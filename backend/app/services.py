"""Transaction-scoped repository operations. Caller owns commit/rollback."""
from hashlib import sha256
from uuid import uuid4
import json
from sqlalchemy import or_, and_, select, insert, update, delete, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from fastapi.encoders import jsonable_encoder
from . import models as m
from .domain import workflow as w, policy, generation as g
from .domain.errors import DomainError
from .domain.naming import normalize_name
from .domain.operations import custom_spec, signature_key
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
    # Only the loopback API identity dependency can set this internal capability.
    if actor.get('_local_pilot') and actor['role']==policy.OPERATOR and actor['is_active'] and action in ('open_session','manage_catalogue') and sid is None: return
    member=assigned(db,actor,sid) if sid else False
    policy.authorize(action,actor['role'],is_active=actor['is_active'],assigned_to_session=member,is_attempt_performer=performer==actor['id'])
    # Phase 3G: older command paths must not bypass supervisor history/recovery scope.
    if sid and actor['role']==policy.SUPERVISOR and not member:
        fail('UNAUTHORIZED_ACTION','Supervisor is not assigned to this session')
def read_session(db,actor,sid):
    if not actor['is_active'] or (actor['role'] in (policy.OPERATOR,policy.SUPERVISOR) and not assigned(db,actor,sid)): fail('UNAUTHORIZED_ACTION','Session access denied')
    return one(db,m.work_session,sid)
def require_task_owner(actor, task):
    if actor['role'] == policy.OPERATOR and task['generated_by'] != actor['id']:
        fail('UNAUTHORIZED_ACTION', 'Task belongs to another operator')

def audit(db,actor,key,action,table,ident,before,after,reason=None):
    add(db,m.audit,actor_id=actor['id'],action=action,entity_type=table.name,entity_id=ident,old_state=jsonable_encoder(before),new_state=jsonable_encoder(after),reason=reason,request_id=str(uuid4()),idempotency_key=key)
def authorize_replay(db,actor,scope,payload):
    """Recheck current permissions, without reapplying historical state transitions."""
    if isinstance(scope,list) and scope[0]=='catalogue_create':
        permit(db,actor,'manage_catalogue'); return
    if scope == 'open_session':
        permit(db,actor,'open_session')
        sid=db.scalar(select(m.work_session.c.id).where(m.work_session.c.session_date==payload['session_date'],m.work_session.c.shift_id==payload['shift_id'],m.work_session.c.site_id==payload['site_id']))
        if sid: read_session(db,actor,sid)
        return
    action,ident,*rest=scope
    if action in ('allocate','edit_equipment'):
        permit(db,actor,'allocate_equipment',ident); return
    if action == 'resolve_workspace':
        permit(db,actor,'generate',ident); return
    if action=='delete_tasks':
        permit(db,actor,'delete_pending',ident)
        for tid in payload['task_ids']:
            require_task_owner(actor, one(db,m.task,tid))
        return
    if action in ('generate','close','reopen'):
        permit(db,actor,action if action=='generate' else action+'_session',ident); return
    if action in ('history_correct','history_recover'):
        from . import history
        if action=='history_correct': history.authorize_correction(db,actor,ident,rest[0])
        else: history.authorize_recovery(db,actor,ident)
        return
    t=one(db,m.task,ident)
    if action not in ('complete','abort','finish','leave'):
        require_task_owner(actor,t)
    performer=None
    if action in ('complete','abort','finish'):
        a=one(db,m.attempt,rest[0])
        if a['task_id']!=ident: fail('INVALID_REQUEST','Attempt does not belong to task')
        performer=a['performer_id']
    permit(db,actor,{'delete':'delete_pending','switch_gripper':'generate'}.get(action,action),t['session_id'],performer)
    if action=='switch_gripper':
        if t['generated_by']!=actor['id']:
            fail('UNAUTHORIZED_ACTION','Only the task generator can move unfinished work')
    if action=='retake' and payload.get('allocation_id')!=t['allocation_id']:
        permit(db,actor,'generate',t['session_id'])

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
        authorize_replay(db,current | ({'_local_pilot':True} if actor.get('_local_pilot') else {}),scope,payload)
        if isinstance(scope,list) and scope[0]=='pick':
            active=selection_for_actor(db,current['id'])
            if not active or str(active['id'])!=existing['response_json'].get('selection_id'):
                fail('STALE_SELECTION','Selection has changed; pick the task again')
        response=existing['response_json']
        if current['role']==policy.OPERATOR and isinstance(response,dict) and 'attempts' in response:
            # Pre-upgrade responses may carry another operator's attempt details.
            actor_id=str(current['id'])
            attempts=[item for item in response['attempts']
                      if item['performer_id']==actor_id
                      or (item['performer_id'] is None and item['requested_by']==actor_id)]
            effective=w.effective_attempt(views(attempts))
            return response|{'attempts':attempts,'effective_attempt_number':effective.number if effective else None}
        return response
    result=jsonable_encoder(fn())
    db.execute(insert(m.idempotency).values(user_id=actor['id'],key=key,request_hash=digest,status_code=200,response_json=result))
    return result

def session_open(db,actor,key,p):
    permit(db,actor,'open_session') # provisional privileged opening policy
    shift=one(db,m.shift,p['shift_id']); site=one(db,m.site,p['site_id'])
    if not shift['active'] or not site['active']: fail('INVALID_REQUEST','Inactive shift or site')
    from .dashboard import visible_at, catalogue_for_site
    db.execute(select(func.pg_advisory_xact_lock(3190305)))
    if not db.scalar(select(m.shift.c.id).where(m.shift.c.id==shift['id'],visible_at(m.shift,m.site_shift,site['id']))): fail('INVALID_REQUEST','Shift belongs to another site')
    existing=db.execute(select(m.work_session).where(m.work_session.c.session_date==p['session_date'],m.work_session.c.shift_id==shift['id'],m.work_session.c.site_id==site['id'])).mappings().one_or_none()
    if existing:
        enroll_local(db,actor,key,existing)
        read_session(db,actor,existing['id'])
        return dict(existing)
    if shift['id'] not in {x['id'] for x in catalogue_for_site(db,site['id'])['shift']}: fail('INVALID_REQUEST','Use the site-specific shift schedule for new sessions')
    values=dict(session_date=p['session_date'],shift_id=shift['id'],site_id=site['id'],shift_start=shift['start_time'],shift_end=shift['end_time'],prefix=p.get('prefix','A'))
    created=db.execute(pg_insert(m.work_session).values(**values).on_conflict_do_nothing(index_elements=['session_date','shift_id','site_id']).returning(m.work_session)).mappings().one_or_none()
    if created:
        result=dict(created)
        audit(db,actor,key,'open_session',m.work_session,result['id'],None,result)
        # Preserve ability of a supervisor to open and work in a new session.
        # No self-enrolment into sessions already created by somebody else.
        if actor['role']==policy.SUPERVISOR:
            member=add(db,m.assignment,session_id=result['id'],user_id=actor['id'],assigned_by=actor['id'])
            audit(db,actor,key,'assign_session_creator',m.work_session,result['id'],None,member)
        enroll_local(db,actor,key,result)
        return result
    result=dict(db.execute(select(m.work_session).where(m.work_session.c.session_date==p['session_date'],m.work_session.c.shift_id==shift['id'],m.work_session.c.site_id==site['id'])).mappings().one())
    enroll_local(db,actor,key,result)
    read_session(db,actor,result['id'])
    return result
def enroll_local(db,actor,key,session):
    if not actor.get('_local_pilot'): return
    if session['status']!='open': fail('SESSION_CLOSED','Session is closed; choose another shift or date')
    member=db.execute(pg_insert(m.assignment).values(session_id=session['id'],user_id=actor['id'],assigned_by=actor['id']).on_conflict_do_nothing(index_elements=['session_id','user_id']).returning(m.assignment)).mappings().one_or_none()
    if member: audit(db,actor,key,'local_self_enrollment',m.work_session,session['id'],None,dict(member))
def session_transition(db,actor,key,sid,action,reason=None):
    execution_lock(db)
    s=one(db,m.work_session,sid,True); permit(db,actor,action+'_session',sid)
    if action=='close':
        if s['status']!='open': fail('INVALID_STATE_TRANSITION','Already closed')
        running=db.scalar(select(m.attempt.c.id).join(m.task,m.task.c.id==m.attempt.c.task_id).where(m.task.c.session_id==sid,m.attempt.c.state==w.A_RUNNING).limit(1))
        if running: fail('INVALID_STATE_TRANSITION','Running attempts prevent closure')
        for selected in rows(db,select(m.selection).join(m.allocation,m.allocation.c.id==m.selection.c.allocation_id).where(m.allocation.c.session_id==sid)):
            release_selection(db,actor,key,selected,'Session closed')
        result=change(db,m.work_session,sid,status='closed',closed_at=now(db),closed_by=actor['id'])
    else:
        if s['status']!='closed' or not reason or not reason.strip(): fail('INVALID_STATE_TRANSITION','Closed session and reason required')
        result=change(db,m.work_session,sid,status='open',closed_at=None,closed_by=None)
    audit(db,actor,key,action+'_session',m.work_session,sid,s,result,reason); return result

def equipment_values(p):
    left=p['umi_left'].strip(); right=p['umi_right'].strip()
    if not normalize_name(left) or not normalize_name(right) or normalize_name(left)==normalize_name(right):
        fail('INVALID_REQUEST','Two distinct gripper identifiers required')
    trinet=(p.get('trinet') or '').strip() or None
    cards=p.get('sd_cards')
    if cards is not None:
        if any(not normalize_name(x) for x in cards): fail('INVALID_REQUEST','Blank SD card number')
        cards=list(dict.fromkeys(x.strip() for x in cards))
    return dict(prefix=p['prefix'],umi_left=left,umi_right=right,trinet=trinet,sd_cards=cards)

def check_equipment_conflicts(db,sid,values,exclude=None):
    def n(v): return normalize_name(v) if v else None
    def pair(row): return {n(row['umi_left']),n(row['umi_right'])}-{None}
    ids=pair(values); trinet=n(values['trinet'])
    for existing in rows(db,select(m.allocation).where(m.allocation.c.session_id==sid)):
        if existing['id']==exclude: continue
        if existing['prefix']==values['prefix'] or ids.intersection(pair(existing)) or (trinet and trinet==n(existing['trinet'])):
            fail('DATA_CONFLICT','Prefix or equipment already allocated in this session')
        # Retain identity across component replacements, without reserving every
        # old component independently. A prior full pair or Trinet is not a new allocation.
        old_versions=rows(db,select(m.audit.c.old_state).where(m.audit.c.entity_type==m.allocation.name,m.audit.c.entity_id==existing['id'],m.audit.c.action=='edit_equipment'))
        for v in old_versions:
            old=v['old_state']
            if old and (ids==pair(old) or (trinet and trinet==n(old['trinet']))):
                fail('DATA_CONFLICT','Equipment was already assigned in this session; edit the existing allocation')

def create_allocation(db,actor,key,sid,p):
    session=one(db,m.work_session,sid,True); permit(db,actor,'allocate_equipment',sid)
    if session['status']!='open': fail('SESSION_CLOSED','Session is closed')
    values=equipment_values(p); check_equipment_conflicts(db,sid,values)
    start=p.get('starting_task_number')
    if start is not None and (type(start) is not int or not 1<=start<=999999): fail('INVALID_REQUEST','Starting task number must be an integer from 1 to 999999')
    result=add(db,m.allocation,session_id=sid,next_task_seq=start if start is not None else 1,**values)
    audit(db,actor,key,'allocate',m.allocation,result['id'],None,result); return result

def edit_allocation(db,actor,key,sid,gid,p):
    execution_lock(db)
    session=one(db,m.work_session,sid,True); permit(db,actor,'allocate_equipment',sid)
    if session['status']!='open': fail('SESSION_CLOSED','Session is closed')
    old=selected_allocation(db,sid,gid)
    expected={k:old[k] for k in ('prefix','umi_left','umi_right','trinet','sd_cards')}
    if p['expected']!=expected: fail('STALE_EQUIPMENT','Equipment was changed by another user; reload before editing')
    values=equipment_values(p)
    if not p['reason'].strip(): fail('INVALID_REQUEST','Equipment edit requires a reason')
    if db.scalar(select(m.selection.c.id).where(m.selection.c.allocation_id==gid)) or db.scalar(select(m.attempt.c.id).join(m.task,m.task.c.id==m.attempt.c.task_id).where(m.task.c.allocation_id==gid,m.attempt.c.state==w.A_RUNNING).limit(1)):
        fail('EQUIPMENT_BUSY','Finish or leave the selected task before changing equipment')
    if old['prefix']!=values['prefix'] and (old['next_task_seq']!=1 or db.scalar(select(m.task.c.id).where(m.task.c.allocation_id==gid,m.task.c.first_started_at.is_not(None)).limit(1))):
        fail('INVALID_STATE_TRANSITION','Task ID prefix is fixed after execution begins')
    check_equipment_conflicts(db,sid,values,exclude=gid)
    result=change(db,m.allocation,gid,**values)
    audit(db,actor,key,'edit_equipment',m.allocation,gid,old,result,p['reason']); return result

def equipment_suggestions(db,actor,sid):
    session=read_session(db,actor,sid)
    # Return configuration only, not prior operators, task IDs, or prefixes.
    q=select(m.allocation.c.umi_left,m.allocation.c.umi_right,m.allocation.c.trinet,m.allocation.c.sd_cards).join(m.work_session,m.work_session.c.id==m.allocation.c.session_id).where(m.work_session.c.site_id==session['site_id'],m.allocation.c.umi_left.is_not(None),m.allocation.c.umi_right.is_not(None)).order_by(m.work_session.c.session_date.desc(),m.work_session.c.shift_start.desc(),m.allocation.c.id).limit(200)
    result=[]; seen=set()
    for item in rows(db,q):
        k=json.dumps(item,sort_keys=True)
        if k not in seen: result.append(item); seen.add(k)
    return result[:100]

def selected_allocation(db,sid,ident,verified=False):
    a=one(db,m.allocation,ident)
    if a['session_id']!=sid: fail('INVALID_REQUEST','Gripper allocation belongs to another session')
    if verified and (a['umi_left'] is None or a['umi_right'] is None): fail('INVALID_REQUEST','Legacy allocation needs verified equipment before new work')
    return a

def operation_spec(db, p):
    if bool(p.get('operation_id')) == bool(p.get('custom_operation')):
        fail('INVALID_GENERATION_REQUEST','Select an existing operation or enter a custom operation, not both')
    if p.get('custom_operation'):
        return custom_spec(p['custom_operation'])
    op=one(db,m.operation,p['operation_id'])
    if not op['active']: fail('INVALID_GENERATION_REQUEST','Inactive operation')
    roles=tuple(db.scalars(select(m.role.c.role_key).where(m.role.c.operation_id==op['id']).order_by(m.role.c.position)))
    return g.OperationSpec(op['code'],op['name'],op['pattern'],op['group_size'] or 2,roles,op['title_template'],op['allow_repeated_materials'])

def matching_tasks(db,sid,allocation_id,environment_id,workstation_id,operation_name,generated_by):
    # Session row lock held by every generation / cross-equipment repeat writer.
    # Include inactive presets: historical tasks still protect against duplicates.
    q=select(m.task.c.signature,m.operation.c.name).join(m.operation,m.operation.c.id==m.task.c.operation_id).where(m.task.c.session_id==sid,m.task.c.allocation_id==allocation_id,m.task.c.environment_id==environment_id,m.task.c.workstation_id==workstation_id,m.task.c.generated_by==generated_by,m.task.c.status!='deleted')
    return [r['signature'] for r in rows(db,q) if normalize_name(r['name'])==normalize_name(operation_name)]

def save_operation(db,actor,key,p,spec):
    if p.get('operation_id'): return p['operation_id']
    # Serialize catalogue preset creation across sessions; no lock during preview.
    db.execute(select(func.pg_advisory_xact_lock(3190306)))
    # Reuse exact active presets, including seeded definitions. Other patterns/templates
    # are immutable variants of the same normalized business operation.
    for op in rows(db,select(m.operation).order_by(m.operation.c.id)):
        if normalize_name(op['name'])!=normalize_name(spec.name) or op['pattern']!=spec.pattern or (op['group_size'] or 2)!=spec.group_size or op['title_template']!=spec.title_template or op['allow_repeated_materials']!=spec.allow_repeated_materials: continue
        roles=tuple(db.scalars(select(m.role.c.role_key).where(m.role.c.operation_id==op['id']).order_by(m.role.c.position)))
        if roles!=spec.role_keys: continue
        if not op['active']: fail('INVALID_GENERATION_REQUEST','Matching operation preset is inactive')
        return op['id']
    op=add(db,m.operation,code=spec.code,name=spec.name,pattern=spec.pattern,group_size=spec.group_size if spec.pattern==g.GROUP else None,title_template=spec.title_template,allow_repeated_materials=spec.allow_repeated_materials)
    for pos,role in enumerate(spec.role_keys,1): db.execute(insert(m.role).values(operation_id=op['id'],role_key=role,position=pos))
    audit(db,actor,key,'create_operation',m.operation,op['id'],None,op|{'role_keys':list(spec.role_keys)})
    return op['id']

def generation_plan(db,actor,sid,p,lock=False):
    session=one(db,m.work_session,sid,lock); permit(db,actor,'generate',sid)
    if session['status']!='open': fail('SESSION_CLOSED','Session is closed')
    selected_allocation(db,sid,p['allocation_id'],verified=True)
    from .dashboard import visible_at
    if not db.scalar(select(m.environment.c.id).where(m.environment.c.id==p['environment_id'],visible_at(m.environment,m.site_environment,session['site_id']))): fail('INVALID_GENERATION_REQUEST','Environment belongs to another site')
    env=one(db,m.environment,p['environment_id']); station=one(db,m.workstation,p['workstation_id']) if p.get('workstation_id') else None
    if not env['active'] or (station and (not station['active'] or station['environment_id']!=env['id'])): fail('INVALID_GENERATION_REQUEST','Invalid or inactive catalogue selection')
    spec=operation_spec(db,p)
    if (spec.pattern==g.ROLES and p.get('materials')) or (spec.pattern!=g.ROLES and p.get('role_materials')): fail('INVALID_GENERATION_REQUEST','Input does not match operation pattern')
    existing={signature_key(sig) for sig in matching_tasks(db,sid,p['allocation_id'],env['id'],p.get('workstation_id'),spec.name,actor['id'])}
    req=g.GenerationRequest(spec,str(env['id']),str(station['id']) if station else None,station['name'] if station else '',tuple(p.get('materials',[])),{k:tuple(v) for k,v in p.get('role_materials',{}).items()})
    planned=g.generate(req)
    return g.GenerationResult([t for t in planned.created if signature_key(t.signature) not in existing],[g.SkippedTask(t,'ALREADY_EXISTS') for t in planned.created if signature_key(t.signature) in existing],planned.collapsed_inputs)

def generate_batch(db,actor,key,sid,p):
    result=generation_plan(db,actor,sid,p,True)
    p=p|{'operation_id':save_operation(db,actor,key,p,operation_spec(db,p))}
    b=add(db,m.batch,session_id=sid,allocation_id=p['allocation_id'],environment_id=p['environment_id'],workstation_id=p.get('workstation_id'),operation_id=p['operation_id'],requested_by=actor['id'],request_key=key,created_count=len(result.created),skipped_count=len(result.skipped))
    inputs=[(None,n) for n in p.get('materials',[])]+[(r,n) for r,ns in p.get('role_materials',{}).items() for n in ns]
    # Send batch rows together instead of one network round trip per input,
    # task and material. Explicit UUIDs keep material linkage and response order
    # independent of PostgreSQL RETURNING order. The original transaction,
    # locks, constraints, audit event and idempotency record still apply.
    input_rows=[dict(batch_id=b['id'],position=pos,role_key=r,name_display=n,name_normalized=normalize_name(n)) for pos,(r,n) in enumerate(inputs,1)]
    if input_rows: db.execute(insert(m.batch_input),input_rows)
    task_rows=[]; material_rows=[]
    for t in result.created:
        tid=uuid4()
        task_rows.append(dict(id=tid,session_id=sid,allocation_id=p['allocation_id'],batch_id=b['id'],generated_by=actor['id'],environment_id=p['environment_id'],workstation_id=p.get('workstation_id'),operation_id=p['operation_id'],title_body=t.title_body.upper(),signature=t.signature,signature_hash=sha256(t.signature.encode()).hexdigest()))
        # Preserve unique material rows; the canonical signature contains all occurrences.
        quantities={}
        for r,n in t.materials:
            k=(r,n); quantities[k]=quantities.get(k,0)+1
        material_rows.extend(dict(task_id=tid,position=pos,role_key=r,name_display=n,name_normalized=normalize_name(n),quantity=q) for pos,((r,n),q) in enumerate(quantities.items(),1))
    tasks=[]
    if task_rows:
        returned={row['id']:dict(row) for row in db.execute(insert(m.task).returning(m.task),task_rows).mappings()}
        tasks=[returned[row['id']] for row in task_rows]
    if material_rows: db.execute(insert(m.material),material_rows)
    audit(db,actor,key,'generate',m.batch,b['id'],None,b)
    return {'batch':b,'tasks':tasks,'skipped':result.skipped,'collapsed_inputs':result.collapsed_inputs}
def repeat_on_gripper(db,actor,key,source,allocation,p):
    """Explicit cross-gripper repeat. Caller holds the session and source task locks.

    Copies exactly the selected task's material snapshot, never other batch inputs.
    The result is a new Pending task, not a started attempt or a retake of the source.
    """
    permit(db,actor,'generate',source['session_id'])
    if p.get('allocated_seconds') is not None:
        fail('INVALID_REQUEST','Allocate duration when starting the new task')
    env=one(db,m.environment,source['environment_id']); op=one(db,m.operation,source['operation_id'])
    station=one(db,m.workstation,source['workstation_id']) if source['workstation_id'] else None
    if not env['active'] or not op['active'] or (station and not station['active']):
        fail('INVALID_GENERATION_REQUEST','Cannot repeat using inactive catalogue entries')
    existing=signature_key(source['signature']) in {signature_key(sig) for sig in matching_tasks(db,source['session_id'],allocation['id'],source['environment_id'],source['workstation_id'],op['name'],actor['id'])}
    if existing: fail('DUPLICATE_GENERATION','Matching task already exists for destination gripper; open that task instead')
    materials=rows(db,select(m.material).where(m.material.c.task_id==source['id']).order_by(m.material.c.position))
    if not materials: fail('INVALID_GENERATION_REQUEST','Source task has no recorded materials')
    context={k:source[k] for k in ('session_id','environment_id','workstation_id','operation_id')}|{'allocation_id':allocation['id']}
    b=add(db,m.batch,**context,requested_by=actor['id'],request_key=key,created_count=1,skipped_count=0)
    new=add(db,m.task,**context,batch_id=b['id'],generated_by=actor['id'],title_body=source['title_body'].upper(),signature=source['signature'],signature_hash=source['signature_hash'])
    for item in materials:
        values={k:item[k] for k in ('position','role_key','name_display','name_normalized')}
        db.execute(insert(m.batch_input).values(batch_id=b['id'],**values))
        db.execute(insert(m.material).values(task_id=new['id'],quantity=item['quantity'],**values))
    audit(db,actor,key,'generate',m.batch,b['id'],None,b)
    audit(db,actor,key,'repeat_on_gripper',m.task,new['id'],None,new|{'source_task_id':source['id']})
    return detail(db,new['id'])|{'repeat_source_task_id':source['id']}

def switch_gripper(db,actor,key,tid,destination):
    """Move unfinished work by replacing it atomically and retaining the original audit history."""
    execution_lock(db)
    source=one(db,m.task,tid)
    require_task_owner(actor,source)
    permit(db,actor,'generate',source['session_id'])
    session=one(db,m.work_session,source['session_id'],True)
    source=one(db,m.task,tid,True)
    # Preserve generator attribution even for privileged operators.
    if source['generated_by']!=actor['id']:
        fail('UNAUTHORIZED_ACTION','Only the task generator can move unfinished work')
    if destination==source['allocation_id']:
        fail('INVALID_REQUEST','Choose a different gripper')
    allocation=selected_allocation(db,session['id'],destination,verified=True)
    attempts=rows(db,select(m.attempt).where(m.attempt.c.task_id==tid))
    validate_deletion(source,session['status']=='open',selection_for_task(db,tid),attempts)
    if db.scalar(select(m.selection.c.id).where(m.selection.c.allocation_id==destination)):
        fail('EQUIPMENT_BUSY','Destination gripper is in use')
    replacement=repeat_on_gripper(db,actor,key,source,allocation,{})
    removed=change(db,m.task,tid,status=w.DELETED,deleted_at=now(db))
    audit(db,actor,key,'switch_gripper',m.task,tid,source,
          removed|{'replacement_task_id':replacement['id']})
    return replacement


def execution_lock(db):
    """Pilot-wide short transaction lock for task selection/switch/commands/closure.

    Acquired before session/task locks, never held during physical work. A global
    lock deliberately avoids cross-session deadlocks when a pick aborts old work.
    """
    db.execute(select(func.pg_advisory_xact_lock(24023,1)))

def selection_for_actor(db,actor_id):
    return next(iter(rows(db,select(m.selection).where(m.selection.c.actor_id==actor_id))),None)

def selection_for_task(db,tid):
    return next(iter(rows(db,select(m.selection).where(m.selection.c.task_id==tid))),None)

def release_selection(db,actor,key,selected,reason):
    if selected:
        db.execute(delete(m.selection).where(m.selection.c.id==selected['id']))
        audit(db,actor,key,'release_selection',m.selection,selected['id'],selected,None,reason)

def selection_response(db,tid,actor,notice=None):
    result=detail(db,tid,actor)
    return result|{'notice':notice}

def reserve_selection(db,actor,key,t):
    selected=add(db,m.selection,actor_id=actor['id'],task_id=t['id'],allocation_id=t['allocation_id'])
    audit(db,actor,key,'pick',m.selection,selected['id'],None,selected)
    return selected

def pick_task(db,actor,key,tid):
    execution_lock(db)
    t=one(db,m.task,tid); session=one(db,m.work_session,t['session_id'],True); t=one(db,m.task,tid,True)
    permit(db,actor,'pick',session['id'])
    require_task_owner(actor,t)
    if session['status']!='open': fail('SESSION_CLOSED','Session is closed')
    selected_allocation(db,session['id'],t['allocation_id'],verified=True)
    prior=selection_for_actor(db,actor['id'])
    if prior and prior['task_id']==tid:
        return selection_response(db,tid,actor)
    if t['status'] not in (w.PENDING,w.INCOMPLETE,w.RETAKE_READY): fail('INVALID_STATE_TRANSITION','Task is not available to pick')
    occupied=next(iter(rows(db,select(m.selection).where(m.selection.c.allocation_id==t['allocation_id']))),None)
    if occupied and occupied['actor_id']!=actor['id']: fail('EQUIPMENT_BUSY','Equipment is already selected by another user')
    notice=None
    if prior:
        old=one(db,m.task,prior['task_id'])
        if old['status']==w.IN_PROGRESS:
            running=next(iter(rows(db,select(m.attempt).where(m.attempt.c.task_id==old['id'],m.attempt.c.state==w.A_RUNNING))),None)
            if not running or running['performer_id']!=actor['id']: fail('INVALID_STATE_TRANSITION','Previous attempt cannot be safely aborted')
            old_result=task_command(db,actor,key,old['id'],'abort',{'reason':'Operator picked another task'},running['id'])
            returned=old_result['status']==w.INCOMPLETE
            notice={'code':'PREVIOUS_TASK_ABORTED','task_uuid':old['id'],'title':old['title_body'],'returned_to_available':returned,'message':'Previous task aborted and returned to the available tasks list.' if returned else 'Previous retake aborted. Earlier completed result retained.'}
        else:
            release_selection(db,actor,key,prior,'Operator picked another task before Start')
            notice={'code':'PREVIOUS_SELECTION_RELEASED','task_uuid':old['id'],'title':old['title_body'],'returned_to_available':True,'message':'Previous task selection released. No attempt was started.'}
    reserve_selection(db,actor,key,t)
    result=selection_response(db,tid,actor,notice)
    if notice and prior['allocation_id']==t['allocation_id'] and result['provisional_task_id'] and old['task_seq'] is None:
        notice['message']+=f" Provisional ID {result['provisional_task_id']} released and assigned to the newly selected task."
    return result

def leave_task(db,actor,key,tid,p):
    execution_lock(db)
    t=one(db,m.task,tid); one(db,m.work_session,t['session_id'],True); t=one(db,m.task,tid,True)
    permit(db,actor,'leave',t['session_id'])
    selected=selection_for_task(db,tid)
    if not selected or selected['actor_id']!=actor['id'] or selected['id']!=p['selection_id']:
        fail('STALE_SELECTION','Task selection no longer active')
    if t['status']==w.IN_PROGRESS:
        running=next(iter(rows(db,select(m.attempt).where(m.attempt.c.task_id==tid,m.attempt.c.state==w.A_RUNNING))),None)
        if not running or running['performer_id']!=actor['id']: fail('INVALID_STATE_TRANSITION','No owned running attempt')
        result=task_command(db,actor,key,tid,'abort',{'reason':'Operator left task'},running['id'])
        returned=result['status']==w.INCOMPLETE
        return result|{'notice':{'code':'TASK_ABORTED','task_uuid':tid,'returned_to_available':returned,'message':'Task aborted and returned to the available tasks list.' if returned else 'Retake aborted. Earlier completed result retained.'}}
    release_selection(db,actor,key,selected,'Operator left task before Start')
    return selection_response(db,tid,actor,{'code':'SELECTION_RELEASED','task_uuid':tid,'returned_to_available':True,'message':'Task selection released. No attempt was started.'})

def detail(db,tid,actor=None):
    t=one(db,m.task,tid)
    attempts=select(m.attempt).where(m.attempt.c.task_id==tid).order_by(m.attempt.c.attempt_number)
    if actor and actor['role']==policy.OPERATOR:
        attempts=attempts.where(or_(m.attempt.c.performer_id==actor['id'],
                                   and_(m.attempt.c.performer_id.is_(None),m.attempt.c.requested_by==actor['id'])))
    at=rows(db,attempts)
    effective=w.effective_attempt(views(at))
    devices={d['attempt_id']:d for d in rows(db,select(m.device).join(m.attempt,m.attempt.c.id==m.device.c.attempt_id).where(m.attempt.c.task_id==tid))}
    for a in at:
        a['device']=devices.get(a['id'])
        a['elapsed_seconds']=w.elapsed_seconds(a['started_at'],a['finished_at'] or a['ended_at']) if a['finished_at'] or a['ended_at'] else None
    allocation=one(db,m.allocation,t['allocation_id'])
    occupied=next(iter(rows(db,select(m.selection).where(m.selection.c.allocation_id==t['allocation_id']))),None)
    selected=occupied if occupied and occupied['task_id']==tid else None
    owned=selected if actor and selected and selected['actor_id']==actor['id'] else None
    session_open=one(db,m.work_session,t['session_id'])['status']=='open'
    available=(t['status'] in (w.PENDING,w.INCOMPLETE,w.RETAKE_READY) and not selected
               and (not occupied or (actor is not None and occupied['actor_id']==actor['id']))
               and session_open)
    provisional=task_code(allocation['prefix'],allocation['next_task_seq']) if owned and t['task_seq'] is None else None
    can_delete=(session_open and not selected and t['status'] in (w.PENDING,w.INCOMPLETE)
                and t['task_seq'] is None and not db.scalar(select(m.attempt.c.id).where(m.attempt.c.task_id==tid,m.attempt.c.state!=w.A_ABORTED).limit(1)))
    replacement_id=None
    if t['status']==w.DELETED:
        replacement_id=db.scalar(select(m.audit.c.new_state['replacement_task_id'].astext)
                                 .where(m.audit.c.entity_id==tid,m.audit.c.entity_type=='task',
                                        m.audit.c.action=='switch_gripper').limit(1))
    return {**t,'replacement_task_id':replacement_id,'can_delete':can_delete,'can_switch_gripper':bool(can_delete and actor and t['generated_by']==actor['id']),'session_open':session_open,'selection_id':owned['id'] if owned else None,'selected_by_me':bool(owned),'provisional_task_id':provisional,'provisional_title':display_title(t['title_body'],allocation['prefix'],allocation['next_task_seq']) if provisional else None,'available_to_pick':available,'gripper_allocation':allocation,'task_id':task_code(t['task_prefix'],t['task_seq']) if t['task_seq'] else None,'title':display_title(t['title_body'],t['task_prefix'],t['task_seq']),'time_slot':time_slot(t['first_started_at']) if t['first_started_at'] else None,'materials':rows(db,select(m.material).where(m.material.c.task_id==tid).order_by(m.material.c.position)),'attempts':at,'effective_attempt_number':effective.number if effective else None,'server_time':now(db)}
def views(at): return [w.AttemptView(a['attempt_number'],a['state'],a['invalid']) for a in at]
def task_command(db,actor,key,tid,action,p,attempt_id=None):
    execution_lock(db)
    initial=one(db,m.task,tid); s=one(db,m.work_session,initial['session_id'],True); t=one(db,m.task,tid,True)
    at=rows(db,select(m.attempt).where(m.attempt.c.task_id==tid).order_by(m.attempt.c.attempt_number).with_for_update()); last=at[-1] if at else None
    permit(db,actor,{'delete':'delete_pending'}.get(action,action),s['id'],last['performer_id'] if last else None)
    if action not in ('finish','complete','abort'):
        require_task_owner(actor,t)
    allocation=selected_allocation(db,s['id'],t['allocation_id'])
    if action in ('start','retake'):
        selected=selected_allocation(db,s['id'],p['allocation_id'],verified=True) if p.get('allocation_id') else None
        if selected is None: fail('INVALID_REQUEST','Gripper allocation required')
        if action=='start' and selected['id']!=allocation['id']: fail('INVALID_REQUEST','Start requires the task gripper; create a new task for different grippers')
        if action=='retake' and selected['id']!=allocation['id']:
            w.retake(t['status'],s['status']=='open',last['attempt_number'] if last else 0,p['expected_last'])
            return repeat_on_gripper(db,actor,key,t,selected,p)
    opened=s['status']=='open'; reason=p.get('reason'); a=None; before_a=last
    if action=='start':
        chosen=selection_for_task(db,tid)
        token=p.get('selection_id')
        if token is None or not chosen or chosen['id']!=token or chosen['actor_id']!=actor['id']:
            fail('STALE_SELECTION','Start requires the current Pick selection token')
        running=db.scalar(select(m.attempt.c.id).where(m.attempt.c.performer_id==actor['id'],m.attempt.c.state==w.A_RUNNING).limit(1))
        outcome=w.start(t['status'],opened,bool(running)); stamp=now(db)
        values={'status':outcome.task_state}
        if t['first_started_at'] is None: values['first_started_at']=stamp
        if outcome.create_attempt:
            if p.get('allocated_seconds') is None: fail('INVALID_REQUEST','Allocated seconds required for new attempt')
            a=add(db,m.attempt,task_id=tid,attempt_number=w.next_attempt_number(views(at)),performer_id=actor['id'],requested_by=actor['id'],state=w.A_RUNNING,allocated_seconds=p['allocated_seconds'],started_at=stamp); before_a=None
        else:
            if not last or last['state']!=w.A_NOT_STARTED: fail('INVALID_STATE_TRANSITION','Prepared attempt missing')
            a=change(db,m.attempt,last['id'],performer_id=actor['id'],state=w.A_RUNNING,started_at=stamp,allocated_seconds=p.get('allocated_seconds') or last['allocated_seconds'])
        new=change(db,m.task,tid,**values)
    elif action=='retake':
        state=w.retake(t['status'],opened,last['attempt_number'] if last else 0,p['expected_last']); a=add(db,m.attempt,task_id=tid,attempt_number=w.next_attempt_number(views(at)),requested_by=actor['id'],state=w.A_NOT_STARTED,allocated_seconds=p.get('allocated_seconds') or last['allocated_seconds']); before_a=None; new=change(db,m.task,tid,status=state)
    elif action=='finish':
        if not last or last['id']!=attempt_id: fail('STALE_ATTEMPT','Attempt is not current')
        w.complete(t['status'],last['state'])
        chosen=selection_for_task(db,tid)
        if not chosen or chosen['id']!=p['selection_id'] or chosen['actor_id']!=actor['id']: fail('STALE_SELECTION','Finish requires current selection')
        if last['finished_at'] is None:
            a=change(db,m.attempt,last['id'],finished_at=now(db))
            audit(db,actor,key,'finish',m.attempt,a['id'],last,a)
        return detail(db,tid,actor)
    elif action in ('complete','abort'):
        if not last or last['id']!=attempt_id: fail('STALE_ATTEMPT','Attempt is not current')
        state,astate=w.complete(t['status'],last['state']) if action=='complete' else w.abort(t['status'],last['state'],views(at),reason or '')
        if action=='complete' and (p.get('selection_id') is not None or last['finished_at'] is not None):
            chosen=selection_for_task(db,tid)
            if not chosen or chosen['id']!=p.get('selection_id') or chosen['actor_id']!=actor['id']: fail('STALE_SELECTION','Completion requires current selection')
            if last['finished_at'] is None: fail('INVALID_STATE_TRANSITION','Finish execution before confirming')
            if p.get('cycles') is None or p.get('captured_minutes') is None: fail('INVALID_REQUEST','Confirm cycles and duration')
        vals={'state':astate,'ended_at':last['finished_at'] or now(db)}
        if action=='complete': vals.update(cycles=p.get('cycles'),captured_minutes=p.get('captured_minutes'))
        else: vals['abort_reason']=reason
        a=change(db,m.attempt,last['id'],**vals)
        task_values={'status':state}
        if action=='complete' and t['task_seq'] is None:
            task_values.update(task_prefix=allocation['prefix'],task_seq=allocation['next_task_seq'])
            change(db,m.allocation,allocation['id'],next_task_seq=allocation['next_task_seq']+1)
        new=change(db,m.task,tid,**task_values)
        release_selection(db,actor,key,selection_for_task(db,tid),action)
        if action=='complete':
            equipment=dict(p.get('device') or {})
            for field in ('umi_left','umi_right'):
                if allocation[field] is not None and equipment.get(field) not in (None,allocation[field]): fail('INVALID_REQUEST','Recorded gripper differs from task allocation')
                if allocation[field] is not None: equipment[field]=allocation[field]
            # Optional recording defaults can be supplied when equipment is entered;
            # actual SD/Trinet values may be overridden per attempt.
            for field in ('trinet','sd_cards'):
                if equipment.get(field) is None: equipment[field]=allocation[field]
            device=dict(db.execute(insert(m.device).values(attempt_id=a['id'],**equipment).returning(m.device)).mappings().one())
            audit(db,actor,key,'record_device',m.device,a['id'],None,device)
        else:
            device=add(db,m.device,attempt_id=a['id'],**{field:allocation[field] for field in ('umi_left','umi_right','trinet','sd_cards')})
            audit(db,actor,key,'record_device',m.device,a['id'],None,device)
    elif action=='delete':
        validate_deletion(t,opened,selection_for_task(db,tid),at)
        new=change(db,m.task,tid,status=w.delete(t['status']),deleted_at=now(db))
    elif action=='void':
        release_selection(db,actor,key,selection_for_task(db,tid),'Task voided')
        new=change(db,m.task,tid,status=w.void(t['status'],any(x['state']==w.A_RUNNING for x in at),reason or ''),void_reason=reason)
    else: fail('INVALID_REQUEST','Unknown command')
    audit(db,actor,key,action,m.task,tid,t,new,reason)
    if a: audit(db,actor,key,action,m.attempt,a['id'],before_a,a,reason)
    return detail(db,tid,actor)


def validate_deletion(t,opened,selected,attempts):
    if not opened: fail('SESSION_CLOSED','Session is closed')
    if selected: fail('EQUIPMENT_BUSY','Release the selected task before deleting it')
    w.delete(t['status'])
    if t['task_seq'] is not None or any(a['state']!=w.A_ABORTED for a in attempts):
        fail('INVALID_STATE_TRANSITION','Completed or active attempts cannot be deleted')


def delete_tasks(db,actor,key,sid,ids):
    """All-or-nothing deletion of a bounded selection from one session."""
    if not ids or len(ids)>50 or len(ids)!=len(set(ids)): fail('INVALID_REQUEST','Select 1 to 50 distinct tasks')
    execution_lock(db)
    session=one(db,m.work_session,sid,True)
    permit(db,actor,'delete_pending',sid)
    tasks=rows(db,select(m.task).where(m.task.c.id.in_(ids),m.task.c.session_id==sid).order_by(m.task.c.id).with_for_update())
    if len(tasks)!=len(ids): fail('NOT_FOUND','A selected task is not in this session')
    selections={x['task_id'] for x in rows(db,select(m.selection).where(m.selection.c.task_id.in_(ids)))}
    attempts={tid:[] for tid in ids}
    for a in rows(db,select(m.attempt).where(m.attempt.c.task_id.in_(ids))): attempts[a['task_id']].append(a)
    for t in tasks:
        require_task_owner(actor,t)
        validate_deletion(t,session['status']=='open',t['id'] in selections,attempts[t['id']])
    updated={t['id']:t for t in rows(db,update(m.task).where(m.task.c.id.in_(ids)).values(status=w.DELETED,deleted_at=func.clock_timestamp()).returning(m.task))}
    db.execute(insert(m.audit),[dict(actor_id=actor['id'],action='delete',entity_type=m.task.name,entity_id=t['id'],old_state=jsonable_encoder(t),new_state=jsonable_encoder(updated[t['id']]),reason=None,request_id=str(uuid4()),idempotency_key=key) for t in tasks])
    return {'deleted_ids':ids,'deleted_count':len(ids)}
