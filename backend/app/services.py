"""Transaction-scoped repository operations. Caller owns commit/rollback."""
from hashlib import sha256
from uuid import uuid4
import json
from sqlalchemy import select, insert, update, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from fastapi.encoders import jsonable_encoder
from . import models as m
from .domain import workflow as w, policy, generation as g
from .domain.errors import DomainError
from .domain.naming import normalize_name
from .domain.titles import display_title, task_code
from .domain.timeslot import time_slot

def fail(code,msg): raise DomainError(code,msg)
def one(db,table,ident,lock=False):
    q=select(table).where(table.c.id==ident)
    if lock: q=q.with_for_update()
    row=db.execute(q).mappings().one_or_none()
    if row is None: fail('NOT_FOUND',f'{table.name} not found')
    return dict(row)
def rows(db,q): return [dict(x) for x in db.execute(q).mappings()]
def now(db): return db.scalar(select(func.clock_timestamp()))
def add(db,table,**values): return dict(db.execute(insert(table).values(**values).returning(table)).mappings().one())
def change(db,table,ident,**values): return dict(db.execute(update(table).where(table.c.id==ident).values(**values).returning(table)).mappings().one())
def assigned(db,actor,sid): return db.scalar(select(m.assignment.c.user_id).where(m.assignment.c.user_id==actor['id'],m.assignment.c.session_id==sid)) is not None
def permit(db,actor,action,sid=None,performer=None):
    policy.authorize(action,actor['role'],is_active=actor['is_active'],assigned_to_session=assigned(db,actor,sid) if sid else False,is_attempt_performer=performer==actor['id'])
def read_session(db,actor,sid):
    if not actor['is_active'] or (actor['role']==policy.OPERATOR and not assigned(db,actor,sid)): fail('UNAUTHORIZED_ACTION','Session access denied')
    return one(db,m.work_session,sid)
def audit(db,actor,key,action,table,ident,before,after,reason=None):
    add(db,m.audit,actor_id=actor['id'],action=action,entity_type=table.name,entity_id=ident,old_state=jsonable_encoder(before),new_state=jsonable_encoder(after),reason=reason,request_id=str(uuid4()),idempotency_key=key)
def authorize_replay(db,actor,scope):
    """Recheck current permissions, without reapplying historical state transitions."""
    if scope == 'open_session':
        permit(db,actor,'open_session'); return
    action,ident,*rest=scope
    if action in ('generate','close','reopen'):
        permit(db,actor,action if action=='generate' else action+'_session',ident); return
    t=one(db,m.task,ident)
    performer=None
    if action in ('complete','abort'):
        a=one(db,m.attempt,rest[0])
        if a['task_id']!=ident: fail('INVALID_REQUEST','Attempt does not belong to task')
        performer=a['performer_id']
    permit(db,actor,{'delete':'delete_pending'}.get(action,action),t['session_id'],performer)

def command(db,actor,key,scope,payload,fn):
    """Serialize same actor/key with transaction advisory lock, including initially missing records."""
    if not key or not key.strip() or '\x00' in key or len(key)>128: fail('INVALID_REQUEST','Idempotency key required (max 128 characters)')
    digest=sha256(json.dumps(jsonable_encoder([scope,payload]),sort_keys=True,separators=(',',':')).encode()).hexdigest()
    lock=int.from_bytes(sha256(f"{actor['id']}:{key}".encode()).digest()[:8],'big',signed=True)
    db.execute(select(func.pg_advisory_xact_lock(lock)))
    current=one(db,m.user,actor['id'])
    if not current['is_active'] or current['role']!=actor['role']: fail('UNAUTHORIZED_ACTION','User permissions changed; retry with current identity')
    existing=db.execute(select(m.idempotency).where(m.idempotency.c.user_id==actor['id'],m.idempotency.c.key==key)).mappings().one_or_none()
    if existing:
        if existing['request_hash']!=digest: fail('IDEMPOTENCY_CONFLICT','Key already used for another request')
        authorize_replay(db,current,scope)
        return existing['response_json']
    result=jsonable_encoder(fn())
    db.execute(insert(m.idempotency).values(user_id=actor['id'],key=key,request_hash=digest,status_code=200,response_json=result))
    return result

def session_open(db,actor,key,p):
    permit(db,actor,'open_session') # provisional privileged opening policy
    shift=one(db,m.shift,p['shift_id']); site=one(db,m.site,p['site_id'])
    if not shift['active'] or not site['active']: fail('INVALID_REQUEST','Inactive shift or site')
    values=dict(session_date=p['session_date'],shift_id=shift['id'],site_id=site['id'],shift_start=shift['start_time'],shift_end=shift['end_time'],prefix=p.get('prefix','A'))
    created=db.execute(pg_insert(m.work_session).values(**values).on_conflict_do_nothing(index_elements=['session_date','shift_id','site_id']).returning(m.work_session)).mappings().one_or_none()
    if created:
        result=dict(created); audit(db,actor,key,'open_session',m.work_session,result['id'],None,result); return result
    return dict(db.execute(select(m.work_session).where(m.work_session.c.session_date==p['session_date'],m.work_session.c.shift_id==shift['id'],m.work_session.c.site_id==site['id'])).mappings().one())
def session_transition(db,actor,key,sid,action,reason=None):
    s=one(db,m.work_session,sid,True); permit(db,actor,action+'_session',sid)
    if action=='close':
        if s['status']!='open': fail('INVALID_STATE_TRANSITION','Already closed')
        running=db.scalar(select(m.attempt.c.id).join(m.task,m.task.c.id==m.attempt.c.task_id).where(m.task.c.session_id==sid,m.attempt.c.state==w.A_RUNNING).limit(1))
        if running: fail('INVALID_STATE_TRANSITION','Running attempts prevent closure')
        result=change(db,m.work_session,sid,status='closed',closed_at=now(db),closed_by=actor['id'])
    else:
        if s['status']!='closed' or not reason or not reason.strip(): fail('INVALID_STATE_TRANSITION','Closed session and reason required')
        result=change(db,m.work_session,sid,status='open',closed_at=None,closed_by=None)
    audit(db,actor,key,action+'_session',m.work_session,sid,s,result,reason); return result

def generation_plan(db,actor,sid,p,lock=False):
    s=one(db,m.work_session,sid,lock); permit(db,actor,'generate',sid)
    if s['status']!='open': fail('SESSION_CLOSED','Session is closed')
    env=one(db,m.environment,p['environment_id']); op=one(db,m.operation,p['operation_id']); station=one(db,m.workstation,p['workstation_id']) if p.get('workstation_id') else None
    if not env['active'] or not op['active'] or (station and (not station['active'] or station['environment_id']!=env['id'])): fail('INVALID_GENERATION_REQUEST','Invalid or inactive catalogue selection')
    roles=tuple(db.scalars(select(m.role.c.role_key).where(m.role.c.operation_id==op['id']).order_by(m.role.c.position)))
    spec=g.OperationSpec(op['code'],op['name'],op['pattern'],op['group_size'] or 2,roles,op['title_template'])
    if (spec.pattern==g.ROLES and p.get('materials')) or (spec.pattern!=g.ROLES and p.get('role_materials')): fail('INVALID_GENERATION_REQUEST','Input does not match operation pattern')
    existing=set((str(t['environment_id']),str(t['workstation_id']) if t['workstation_id'] else None,op['code'],t['signature']) for t in rows(db,select(m.task).where(m.task.c.session_id==sid,m.task.c.environment_id==env['id'],m.task.c.workstation_id==p.get('workstation_id'),m.task.c.operation_id==op['id'],m.task.c.status!='deleted')))
    req=g.GenerationRequest(spec,str(env['id']),str(station['id']) if station else None,station['name'] if station else '',tuple(p.get('materials',[])),{k:tuple(v) for k,v in p.get('role_materials',{}).items()})
    return g.generate(req,existing)
def generate_batch(db,actor,key,sid,p):
    result=generation_plan(db,actor,sid,p,True)
    b=add(db,m.batch,session_id=sid,environment_id=p['environment_id'],workstation_id=p.get('workstation_id'),operation_id=p['operation_id'],requested_by=actor['id'],request_key=key,created_count=len(result.created),skipped_count=len(result.skipped))
    inputs=[(None,n) for n in p.get('materials',[])]+[(r,n) for r,ns in p.get('role_materials',{}).items() for n in ns]
    for pos,(r,n) in enumerate(inputs,1): db.execute(insert(m.batch_input).values(batch_id=b['id'],position=pos,role_key=r,name_display=n,name_normalized=normalize_name(n)))
    tasks=[]
    for t in result.created:
        row=add(db,m.task,session_id=sid,batch_id=b['id'],environment_id=p['environment_id'],workstation_id=p.get('workstation_id'),operation_id=p['operation_id'],title_body=t.title_body,signature=t.signature,signature_hash=sha256(t.signature.encode()).hexdigest())
        for pos,(r,n) in enumerate(t.materials,1): db.execute(insert(m.material).values(task_id=row['id'],position=pos,role_key=r,name_display=n,name_normalized=normalize_name(n)))
        tasks.append(row)
    audit(db,actor,key,'generate',m.batch,b['id'],None,b)
    return {'batch':b,'tasks':tasks,'skipped':result.skipped,'collapsed_inputs':result.collapsed_inputs}
def detail(db,tid):
    t=one(db,m.task,tid); at=rows(db,select(m.attempt).where(m.attempt.c.task_id==tid).order_by(m.attempt.c.attempt_number)); effective=w.effective_attempt(views(at))
    devices={d['attempt_id']:d for d in rows(db,select(m.device).join(m.attempt,m.attempt.c.id==m.device.c.attempt_id).where(m.attempt.c.task_id==tid))}
    for a in at:
        a['device']=devices.get(a['id'])
        a['elapsed_seconds']=w.elapsed_seconds(a['started_at'],a['ended_at']) if a['ended_at'] else None
    return {**t,'task_id':task_code(t['task_prefix'],t['task_seq']) if t['task_seq'] else None,'title':display_title(t['title_body'],t['task_prefix'],t['task_seq']),'time_slot':time_slot(t['first_started_at']) if t['first_started_at'] else None,'materials':rows(db,select(m.material).where(m.material.c.task_id==tid).order_by(m.material.c.position)),'attempts':at,'effective_attempt_number':effective.number if effective else None,'server_time':now(db)}
def views(at): return [w.AttemptView(a['attempt_number'],a['state'],a['invalid']) for a in at]
def task_command(db,actor,key,tid,action,p,attempt_id=None):
    initial=one(db,m.task,tid); s=one(db,m.work_session,initial['session_id'],True); t=one(db,m.task,tid,True)
    at=rows(db,select(m.attempt).where(m.attempt.c.task_id==tid).order_by(m.attempt.c.attempt_number).with_for_update()); last=at[-1] if at else None
    permit(db,actor,{'delete':'delete_pending'}.get(action,action),s['id'],last['performer_id'] if last else None)
    opened=s['status']=='open'; reason=p.get('reason'); a=None; before_a=last
    if action=='start':
        running=db.scalar(select(m.attempt.c.id).where(m.attempt.c.performer_id==actor['id'],m.attempt.c.state==w.A_RUNNING).limit(1))
        outcome=w.start(t['status'],opened,bool(running)); stamp=now(db)
        values={'status':outcome.task_state}
        if outcome.allocate_task_id:
            values.update(task_prefix=s['prefix'],task_seq=s['next_task_seq'],first_started_at=stamp); change(db,m.work_session,s['id'],next_task_seq=s['next_task_seq']+1)
        if outcome.create_attempt:
            if p.get('allocated_seconds') is None: fail('INVALID_REQUEST','Allocated seconds required for new attempt')
            a=add(db,m.attempt,task_id=tid,attempt_number=w.next_attempt_number(views(at)),performer_id=actor['id'],requested_by=actor['id'],state=w.A_RUNNING,allocated_seconds=p['allocated_seconds'],started_at=stamp); before_a=None
        else:
            if not last or last['state']!=w.A_NOT_STARTED: fail('INVALID_STATE_TRANSITION','Prepared attempt missing')
            if p.get('allocated_seconds') not in (None,last['allocated_seconds']): fail('INVALID_REQUEST','Prepared duration cannot be changed at Start')
            a=change(db,m.attempt,last['id'],performer_id=actor['id'],state=w.A_RUNNING,started_at=stamp)
        new=change(db,m.task,tid,**values)
    elif action=='retake':
        state=w.retake(t['status'],opened,last['attempt_number'] if last else 0,p['expected_last']); a=add(db,m.attempt,task_id=tid,attempt_number=w.next_attempt_number(views(at)),requested_by=actor['id'],state=w.A_NOT_STARTED,allocated_seconds=p.get('allocated_seconds') or last['allocated_seconds']); before_a=None; new=change(db,m.task,tid,status=state)
    elif action in ('complete','abort'):
        if not last or last['id']!=attempt_id: fail('STALE_ATTEMPT','Attempt is not current')
        state,astate=w.complete(t['status'],last['state']) if action=='complete' else w.abort(t['status'],last['state'],views(at),reason or '')
        vals={'state':astate,'ended_at':now(db)}
        if action=='complete': vals.update(cycles=p.get('cycles'),captured_minutes=p.get('captured_minutes'))
        else: vals['abort_reason']=reason
        a=change(db,m.attempt,last['id'],**vals); new=change(db,m.task,tid,status=state)
        if action=='complete' and p.get('device'):
            device=dict(db.execute(insert(m.device).values(attempt_id=a['id'],**p['device']).returning(m.device)).mappings().one())
            audit(db,actor,key,'record_device',m.device,a['id'],None,device)
    elif action=='delete':
        new=change(db,m.task,tid,status=w.delete(t['status']),deleted_at=now(db))
    elif action=='void':
        new=change(db,m.task,tid,status=w.void(t['status'],any(x['state']==w.A_RUNNING for x in at),reason or ''),void_reason=reason)
    else: fail('INVALID_REQUEST','Unknown command')
    audit(db,actor,key,action,m.task,tid,t,new,reason)
    if a: audit(db,actor,key,action,m.attempt,a['id'],before_a,a,reason)
    return detail(db,tid)
