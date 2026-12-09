"""Dashboard reads and catalogue commands; no execution state changes."""
from sqlalchemy import select, func, or_, insert, Text
from . import models as m, services as s
from .domain import policy
from .domain.naming import normalize_name
from .domain.shifts import ShiftDef, validate_shifts

STATUSES=('pending','in_progress','completed','incomplete','retake_ready','voided','deleted')

def visible_at(table, binding, site_id):
    col=binding.c[f"{table.name}_id"]
    return or_(~select(col).where(col==table.c.id).exists(),select(col).where(col==table.c.id,binding.c.site_id==site_id).exists())

def catalogue_for_site(db, site_id):
    s.one(db,m.site,site_id)
    envs=s.rows(db,select(m.environment).where(m.environment.c.active,visible_at(m.environment,m.site_environment,site_id)).order_by(m.environment.c.name))
    local_shift=select(m.site_shift.c.shift_id).where(m.site_shift.c.site_id==site_id)
    shifts=s.rows(db,select(m.shift).where(m.shift.c.active,visible_at(m.shift,m.site_shift,site_id)).order_by(m.shift.c.start_time))
    # Shared definitions remain available for historical compatibility; local schedule is preferred.
    local_ids=set(db.scalars(local_shift)); shifts=[x for x in shifts if x['id'] in local_ids] if local_ids else shifts
    stations=s.rows(db,select(m.workstation).where(m.workstation.c.active,m.workstation.c.environment_id.in_([e['id'] for e in envs])).order_by(m.workstation.c.name))
    return {'environment':envs,'shift':shifts,'workstation':stations}

def clean(name):
    if not normalize_name(name): s.fail('INVALID_REQUEST','Name cannot be blank')
    return ' '.join(name.split())

def manage(db,actor,key,kind,p):
    s.permit(db,actor,'manage_catalogue')
    # Serialize catalogue mutations, including duplicate checks for new names.
    db.execute(select(func.pg_advisory_xact_lock(3190305)))
    name=clean(p['name']); norm=normalize_name(name)
    if kind=='site':
        table=m.site; candidates=s.rows(db,select(table)); values={'name':name}
    elif kind=='environment':
        site=s.one(db,m.site,p['site_id']);
        if not site['active']: s.fail('INVALID_REQUEST','Inactive site')
        table=m.environment; candidates=catalogue_for_site(db,site['id'])['environment']; values={'name':name,'normalized_name':f"{site['id']}:{norm}"}
    elif kind=='workstation':
        env=s.one(db,m.environment,p['environment_id']);
        if not env['active']: s.fail('INVALID_REQUEST','Inactive environment')
        table=m.workstation; candidates=s.rows(db,select(table).where(table.c.environment_id==env['id'])); values={'name':name,'environment_id':env['id']}
    elif kind=='shift':
        site=s.one(db,m.site,p['site_id']);
        if not site['active']: s.fail('INVALID_REQUEST','Inactive site')
        table=m.shift; candidates=catalogue_for_site(db,site['id'])['shift']; values={'name':f"{site['name']} — {name}",'start_time':p['start_time'],'end_time':p['end_time']}
        # Site-specific schedules may replace the shared defaults; check only local shifts.
        local=s.rows(db,select(m.shift).join(m.site_shift,m.site_shift.c.shift_id==m.shift.c.id).where(m.site_shift.c.site_id==site['id'],m.shift.c.active))
        candidates=local
        try: validate_shifts([ShiftDef(x['name'],x['start_time'],x['end_time']) for x in local]+[ShiftDef(name,p['start_time'],p['end_time'])])
        except ValueError as e: s.fail('INVALID_REQUEST',str(e))
    else: s.fail('INVALID_REQUEST','Unknown catalogue type')
    if any(normalize_name(x['name']) in {norm,normalize_name(values['name'])} for x in candidates): s.fail('DATA_CONFLICT','Name already exists')
    result=s.add(db,table,**values)
    if kind in ('environment','shift'):
        binding=m.site_environment if kind=='environment' else m.site_shift
        db.execute(insert(binding).values({f'{kind}_id':result['id'],'site_id':p['site_id']}))
    s.audit(db,actor,key,'create_'+kind,table,result['id'],None,result)
    return result

def resolve_workspace(db,actor,key,sid,p):
    """Session-scoped get-or-create. Administrative catalogue endpoints stay restricted."""
    session=s.one(db,m.work_session,sid,True)
    s.permit(db,actor,'generate',sid)
    if session['status']!='open': s.fail('SESSION_CLOSED','Session is closed')
    site=s.one(db,m.site,session['site_id'])
    if not site['active']: s.fail('INVALID_REQUEST','Inactive site')
    env_name=clean(p['environment_name']); station_name=clean(p['workstation_name']) if p.get('workstation_name') else None
    db.execute(select(func.pg_advisory_xact_lock(3190305)))
    def find_unique(candidates,name):
        matches=[x for x in candidates if normalize_name(x['name'])==normalize_name(name)]
        if len(matches)>1: s.fail('DATA_CONFLICT','Ambiguous existing catalogue name; ask a supervisor')
        if matches and not matches[0]['active']: s.fail('INVALID_REQUEST','Catalogue entry is inactive')
        return matches[0] if matches else None
    # Reuse visible definitions; shared legacy definitions remain valid to
    # avoid changing existing task identity. Do not silently reactivate entries.
    envs=s.rows(db,select(m.environment).where(visible_at(m.environment,m.site_environment,site['id'])))
    env=find_unique(envs,env_name)
    if not env:
        env=s.add(db,m.environment,name=env_name,normalized_name=f"{site['id']}:{normalize_name(env_name)}")
        db.execute(insert(m.site_environment).values(environment_id=env['id'],site_id=site['id']))
        s.audit(db,actor,key,'create_environment',m.environment,env['id'],None,env)
    station=None
    if station_name:
        station=find_unique(s.rows(db,select(m.workstation).where(m.workstation.c.environment_id==env['id'])),station_name)
        if not station:
            station=s.add(db,m.workstation,name=station_name,environment_id=env['id'])
            s.audit(db,actor,key,'create_workstation',m.workstation,station['id'],None,station)
    return {'environment':env,'workstation':station}


def task_query(db,actor,sid,allocation_id=None,status=None,search=None,environment_id=None,workstation_id=None):
    s.read_session(db,actor,sid)
    q=select(m.task).where(m.task.c.session_id==sid)
    if actor['role']==policy.OPERATOR: q=q.where(m.task.c.generated_by==actor['id'])
    if allocation_id: q=q.where(m.task.c.allocation_id==allocation_id)
    if status: q=q.where(m.task.c.status==status)
    if environment_id: q=q.where(m.task.c.environment_id==environment_id)
    if workstation_id: q=q.where(m.task.c.workstation_id==workstation_id)
    if search and search.strip():
        term=search.strip(); code=m.task.c.task_prefix+'-'+func.lpad(m.task.c.task_seq.cast(Text),func.greatest(2,func.length(m.task.c.task_seq.cast(Text))),'0')
        q=q.where(or_(m.task.c.title_body.icontains(term,autoescape=True),code.icontains(term,autoescape=True)))
    return q

def summary(db,actor,sid,allocation_id=None):
    q=task_query(db,actor,sid,allocation_id).subquery()
    counts={k:0 for k in STATUSES}
    counts.update(dict(db.execute(select(q.c.status,func.count()).group_by(q.c.status)).all()))
    return {'counts':counts,'total':sum(counts.values())}
