"""Historical reads and audited commands. Session assignments scope supervisor access."""
from decimal import Decimal
from sqlalchemy import select, or_, and_, func, exists, String, cast
from . import models as m, services as s
from .domain import policy


def scope(actor):
    assigned = exists(select(m.assignment.c.user_id).where(m.assignment.c.session_id == m.task.c.session_id, m.assignment.c.user_id == actor['id']).correlate(m.task))
    own = exists(select(m.attempt.c.id).where(m.attempt.c.task_id == m.task.c.id, m.attempt.c.performer_id == actor['id']).correlate(m.task))
    if not actor['is_active']: return False
    if actor['role'] == policy.ADMIN: return True
    if actor['role'] == policy.SUPERVISOR: return assigned
    if actor['role'] == policy.OPERATOR: return or_(assigned, own)
    return False


def access(db, actor, tid):
    t = s.one(db, m.task, tid)
    if not db.scalar(select(m.task.c.id).where(m.task.c.id == tid, scope(actor))):
        s.fail('UNAUTHORIZED_ACTION', 'History access denied')
    return t


def history_list(db, actor, filters, limit, offset):
    t, ws = m.task, m.work_session
    effective=select(m.attempt.c.performer_id,m.attempt.c.attempt_number,m.attempt.c.captured_minutes,m.attempt.c.cycles).where(m.attempt.c.task_id==t.c.id,m.attempt.c.state=='completed',m.attempt.c.invalid.is_(False)).order_by(m.attempt.c.attempt_number.desc()).limit(1).correlate(t).lateral('effective')
    visible_effective=t.c.status.notin_(['voided','deleted'])
    if actor['role']==policy.OPERATOR:
        visible_effective=and_(visible_effective,or_(effective.c.performer_id==actor['id'],exists(select(m.assignment.c.user_id).where(m.assignment.c.session_id==t.c.session_id,m.assignment.c.user_id==actor['id']).correlate(t))))
    performer=m.user.alias('effective_performer')
    q = select(t, ws.c.session_date, ws.c.site_id, ws.c.shift_id,
               m.site.c.name.label('site_name'), m.shift.c.name.label('shift_name'),
               m.environment.c.name.label('environment_name'), m.workstation.c.name.label('workstation_name'),
               m.operation.c.name.label('operation_name'), m.allocation.c.prefix.label('allocation_prefix'),
               effective.c.attempt_number.label('effective_attempt_number'),effective.c.captured_minutes.label('effective_captured_minutes'),effective.c.cycles.label('effective_cycles'),performer.c.display_name.label('effective_performer_name'))\
        .select_from(t).join(ws, t.c.session_id == ws.c.id).join(m.site, ws.c.site_id == m.site.c.id)\
        .join(m.shift, ws.c.shift_id == m.shift.c.id).join(m.environment, t.c.environment_id == m.environment.c.id)\
        .outerjoin(m.workstation, t.c.workstation_id == m.workstation.c.id).join(m.operation, t.c.operation_id == m.operation.c.id)\
        .join(m.allocation, t.c.allocation_id == m.allocation.c.id).outerjoin(effective,visible_effective).outerjoin(performer,performer.c.id==effective.c.performer_id).where(scope(actor))
    for name, col in [('site_id',ws.c.site_id),('shift_id',ws.c.shift_id),('environment_id',t.c.environment_id),('workstation_id',t.c.workstation_id),('operation_id',t.c.operation_id),('allocation_id',t.c.allocation_id)]:
        if filters.get(name) is not None: q = q.where(col == filters[name])
    if filters.get('date_from'): q = q.where(ws.c.session_date >= filters['date_from'])
    if filters.get('date_to'): q = q.where(ws.c.session_date <= filters['date_to'])
    if filters.get('date_from') and filters.get('date_to') and filters['date_from'] > filters['date_to']: s.fail('INVALID_REQUEST','Invalid date range')
    # Historical access outside an assigned session is restricted to the operator's own attempts.
    visible_attempt = True
    if actor['role'] == policy.OPERATOR:
        visible_attempt = or_(m.attempt.c.performer_id == actor['id'], exists(select(m.assignment.c.user_id).where(m.assignment.c.session_id == t.c.session_id,m.assignment.c.user_id == actor['id']).correlate(t)))
    status = filters.get('status','completed')
    if status == 'aborted': q = q.where(exists(select(m.attempt.c.id).where(m.attempt.c.task_id == t.c.id,m.attempt.c.state == 'aborted',visible_attempt)))
    elif status == 'selected': q = q.where(exists(select(m.selection.c.id).where(m.selection.c.task_id == t.c.id)))
    elif status != 'all': q = q.where(t.c.status == status)
    if filters.get('performer_id'): q = q.where(exists(select(m.attempt.c.id).where(m.attempt.c.task_id == t.c.id,m.attempt.c.performer_id == filters['performer_id'],visible_attempt)))
    if filters.get('search'):
        needle = filters['search'].strip()
        if needle:
            code = t.c.task_prefix + '-' + func.lpad(cast(t.c.task_seq,String),func.greatest(2,func.length(cast(t.c.task_seq,String))),'0')
            q = q.where(or_(t.c.title_body.icontains(needle,autoescape=True),code.icontains(needle,autoescape=True),m.operation.c.name.icontains(needle,autoescape=True),exists(select(m.material.c.task_id).where(m.material.c.task_id == t.c.id,m.material.c.name_display.icontains(needle,autoescape=True)))))
    rows = s.rows(db,q.order_by(ws.c.session_date.desc(),t.c.id).limit(limit+1).offset(offset))
    return {'items': rows[:limit], 'has_more': len(rows)>limit}


def history_detail(db,actor,tid):
    t = access(db,actor,tid)
    db.execute(select(m.work_session.c.id).where(m.work_session.c.id==t['session_id']).with_for_update(read=True))
    t = access(db,actor,tid)
    result = s.detail(db,tid,actor)
    if actor['role']==policy.OPERATOR and not s.assigned(db,actor,t['session_id']):
        result['attempts']=[a for a in result['attempts'] if a['performer_id']==actor['id']]
        result['gripper_allocation']=None
        result['available_to_pick']=False
        if not any(a['attempt_number']==result['effective_attempt_number'] for a in result['attempts']): result['effective_attempt_number']=None
    for a in result['attempts']:
        a['performer_name']=s.one(db,m.user,a['performer_id'])['display_name'] if a['performer_id'] else None
        a['can_correct']=a['state']=='completed' and not a['invalid'] and (actor['role']!=policy.OPERATOR or a['performer_id']==actor['id'])
        # Assigned operators can see task/attempt outcomes, but correction reasons and
        # authors are restricted to their own attempts (or scoped supervisor/admin).
        a['corrections']=s.rows(db,select(m.correction,m.user.c.display_name.label('author_name')).select_from(m.correction).join(m.user,m.correction.c.author_id==m.user.c.id).where(m.correction.c.attempt_id==a['id']).order_by(m.correction.c.created_at,m.correction.c.id)) if actor['role']!=policy.OPERATOR or a['performer_id']==actor['id'] else []
    selected=s.selection_for_task(db,tid)
    result['recovery_selection_id']=selected['id'] if selected and actor['role'] in (policy.SUPERVISOR,policy.ADMIN) else None
    result['recovery_selected_by']=s.one(db,m.user,selected['actor_id'])['display_name'] if result['recovery_selection_id'] else None
    result['recovery_picked_at']=selected['picked_at'] if result['recovery_selection_id'] else None
    result['session']=s.one(db,m.work_session,t['session_id'])
    result['site_name']=s.one(db,m.site,result['session']['site_id'])['name']
    result['shift_name']=s.one(db,m.shift,result['session']['shift_id'])['name']
    result['environment_name']=s.one(db,m.environment,t['environment_id'])['name']
    result['workstation_name']=s.one(db,m.workstation,t['workstation_id'])['name'] if t['workstation_id'] else None
    result['operation_name']=s.one(db,m.operation,t['operation_id'])['name']
    return result


def authorize_correction(db,actor,tid,aid):
    access(db,actor,tid)
    a=s.one(db,m.attempt,aid)
    if a['task_id']!=tid: s.fail('INVALID_REQUEST','Attempt does not belong to task')
    s.permit(db,actor,'correct_attempt',s.one(db,m.task,tid)['session_id'],a['performer_id'])
    return a


def correct(db,actor,key,tid,aid,p):
    s.execution_lock(db)
    t=access(db,actor,tid)
    s.one(db,m.work_session,t['session_id'],True)
    authorize_correction(db,actor,tid,aid)
    a=s.one(db,m.attempt,aid,True)
    if a['state']!='completed' or a['invalid']: s.fail('INVALID_STATE_TRANSITION','Only valid completed attempts can be corrected')
    reason=p['reason'].strip()
    if not reason: s.fail('INVALID_REQUEST','Correction reason required')
    expected=p['expected']
    if any(a[field]!=expected[field] for field in ('cycles','captured_minutes')): s.fail('STALE_ATTEMPT','Measurements changed; reload before correcting')
    values={field:p[field] for field in ('cycles','captured_minutes') if a[field]!=p[field]}
    if not values: s.fail('INVALID_REQUEST','No measurement changes')
    for field,value in values.items():
        old=a[field]
        s.add(db,m.correction,attempt_id=aid,field=field,old_value=str(old) if isinstance(old,Decimal) else old,new_value=str(value) if isinstance(value,Decimal) else value,reason=reason,author_id=actor['id'])
    updated=s.change(db,m.attempt,aid,**values)
    s.audit(db,actor,key,'correct_attempt',m.attempt,aid,a,updated,reason)
    return {'attempt_id':aid,'cycles':updated['cycles'],'captured_minutes':updated['captured_minutes']}


def authorize_recovery(db,actor,tid):
    if actor['role'] not in (policy.SUPERVISOR,policy.ADMIN): s.fail('UNAUTHORIZED_ACTION','Recovery requires supervisor or administrator')
    t=access(db,actor,tid)
    s.permit(db,actor,'recover_selection',t['session_id'])
    return t


def recover(db,actor,key,tid,p):
    s.execution_lock(db)
    t=authorize_recovery(db,actor,tid)
    s.one(db,m.work_session,t['session_id'],True)
    authorize_recovery(db,actor,tid)
    selected=s.selection_for_task(db,tid)
    if not selected or selected['id']!=p['selection_id']: s.fail('STALE_SELECTION','Selection changed; reload before recovery')
    if t['status']=='in_progress':
        running=next(iter(s.rows(db,select(m.attempt).where(m.attempt.c.task_id==tid,m.attempt.c.state=='in_progress'))),None)
        if not running or running['performer_id']!=selected['actor_id']: s.fail('INVALID_STATE_TRANSITION','Selection does not match running attempt')
        s.task_command(db,actor,key,tid,'abort',{'reason':'Supervisor/administrator recovery'},running['id'])
    else: s.release_selection(db,actor,key,selected,'Supervisor/administrator recovery')
    s.audit(db,actor,key,'recover_selection',m.selection,selected['id'],selected,None,'Abandoned selection recovery')
    return {'task_uuid':tid,'recovered':True}


def filter_options(db,actor):
    t=m.task
    options={}
    for label,table,column in [('environment',m.environment,t.c.environment_id),('workstation',m.workstation,t.c.workstation_id),('operation',m.operation,t.c.operation_id)]:
        options[label]=s.rows(db,select(table.c.id,table.c.name).where(table.c.id.in_(select(column).where(scope(actor)))).order_by(table.c.name,table.c.id))
    for label,table,column in [('site',m.site,m.work_session.c.site_id),('shift',m.shift,m.work_session.c.shift_id)]:
        options[label]=s.rows(db,select(table.c.id,table.c.name).where(table.c.id.in_(select(column).select_from(m.work_session).join(t,t.c.session_id==m.work_session.c.id).where(scope(actor)))).order_by(table.c.name,table.c.id))
    a=m.attempt
    q=select(a.c.performer_id).select_from(a).join(t,t.c.id==a.c.task_id).where(scope(actor))
    if actor['role']==policy.OPERATOR:
        q=q.where(or_(a.c.performer_id==actor['id'],exists(select(m.assignment.c.user_id).where(m.assignment.c.session_id==t.c.session_id,m.assignment.c.user_id==actor['id']).correlate(t))))
    options['performer']=s.rows(db,select(m.user.c.id,m.user.c.display_name.label('name'),m.user.c.operator_code).where(m.user.c.id.in_(q)).order_by(m.user.c.display_name,m.user.c.id))
    options['allocation']=s.rows(db,select(m.allocation.c.id,(m.site.c.name+' / '+cast(m.work_session.c.session_date,String)+' / '+m.shift.c.name+' / '+m.allocation.c.prefix).label('name')).select_from(m.allocation).join(m.work_session,m.allocation.c.session_id==m.work_session.c.id).join(m.site,m.work_session.c.site_id==m.site.c.id).join(m.shift,m.work_session.c.shift_id==m.shift.c.id).where(m.allocation.c.id.in_(select(t.c.allocation_id).where(scope(actor)))).order_by(m.work_session.c.session_date.desc(),m.site.c.name,m.allocation.c.prefix))
    return options
