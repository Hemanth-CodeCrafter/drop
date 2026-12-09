"""FastAPI boundary. No public sign-up or browser database writes."""
import os
from contextlib import asynccontextmanager
from functools import lru_cache
from urllib.parse import urlsplit
from uuid import UUID
from datetime import date, time
from typing import Annotated, Literal
import jwt
from fastapi import FastAPI, Depends, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, IntegrityError
from . import models as m, services as s, dashboard as d
from .domain.errors import DomainError
from . import pilot

origins=[x.strip() for x in os.getenv('DROP_CORS_ORIGINS','').split(',') if x.strip()]
if '*' in origins: raise RuntimeError('Wildcard CORS is not allowed')


def database_url():
    value = os.getenv('DATABASE_URL', '').strip()
    if not value:
        raise RuntimeError('DATABASE_URL is required. Set the DROP runtime PostgreSQL URL before starting Uvicorn.')
    try:
        url = make_url(value)
        if url.get_backend_name() != 'postgresql' or not url.database:
            raise ValueError
    except (ArgumentError, ValueError):
        raise RuntimeError('DATABASE_URL must be a valid PostgreSQL SQLAlchemy URL with a database name.') from None
    return url


@asynccontextmanager
async def lifespan(_app):
    database_url()
    if pilot.enabled():
        if pilot.ORIGIN not in origins:
            raise RuntimeError(f'Set DROP_CORS_ORIGINS={pilot.ORIGIN} before starting the local pilot.')
    else:
        try:
            issuer = urlsplit(os.getenv('SUPABASE_URL', ''))
            configured = issuer.scheme == 'https' and bool(issuer.hostname)
        except ValueError:
            configured = False
        if not configured:
            raise RuntimeError('Set SUPABASE_URL to the HTTPS Supabase project URL for authenticated mode.')
    yield


app=FastAPI(title='DROP',version='0.2.3',lifespan=lifespan)
if origins: app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST','DELETE'],allow_headers=['Authorization','Content-Type','Idempotency-Key','X-DROP-Pilot'])
@lru_cache
def engine(): return create_engine(database_url(),pool_pre_ping=True)
bearer=HTTPBearer(auto_error=False)
@lru_cache
def jwks(issuer): return jwt.PyJWKClient(issuer+'/.well-known/jwks.json',timeout=5)
def token_subject(credentials):
    if not credentials: raise HTTPException(401,'Bearer token required')
    issuer=os.getenv('SUPABASE_URL','').rstrip('/')+'/auth/v1'
    if not issuer.startswith('https://'): raise HTTPException(503,'Authentication not configured')
    try:
        token=credentials.credentials
        if len(token)>8192: raise jwt.InvalidTokenError('Token too large')
        header=jwt.get_unverified_header(token)
        if header.get('alg') not in ('RS256','ES256') or not isinstance(header.get('kid'),str) or not header['kid']:
            raise jwt.InvalidTokenError('Unsupported signing header')
        key=jwks(issuer).get_signing_key_from_jwt(token)
        if key.algorithm_name != header['alg'] or key.key_id != header['kid']: raise jwt.InvalidTokenError('Signing algorithm mismatch')
        claims=jwt.decode(token,key.key,algorithms=['RS256','ES256'],audience='authenticated',issuer=issuer,options={'require':['exp','sub','iss','aud']})
        return UUID(claims['sub'])
    except jwt.PyJWKClientConnectionError: raise HTTPException(503,'Authentication key service unavailable')
    except (jwt.PyJWTError,ValueError,TypeError): raise HTTPException(401,'Invalid or expired token')
def authenticated_subject(request:Request,credentials:Annotated[HTTPAuthorizationCredentials|None,Depends(bearer)]):
    if credentials and credentials.credentials.startswith('pilot:'):
        pilot.require_local(request)
        try: return ('pilot',UUID(credentials.credentials[6:]))
        except ValueError: raise HTTPException(401,'Invalid pilot profile')
    return token_subject(credentials)
def database(sub:Annotated[UUID|tuple,Depends(authenticated_subject)]):
    with engine().begin() as conn: yield conn
DB=Annotated[object,Depends(database,scope="function")]
def identity(sub:Annotated[UUID|tuple,Depends(authenticated_subject)], db:DB):
    local=isinstance(sub,tuple)
    actor=db.execute(select(m.user).where(m.user.c.id==sub[1] if local else m.user.c.auth_user_id==sub)).mappings().one_or_none()
    if not actor or not actor['is_active'] or pilot.is_profile(actor)!=local: raise HTTPException(403,'Inactive or unknown DROP user')
    return dict(actor) | ({'_local_pilot':True} if local else {})
Actor=Annotated[dict,Depends(identity)]
Key=Annotated[str,Header(alias='Idempotency-Key',min_length=1,max_length=128)]
def check_text(value):
    if isinstance(value,str) and ('\x00' in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value)):
        raise ValueError('Invalid Unicode character')
    if isinstance(value,list):
        for item in value: check_text(item)
    if isinstance(value,dict):
        for k,v in value.items(): check_text(k); check_text(v)
    return value
class Input(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    @field_validator('*',mode='before')
    @classmethod
    def validate_text(cls,value): return check_text(value)
Name=Annotated[str,StringConstraints(min_length=1,max_length=200)]
class CustomOperation(Input):
    name:Name
    pattern:Literal['single','group','roles']
    group_size:Literal[2,3]|None=None
    allow_repeated_materials:bool=Field(default=False,strict=True)
    @field_validator('group_size',mode='before')
    @classmethod
    def validate_group_size(cls,value):
        if value is not None and type(value) is not int: raise ValueError('Group size must be an integer')
        return value
    role_keys:list[Name]=Field(default_factory=list,max_length=30)
    title_template:str|None=Field(default=None,max_length=1000)
class Generate(Input):
    allocation_id:UUID
    environment_id:UUID
    workstation_id:UUID|None=None
    operation_id:UUID|None=None
    custom_operation:CustomOperation|None=None
    materials:list[Name]=Field(default_factory=list,max_length=30)
    role_materials:dict[Name,Annotated[list[Name],Field(max_length=30)]]=Field(default_factory=dict,max_length=30)
class SiteInput(Input):
    name:Name
class PilotOperatorInput(Input):
    name:Name
class EnvironmentInput(SiteInput):
    site_id:UUID
class StationInput(SiteInput):
    environment_id:UUID
class ShiftInput(EnvironmentInput):
    start_time:time
    end_time:time
class WorkspaceInput(Input):
    environment_name:Name
    workstation_name:Name|None=None
class EquipmentSnapshot(Input):
    prefix:str=Field(pattern=r'^[A-Z]{1,8}$')
    # Exact stored values, including legacy blanks, are accepted for stale-write detection.
    umi_left:str|None
    umi_right:str|None
    trinet:str|None
    sd_cards:list[str]|None
class EquipmentEdit(Input):
    prefix:str=Field(pattern=r'^[A-Z]{1,8}$')
    umi_left:Name
    umi_right:Name
    trinet:Name|None=None
    sd_cards:list[Name]|None=Field(default=None,max_length=30)
    reason:str=Field(min_length=1,max_length=2000)
    expected:EquipmentSnapshot
class SessionInput(Input):
    session_date:date
    site_id:UUID
    shift_id:UUID
class Start(Input):
    allocation_id:UUID
    allocated_seconds:int|None=Field(default=None,gt=0,le=86400)
class StartPicked(Start): selection_id:UUID
class Retake(Start): expected_last:int=Field(ge=1)
class Leave(Input): selection_id:UUID
class AllocationInput(Input):
    prefix:str=Field(pattern=r'^[A-Z]{1,8}$')
    umi_left:Name
    umi_right:Name
    trinet:Name|None=None
    sd_cards:list[Name]|None=Field(default=None,max_length=30)
    starting_task_number:int|None=Field(default=None,ge=1,le=999999,strict=True)
class DeleteTasks(Input):
    task_ids:list[UUID]=Field(min_length=1,max_length=50)
class Reason(Input): reason:str=Field(min_length=1,max_length=2000)
class Device(Input):
    umi_left:Name|None=None
    umi_right:Name|None=None
    sd_cards:list[Name]|None=Field(default=None,max_length=30)
    trinet:Name|None=None
class Complete(Input):
    selection_id:UUID|None=None
    cycles:int|None=Field(default=None,ge=0,le=2147483647)
    captured_minutes:float|None=Field(default=None,ge=0,le=1000000)
    device:Device|None=None
@app.exception_handler(RequestValidationError)
def validation_error(req,exc):
    # Do not echo arbitrary invalid input, credentials or invalid UTF-8 in an error response.
    def safe(value): return str(value).encode('utf-8','replace').decode('utf-8')
    errors=[{'loc':[v if isinstance(v,int) else safe(v) for v in e['loc']],
             'type':safe(e['type']),'msg':safe(e['msg'])} for e in exc.errors()]
    return JSONResponse(status_code=422,content={'code':'INVALID_REQUEST','message':'Request validation failed','detail':errors})
@app.exception_handler(DomainError)
def domain_error(req,exc):
    status={'NOT_FOUND':404,'UNAUTHORIZED_ACTION':403,'INVALID_REQUEST':422,'INVALID_GENERATION_REQUEST':422}.get(exc.code,409)
    return JSONResponse(status_code=status,content={'code':exc.code,'message':exc.message})
@app.exception_handler(IntegrityError)
def integrity_error(req,exc):
    name=getattr(getattr(exc.orig,'diag',None),'constraint_name',None)
    code={'uq_attempt_running_performer':'OPERATOR_ALREADY_RUNNING','uq_task_duplicate':'DUPLICATE_GENERATION','uq_attempt_open_task':'INVALID_STATE_TRANSITION','uq_task_selection_allocation_id':'EQUIPMENT_BUSY','task_selection_allocation_id_key':'EQUIPMENT_BUSY'}.get(name,'DATA_CONFLICT')
    return JSONResponse(status_code=409,content={'code':code,'message':'Database integrity conflict'})
@app.get('/health')
def health(): return {'status':'ok'}
def pilot_access(request:Request):
    pilot.require_local(request)
    if request.headers.get('x-drop-pilot')!='1': raise HTTPException(403,'Pilot request header required')
def pilot_database(_:Annotated[None,Depends(pilot_access)]):
    with engine().begin() as conn: yield conn
PilotDB=Annotated[object,Depends(pilot_database,scope="function")]
@app.get('/api/v1/pilot/operators')
def pilot_operators(db:PilotDB):
    return [pilot.public_profile(row) for row in pilot.profiles(db) if row['is_active']]
@app.post('/api/v1/pilot/operators')
def pilot_register(p:PilotOperatorInput,db:PilotDB):
    return pilot.register(db,p.name)
@app.get('/api/v1/me')
def me(db:DB,actor:Actor):
    return {'user':{k:v for k,v in actor.items() if k!='_local_pilot'},'active_selection':s.selection_for_actor(db,actor['id']),'running_attempt':next(iter(s.rows(db,select(m.attempt).where(m.attempt.c.performer_id==actor['id'],m.attempt.c.state=='in_progress'))),None),'server_time':s.now(db)}
@app.get('/api/v1/catalogue')
def catalogue(db:DB,actor:Actor):
    return {t.name:s.rows(db,select(t).where(t.c.active)) for t in [m.site,m.shift,m.environment,m.workstation,m.operation]} | {'operation_roles':s.rows(db,select(m.role))}
def session_response(value):
    # Legacy columns remain for historical migration compatibility, not live numbering.
    return {k:v for k,v in value.items() if k not in ('prefix','next_task_seq')}
@app.get('/api/v1/sites/{site_id}/catalogue')
def site_catalogue(site_id:UUID,db:DB,actor:Actor): return d.catalogue_for_site(db,site_id)

def create_catalogue(kind,p,db,actor,key):
    data=p.model_dump(); return s.command(db,actor,key,['catalogue_create',kind],data,lambda:d.manage(db,actor,key,kind,data))
@app.post('/api/v1/sites')
def create_site(p:SiteInput,db:DB,actor:Actor,key:Key): return create_catalogue('site',p,db,actor,key)
@app.post('/api/v1/environments')
def create_environment(p:EnvironmentInput,db:DB,actor:Actor,key:Key): return create_catalogue('environment',p,db,actor,key)
@app.post('/api/v1/workstations')
def create_station(p:StationInput,db:DB,actor:Actor,key:Key): return create_catalogue('workstation',p,db,actor,key)
@app.post('/api/v1/shifts')
def create_shift(p:ShiftInput,db:DB,actor:Actor,key:Key): return create_catalogue('shift',p,db,actor,key)
@app.get('/api/v1/sessions/{sid}/summary')
def session_summary(sid:UUID,db:DB,actor:Actor,allocation_id:UUID|None=None): return d.summary(db,actor,sid,allocation_id)
@app.get('/api/v1/sessions')
def sessions(db:DB,actor:Actor,limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0),site_id:UUID|None=None,session_date:date|None=None,shift_id:UUID|None=None):
    q=select(m.work_session)
    if site_id: q=q.where(m.work_session.c.site_id==site_id)
    if session_date: q=q.where(m.work_session.c.session_date==session_date)
    if shift_id: q=q.where(m.work_session.c.shift_id==shift_id)
    if actor['role'] in ('operator','supervisor'): q=q.where(m.work_session.c.id.in_(select(m.assignment.c.session_id).where(m.assignment.c.user_id==actor['id'])))
    return [session_response(x) for x in s.rows(db,q.order_by(m.work_session.c.session_date.desc(),m.work_session.c.id).limit(limit).offset(offset))]
@app.get('/api/v1/sessions/{sid}')
def session_detail(sid:UUID,db:DB,actor:Actor):
    return session_response(s.read_session(db,actor,sid))
@app.post('/api/v1/sessions')
def open_session(p:SessionInput,db:DB,actor:Actor,key:Key):
    data=p.model_dump(); return session_response(s.command(db,actor,key,'open_session',data,lambda:s.session_open(db,actor,key,data)))
@app.post('/api/v1/sessions/{sid}/close')
def close_session(sid:UUID,db:DB,actor:Actor,key:Key): return session_response(s.command(db,actor,key,['close',sid],{},lambda:s.session_transition(db,actor,key,sid,'close')))
@app.post('/api/v1/sessions/{sid}/reopen')
def reopen_session(sid:UUID,p:Reason,db:DB,actor:Actor,key:Key): return session_response(s.command(db,actor,key,['reopen',sid],p.model_dump(),lambda:s.session_transition(db,actor,key,sid,'reopen',p.reason)))
@app.get('/api/v1/sessions/{sid}/grippers')
def grippers(sid:UUID,db:DB,actor:Actor):
    s.read_session(db,actor,sid); return s.rows(db,select(m.allocation).where(m.allocation.c.session_id==sid).order_by(m.allocation.c.prefix))
@app.post('/api/v1/sessions/{sid}/grippers')
def create_gripper(sid:UUID,p:AllocationInput,db:DB,actor:Actor,key:Key):
    data=p.model_dump()
    if data['starting_task_number'] is None: data.pop('starting_task_number')
    return s.command(db,actor,key,['allocate',sid],data,lambda:s.create_allocation(db,actor,key,sid,data))
@app.post('/api/v1/sessions/{sid}/workspace')
def resolve_workspace(sid:UUID,p:WorkspaceInput,db:DB,actor:Actor,key:Key):
    data=p.model_dump(); return s.command(db,actor,key,['resolve_workspace',sid],data,lambda:d.resolve_workspace(db,actor,key,sid,data))
@app.post('/api/v1/sessions/{sid}/grippers/{gid}/edit')
def edit_gripper(sid:UUID,gid:UUID,p:EquipmentEdit,db:DB,actor:Actor,key:Key):
    data=p.model_dump(); return s.command(db,actor,key,['edit_equipment',sid,gid],data,lambda:s.edit_allocation(db,actor,key,sid,gid,data))
@app.get('/api/v1/sessions/{sid}/equipment-suggestions')
def equipment_suggestions(sid:UUID,db:DB,actor:Actor): return s.equipment_suggestions(db,actor,sid)
def generation_payload(p):
    data=p.model_dump()
    if data['custom_operation'] is None: data.pop('custom_operation')
    else:
        custom=data['custom_operation']
        if not custom['allow_repeated_materials']: custom.pop('allow_repeated_materials')
        # Do not change old request fingerprints or legacy pair preset identity.
        if custom['group_size'] is None or (custom['pattern']=='group' and custom['group_size']==2):
            custom.pop('group_size')
    if data['operation_id'] is None: data.pop('operation_id')
    return data
@app.post('/api/v1/sessions/{sid}/generation-previews')
def preview(sid:UUID,p:Generate,db:DB,actor:Actor): return s.generation_plan(db,actor,sid,generation_payload(p))
@app.post('/api/v1/sessions/{sid}/generation-batches')
def generate(sid:UUID,p:Generate,db:DB,actor:Actor,key:Key):
    data=generation_payload(p); return s.command(db,actor,key,['generate',sid],data,lambda:s.generate_batch(db,actor,key,sid,data))
@app.get('/api/v1/sessions/{sid}/tasks')
def tasks(sid:UUID,db:DB,actor:Actor,limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0),allocation_id:UUID|None=None,status:Literal['pending','in_progress','completed','incomplete','retake_ready','voided','deleted']|None=None,search:str|None=Query(None,max_length=200),environment_id:UUID|None=None,workstation_id:UUID|None=None):
    if search:
        try: check_text(search)
        except ValueError: raise HTTPException(422,'Invalid search text')
    q=d.task_query(db,actor,sid,allocation_id,status,search,environment_id,workstation_id)
    if status is None: q=q.where(m.task.c.status!='deleted')
    selected=select(m.selection.c.id).where(m.selection.c.task_id==m.task.c.id).exists()
    bad_attempt=select(m.attempt.c.id).where(m.attempt.c.task_id==m.task.c.id,m.attempt.c.state!='aborted').exists()
    generator_name=select(m.user.c.display_name).where(m.user.c.id==m.task.c.generated_by).scalar_subquery()
    q=q.add_columns(generator_name.label('generator_name'),(m.task.c.status.in_(['pending','incomplete']) & m.task.c.task_seq.is_(None) & ~selected & ~bad_attempt).label('can_delete'))
    return s.rows(db,q.order_by(m.task.c.allocation_id,m.task.c.task_seq.asc().nulls_last(),m.task.c.id).limit(limit).offset(offset))
@app.post('/api/v1/sessions/{sid}/tasks/delete')
def delete_selected(sid:UUID,p:DeleteTasks,db:DB,actor:Actor,key:Key):
    data=p.model_dump(); return s.command(db,actor,key,['delete_tasks',sid],data,lambda:s.delete_tasks(db,actor,key,sid,p.task_ids))
@app.get('/api/v1/tasks/{tid}')
def task(tid:UUID,db:DB,actor:Actor):
    t=s.one(db,m.task,tid); s.read_session(db,actor,t['session_id'])
    # A shared session lock keeps task, attempt and material reads consistent with commands.
    db.execute(select(m.work_session.c.id).where(m.work_session.c.id==t['session_id']).with_for_update(read=True))
    s.read_session(db,actor,t['session_id'])
    # A pre-existing selection may be finished by its holder after upgrade.
    selected=s.selection_for_task(db,tid)
    if not selected or selected['actor_id']!=actor['id']:
        s.require_task_owner(actor,t)
    return s.detail(db,tid,actor)
def run(db,actor,key,tid,action,data,aid=None): return s.command(db,actor,key,[action,tid,aid],data,lambda:s.task_command(db,actor,key,tid,action,data,aid))
class SwitchGripper(Input):
    allocation_id:UUID

@app.post('/api/v1/tasks/{tid}/switch-gripper')
def switch_gripper(tid:UUID,p:SwitchGripper,db:DB,actor:Actor,key:Key):
    return s.command(db,actor,key,['switch_gripper',tid],p.model_dump(),
                     lambda:s.switch_gripper(db,actor,key,tid,p.allocation_id))

@app.post('/api/v1/tasks/{tid}/pick')
def pick(tid:UUID,db:DB,actor:Actor,key:Key): return s.command(db,actor,key,['pick',tid],{},lambda:s.pick_task(db,actor,key,tid))
@app.post('/api/v1/tasks/{tid}/leave')
def leave(tid:UUID,p:Leave,db:DB,actor:Actor,key:Key):
    data=p.model_dump(); return s.command(db,actor,key,['leave',tid],data,lambda:s.leave_task(db,actor,key,tid,data))
@app.post('/api/v1/tasks/{tid}/start')
def start(tid:UUID,p:StartPicked,db:DB,actor:Actor,key:Key): return run(db,actor,key,tid,'start',p.model_dump())
@app.post('/api/v1/tasks/{tid}/retake')
def retake(tid:UUID,p:Retake,db:DB,actor:Actor,key:Key): return run(db,actor,key,tid,'retake',p.model_dump())
@app.post('/api/v1/attempts/{aid}/finish')
def finish(aid:UUID,p:Leave,db:DB,actor:Actor,key:Key): return run(db,actor,key,s.one(db,m.attempt,aid)['task_id'],'finish',p.model_dump(),aid)
@app.post('/api/v1/attempts/{aid}/complete')
def complete(aid:UUID,p:Complete,db:DB,actor:Actor,key:Key): return run(db,actor,key,s.one(db,m.attempt,aid)['task_id'],'complete',p.model_dump(),aid)
@app.post('/api/v1/attempts/{aid}/abort')
def abort(aid:UUID,p:Reason,db:DB,actor:Actor,key:Key): return run(db,actor,key,s.one(db,m.attempt,aid)['task_id'],'abort',p.model_dump(),aid)
@app.delete('/api/v1/tasks/{tid}')
def delete(tid:UUID,db:DB,actor:Actor,key:Key): return run(db,actor,key,tid,'delete',{})
@app.post('/api/v1/tasks/{tid}/void')
def void(tid:UUID,p:Reason,db:DB,actor:Actor,key:Key): return run(db,actor,key,tid,'void',p.model_dump())

# Phase 3G: historical access uses explicit session assignment for supervisors.
from decimal import Decimal
from . import history as h

class ExpectedMeasurements(Input):
    cycles:int|None=Field(ge=0,le=2147483647)
    captured_minutes:Decimal|None=Field(ge=0,le=1000000,decimal_places=3)
class CorrectionInput(Input):
    cycles:int=Field(ge=0,le=2147483647)
    captured_minutes:Decimal=Field(ge=0,le=1000000,decimal_places=3)
    reason:str=Field(min_length=1,max_length=2000)
    expected:ExpectedMeasurements

@app.get('/api/v1/history')
def history(db:DB,actor:Actor,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),date_from:date|None=None,date_to:date|None=None,site_id:UUID|None=None,shift_id:UUID|None=None,performer_id:UUID|None=None,environment_id:UUID|None=None,workstation_id:UUID|None=None,operation_id:UUID|None=None,allocation_id:UUID|None=None,status:Literal['all','completed','incomplete','aborted','selected','pending','in_progress','retake_ready','voided','deleted']='completed',search:str|None=Query(None,max_length=200)):
    if search:
        try: check_text(search)
        except ValueError: raise HTTPException(422,'Invalid search text')
    return h.history_list(db,actor,locals(),limit,offset)
@app.get('/api/v1/history/tasks/{tid}')
def history_task(tid:UUID,db:DB,actor:Actor): return h.history_detail(db,actor,tid)
@app.post('/api/v1/history/tasks/{tid}/attempts/{aid}/correct')
def correct_attempt(tid:UUID,aid:UUID,p:CorrectionInput,db:DB,actor:Actor,key:Key):
    data=p.model_dump(); return s.command(db,actor,key,['history_correct',tid,aid],data,lambda:h.correct(db,actor,key,tid,aid,data))
@app.post('/api/v1/history/tasks/{tid}/recover')
def recover_task(tid:UUID,p:Leave,db:DB,actor:Actor,key:Key):
    data=p.model_dump(); return s.command(db,actor,key,['history_recover',tid],data,lambda:h.recover(db,actor,key,tid,data))

@app.get('/api/v1/history/filters')
def history_filters(db:DB,actor:Actor): return h.filter_options(db,actor)
