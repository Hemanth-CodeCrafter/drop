"""Real integration tests. Requires a fresh, disposable PostgreSQL 15+ DB, NOT production."""
import os
from datetime import date,time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID,uuid4
import pytest
from sqlalchemy import create_engine, select, insert, func, text
from sqlalchemy.exc import IntegrityError, DBAPIError
from alembic.config import Config
from alembic import command as alembic
from app import models as m, services as s
from app.domain.errors import DomainError
from tests.disposable_postgres import disposable_postgres_url

pytestmark=pytest.mark.postgres
@pytest.fixture(scope='module')
def pg():
    url=os.getenv('DROP_TEST_DATABASE_URL')
    if not url:
        if os.getenv('DROP_REQUIRE_POSTGRES')=='1': pytest.fail('DROP_REQUIRE_POSTGRES=1 requires DROP_TEST_DATABASE_URL')
        pytest.skip('DROP_TEST_DATABASE_URL not set; PostgreSQL tests not executed')
    try:
        target = disposable_postgres_url(url, 'drop_test')
    except ValueError as error:
        pytest.fail(str(error), pytrace=False)
    engine=create_engine(target,connect_args={"options":"-c statement_timeout=15000 -c lock_timeout=10000"})
    with engine.connect() as c:
        assert c.scalar(text("SELECT current_database()")) == 'drop_test'
        assert c.scalar(text("SELECT to_regnamespace('drop') IS NULL AND to_regclass('public.alembic_version') IS NULL")), 'Use a fresh disposable DB'
        assert int(c.scalar(text('SHOW server_version_num')))>=150000
    old=os.environ.get('MIGRATION_DATABASE_URL'); os.environ['MIGRATION_DATABASE_URL']=url
    try:
        cfg=Config('alembic.ini')
        alembic.upgrade(cfg,'0001_foundation')
        # Seed a representative Phase 2 task before the new revision. Test the upgrade,
        # not only creation of an empty final schema.
        with engine.begin() as db:
            actor=s.add(db,m.user,auth_user_id=uuid4(),operator_code='migration-baseline',display_name='Migration fixture',role='supervisor')
            site=s.add(db,m.site,name='migration-baseline'); shift=s.add(db,m.shift,name='migration-baseline',start_time=time(20),end_time=time(2))
            session=s.add(db,m.work_session,site_id=site['id'],shift_id=shift['id'],session_date=date(2026,11,7),shift_start=time(20),shift_end=time(2))
            env=s.add(db,m.environment,name='migration-baseline',normalized_name='migration-baseline')
            from sqlalchemy import MetaData, Table
            old_op=Table('operation',MetaData(schema='drop'),autoload_with=db)
            op=s.add(db,old_op,id=uuid4(),code='migration-baseline',name='Sorting',pattern='single',title_template='{operation} {materials}')
            # Use reflected old tables: current mappings contain revision 0003 columns.
            from sqlalchemy import MetaData, Table, update
            from hashlib import sha256
            md=MetaData(schema='drop')
            old_batch=Table('generation_batch',md,autoload_with=db)
            old_task=Table('task',md,autoload_with=db)
            bid=uuid4(); tid=uuid4(); stamp=s.now(db)
            db.execute(insert(old_batch).values(id=bid,session_id=session['id'],environment_id=env['id'],operation_id=op['id'],requested_by=actor['id'],request_key='baseline',created_count=1,skipped_count=0))
            db.execute(insert(old_task).values(id=tid,session_id=session['id'],batch_id=bid,environment_id=env['id'],operation_id=op['id'],status='completed',title_body='Sorting Cup',signature='legacy',signature_hash=sha256(b'legacy').hexdigest(),task_prefix='A',task_seq=1,first_started_at=stamp))
            db.execute(insert(Table('task_material',md,autoload_with=db)).values(task_id=tid,position=1,name_display='Cup',name_normalized='cup'))
            s.add(db,Table('task_attempt',md,autoload_with=db),id=uuid4(),task_id=tid,attempt_number=1,requested_by=actor['id'],performer_id=actor['id'],state='completed',allocated_seconds=180,started_at=stamp,ended_at=stamp,cycles=5)
            s.change(db,m.work_session,session['id'],next_task_seq=2)
        alembic.upgrade(cfg,'head')
    finally:
        if old is None: os.environ.pop('MIGRATION_DATABASE_URL',None)
        else: os.environ['MIGRATION_DATABASE_URL']=old
    yield engine
    engine.dispose()
@pytest.fixture
def setup(pg):
    suffix=uuid4().hex
    with pg.begin() as db:
        a=s.add(db,m.user,auth_user_id=uuid4(),operator_code=suffix+'a',display_name='A',role='supervisor')
        b=s.add(db,m.user,auth_user_id=uuid4(),operator_code=suffix+'b',display_name='B',role='supervisor')
        site=s.add(db,m.site,name=suffix); shift=s.add(db,m.shift,name=suffix,start_time=time(8),end_time=time(14))
        session=s.session_open(db,a,'open'+suffix,dict(site_id=site['id'],shift_id=shift['id'],session_date=date(2026,11,30)))
        # Both supervisors in this fixture are authorized for this session.
        db.execute(insert(m.assignment).values(session_id=session['id'],user_id=b['id'],assigned_by=a['id']))
        env=s.add(db,m.environment,name=suffix,normalized_name=suffix)
        op=s.add(db,m.operation,code=suffix,name='Sorting',pattern='single',title_template='{operation} {materials}')
        allocation=s.create_allocation(db,a,'alloc',session['id'],dict(prefix='A',umi_left='1',umi_right='2'))
        p=dict(allocation_id=allocation['id'],environment_id=env['id'],operation_id=op['id'],workstation_id=None,materials=['A','B'],role_materials={})
    return a,b,session['id'],p

def gen(pg,a,sid,p,key):
    with pg.begin() as db: return s.command(db,a,key,['generate',sid],p,lambda:s.generate_batch(db,a,key,sid,p))
def pick(pg,a,tid,key):
    with pg.begin() as db:
        return s.command(db,a,key,['pick',tid],{},lambda:s.pick_task(db,a,key,tid))

def leave(pg,a,tid,token,key):
    with pg.begin() as db:
        payload={'selection_id':token}
        return s.command(db,a,key,['leave',tid],payload,lambda:s.leave_task(db,a,key,tid,payload))

def cmd(pg,a,tid,action,p,key,aid=None):
    from uuid import UUID
    # Existing execution tests explicitly select before Start, matching the new API.
    # New lifecycle tests pass the real selection token to exercise stale-tab behavior.
    if action=='start' and 'selection_id' not in p:
        chosen=pick(pg,a,tid,'pick-'+key)
        p=p|{'selection_id':UUID(chosen['selection_id'])}
    with pg.begin() as db:
        if action in ('start','retake') and 'allocation_id' not in p: p=p|{'allocation_id':s.one(db,m.task,tid)['allocation_id']}
        return s.command(db,a,key,[action,tid,aid],p,lambda:s.task_command(db,a,key,tid,action,p,aid))
def race(f,g):
    barrier=Barrier(2)
    def run(fn):
        barrier.wait(timeout=10)
        try: return fn()
        except (DomainError,IntegrityError) as e: return e
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(run,f); b=pool.submit(run,g); return a.result(timeout=20),b.result(timeout=20)
def test_generation_and_retry(pg,setup):
    a,b,sid,p=setup
    first=gen(pg,a,sid,p,'g'); assert len(first['tasks'])==2
    assert gen(pg,a,sid,p,'g')==first
    second=gen(pg,a,sid,p|{'materials':['A','C']},'g2'); assert len(second['tasks'])==1 and len(second['skipped'])==1
    with pytest.raises(DomainError): gen(pg,a,sid,p|{'materials':['X']},'g')
def test_concurrent_generation(pg,setup):
    a,b,sid,p=setup
    x,y=race(lambda:gen(pg,a,sid,p,'g'),lambda:gen(pg,b,sid,p,'g'))
    assert sorted([len(x['tasks']),len(y['tasks'])])==[2,2]
    assert len(gen(pg,a,sid,p,'again')['skipped'])==2
    assert len(gen(pg,b,sid,p,'again')['skipped'])==2
def test_start_and_retake(pg,setup):
    a,b,sid,p=setup
    from uuid import UUID
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    first=cmd(pg,a,tid,'start',{'allocated_seconds':180},'start'); assert first['task_id'] is None and first['provisional_task_id']=='A-01'
    assert cmd(pg,a,tid,'start',{'allocated_seconds':180},'start')==first
    aid=UUID(first['attempts'][0]['id']); done=cmd(pg,a,tid,'complete',{'cycles':5},'complete',aid)
    assert done['status']=='completed' and done['task_id']=='A-01' and done['provisional_task_id'] is None
    ready=cmd(pg,a,tid,'retake',{'expected_last':1},'retake'); assert ready['attempts'][1]['started_at'] is None
    started=cmd(pg,a,tid,'start',{},'start2'); assert len(started['attempts'])==2 and started['task_id']=='A-01' and started['first_started_at']==first['first_started_at']
    aborted=cmd(pg,a,tid,'abort',{'reason':'mistake'},'abort',UUID(started['attempts'][1]['id'])); assert aborted['status']=='completed' and aborted['effective_attempt_number']==1

def test_simultaneous_start(pg,setup):
    a,b,sid,p=setup
    from uuid import UUID
    t1,t2=[UUID(t['id']) for t in gen(pg,a,sid,p,'g')['tasks']]
    x,y=race(lambda:cmd(pg,a,t1,'start',{'allocated_seconds':180},'s'),lambda:cmd(pg,b,t2,'start',{'allocated_seconds':180},'s'))
    assert sum(isinstance(v,dict) for v in (x,y))==1
    winner=next(v for v in (x,y) if isinstance(v,dict)); assert winner['task_id'] is None and winner['provisional_task_id']=='A-01'
    loser=next(v for v in (x,y) if not isinstance(v,dict)); assert isinstance(loser,DomainError) and loser.code=='EQUIPMENT_BUSY'
def test_same_task_race(pg,setup):
    a,b,sid,p=setup
    from uuid import UUID
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    x,y=race(lambda:cmd(pg,a,tid,'start',{'allocated_seconds':180},'s'),lambda:cmd(pg,b,tid,'start',{'allocated_seconds':180},'s'))
    assert sum(isinstance(v,dict) for v in (x,y))==1
    with pg.begin() as db: assert db.scalar(select(func.count()).select_from(m.attempt).where(m.attempt.c.task_id==tid))==1

def test_failed_start_rolls_back_counter(pg,setup):
    a,b,sid,p=setup
    from uuid import UUID
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    with pytest.raises(DomainError): cmd(pg,a,tid,'start',{},'bad')
    with pg.begin() as db:
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==1
        assert s.one(db,m.task,tid)['status']=='pending'

def test_delete_start_race(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    x,y=race(lambda:cmd(pg,a,tid,'start',{'allocated_seconds':120},'s'),lambda:cmd(pg,b,tid,'delete',{},'d'))
    assert sum(isinstance(v,dict) for v in (x,y))==1
    with pg.begin() as db:
        t=s.one(db,m.task,tid); session=s.one(db,m.allocation,p['allocation_id'])
        assert (t['status'],session['next_task_seq']) in [('deleted',1),('in_progress',1)]

def test_complete_abort_race(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    first=cmd(pg,a,tid,'start',{'allocated_seconds':120},'s'); aid=UUID(first['attempts'][0]['id'])
    x,y=race(lambda:cmd(pg,a,tid,'complete',{'cycles':3},'c',aid),lambda:cmd(pg,b,tid,'abort',{'reason':'error'},'a',aid))
    assert sum(isinstance(v,dict) for v in (x,y))==1
    with pg.begin() as db:
        attempt=s.one(db,m.attempt,aid); task=s.one(db,m.task,tid)
        assert (attempt['state'],task['status']) in [('completed','completed'),('aborted','incomplete')]
        assert attempt['ended_at'] is not None

def test_close_start_race(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    def close():
        with pg.begin() as db: return s.command(db,b,'close',['close',sid],{},lambda:s.session_transition(db,b,'close',sid,'close'))
    x,y=race(lambda:cmd(pg,a,tid,'start',{'allocated_seconds':120},'s'),close)
    assert sum(isinstance(v,dict) for v in (x,y))==1
    with pg.begin() as db:
        assert (s.one(db,m.work_session,sid)['status'],s.one(db,m.task,tid)['status']) in [('closed','pending'),('open','in_progress')]

def test_concurrent_retake(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    first=cmd(pg,a,tid,'start',{'allocated_seconds':120},'s')
    cmd(pg,a,tid,'complete',{},'c',UUID(first['attempts'][0]['id']))
    x,y=race(lambda:cmd(pg,a,tid,'retake',{'expected_last':1},'r'),lambda:cmd(pg,b,tid,'retake',{'expected_last':1},'r'))
    assert sum(isinstance(v,dict) for v in (x,y))==1
    with pg.begin() as db:
        attempts=s.rows(db,select(m.attempt).where(m.attempt.c.task_id==tid).order_by(m.attempt.c.attempt_number))
        assert [a['state'] for a in attempts]==['completed','not_started']
        assert attempts[1]['started_at'] is None

def test_cross_session_performer_race(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        old=s.one(db,m.work_session,sid)
        second=s.session_open(db,a,'open2',dict(site_id=old['site_id'],shift_id=old['shift_id'],session_date=date(2026,12,1)))
        second_alloc=s.create_allocation(db,a,'alloc2',second['id'],dict(prefix='A',umi_left='1',umi_right='2'))
    t1=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); t2=UUID(gen(pg,a,second['id'],p|{'allocation_id':second_alloc['id']},'g2')['tasks'][0]['id'])
    x,y=race(lambda:cmd(pg,a,t1,'start',{'allocated_seconds':120},'s1'),lambda:cmd(pg,a,t2,'start',{'allocated_seconds':120},'s2'))
    assert sum(isinstance(v,dict) for v in (x,y)) in (1,2)
    with pg.begin() as db:
        assert db.scalar(select(func.count()).select_from(m.attempt).where(m.attempt.c.performer_id==a['id'],m.attempt.c.state=='in_progress'))==1
        counters=[s.one(db,m.allocation,i)['next_task_seq'] for i in (p['allocation_id'],second_alloc['id'])]
        assert sorted(counters)==[1,1]

def test_replay_rechecks_assignment(pg,setup):
    from sqlalchemy import delete
    a,b,sid,p=setup
    with pg.begin() as db:
        operator=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
        db.execute(insert(m.assignment).values(session_id=sid,user_id=operator['id'],assigned_by=a['id']))
    assert len(gen(pg,operator,sid,p,'g')['tasks'])==2
    with pg.begin() as db: db.execute(delete(m.assignment).where(m.assignment.c.user_id==operator['id']))
    with pytest.raises(DomainError) as err: gen(pg,operator,sid,p,'g')
    assert err.value.code=='UNAUTHORIZED_ACTION'

def test_runtime_privilege_allowlist(pg,setup):
    from pathlib import Path
    # Disposable test cluster only. Simulate an overprivileged reused login.
    with pg.begin() as db:
        db.execute(text('CREATE ROLE drop_runtime NOLOGIN'))
        db.execute(text('GRANT ALL ON SCHEMA "drop" TO drop_runtime'))
        db.execute(text('GRANT ALL ON ALL TABLES IN SCHEMA "drop" TO drop_runtime'))
        sql=Path('scripts/runtime_grants.sql').read_text()
        # No semicolons inside quoted strings in this script.
        for statement in sql.split(';'):
            if statement.strip(): db.exec_driver_sql(statement)
        db.execute(text('SET LOCAL ROLE drop_runtime'))
        for table,privilege,allowed in [('audit_event','INSERT',True),('audit_event','UPDATE',False),('audit_event','DELETE',False),('task','DELETE',False),('task','UPDATE',False),('task_attempt','UPDATE',False),('app_user','UPDATE',False),('app_user','INSERT',False),('generation_batch','UPDATE',False),('idempotency_record','UPDATE',False),('operation','INSERT',True),('operation','UPDATE',False),('operation','DELETE',False),('operation_role','INSERT',True),('operation_role','UPDATE',False),('operation_role','DELETE',False),('attempt_correction','INSERT',True),('attempt_correction','UPDATE',False),('attempt_correction','DELETE',False),('session_assignment','UPDATE',False),('session_assignment','DELETE',False)]:
            assert db.scalar(text('SELECT has_table_privilege(:name,:priv)'),{'name':f'"drop".{table}','priv':privilege}) is allowed
        assert not db.scalar(text("SELECT has_schema_privilege('drop','CREATE')"))
        for table,column,allowed in [('task','status',True),('task','title_body',False),('task','signature_hash',False),('task','batch_id',False),('task_attempt','state',True),('task_attempt','task_id',False),('work_session','next_task_seq',False),('gripper_allocation','next_task_seq',True),('gripper_allocation','prefix',True),('gripper_allocation','umi_right',True),('gripper_allocation','session_id',False),('gripper_allocation','id',False),('attempt_device','umi_right',False),('work_session','session_date',False)]:
            assert db.scalar(text("SELECT has_column_privilege(:name,:col,'UPDATE')"),{'name':f'"drop".{table}','col':column}) is allowed
        # Run a real command sequence as the restricted role, including row locks.
        actor,_,sid,p=setup
        from app import dashboard as d
        old=_equipment_snapshot(s.one(db,m.allocation,p['allocation_id']))
        edit=old|{'umi_right':'45','expected':old,'reason':'Runtime correction test'}
        result=s.command(db,actor,'grant-edit',['edit_equipment',sid,p['allocation_id']],edit,lambda:s.edit_allocation(db,actor,'grant-edit',sid,p['allocation_id'],edit))
        assert result['umi_right']=='45' and result['next_task_seq']==1
        workspace={'environment_name':'Runtime workspace '+uuid4().hex,'workstation_name':'Bench'}
        resolved=s.command(db,actor,'grant-workspace',['resolve_workspace',sid],workspace,lambda:d.resolve_workspace(db,actor,'grant-workspace',sid,workspace))
        assert resolved['workstation']['name']=='Bench'
        generated=s.command(db,actor,'grant-g',['generate',sid],p,lambda:s.generate_batch(db,actor,'grant-g',sid,p))
        from uuid import UUID
        tid=UUID(generated['tasks'][0]['id'])
        chosen=s.command(db,actor,'grant-p',['pick',tid],{},lambda:s.pick_task(db,actor,'grant-p',tid))
        start_data={'allocated_seconds':120,'allocation_id':p['allocation_id'],'selection_id':UUID(chosen['selection_id'])}
        started=s.command(db,actor,'grant-s',['start',tid,None],start_data,lambda:s.task_command(db,actor,'grant-s',tid,'start',start_data))
        assert started['task_id'] is None and started['provisional_task_id']=='A-01'
        aid=UUID(started['attempts'][0]['id'])
        finish_data={'selection_id':UUID(chosen['selection_id'])}
        finished=s.command(db,actor,'grant-f',['finish',tid,aid],finish_data,lambda:s.task_command(db,actor,'grant-f',tid,'finish',finish_data,aid))
        assert finished['attempts'][0]['finished_at'] and finished['task_id'] is None
        complete_data=finish_data|{'cycles':8,'captured_minutes':2}
        done=s.command(db,actor,'grant-c',['complete',tid,aid],complete_data,lambda:s.task_command(db,actor,'grant-c',tid,'complete',complete_data,aid))
        assert done['status']=='completed'
        from app import history as h
        correction={'cycles':9,'captured_minutes':3,'reason':'Restricted role correction','expected':{'cycles':8,'captured_minutes':2}}
        corrected=s.command(db,actor,'grant-correct',['history_correct',tid,aid],correction,lambda:h.correct(db,actor,'grant-correct',tid,aid,correction))
        assert corrected['cycles']==9 and corrected['captured_minutes']==3
        assert h.history_detail(db,actor,tid)['attempts'][0]['corrections']
        session=s.one(db,m.work_session,sid)
        created=s.session_open(db,actor,'grant-open',dict(site_id=session['site_id'],shift_id=session['shift_id'],session_date=date(2026,12,30)))
        assert s.assigned(db,actor,created['id'])
        custom={k:v for k,v in p.items() if k!='operation_id'}|{'materials':[],'role_materials':{'top':['Cup'],'base':['Tray']},'custom_operation':{'name':'Runtime stacking '+uuid4().hex,'pattern':'roles','role_keys':['top','base']}}
        custom_result=s.command(db,actor,'grant-custom',['generate',sid],custom,lambda:s.generate_batch(db,actor,'grant-custom',sid,custom))
        assert len(custom_result['tasks'])==1
        # An actual forbidden operation, not just privilege introspection.
        with pytest.raises(DBAPIError) as err:
            with db.begin_nested(): db.execute(text('DELETE FROM "drop".audit_event WHERE false'))
        assert getattr(err.value.orig,'sqlstate',None)=='42501'
        db.execute(text('RESET ROLE'))
        from app import pilot
        for statement in Path('scripts/local_pilot_grants.sql').read_text().split(';'):
            if statement.strip(): db.exec_driver_sql(statement)
        db.execute(text('SET LOCAL ROLE drop_runtime'))
        assert not db.scalar(text("SELECT has_table_privilege('\"drop\".app_user','INSERT')"))
        profile=pilot.register(db,'Restricted pilot '+uuid4().hex)
        assert profile['role']=='operator'
        assert pilot.is_profile(s.one(db,m.user,profile['id']))
        db.execute(text('RESET ROLE'))
        db.exec_driver_sql(Path('scripts/disable_local_pilot.sql').read_text())
        db.execute(text('DROP OWNED BY drop_runtime'))
        db.execute(text('DROP ROLE drop_runtime'))

def test_authenticated_api_lifecycle(pg,setup,signed_tokens,monkeypatch):
    from uuid import UUID
    from app import main as api
    from tests.http_client import Client
    from fastapi.encoders import jsonable_encoder
    from sqlalchemy import update
    a,b,sid,p=setup
    monkeypatch.setattr(api,'engine',lambda:pg)
    client=Client(api.app)
    with pg.begin() as db:
        operator=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
        db.execute(insert(m.assignment).values(session_id=sid,user_id=operator['id'],assigned_by=a['id']))
        outsider=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Outsider',role='operator')
    def headers(user,key='unused'):
        return {'Authorization':'Bearer '+signed_tokens(sub=str(user['auth_user_id'])),'Idempotency-Key':key}
    base='/api/v1'; body=jsonable_encoder(p)
    assert client.get(base+'/me',headers=headers(operator)).status_code==200
    assert client.post(f'{base}/sessions/{sid}/generation-previews',json=body|{'materials':['invalid\x00name']},headers=headers(operator)).status_code==422
    assert client.get(f'{base}/sessions/{sid}/tasks',headers=headers(outsider)).status_code==403
    preview=client.post(f'{base}/sessions/{sid}/generation-previews',json=body,headers=headers(operator)); assert preview.status_code==200,preview.text
    with pg.begin() as db: assert db.scalar(select(func.count()).select_from(m.task).where(m.task.c.session_id==sid))==0
    generated=client.post(f'{base}/sessions/{sid}/generation-batches',json=body,headers=headers(operator,'g')); assert generated.status_code==200,generated.text
    tid=generated.json()['tasks'][0]['id']
    assert client.post(f'{base}/tasks/{tid}/pick',headers=headers(outsider,'pick')).status_code==403
    picked=client.post(f'{base}/tasks/{tid}/pick',headers=headers(operator,'pick')); assert picked.status_code==200,picked.text
    assert picked.json()['task_id'] is None and picked.json()['provisional_task_id']=='A-01'
    start_body={'allocated_seconds':120,'allocation_id':str(p['allocation_id']),'selection_id':picked.json()['selection_id']}
    assert client.post(f'{base}/tasks/{tid}/start',json=start_body,headers=headers(outsider,'s')).status_code==403
    started=client.post(f'{base}/tasks/{tid}/start',json=start_body,headers=headers(operator,'s')); assert started.status_code==200,started.text
    aid=started.json()['attempts'][0]['id']
    assert client.post(f'{base}/attempts/{aid}/complete',json={},headers=headers(outsider,'c')).status_code==403
    done=client.post(f'{base}/attempts/{aid}/complete',json={'cycles':2,'device':{'sd_cards':['21','E4','31']}},headers=headers(operator,'c')); assert done.status_code==200,done.text
    assert done.json()['attempts'][0]['device']['sd_cards']==['21','E4','31']
    with pg.begin() as db:
        assert db.scalar(select(func.count()).select_from(m.audit).where(m.audit.c.action=='record_device',m.audit.c.entity_id==UUID(aid)))==1
    assert client.get(f'{base}/tasks/{tid}',headers=headers(operator)).json()['attempts'][0]['device']['sd_cards']==['21','E4','31']
    assert client.post(f'{base}/tasks/{tid}/void',json={'reason':'wrong'},headers=headers(operator,'v')).status_code==403
    with pg.begin() as db: db.execute(update(m.user).where(m.user.c.id==operator['id']).values(is_active=False))
    assert client.get(base+'/me',headers=headers(operator)).status_code==403
    assert client.post(f'{base}/sessions/{sid}/generation-batches',json=body,headers=headers(operator,'g')).status_code==403

def test_migration_preserves_existing_task(pg):
    with pg.begin() as db:
        assert db.scalar(text('SELECT version_num FROM alembic_version'))=='0009_material_repetition'
        tid=db.scalar(select(m.task.c.id).join(m.batch,m.batch.c.id==m.task.c.batch_id).join(m.user,m.user.c.id==m.batch.c.requested_by).where(m.user.c.operator_code=='migration-baseline'))
        task=s.detail(db,tid)
        assert task['task_id']=='A-01' and task['status']=='completed' and task['title_body']=='Sorting Cup'
        assert task['attempts'][0]['cycles']==5 and task['effective_attempt_number']==1
        original=s.one(db,m.batch,task['batch_id'])
        assert task['generated_by']==original['requested_by']
        assert task['materials'][0]['quantity']==1
        assert s.one(db,m.operation,task['operation_id'])['allow_repeated_materials'] is False

def test_database_rejects_context_mismatch(pg,setup):
    from sqlalchemy import update
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    with pg.begin() as db:
        station=s.add(db,m.workstation,environment_id=p['environment_id'],name='Different station')
        task=s.one(db,m.task,tid)
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): db.execute(update(m.task).where(m.task.c.id==tid).values(workstation_id=station['id']))
        assert err.value.orig.diag.constraint_name=='ck_task_batch_context'
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): db.execute(update(m.batch).where(m.batch.c.id==task['batch_id']).values(workstation_id=station['id']))
        assert err.value.orig.diag.constraint_name=='ck_batch_context_immutable'
        assert s.one(db,m.task,tid)['workstation_id'] is None

def test_database_enforces_duplicate_with_null_station(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    with pg.begin() as db:
        task=s.one(db,m.task,tid); task.pop('id')
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): s.add(db,m.task,**task)
        assert err.value.orig.diag.constraint_name=='uq_task_duplicate'

def test_database_enforces_attempt_timing(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    with pg.begin() as db:
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): s.add(db,m.attempt,task_id=tid,attempt_number=1,requested_by=a['id'],state='not_started',allocated_seconds=120,started_at=s.now(db))
        assert err.value.orig.diag.constraint_name=='ck_task_attempt_timing'

def test_pending_delete_releases_duplicate_without_consuming_id(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    initial=gen(pg,a,sid,p,'g'); tid=UUID(initial['tasks'][0]['id'])
    deleted=cmd(pg,a,tid,'delete',{},'d'); assert deleted['status']=='deleted' and deleted['task_id'] is None
    second=gen(pg,a,sid,p,'g2'); assert len(second['tasks'])==1 and len(second['skipped'])==1
    started=cmd(pg,a,UUID(second['tasks'][0]['id']),'start',{'allocated_seconds':60},'s'); assert started['task_id'] is None and started['provisional_task_id']=='A-01'

def test_concurrent_same_idempotency_key(pg,setup):
    a,b,sid,p=setup
    x,y=race(lambda:gen(pg,a,sid,p,'same'),lambda:gen(pg,a,sid,p,'same'))
    assert x==y and len(x['tasks'])==2
    with pg.begin() as db:
        assert db.scalar(select(func.count()).select_from(m.batch).where(m.batch.c.session_id==sid))==1
        assert db.scalar(select(func.count()).select_from(m.idempotency).where(m.idempotency.c.user_id==a['id'],m.idempotency.c.key=='same'))==1

def test_replay_rechecks_role_change(pg,setup):
    from uuid import UUID
    from sqlalchemy import update
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    started=cmd(pg,a,tid,'start',{'allocated_seconds':120},'s')
    cmd(pg,a,tid,'complete',{},'c',UUID(started['attempts'][0]['id']))
    cmd(pg,a,tid,'void',{'reason':'invalid'},'v')
    with pg.begin() as db:
        db.execute(update(m.user).where(m.user.c.id==a['id']).values(role='operator'))
        current=s.one(db,m.user,a['id'])
    with pytest.raises(DomainError) as err: cmd(pg,current,tid,'void',{'reason':'invalid'},'v')
    assert err.value.code=='UNAUTHORIZED_ACTION'


def test_gripper_independent_sequences_and_operator_switch(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        other=s.create_allocation(db,a,'alloc-b',sid,dict(prefix='B',umi_left='3',umi_right='4'))
    q=p|{'allocation_id':other['id']}
    ta=UUID(gen(pg,a,sid,p,'ga')['tasks'][0]['id'])
    tb,tb2=[UUID(x['id']) for x in gen(pg,b,sid,q,'gb')['tasks']]
    first=cmd(pg,a,ta,'start',{'allocated_seconds':120},'sa'); assert first['task_id'] is None and first['provisional_task_id']=='A-01'
    cmd(pg,a,ta,'complete',{},'ca',UUID(first['attempts'][0]['id']))
    second=cmd(pg,b,tb,'start',{'allocated_seconds':120},'sb'); assert second['task_id'] is None and second['provisional_task_id']=='B-01'
    cmd(pg,b,tb,'complete',{},'cb',UUID(second['attempts'][0]['id']))
    third=cmd(pg,a,tb2,'start',{'allocated_seconds':120},'sb2'); assert third['task_id'] is None and third['provisional_task_id']=='B-02'
    assert third['attempts'][0]['performer_id']==str(a['id'])
    done=cmd(pg,a,tb2,'complete',{'captured_minutes':3},'cb2',UUID(third['attempts'][0]['id']))
    assert done['attempts'][0]['device']['umi_left']=='3'
    # B's generation does not block A, even when A performed B's second task.
    request={'expected_last':1,'allocation_id':other['id']}
    repeated=cmd(pg,a,ta,'retake',request,'repeat-as-a')
    assert repeated['status']=='pending' and repeated['task_id'] is None
    assert repeated['attempts']==[] and repeated['generated_by']==str(a['id'])
    assert repeated['allocation_id']==str(other['id']) and repeated['repeat_source_task_id']==str(ta)
    with pg.begin() as db:
        assert s.one(db,m.task,ta)['status']=='completed'
        assert s.one(db,m.allocation,other['id'])['next_task_seq']==3
    # A cannot generate that same repeat a second time.
    with pytest.raises(DomainError) as err: cmd(pg,a,ta,'retake',request,'wrong-r')
    assert err.value.code=='DUPLICATE_GENERATION'
    ready=cmd(pg,a,ta,'retake',{'expected_last':1},'r'); assert ready['task_id']=='A-01'
    with pytest.raises(DomainError): cmd(pg,a,ta,'start',{'allocation_id':other['id']},'wrong-s')
    retake=cmd(pg,a,ta,'start',{},'rs'); assert retake['task_id']=='A-01' and len(retake['attempts'])==2


def test_gripper_context_and_material_duplicates(pg,setup):
    a,b,sid,p=setup
    p=p|{'materials':['Yellow napkin','Yellow towel','Yellow cloth','YELLOW   NAPKIN']}
    first=gen(pg,a,sid,p,'g'); assert len(first['tasks'])==3
    assert len(gen(pg,a,sid,p,'again')['tasks'])==0
    with pg.begin() as db:
        other=s.create_allocation(db,a,'alloc-b',sid,dict(prefix='B',umi_left='3',umi_right='4'))
        station=s.add(db,m.workstation,environment_id=p['environment_id'],name='Belt')
        env=s.add(db,m.environment,name='Other',normalized_name='other-'+uuid4().hex)
    assert len(gen(pg,a,sid,p|{'allocation_id':other['id']},'gb')['tasks'])==3
    assert len(gen(pg,a,sid,p|{'workstation_id':station['id']},'gs')['tasks'])==3
    assert len(gen(pg,a,sid,p|{'environment_id':env['id']},'ge')['tasks'])==3


def test_cross_allocation_concurrent_start(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        other=s.create_allocation(db,a,'alloc-b',sid,dict(prefix='B',umi_left='3',umi_right='4'))
    ta=UUID(gen(pg,a,sid,p,'ga')['tasks'][0]['id']); tb=UUID(gen(pg,b,sid,p|{'allocation_id':other['id']},'gb')['tasks'][0]['id'])
    x,y=race(lambda:cmd(pg,a,ta,'start',{'allocated_seconds':120},'s'),lambda:cmd(pg,b,tb,'start',{'allocated_seconds':120},'s'))
    assert {x['provisional_task_id'],y['provisional_task_id']}=={'A-01','B-01'} and x['task_id'] is None and y['task_id'] is None


def test_wrong_equipment_completion_rolls_back(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); started=cmd(pg,a,tid,'start',{'allocated_seconds':120},'s')
    aid=UUID(started['attempts'][0]['id'])
    with pytest.raises(DomainError): cmd(pg,a,tid,'complete',{'device':{'umi_left':'wrong'}},'bad',aid)
    with pg.begin() as db:
        assert s.one(db,m.attempt,aid)['state']=='in_progress'
        assert s.one(db,m.task,tid)['task_seq'] is None
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==1
        assert s.selection_for_actor(db,a['id'])['task_id']==tid


def test_gripper_allocation_provisioning(pg,setup):
    a,b,sid,p=setup
    with pg.begin() as db:
        with pytest.raises(DomainError): s.create_allocation(db,a,'dup',sid,dict(prefix='A',umi_left='3',umi_right='4'))
        with pytest.raises(DomainError): s.create_allocation(db,a,'dup-equip',sid,dict(prefix='B',umi_left='2',umi_right='5'))
        operator=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
        with pytest.raises(DomainError): s.create_allocation(db,operator,'no',sid,dict(prefix='C',umi_left='6',umi_right='7'))


def test_migration_allocation_preserves_counter(pg):
    with pg.begin() as db:
        sid=db.scalar(select(m.work_session.c.id).join(m.site,m.site.c.id==m.work_session.c.site_id).where(m.site.c.name=='migration-baseline'))
        alloc=s.one(db,m.allocation,sid)
        assert alloc['prefix']=='A' and alloc['next_task_seq']==2
        assert alloc['umi_left'] is None and alloc['umi_right'] is None


def test_cross_gripper_retake_creates_new_pending_task(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        target=s.create_allocation(db,a,'alloc-b',sid,dict(prefix='B',umi_left='3',umi_right='4'))
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    first=cmd(pg,a,tid,'start',{'allocated_seconds':120},'s')
    cmd(pg,a,tid,'complete',{'captured_minutes':4},'c',UUID(first['attempts'][0]['id']))
    request={'expected_last':1,'allocation_id':target['id']}
    copied=cmd(pg,b,tid,'retake',request,'repeat')
    assert copied['status']=='pending' and copied['task_id'] is None and copied['attempts']==[]
    assert copied['repeat_source_task_id']==str(tid) and copied['allocation_id']==str(target['id'])
    assert cmd(pg,b,tid,'retake',request,'repeat')==copied
    with pg.begin() as db:
        assert s.one(db,m.task,tid)['status']=='completed'
        assert s.one(db,m.allocation,target['id'])['next_task_seq']==1
    started=cmd(pg,b,UUID(copied['id']),'start',{'allocated_seconds':120},'sb')
    assert started['task_id'] is None and started['provisional_task_id']=='B-01' and started['attempts'][0]['attempt_number']==1
    with pytest.raises(DomainError) as err: cmd(pg,b,tid,'retake',request,'repeat2')
    assert err.value.code=='DUPLICATE_GENERATION'


def test_allocation_from_other_session_rejected(pg,setup):
    a,b,sid,p=setup
    with pg.begin() as db:
        old=s.one(db,m.work_session,sid)
        another=s.session_open(db,a,'next',dict(site_id=old['site_id'],shift_id=old['shift_id'],session_date=date(2026,12,2)))
        allocation=s.create_allocation(db,a,'next-gripper',another['id'],dict(prefix='A',umi_left='1',umi_right='2'))
    with pytest.raises(DomainError): gen(pg,a,sid,p|{'allocation_id':allocation['id']},'wrong')


def test_database_rejects_wrong_allocation_prefix(pg,setup):
    from uuid import UUID
    from sqlalchemy import update
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    started=cmd(pg,a,tid,'start',{'allocated_seconds':120},'s')
    cmd(pg,a,tid,'complete',{},'c',UUID(started['attempts'][0]['id']))
    with pg.begin() as db:
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): db.execute(update(m.task).where(m.task.c.id==tid).values(task_prefix='B'))
        assert err.value.orig.diag.constraint_name=='ck_task_completion_identity'


def test_pick_jumbled_order_and_complete_assigns_only_then(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    created=gen(pg,a,sid,p|{'materials':['Napkin','Towel','Cloth']},'g')['tasks']
    assert all(t['task_seq'] is None and t['task_prefix'] is None for t in created)
    t1,t2,t3=[UUID(t['id']) for t in created]
    picked=pick(pg,a,t3,'pick3')
    assert picked['task_id'] is None and picked['provisional_task_id']=='A-01'
    assert picked['attempts']==[] and picked['first_started_at'] is None
    assert pick(pg,a,t3,'pick3')==picked
    with pg.begin() as db:
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==1
        # No preview token/provisional title exposed to another user.
        assert s.detail(db,t3,b)['selection_id'] is None
        assert s.detail(db,t3,b)['provisional_task_id'] is None
    started=cmd(pg,a,t3,'start',{'allocated_seconds':60,'selection_id':UUID(picked['selection_id'])},'s3')
    assert started['task_id'] is None and started['provisional_task_id']=='A-01'
    with pg.begin() as db:
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==1
        assert s.one(db,m.task,t3)['task_seq'] is None
    done=cmd(pg,a,t3,'complete',{'cycles':2},'c3',UUID(started['attempts'][0]['id']))
    assert done['task_id']=='A-01' and done['selection_id'] is None
    assert done['attempts'][0]['performer_id']==str(a['id'])
    next_pick=pick(pg,a,t1,'pick1')
    assert next_pick['provisional_task_id']=='A-02'
    with pg.begin() as db:
        assert s.one(db,m.task,t2)['task_seq'] is None
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==2


def test_switch_before_start_releases_number_without_attempt(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    t1,t2=[UUID(t['id']) for t in gen(pg,a,sid,p,'g')['tasks']]
    first=pick(pg,a,t1,'p1'); second=pick(pg,a,t2,'p2')
    assert first['provisional_task_id']==second['provisional_task_id']=='A-01'
    assert first['selection_id']!=second['selection_id']
    assert second['notice']['code']=='PREVIOUS_SELECTION_RELEASED'
    with pg.begin() as db:
        old=s.detail(db,t1,a)
        assert old['status']=='pending' and old['attempts']==[] and old['available_to_pick']
    with pytest.raises(DomainError) as err:
        cmd(pg,a,t1,'start',{'selection_id':UUID(first['selection_id']),'allocated_seconds':60},'stale-start')
    assert err.value.code=='STALE_SELECTION'
    with pytest.raises(DomainError) as err: pick(pg,a,t1,'p1')
    assert err.value.code=='STALE_SELECTION'


def test_switch_running_aborts_returns_and_reuses_provisional_id(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    t1,t2=[UUID(t['id']) for t in gen(pg,a,sid,p,'g')['tasks']]
    first=pick(pg,a,t1,'p1'); started=cmd(pg,a,t1,'start',{'selection_id':UUID(first['selection_id']),'allocated_seconds':60},'s1')
    old_aid=UUID(started['attempts'][0]['id'])
    second=pick(pg,a,t2,'p2')
    assert second['notice']['code']=='PREVIOUS_TASK_ABORTED'
    assert second['notice']['returned_to_available'] is True
    assert 'returned to the available tasks list' in second['notice']['message']
    assert second['notice']['task_uuid']==str(t1)
    assert second['provisional_task_id']=='A-01'
    assert pick(pg,a,t2,'p2')==second  # lost response replays the notification while still selected
    with pg.begin() as db:
        old=s.detail(db,t1,a)
        assert old['status']=='incomplete' and old['task_id'] is None and old['available_to_pick']
        assert old['attempts'][0]['state']=='aborted' and old['attempts'][0]['ended_at'] is not None
        assert old['effective_attempt_number'] is None
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==1
    with pytest.raises(DomainError): cmd(pg,a,t1,'complete',{},'stale-complete',old_aid)
    next_start=cmd(pg,a,t2,'start',{'selection_id':UUID(second['selection_id']),'allocated_seconds':60},'s2')
    done=cmd(pg,a,t2,'complete',{'captured_minutes':4},'c2',UUID(next_start['attempts'][0]['id']))
    assert done['task_id']=='A-01'
    retry=pick(pg,a,t1,'pick-retry'); assert retry['provisional_task_id']=='A-02'
    retry_start=cmd(pg,a,t1,'start',{'selection_id':UUID(retry['selection_id']),'allocated_seconds':60},'s-retry')
    assert len(retry_start['attempts'])==2 and retry_start['task_id'] is None
    retry_done=cmd(pg,a,t1,'complete',{'captured_minutes':3},'c-retry',UUID(retry_start['attempts'][1]['id']))
    assert retry_done['task_id']=='A-02' and retry_done['effective_attempt_number']==2


def test_explicit_leave_running_then_repick(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    first=pick(pg,a,tid,'p1'); token=UUID(first['selection_id'])
    cmd(pg,a,tid,'start',{'selection_id':token,'allocated_seconds':60},'s')
    with pytest.raises(DomainError): leave(pg,b,tid,token,'other-leave')
    result=leave(pg,a,tid,token,'leave')
    assert result['notice']['code']=='TASK_ABORTED' and result['notice']['returned_to_available']
    assert result['task_id'] is None and result['selection_id'] is None
    assert leave(pg,a,tid,token,'leave')==result
    new=pick(pg,b,tid,'p2'); assert new['provisional_task_id']=='A-01'
    with pytest.raises(DomainError): leave(pg,a,tid,token,'stale-leave')


def test_pick_busy_equipment_does_not_abort_previous(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        other=s.create_allocation(db,a,'alloc-b',sid,dict(prefix='B',umi_left='3',umi_right='4'))
    ta=UUID(gen(pg,a,sid,p,'ga')['tasks'][0]['id'])
    tb=UUID(gen(pg,b,sid,p|{'allocation_id':other['id']},'gb')['tasks'][0]['id'])
    pa=pick(pg,a,ta,'pa'); cmd(pg,a,ta,'start',{'selection_id':UUID(pa['selection_id']),'allocated_seconds':60},'sa')
    pb=pick(pg,b,tb,'pb')
    assert pb['provisional_task_id']=='B-01'
    with pytest.raises(DomainError) as err: pick(pg,a,tb,'busy')
    assert err.value.code=='EQUIPMENT_BUSY'
    with pg.begin() as db:
        assert s.detail(db,ta,a)['status']=='in_progress'
        assert s.selection_for_actor(db,a['id'])['task_id']==ta


def test_complete_vs_pick_race_never_duplicate_or_skip_id(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    t1,t2=[UUID(t['id']) for t in gen(pg,a,sid,p,'g')['tasks']]
    first=pick(pg,a,t1,'p1'); started=cmd(pg,a,t1,'start',{'selection_id':UUID(first['selection_id']),'allocated_seconds':60},'s1')
    aid=UUID(started['attempts'][0]['id'])
    done,chosen=race(lambda:cmd(pg,a,t1,'complete',{},'c1',aid),lambda:pick(pg,a,t2,'p2'))
    assert isinstance(chosen,dict)
    if isinstance(done,dict):
        assert done['task_id']=='A-01' and chosen['provisional_task_id']=='A-02'
        assert chosen['notice'] is None
    else:
        assert chosen['provisional_task_id']=='A-01' and chosen['notice']['code']=='PREVIOUS_TASK_ABORTED'
    with pg.begin() as db:
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==(2 if isinstance(done,dict) else 1)
    start2=cmd(pg,a,t2,'start',{'selection_id':UUID(chosen['selection_id']),'allocated_seconds':60},'s2')
    done2=cmd(pg,a,t2,'complete',{},'c2',UUID(start2['attempts'][0]['id']))
    assert done2['task_id']==chosen['provisional_task_id']


def test_equipment_entry_assigned_operator_and_recording_defaults(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        operator=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
        db.execute(insert(m.assignment).values(session_id=sid,user_id=operator['id'],assigned_by=a['id']))
        data=dict(prefix='B',umi_left='31',umi_right='32',trinet='113',sd_cards=['21','E4','31'])
        allocation=s.command(db,operator,'op-equipment',['allocate',sid],data,lambda:s.create_allocation(db,operator,'op-equipment',sid,data))
    tid=UUID(gen(pg,operator,sid,p|{'allocation_id':UUID(allocation['id'])},'g')['tasks'][0]['id'])
    started=cmd(pg,operator,tid,'start',{'allocated_seconds':60},'s')
    done=cmd(pg,a,tid,'complete',{'cycles':3,'device':{'trinet':'114'}},'supervisor-complete',UUID(started['attempts'][0]['id']))
    assert done['task_id']=='B-01'
    assert done['attempts'][0]['performer_id']==str(operator['id'])
    device=done['attempts'][0]['device']
    assert device['umi_left']=='31' and device['umi_right']=='32' and device['trinet']=='114' and device['sd_cards']==['21','E4','31']


def test_switch_from_running_retake_preserves_original_id(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    t1,t2=[UUID(t['id']) for t in gen(pg,a,sid,p,'g')['tasks']]
    first=cmd(pg,a,t1,'start',{'allocated_seconds':60},'s1')
    cmd(pg,a,t1,'complete',{},'c1',UUID(first['attempts'][0]['id']))
    cmd(pg,a,t1,'retake',{'expected_last':1},'r')
    retake=pick(pg,a,t1,'pr'); assert retake['task_id']=='A-01' and retake['provisional_task_id'] is None
    cmd(pg,a,t1,'start',{'selection_id':UUID(retake['selection_id'])},'rs')
    new=pick(pg,a,t2,'p2')
    assert new['notice']['code']=='PREVIOUS_TASK_ABORTED' and not new['notice']['returned_to_available']
    assert new['provisional_task_id']=='A-02'
    with pg.begin() as db:
        old=s.detail(db,t1,a)
        assert old['status']=='completed' and old['task_id']=='A-01' and old['effective_attempt_number']==1
        assert old['attempts'][1]['state']=='aborted'


def test_database_rejects_permanent_id_before_completion(pg,setup):
    from uuid import UUID
    from sqlalchemy import update
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    started=cmd(pg,a,tid,'start',{'allocated_seconds':60},'s')
    with pg.begin() as db:
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): db.execute(update(m.task).where(m.task.c.id==tid).values(task_prefix='A',task_seq=1))
        assert err.value.orig.diag.constraint_name=='ck_task_completion_identity'
        assert s.one(db,m.task,tid)['task_seq'] is None
    done=cmd(pg,a,tid,'complete',{},'c',UUID(started['attempts'][0]['id']))
    assert done['task_id']=='A-01'


def test_pair_batches_only_current_input_even_after_completion(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        op=s.add(db,m.operation,code=uuid4().hex,name='Sorting',pattern='group',group_size=2,title_template='{operation} {materials}')
    p=p|{'operation_id':op['id']}
    first=gen(pg,a,sid,p|{'materials':['A','B','C']},'g1')
    assert len(first['tasks'])==3
    for i,row in enumerate(first['tasks']):
        tid=UUID(row['id']); st=cmd(pg,a,tid,'start',{'allocated_seconds':60},f's{i}')
        cmd(pg,a,tid,'complete',{},f'c{i}',UUID(st['attempts'][0]['id']))
    second=gen(pg,a,sid,p|{'materials':['D','E']},'g2')
    assert len(second['tasks'])==1 and second['skipped']==[]
    third=gen(pg,a,sid,p|{'materials':['A','B','C','D','E']},'g3')
    assert len(third['tasks'])==6 and len(third['skipped'])==4
    with pg.begin() as db:
        assert db.scalar(select(func.count()).select_from(m.task).where(m.task.c.session_id==sid))==10
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==4


def test_water_kettle_single_role_based_task(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        op=s.add(db,m.operation,code=uuid4().hex,name='Pouring',pattern='roles',title_template='POURING {content} INTO THE {destination}')
        db.execute(insert(m.role).values(operation_id=op['id'],role_key='content',position=1))
        db.execute(insert(m.role).values(operation_id=op['id'],role_key='destination',position=2))
    p=p|{'operation_id':op['id'],'materials':[],'role_materials':{'content':['Water'],'destination':['Kettle']}}
    result=gen(pg,a,sid,p,'water'); assert len(result['tasks'])==1
    tid=UUID(result['tasks'][0]['id'])
    assert result['tasks'][0]['title_body']=='POURING WATER INTO THE KETTLE'
    assert result['tasks'][0]['task_seq'] is None
    with pg.begin() as db:
        assert [(x['role_key'],x['name_display']) for x in s.detail(db,tid)['materials']]==[('content','Water'),('destination','Kettle')]
    assert len(gen(pg,a,sid,p,'duplicate-water')['skipped'])==1


def test_session_close_releases_unstarted_selection(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    chosen=pick(pg,a,tid,'p')
    with pg.begin() as db:
        s.command(db,b,'close',['close',sid],{},lambda:s.session_transition(db,b,'close',sid,'close'))
    with pg.begin() as db:
        assert s.selection_for_actor(db,a['id']) is None
        assert s.one(db,m.task,tid)['status']=='pending'
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==1
    with pytest.raises(DomainError): cmd(pg,a,tid,'start',{'selection_id':UUID(chosen['selection_id']),'allocated_seconds':60},'stale')

# Phase 3D: real database dashboard and configuration acceptance tests.
def test_tracker_sites_seeded(pg):
    with pg.begin() as db:
        assert {'Site-1(BNB)','Site-2(Cafe/Restraunt)','Factory(Paragon)'} <= set(db.scalars(select(m.site.c.name)))

def test_site_management_permissions_and_replay(pg,setup,signed_tokens,monkeypatch):
    from app import main as api
    from tests.http_client import Client
    from sqlalchemy import update
    a,b,sid,p=setup
    monkeypatch.setattr(api,'engine',lambda:pg)
    with pg.begin() as db:
        op=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
        admin=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Admin',role='administrator')
    client=Client(api.app)
    def hdr(u,k):return {'Authorization':'Bearer '+signed_tokens(sub=str(u['auth_user_id'])),'Idempotency-Key':k}
    name='Warehouse '+uuid4().hex
    path='/api/v1/sites'
    assert client.post(path,json={'name':name},headers=hdr(op,'x')).status_code==403
    result=client.post(path,json={'name':name},headers=hdr(a,'new')); assert result.status_code==200,result.text
    assert client.post(path,json={'name':name},headers=hdr(a,'new')).json()==result.json()
    assert client.post(path,json={'name':' '+name.upper()+' '},headers=hdr(admin,'dup')).status_code==409
    assert client.post(path,json={'name':'Admin '+uuid4().hex},headers=hdr(admin,'admin')).status_code==200
    with pg.begin() as db: db.execute(update(m.user).where(m.user.c.id==a['id']).values(role='operator'))
    assert client.post(path,json={'name':name},headers=hdr(a,'new')).status_code==403

def test_site_specific_catalogue_and_generation(pg,setup):
    from app import dashboard as d
    a,b,sid,p=setup
    with pg.begin() as db:
        site=s.one(db,m.work_session,sid)['site_id']
        other=d.manage(db,a,'site','site',{'name':uuid4().hex})['id']
        name='Kitchen '+uuid4().hex
        e=d.manage(db,a,'env','environment',{'name':name,'site_id':site})
        e2=d.manage(db,a,'env2','environment',{'name':name,'site_id':other})
        w=d.manage(db,a,'ws','workstation',{'name':'Conveyor belt','environment_id':e['id']})
        catalogue=d.catalogue_for_site(db,site)
        assert e['id'] in {x['id'] for x in catalogue['environment']}
        assert e2['id'] not in {x['id'] for x in catalogue['environment']}
        assert w['id'] in {x['id'] for x in catalogue['workstation']}
        with pytest.raises(DomainError) as err:s.generation_plan(db,a,sid,p|{'environment_id':e2['id']})
        assert err.value.code=='INVALID_GENERATION_REQUEST'
        assert len(s.generation_plan(db,a,sid,p|{'environment_id':e['id'],'workstation_id':w['id']}).created)==2

def test_site_shift_overlap_and_scope(pg,setup):
    from app import dashboard as d
    a,b,sid,p=setup
    with pg.begin() as db:
        site=s.one(db,m.work_session,sid)['site_id'];other=d.manage(db,a,'site','site',{'name':uuid4().hex})['id']
        night=d.manage(db,a,'night','shift',{'name':'Night','site_id':site,'start_time':time(20),'end_time':time(2)})
        with pytest.raises(DomainError):d.manage(db,a,'overlap','shift',{'name':'Overlap','site_id':site,'start_time':time(1),'end_time':time(3)})
        d.manage(db,a,'early','shift',{'name':'Early','site_id':site,'start_time':time(2),'end_time':time(8)})
        assert night['id'] not in {x['id'] for x in d.catalogue_for_site(db,other)['shift']}
        with pytest.raises(DomainError):s.session_open(db,a,'wrong',dict(site_id=other,shift_id=night['id'],session_date=date(2026,12,1)))

def test_dashboard_counts_and_filters(pg,setup):
    from app import dashboard as d
    from uuid import UUID
    a,b,sid,p=setup
    result=gen(pg,a,sid,p,'gen'); tid=UUID(result['tasks'][0]['id'])
    started=cmd(pg,a,tid,'start',{'allocated_seconds':60},'start')
    aid=UUID(started['attempts'][0]['id']);cmd(pg,a,tid,'complete',{},'done',aid)
    with pg.begin() as db:
        counts=d.summary(db,a,sid,p['allocation_id'])
        assert counts['total']==2 and counts['counts']['completed']==1 and counts['counts']['pending']==1
        assert len(s.rows(db,d.task_query(db,a,sid,p['allocation_id'],status='pending')))==1
        assert [x['id'] for x in s.rows(db,d.task_query(db,a,sid,search='a-01'))]==[tid]
        assert not s.rows(db,d.task_query(db,a,sid,search='%'))
        assert len(s.rows(db,d.task_query(db,a,sid,environment_id=p['environment_id'])))==2
        assert len(s.rows(db,d.task_query(db,a,sid).limit(1)))==1 and d.summary(db,a,sid)['total']==2

def test_dashboard_assignment_and_session_filters(pg,setup,signed_tokens,monkeypatch):
    from app import main as api
    from tests.http_client import Client
    a,b,sid,p=setup
    monkeypatch.setattr(api,'engine',lambda:pg)
    with pg.begin() as db:
        op=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
        session=s.one(db,m.work_session,sid)
    client=Client(api.app); headers={'Authorization':'Bearer '+signed_tokens(sub=str(op['auth_user_id']))}
    path=f'/api/v1/sessions/{sid}/summary'
    assert client.get(path,headers=headers).status_code==403
    with pg.begin() as db:db.execute(insert(m.assignment).values(session_id=sid,user_id=op['id'],assigned_by=a['id']))
    assert client.get(path,headers=headers).json()['total']==0
    query=f"?site_id={session['site_id']}&session_date={session['session_date']}&shift_id={session['shift_id']}"
    assert [x['id'] for x in client.get('/api/v1/sessions'+query,headers=headers).json()]==[str(sid)]


def test_dynamic_operations_name_pattern_and_template(pg,setup):
    a,b,sid,p=setup
    p={k:v for k,v in p.items() if k!='operation_id'}
    p=p|{'custom_operation':{'name':'Stacking','pattern':'group'},'materials':['Red cup','Blue cup']}
    with pg.begin() as db:
        before=db.scalar(select(func.count()).select_from(m.operation))
        assert len(s.generation_plan(db,a,sid,p).created)==1
        assert db.scalar(select(func.count()).select_from(m.operation))==before
    first=gen(pg,a,sid,p,'custom-first'); assert len(first['tasks'])==1
    assert first['tasks'][0]['task_seq'] is None
    assert gen(pg,a,sid,p,'custom-first')==first
    same=p|{'custom_operation':{'name':' STACKING ','pattern':'group','title_template':'{operation} WITH {materials}'},'materials':['blue cup','red CUP']}
    assert len(gen(pg,a,sid,same,'custom-duplicate')['skipped'])==1
    different=p|{'custom_operation':{'name':'Arranging','pattern':'group'}}
    assert len(gen(pg,a,sid,different,'custom-different')['tasks'])==1
    individual=p|{'custom_operation':{'name':'Stacking','pattern':'single'}}
    assert len(gen(pg,a,sid,individual,'custom-individual')['tasks'])==2
    with pg.begin() as db:
        assert db.scalar(select(func.count()).select_from(m.operation).where(m.operation.c.code.like('CUSTOM_%'),m.operation.c.name=='Stacking'))>=2


def test_dynamic_roles_and_assignment_permissions(pg,setup):
    a,b,sid,p=setup
    p={k:v for k,v in p.items() if k!='operation_id'}
    p=p|{'materials':[],'role_materials':{'content':['Water'],'destination':['Kettle']},'custom_operation':{'name':'Pouring','pattern':'roles','role_keys':['Content','Destination'],'title_template':'{operation} {content} into the {destination}'}}
    with pg.begin() as db:
        user=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
    with pytest.raises(DomainError,match='Not assigned'):
        gen(pg,user,sid,p,'unassigned')
    with pg.begin() as db:
        db.execute(insert(m.assignment).values(session_id=sid,user_id=user['id'],assigned_by=a['id']))
    first=gen(pg,user,sid,p,'assigned'); assert first['tasks'][0]['title_body']=='POURING WATER INTO THE KETTLE'
    reordered=p|{'custom_operation':p['custom_operation']|{'role_keys':['Destination','Content']}}
    assert len(gen(pg,user,sid,reordered,'reordered')['skipped'])==1
    swapped=p|{'role_materials':{'content':['Kettle'],'destination':['Water']}}
    assert len(gen(pg,user,sid,swapped,'swapped')['tasks'])==1


def test_dynamic_concurrent_presets_do_not_duplicate(pg,setup):
    a,b,sid,p=setup
    p={k:v for k,v in p.items() if k!='operation_id'}
    p=p|{'custom_operation':{'name':'Packing','pattern':'single'},'materials':['Box']}
    other=p|{'custom_operation':{'name':' PACKING ','pattern':'single','title_template':'{operation} THE {materials}'}}
    results=race(lambda:gen(pg,a,sid,p,'race-a'),lambda:gen(pg,b,sid,other,'race-b'))
    assert all(isinstance(r,dict) for r in results)
    assert sum(len(r['tasks']) for r in results)==2
    assert sum(len(r['skipped']) for r in results)==0
    assert len(gen(pg,a,sid,other,'race-again')['skipped'])==1


def test_dynamic_repeat_cannot_bypass_name_duplicate(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    p={k:v for k,v in p.items() if k!='operation_id'}|{'custom_operation':{'name':'Folding','pattern':'single'},'materials':['Towel']}
    source=gen(pg,a,sid,p,'source')['tasks'][0]
    tid=UUID(source['id']); st=cmd(pg,a,tid,'start',{'allocated_seconds':60},'start')
    cmd(pg,a,tid,'complete',{},'complete',UUID(st['attempts'][0]['id']))
    with pg.begin() as db:
        dest=s.create_allocation(db,a,'alloc-other',sid,dict(prefix='B',umi_left='3',umi_right='4'))
    variant=p|{'allocation_id':dest['id'],'custom_operation':{'name':' FOLDING ','pattern':'single','title_template':'{operation} THE {materials}'}}
    assert len(gen(pg,a,sid,variant,'destination')['tasks'])==1
    with pytest.raises(DomainError,match='Matching task already exists'):
        cmd(pg,a,tid,'retake',{'expected_last':1,'allocation_id':dest['id']},'repeat')


# Phase 3E.1: session-scoped free text, prefix correction, equipment snapshots.
def _workspace(pg,actor,sid,key,data):
    from app import dashboard as d
    with pg.begin() as db:
        return s.command(db,actor,key,['resolve_workspace',sid],data,lambda:d.resolve_workspace(db,actor,key,sid,data))


def _equipment_snapshot(row):
    return {k:row[k] for k in ('prefix','umi_left','umi_right','trinet','sd_cards')}


def _edit(pg,actor,sid,gid,key,expected,**updates):
    data=expected|updates|{'expected':expected,'reason':'Audited correction in test'}
    with pg.begin() as db:
        return s.command(db,actor,key,['edit_equipment',sid,gid],data,lambda:s.edit_allocation(db,actor,key,sid,gid,data))


def test_free_text_workspace_scopes_names_and_preserves_duplicates(pg,setup):
    from app import dashboard as d
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        operator=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
        session=s.one(db,m.work_session,sid)
        other_site=s.add(db,m.site,name=uuid4().hex)
        other_session=s.session_open(db,a,'other-session',dict(site_id=other_site['id'],shift_id=session['shift_id'],session_date=session['session_date']))
    data={'environment_name':'Kitchen '+uuid4().hex,'workstation_name':'Conveyor Table'}
    with pytest.raises(DomainError,match='Not assigned'):
        _workspace(pg,operator,sid,'unassigned',data)
    with pg.begin() as db:
        db.execute(insert(m.assignment).values(session_id=sid,user_id=operator['id'],assigned_by=a['id']))
    first=_workspace(pg,operator,sid,'workspace',data)
    assert _workspace(pg,operator,sid,'workspace',data)==first
    normalized={'environment_name':' '+data['environment_name'].upper()+' ','workstation_name':' conveyor   TABLE '}
    assert _workspace(pg,b,sid,'normalized',normalized)==first
    env_id=UUID(first['environment']['id']); station_id=UUID(first['workstation']['id'])
    other=_workspace(pg,a,other_session['id'],'other-workspace',data)
    assert other['environment']['id']!=str(env_id) and other['workstation']['id']!=str(station_id)
    with pg.begin() as db:
        site_cat=d.catalogue_for_site(db,session['site_id'])
        assert env_id in {x['id'] for x in site_cat['environment']}
        assert UUID(other['environment']['id']) not in {x['id'] for x in site_cat['environment']}
        assert station_id in {x['id'] for x in site_cat['workstation']}
    req=p|{'environment_id':env_id,'workstation_id':station_id}
    assert len(gen(pg,operator,sid,req,'first')['tasks'])==2
    assert len(gen(pg,operator,sid,req,'duplicate')['skipped'])==2
    # A genuinely different workstation is still a different task context.
    second=_workspace(pg,operator,sid,'second-station',data|{'workstation_name':'Conveyor Belt'})
    assert second['environment']['id']==str(env_id)
    assert len(gen(pg,operator,sid,req|{'workstation_id':UUID(second['workstation']['id'])},'different')['tasks'])==2
    with pg.begin() as db:
        s.session_transition(db,a,'close',sid,'close')
    with pytest.raises(DomainError,match='Session is closed'):
        _workspace(pg,operator,sid,'after-close',data)


def test_free_text_workspace_concurrent_registration_across_sessions(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    with pg.begin() as db:
        session=s.one(db,m.work_session,sid)
        other=s.session_open(db,a,'next-day',dict(site_id=session['site_id'],shift_id=session['shift_id'],session_date=date(2026,12,1)))
        db.execute(insert(m.assignment).values(session_id=other['id'],user_id=b['id'],assigned_by=a['id']))
    data={'environment_name':'Warehouse '+uuid4().hex,'workstation_name':'Table 1'}
    result=race(lambda:_workspace(pg,a,sid,'first',data),lambda:_workspace(pg,b,other['id'],'second',data|{'workstation_name':' table  1 '}))
    assert all(isinstance(x,dict) for x in result)
    assert result[0]==result[1]
    with pg.begin() as db:
        eid=UUID(result[0]['environment']['id']); wid=UUID(result[0]['workstation']['id'])
        for entity,ident in [('environment',eid),('workstation',wid)]:
            assert db.scalar(select(func.count()).select_from(m.audit).where(m.audit.c.entity_type==entity,m.audit.c.entity_id==ident,m.audit.c.action=='create_'+entity))==1


def test_workspace_rejects_inactive_and_ambiguous_legacy_names(pg,setup):
    from app import dashboard as d
    a,b,sid,p=setup
    name='Inactive '+uuid4().hex
    with pg.begin() as db:
        site=s.one(db,m.work_session,sid)['site_id']
        env=d.manage(db,a,'new','environment',{'site_id':site,'name':name})
        s.change(db,m.environment,env['id'],active=False)
    with pytest.raises(DomainError,match='inactive'):
        _workspace(pg,a,sid,'inactive',{'environment_name':name})
    with pg.begin() as db:
        e=s.one(db,m.environment,p['environment_id'])
        s.add(db,m.workstation,environment_id=e['id'],name='Table')
        s.add(db,m.workstation,environment_id=e['id'],name='TABLE')
    with pytest.raises(DomainError,match='Ambiguous'):
        _workspace(pg,a,sid,'ambiguous',{'environment_name':e['name'],'workstation_name':'table'})


def test_prefix_correction_preserves_pending_identity_and_locks_after_start(pg,setup):
    from uuid import UUID
    from sqlalchemy import update
    a,b,sid,p=setup; gid=p['allocation_id']
    tid=UUID(gen(pg,a,sid,p,'generate')['tasks'][0]['id'])
    with pg.begin() as db: old=_equipment_snapshot(s.one(db,m.allocation,gid))
    corrected=_edit(pg,a,sid,gid,'prefix-correction',old,prefix='B')
    assert corrected['id']==str(gid) and corrected['next_task_seq']==1
    assert len(gen(pg,a,sid,p,'duplicate')['skipped'])==2
    chosen=pick(pg,a,tid,'pick'); assert chosen['provisional_task_id']=='B-01'
    started=cmd(pg,a,tid,'start',{'allocated_seconds':60,'selection_id':UUID(chosen['selection_id'])},'start')
    completed=cmd(pg,a,tid,'complete',{},'complete',UUID(started['attempts'][0]['id']))
    assert completed['task_id']=='B-01'
    with pytest.raises(DomainError,match='fixed after execution'):
        _edit(pg,a,sid,gid,'bad-prefix',_equipment_snapshot(corrected),prefix='C')
    with pg.begin() as db:
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): db.execute(update(m.allocation).where(m.allocation.c.id==gid).values(prefix='C'))
        assert err.value.orig.diag.constraint_name=='ck_allocation_edit_prefix'
        assert s.detail(db,tid)['task_id']=='B-01'


def test_component_replacement_preserves_sequence_devices_and_duplicates(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup; gid=p['allocation_id']
    with pg.begin() as db: old=_equipment_snapshot(s.one(db,m.allocation,gid))
    original=_edit(pg,a,sid,gid,'initial',old,trinet='113',sd_cards=['E4'])
    tids=[UUID(x['id']) for x in gen(pg,a,sid,p,'generate')['tasks']]
    start=cmd(pg,a,tids[0],'start',{'allocated_seconds':60},'start-1')
    first=cmd(pg,a,tids[0],'complete',{},'complete-1',UUID(start['attempts'][0]['id']))
    assert first['task_id']=='A-01' and first['attempts'][0]['device']['umi_right']=='2'
    replaced=_edit(pg,b,sid,gid,'replacement',_equipment_snapshot(original),umi_right='45',sd_cards=['E5'])
    assert replaced['id']==str(gid) and replaced['prefix']=='A' and replaced['next_task_seq']==2
    assert len(gen(pg,a,sid,p,'duplicate')['skipped'])==2
    start2=cmd(pg,a,tids[1],'start',{'allocated_seconds':60},'start-2')
    second=cmd(pg,a,tids[1],'complete',{},'complete-2',UUID(start2['attempts'][0]['id']))
    assert second['task_id']=='A-02' and second['attempts'][0]['device']['umi_right']=='45'
    assert second['attempts'][0]['device']['sd_cards']==['E5']
    with pg.begin() as db:
        detail=s.detail(db,tids[0]); assert detail['attempts'][0]['device']['umi_right']=='2' and detail['attempts'][0]['device']['sd_cards']==['E4']
        audit=s.rows(db,select(m.audit).where(m.audit.c.entity_id==gid,m.audit.c.action=='edit_equipment',m.audit.c.idempotency_key=='replacement'))
        assert len(audit)==1 and audit[0]['old_state']['umi_right']=='2' and audit[0]['new_state']['umi_right']=='45'


def test_equipment_edit_busy_stale_and_aborted_device_snapshot(pg,setup):
    from uuid import UUID
    from sqlalchemy import update
    a,b,sid,p=setup; gid=p['allocation_id']
    with pg.begin() as db: old=_equipment_snapshot(s.one(db,m.allocation,gid))
    tid=UUID(gen(pg,a,sid,p,'generate')['tasks'][0]['id'])
    selection=pick(pg,a,tid,'first-pick')
    with pytest.raises(DomainError,match='Finish or leave'):
        _edit(pg,b,sid,gid,'busy',old,umi_right='45')
    with pg.begin() as db:
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): db.execute(update(m.allocation).where(m.allocation.c.id==gid).values(umi_right='45'))
        assert err.value.orig.diag.constraint_name=='ck_allocation_edit_busy'
    leave(pg,a,tid,UUID(selection['selection_id']),'leave')
    current=_edit(pg,b,sid,gid,'change',old,umi_right='45')
    with pytest.raises(DomainError,match='reload before editing'):
        _edit(pg,a,sid,gid,'stale',old,umi_right='46')
    start=cmd(pg,a,tid,'start',{'allocated_seconds':60},'start')
    with pytest.raises(DomainError,match='Finish or leave'):
        _edit(pg,b,sid,gid,'running',_equipment_snapshot(current),umi_right='46')
    aborted=cmd(pg,a,tid,'abort',{'reason':'Recording interrupted'},'abort',UUID(start['attempts'][0]['id']))
    assert aborted['task_id'] is None and aborted['attempts'][0]['device']['umi_right']=='45'
    with pytest.raises(DomainError,match='fixed after execution'):
        _edit(pg,b,sid,gid,'prefix-after-abort',_equipment_snapshot(current),prefix='D')
    _edit(pg,b,sid,gid,'replacement',_equipment_snapshot(current),umi_right='46')
    with pg.begin() as db:
        assert s.detail(db,tid)['attempts'][0]['device']['umi_right']=='45'
        assert s.one(db,m.allocation,gid)['next_task_seq']==1


def test_physical_equipment_cannot_be_reregistered_under_new_prefix(pg,setup):
    a,b,sid,p=setup; gid=p['allocation_id']
    with pg.begin() as db: old=_equipment_snapshot(s.one(db,m.allocation,gid))
    current=_edit(pg,a,sid,gid,'initial',old,trinet='T113')
    with pg.begin() as db:
        with pytest.raises(DomainError,match='already allocated'):
            s.create_allocation(db,b,'dup-pair',sid,dict(prefix='B',umi_left='２',umi_right='１'))
        with pytest.raises(DomainError,match='already allocated'):
            s.create_allocation(db,b,'dup-trinet',sid,dict(prefix='B',umi_left='3',umi_right='4',trinet=' t113 '))
    _edit(pg,a,sid,gid,'replace',_equipment_snapshot(current),umi_left='31',umi_right='32',trinet='T114')
    with pg.begin() as db:
        with pytest.raises(DomainError,match='already assigned'):
            s.create_allocation(db,b,'old-pair',sid,dict(prefix='B',umi_left='1',umi_right='2'))
        with pytest.raises(DomainError,match='already assigned'):
            s.create_allocation(db,b,'old-trinet',sid,dict(prefix='B',umi_left='3',umi_right='4',trinet='T113'))
        assert s.create_allocation(db,b,'legitimate',sid,dict(prefix='B',umi_left='3',umi_right='4',trinet='T115'))['prefix']=='B'


def test_equipment_suggestions_and_new_commands_enforce_session_access(pg,setup,signed_tokens,monkeypatch):
    from app import main as api
    from tests.http_client import Client
    from sqlalchemy import delete
    a,b,sid,p=setup; gid=p['allocation_id']
    monkeypatch.setattr(api,'engine',lambda:pg)
    with pg.begin() as db:
        user=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Operator',role='operator')
        session=s.one(db,m.work_session,sid)
        prior=s.session_open(db,a,'prior',dict(site_id=session['site_id'],shift_id=session['shift_id'],session_date=date(2026,11,29)))
        s.create_allocation(db,a,'prior-alloc',prior['id'],dict(prefix='Z',umi_left='31',umi_right='32',trinet='T113',sd_cards=['E4']))
        site2=s.add(db,m.site,name=uuid4().hex)
        other=s.session_open(db,a,'other',dict(site_id=site2['id'],shift_id=session['shift_id'],session_date=session['session_date']))
        s.create_allocation(db,a,'other-alloc',other['id'],dict(prefix='Z',umi_left='81',umi_right='82',trinet='OTHER'))
        old=_equipment_snapshot(s.one(db,m.allocation,gid))
    client=Client(api.app); base=f'/api/v1/sessions/{sid}'
    def hdr(key): return {'Authorization':'Bearer '+signed_tokens(sub=str(user['auth_user_id'])),'Idempotency-Key':key}
    edit=old|{'prefix':'B','reason':'Correct allocation','expected':old}
    workspace={'environment_name':'Kitchen '+uuid4().hex,'workstation_name':'Table 1'}
    assert client.get(base+'/equipment-suggestions',headers=hdr('read')).status_code==403
    assert client.post(base+'/workspace',json=workspace,headers=hdr('workspace')).status_code==403
    assert client.post(base+f'/grippers/{gid}/edit',json=edit,headers=hdr('edit')).status_code==403
    with pg.begin() as db: db.execute(insert(m.assignment).values(session_id=sid,user_id=user['id'],assigned_by=a['id']))
    result=client.get(base+'/equipment-suggestions',headers=hdr('read')); assert result.status_code==200,result.text
    choices=result.json()
    assert {'umi_left':'31','umi_right':'32','trinet':'T113','sd_cards':['E4']} in choices
    assert all('prefix' not in x and x['trinet']!='OTHER' for x in choices)
    resolved=client.post(base+'/workspace',json=workspace,headers=hdr('workspace')); assert resolved.status_code==200,resolved.text
    changed=client.post(base+f'/grippers/{gid}/edit',json=edit,headers=hdr('edit')); assert changed.status_code==200,changed.text
    assert changed.json()['prefix']=='B' and changed.json()['id']==str(gid)
    assert client.post(base+f'/grippers/{gid}/edit',json=edit,headers=hdr('edit')).json()==changed.json()
    # Old global catalogue endpoints stay restricted.
    assert client.post('/api/v1/environments',json={'site_id':str(session['site_id']),'name':'Forbidden global'},headers=hdr('global')).status_code==403
    with pg.begin() as db: db.execute(delete(m.assignment).where(m.assignment.c.session_id==sid,m.assignment.c.user_id==user['id']))
    assert client.post(base+'/workspace',json=workspace,headers=hdr('workspace')).status_code==403
    assert client.post(base+f'/grippers/{gid}/edit',json=edit,headers=hdr('edit')).status_code==403

# Phase 3F: Finish is not confirmation; selection and counter remain reserved.
def test_finish_freezes_elapsed_and_confirmation_assigns_id(pg,setup):
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'finish-g')['tasks'][0]['id'])
    started=cmd(pg,a,tid,'start',{'allocated_seconds':260},'finish-start')
    aid=UUID(started['attempts'][0]['id']); token=UUID(started['selection_id'])
    with pytest.raises(DomainError):
        cmd(pg,a,tid,'complete',{'selection_id':token,'cycles':8,'captured_minutes':4},'early-confirm',aid)
    finished=cmd(pg,a,tid,'finish',{'selection_id':token},'finish',aid)
    assert finished['task_id'] is None and finished['status']=='in_progress' and finished['selected_by_me']
    assert finished['attempts'][0]['finished_at'] and finished['attempts'][0]['ended_at'] is None
    repeated=cmd(pg,a,tid,'finish',{'selection_id':token},'finish-again',aid)
    assert repeated['attempts'][0]['finished_at']==finished['attempts'][0]['finished_at']
    done=cmd(pg,a,tid,'complete',{'selection_id':token,'cycles':8,'captured_minutes':4},'confirm',aid)
    assert done['task_id']=='A-01' and done['attempts'][0]['ended_at']==finished['attempts'][0]['finished_at']
    assert done['attempts'][0]['elapsed_seconds']==finished['attempts'][0]['elapsed_seconds']
    assert float(done['attempts'][0]['captured_minutes'])==4 and done['attempts'][0]['cycles']==8


def test_switch_after_finish_releases_provisional_and_rejects_stale_confirmation(pg,setup):
    a,b,sid,p=setup
    t1,t2=[UUID(x['id']) for x in gen(pg,a,sid,p,'g')['tasks']]
    started=cmd(pg,a,t1,'start',{'allocated_seconds':205},'s'); aid=UUID(started['attempts'][0]['id']); token=UUID(started['selection_id'])
    finished=cmd(pg,a,t1,'finish',{'selection_id':token},'f',aid)
    selected=pick(pg,a,t2,'next'); assert selected['provisional_task_id']=='A-01' and selected['notice']['code']=='PREVIOUS_TASK_ABORTED'
    with pytest.raises(DomainError):cmd(pg,a,t1,'complete',{'selection_id':token,'cycles':8,'captured_minutes':3},'stale',aid)
    with pg.begin() as db:
        old=s.detail(db,t1,a); assert old['status']=='incomplete' and old['task_id'] is None and old['attempts'][0]['state']=='aborted'
        from datetime import datetime
        assert old['attempts'][0]['ended_at']==datetime.fromisoformat(finished['attempts'][0]['finished_at'])


def test_retake_timer_edit_and_abort_after_finish_preserves_effective_result(pg,setup):
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); start=cmd(pg,a,tid,'start',{'allocated_seconds':240},'s')
    cmd(pg,a,tid,'complete',{'cycles':8,'captured_minutes':4},'c',UUID(start['attempts'][0]['id']))
    cmd(pg,a,tid,'retake',{'expected_last':1},'r'); started=cmd(pg,a,tid,'start',{'allocated_seconds':225},'rs')
    aid=UUID(started['attempts'][-1]['id']); token=UUID(started['selection_id'])
    assert started['attempts'][-1]['allocated_seconds']==225
    cmd(pg,a,tid,'finish',{'selection_id':token},'rf',aid)
    aborted=leave(pg,a,tid,token,'rl'); assert aborted['task_id']=='A-01' and aborted['effective_attempt_number']==1 and aborted['status']=='completed'


def test_finish_rejects_stale_selection_and_other_actor(pg,setup):
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); started=cmd(pg,a,tid,'start',{'allocated_seconds':240},'s')
    aid=UUID(started['attempts'][0]['id']); token=UUID(started['selection_id'])
    with pytest.raises(DomainError):cmd(pg,a,tid,'finish',{'selection_id':uuid4()},'stale',aid)
    with pytest.raises(DomainError):cmd(pg,b,tid,'finish',{'selection_id':token},'other',aid)

# Phase 3G: role-scoped history, append-only correction and abandoned-selection recovery.
def _history_actor(db, role, sid=None, assigned_by=None):
    actor=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name=f'History {role}',role=role)
    if sid is not None: db.execute(insert(m.assignment).values(session_id=sid,user_id=actor['id'],assigned_by=assigned_by['id']))
    return actor


def _history_done(pg,actor,tid,key='history'):
    started=cmd(pg,actor,tid,'start',{'allocated_seconds':260},key+'-start')
    aid=UUID(started['attempts'][-1]['id']); token=UUID(started['selection_id'])
    cmd(pg,actor,tid,'finish',{'selection_id':token},key+'-finish',aid)
    result=cmd(pg,actor,tid,'complete',{'selection_id':token,'cycles':8,'captured_minutes':4},key+'-complete',aid)
    return aid,result


def _history_correct(pg,actor,tid,aid,key,payload):
    from app import history as h
    with pg.begin() as db:
        return s.command(db,actor,key,['history_correct',tid,aid],payload,lambda:h.correct(db,actor,key,tid,aid,payload))


def _history_recover(pg,actor,tid,token,key):
    from app import history as h
    payload={'selection_id':token}
    with pg.begin() as db:
        return s.command(db,actor,key,['history_recover',tid],payload,lambda:h.recover(db,actor,key,tid,payload))


def test_history_filters_pagination_and_effective_measurements(pg,setup):
    from app import history as h
    a,b,sid,p=setup
    ids=[UUID(x['id']) for x in gen(pg,a,sid,p,'history-g')['tasks']]
    aid,done=_history_done(pg,a,ids[0])
    with pg.begin() as db:
        session=s.one(db,m.work_session,sid)
        filters={'site_id':session['site_id'],'date_from':session['session_date'],'date_to':session['session_date'],'shift_id':session['shift_id'],'allocation_id':p['allocation_id']}
        completed=h.history_list(db,a,filters,50,0)
        assert [x['id'] for x in completed['items']]==[ids[0]]
        assert completed['items'][0]['effective_captured_minutes']==4 and completed['items'][0]['effective_cycles']==8
        assert completed['items'][0]['effective_performer_name']==a['display_name']
        first=h.history_list(db,a,filters|{'status':'all'},1,0)
        second=h.history_list(db,a,filters|{'status':'all'},1,1)
        assert first['has_more'] and not second['has_more'] and {first['items'][0]['id'],second['items'][0]['id']}==set(ids)
        assert h.history_list(db,a,filters|{'search':'a-01'},50,0)['items'][0]['id']==ids[0]
        assert h.history_list(db,a,filters|{'search':'%'},50,0)['items']==[]
        assert h.history_list(db,a,filters|{'performer_id':b['id']},50,0)['items']==[]
        assert h.history_list(db,a,filters|{'environment_id':p['environment_id'],'operation_id':p['operation_id']},50,0)['items'][0]['id']==ids[0]
        options=h.filter_options(db,a)
        assert options['performer'][0]['id']==a['id'] and any(x['id']==p['allocation_id'] for x in options['allocation'])
        detail=h.history_detail(db,a,ids[0]); attempt=detail['attempts'][0]
        assert attempt['id']==aid and attempt['performer_name']==a['display_name'] and attempt['device']['umi_left']=='1'
        assert attempt['finished_at']==attempt['ended_at'] and detail['effective_attempt_number']==1


def test_history_scope_and_legacy_task_access(pg,setup,signed_tokens,monkeypatch):
    from app import main as api, history as h
    from tests.http_client import Client
    a,b,sid,p=setup
    with pg.begin() as db:
        op=_history_actor(db,'operator',sid,a)
        outsider=_history_actor(db,'operator')
        supervisor=_history_actor(db,'supervisor')
        admin=_history_actor(db,'administrator')
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); aid,done=_history_done(pg,op,tid)
    monkeypatch.setattr(api,'engine',lambda:pg)
    client=Client(api.app)
    def hdr(actor,key='h'):return {'Authorization':'Bearer '+signed_tokens(sub=str(actor['auth_user_id'])),'Idempotency-Key':key}
    detail=f'/api/v1/history/tasks/{tid}'
    for actor in (op,a,b,admin): assert client.get(detail,headers=hdr(actor)).status_code==200
    for actor in (outsider,supervisor):
        assert client.get(detail,headers=hdr(actor)).status_code==403
        assert client.get(f'/api/v1/tasks/{tid}',headers=hdr(actor)).status_code==403
        result=client.get('/api/v1/history?allocation_id='+str(p['allocation_id']),headers=hdr(actor)); assert result.status_code==200 and result.json()['items']==[]
    assert client.get(f'/api/v1/sessions/{sid}/tasks',headers=hdr(supervisor)).status_code==403
    assert client.get(f'/api/v1/sessions/{sid}/summary',headers=hdr(supervisor)).status_code==403
    assert client.get('/api/v1/history/filters',headers=hdr(supervisor)).json()['performer']==[]
    assert client.get('/api/v1/history?date_from=2026-12-02&date_to=2026-12-01',headers=hdr(admin)).status_code==422
    assert client.get('/api/v1/history?limit=101',headers=hdr(admin)).status_code==422


def test_history_operator_own_attempt_after_assignment_removed(pg,setup):
    from sqlalchemy import delete
    from app import history as h
    a,b,sid,p=setup
    with pg.begin() as db: op=_history_actor(db,'operator',sid,a)
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); aid,_=_history_done(pg,op,tid)
    cmd(pg,a,tid,'retake',{'expected_last':1},'retake')
    aid2,_=_history_done(pg,b,tid,'retake2')
    with pg.begin() as db:
        db.execute(delete(m.assignment).where(m.assignment.c.user_id==op['id']))
        result=h.history_detail(db,op,tid)
        assert [x['id'] for x in result['attempts']]==[aid]
        assert result['gripper_allocation'] is None and result['effective_attempt_number'] is None
        assert h.history_list(db,op,{'allocation_id':p['allocation_id']},50,0)['items'][0]['effective_performer_name'] is None
        assert h.history_list(db,op,{'allocation_id':p['allocation_id'],'performer_id':b['id']},50,0)['items']==[]
        assert h.filter_options(db,op)['performer'][0]['id']==op['id']
    payload={'cycles':7,'captured_minutes':3,'reason':'Own correction','expected':{'cycles':8,'captured_minutes':4}}
    assert _history_correct(pg,op,tid,aid,'correct-own',payload)['cycles']==7
    with pytest.raises(DomainError) as err:_history_correct(pg,op,tid,aid2,'correct-other',payload)
    assert err.value.code=='UNAUTHORIZED_ACTION'


def test_history_direct_correction_all_roles_and_stale_retry(pg,setup,signed_tokens,monkeypatch):
    from app import main as api, history as h
    from tests.http_client import Client
    a,b,sid,p=setup
    with pg.begin() as db:
        op=_history_actor(db,'operator',sid,a)
        peer=_history_actor(db,'operator',sid,a)
        outsider=_history_actor(db,'supervisor')
        admin=_history_actor(db,'administrator')
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); aid,done=_history_done(pg,op,tid)
    monkeypatch.setattr(api,'engine',lambda:pg); client=Client(api.app)
    path=f'/api/v1/history/tasks/{tid}/attempts/{aid}/correct'
    def hdr(actor,key):return {'Authorization':'Bearer '+signed_tokens(sub=str(actor['auth_user_id'])),'Idempotency-Key':key}
    p1={'cycles':9,'captured_minutes':3.5,'reason':'Wrong input','expected':{'cycles':8,'captured_minutes':4}}
    for actor in (peer,outsider):assert client.post(path,json=p1,headers=hdr(actor,'deny')).status_code==403
    for invalid in (p1|{'captured_minutes':3.1234},p1|{'cycles':-1},p1|{'started_at':'2026-12-01T00:00:00Z'}):
        assert client.post(path,json=invalid,headers=hdr(op,'invalid')).status_code==422
    result=client.post(path,json=p1,headers=hdr(op,'first'));assert result.status_code==200,result.text
    assert result.json()['captured_minutes']==3.5 and result.json()['cycles']==9
    assert client.post(path,json=p1,headers=hdr(op,'first')).json()==result.json()
    assert client.post(path,json=p1,headers=hdr(op,'stale')).status_code==409
    p2={'cycles':10,'captured_minutes':3.5,'reason':'Supervisor correction','expected':{'cycles':9,'captured_minutes':3.5}}
    assert client.post(path,json=p2,headers=hdr(b,'second')).status_code==200
    p3={'cycles':10,'captured_minutes':4,'reason':'Admin correction','expected':{'cycles':10,'captured_minutes':3.5}}
    assert client.post(path,json=p3,headers=hdr(admin,'third')).status_code==200
    with pg.begin() as db:
        corrected=h.history_detail(db,a,tid); current=corrected['attempts'][0]
        assert corrected['task_id']==done['task_id']=='A-01' and corrected['effective_attempt_number']==1
        assert current['cycles']==10 and current['captured_minutes']==4 and current['performer_id']==op['id']
        for field in ('started_at','finished_at','ended_at','allocated_seconds'):
            from fastapi.encoders import jsonable_encoder
            assert jsonable_encoder(current[field])==done['attempts'][0][field]
        assert len(current['corrections'])==4
        peer_attempt=h.history_detail(db,peer,tid)['attempts'][0]
        assert peer_attempt['cycles']==10 and not peer_attempt['can_correct'] and peer_attempt['corrections']==[]
        assert len(h.history_detail(db,op,tid)['attempts'][0]['corrections'])==4
        assert {r['author_id'] for r in current['corrections']}=={op['id'],b['id'],admin['id']}
        assert db.scalar(select(func.count()).select_from(m.audit).where(m.audit.c.entity_id==aid,m.audit.c.action=='correct_attempt'))==3
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==2


def test_history_correction_retakes_and_closed_sessions(pg,setup):
    from app import history as h
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); aid,_=_history_done(pg,a,tid)
    cmd(pg,a,tid,'retake',{'expected_last':1},'retake')
    aid2,_=_history_done(pg,b,tid,'second')
    with pg.begin() as db:s.session_transition(db,a,'close',sid,'close')
    p1={'cycles':10,'captured_minutes':5,'reason':'Correct first','expected':{'cycles':8,'captured_minutes':4}}
    _history_correct(pg,a,tid,aid,'first-correct',p1)
    with pg.begin() as db:
        result=h.history_list(db,a,{'allocation_id':p['allocation_id']},50,0)['items'][0]
        assert result['effective_attempt_number']==2 and result['effective_captured_minutes']==4
    _history_correct(pg,b,tid,aid2,'second-correct',p1)
    with pg.begin() as db:
        result=h.history_list(db,a,{'allocation_id':p['allocation_id']},50,0)['items'][0]
        assert result['effective_attempt_number']==2 and result['effective_captured_minutes']==5 and result['effective_performer_name']==b['display_name']
        assert s.one(db,m.work_session,sid)['status']=='closed'


def test_history_recovery_selected_and_running_attempts(pg,setup):
    from app import history as h
    a,b,sid,p=setup
    with pg.begin() as db:
        op=_history_actor(db,'operator',sid,a)
        outsider=_history_actor(db,'supervisor')
    t1,t2=[UUID(x['id']) for x in gen(pg,a,sid,p,'g')['tasks']]
    chosen=pick(pg,op,t1,'pick-first'); token=UUID(chosen['selection_id'])
    with pytest.raises(DomainError) as err:_history_recover(pg,op,t1,token,'deny-op')
    assert err.value.code=='UNAUTHORIZED_ACTION'
    with pytest.raises(DomainError) as err:_history_recover(pg,outsider,t1,token,'deny-super')
    assert err.value.code=='UNAUTHORIZED_ACTION'
    with pg.begin() as db:
        assert h.history_detail(db,b,t1)['recovery_selection_id']==token
        assert h.history_list(db,b,{'status':'selected','allocation_id':p['allocation_id']},50,0)['items'][0]['id']==t1
    recovered=_history_recover(pg,b,t1,token,'release'); assert recovered['recovered']
    assert _history_recover(pg,b,t1,token,'release')==recovered
    started=cmd(pg,op,t1,'start',{'allocated_seconds':260},'start'); token2=UUID(started['selection_id']);aid=UUID(started['attempts'][0]['id'])
    assert token2!=token
    with pytest.raises(DomainError) as err:_history_recover(pg,b,t1,token,'stale')
    assert err.value.code=='STALE_SELECTION'
    # Legacy abort must not permit an unassigned supervisor to bypass recovery scope.
    with pytest.raises(DomainError) as err:cmd(pg,outsider,t1,'abort',{'reason':'Bypass'},'deny-legacy',aid)
    assert err.value.code=='UNAUTHORIZED_ACTION'
    _history_recover(pg,b,t1,token2,'abort')
    with pg.begin() as db:
        result=h.history_detail(db,b,t1);assert result['status']=='incomplete' and result['task_id'] is None
        assert result['attempts'][0]['state']=='aborted' and result['attempts'][0]['device']['umi_left']=='1'
        assert not result['attempts'][0]['can_correct']
        assert h.history_list(db,b,{'status':'aborted','allocation_id':p['allocation_id']},50,0)['items'][0]['id']==t1
        assert db.scalar(select(func.count()).select_from(m.audit).where(m.audit.c.action=='recover_selection',m.audit.c.entity_id.in_([token,token2])))==2
    assert pick(pg,op,t2,'next')['provisional_task_id']=='A-01'


def test_history_recovery_finished_retake_preserves_effective(pg,setup):
    from app import history as h
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); aid,_=_history_done(pg,a,tid)
    cmd(pg,a,tid,'retake',{'expected_last':1},'retake')
    started=cmd(pg,a,tid,'start',{'allocated_seconds':205},'start2');token=UUID(started['selection_id']);aid2=UUID(started['attempts'][-1]['id'])
    finished=cmd(pg,a,tid,'finish',{'selection_id':token},'finish2',aid2)
    _history_recover(pg,b,tid,token,'recover')
    with pg.begin() as db:
        result=h.history_detail(db,b,tid)
        assert result['status']=='completed' and result['task_id']=='A-01' and result['effective_attempt_number']==1
        assert result['attempts'][1]['state']=='aborted'
        assert result['attempts'][1]['finished_at']==result['attempts'][1]['ended_at']
        assert result['attempts'][0]['captured_minutes']==4 and s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==2
    with pytest.raises(DomainError):cmd(pg,a,tid,'complete',{'selection_id':token,'cycles':8,'captured_minutes':3},'stale-complete',aid2)


def test_history_recovery_races_confirmation(pg,setup):
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    started=cmd(pg,a,tid,'start',{'allocated_seconds':260},'start');aid=UUID(started['attempts'][0]['id']);token=UUID(started['selection_id'])
    cmd(pg,a,tid,'finish',{'selection_id':token},'finish',aid)
    x,y=race(lambda:cmd(pg,a,tid,'complete',{'selection_id':token,'cycles':8,'captured_minutes':4},'confirm',aid),lambda:_history_recover(pg,b,tid,token,'recover'))
    assert sum(isinstance(v,dict) for v in (x,y))==1
    with pg.begin() as db:
        t=s.one(db,m.task,tid); attempt=s.one(db,m.attempt,aid)
        assert (t['status'],attempt['state']) in [('completed','completed'),('incomplete','aborted')]
        assert s.selection_for_task(db,tid) is None
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==(2 if t['status']=='completed' else 1)


def test_history_supervisor_session_creation_does_not_self_enrol_existing(pg,setup):
    a,b,sid,p=setup
    with pg.begin() as db:
        outsider=_history_actor(db,'supervisor')
        session=s.one(db,m.work_session,sid)
        data={k:session[k] for k in ('site_id','shift_id','session_date')}
        assert s.assigned(db,a,sid)
        with pytest.raises(DomainError) as err:s.session_open(db,outsider,'existing',data)
        assert err.value.code=='UNAUTHORIZED_ACTION' and not s.assigned(db,outsider,sid)
        new=s.session_open(db,outsider,'new',data|{'session_date':date(2026,12,10)})
        assert s.assigned(db,outsider,new['id']) and not s.assigned(db,a,new['id'])
        assert db.scalar(select(func.count()).select_from(m.audit).where(m.audit.c.action=='assign_session_creator',m.audit.c.entity_id==new['id']))==1


def test_history_concurrent_corrections_and_replay_authorization(pg,setup):
    from sqlalchemy import delete
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); aid,_=_history_done(pg,a,tid)
    common={'cycles':9,'captured_minutes':3,'reason':'Concurrent correction','expected':{'cycles':8,'captured_minutes':4}}
    second=common|{'cycles':10}
    x,y=race(lambda:_history_correct(pg,a,tid,aid,'correction-a',common),lambda:_history_correct(pg,b,tid,aid,'correction-b',second))
    assert sum(isinstance(v,dict) for v in (x,y))==1
    loser=next(v for v in (x,y) if isinstance(v,DomainError));assert loser.code=='STALE_ATTEMPT'
    winner,body,key=(a,common,'correction-a') if isinstance(x,dict) else (b,second,'correction-b')
    with pg.begin() as db:
        assert db.scalar(select(func.count()).select_from(m.correction).where(m.correction.c.attempt_id==aid))==2
        db.execute(delete(m.assignment).where(m.assignment.c.user_id==winner['id'],m.assignment.c.session_id==sid))
    with pytest.raises(DomainError) as err:_history_correct(pg,winner,tid,aid,key,body)
    assert err.value.code=='UNAUTHORIZED_ACTION'


def test_bulk_generation_preserves_order_and_material_links(pg,setup):
    actor,_,sid,p=setup
    p={**p,'materials':['Zebra','Alpha','Beta']}
    result=gen(pg,actor,sid,p,'phase3i-bulk-generation')
    tasks=result['tasks']
    assert [t['title_body'] for t in tasks]==['SORTING ALPHA','SORTING BETA','SORTING ZEBRA']
    assert len({t['id'] for t in tasks})==3
    assert all(t['task_seq'] is None for t in tasks)
    with pg.begin() as db:
        for t in tasks:
            items=s.rows(db,select(m.material).where(m.material.c.task_id==UUID(t['id'])))
            assert len(items)==1 and items[0]['name_display'].upper()==t['title_body'].removeprefix('SORTING ')
        assert db.scalar(select(func.count()).select_from(m.batch_input).where(m.batch_input.c.batch_id==UUID(result['batch']['id'])))==3
    replay=gen(pg,actor,sid,p,'phase3i-bulk-generation')
    assert replay==result
    duplicate=gen(pg,actor,sid,p,'phase3i-bulk-generation-duplicate')
    assert duplicate['tasks']==[] and len(duplicate['skipped'])==3


def test_local_pilot_registration_enrollment_and_isolation(pg,setup,monkeypatch,signed_tokens):
    from app import main as api, pilot
    from tests.test_local_pilot import request, LOCAL
    a,b,sid,p=setup
    monkeypatch.setenv('DROP_LOCAL_PILOT','1')
    monkeypatch.setattr(api,'engine',lambda:pg)
    from pathlib import Path
    with pg.begin() as db:
        # Function creation and PUBLIC revocation. The test uses the fixture owner;
        # the separate runtime allow-list test checks actual restricted execution.
        for statement in Path('scripts/local_pilot_grants.sql').read_text().split(';')[:2]:
            db.exec_driver_sql(statement)
    name='Local pilot '+uuid4().hex
    response=request('POST','/api/v1/pilot/operators',LOCAL,json={'name':name})
    assert response.status_code==200,response.text
    profile=response.json(); ident=UUID(profile['id'])
    assert profile['role']=='operator'
    assert request('POST','/api/v1/pilot/operators',LOCAL,json={'name':'  '+name.upper()+'  '}).json()['id']==str(ident)
    assert str(ident) in [u['id'] for u in request('GET','/api/v1/pilot/operators',LOCAL).json()]
    assert str(a['id']) not in [u['id'] for u in request('GET','/api/v1/pilot/operators',LOCAL).json()]
    h=LOCAL|{'Authorization':f'Bearer pilot:{ident}'}
    assert request('GET','/api/v1/me',h).json()['user']['id']==str(ident)
    assert request('GET','/api/v1/me',LOCAL|{'Authorization':f'Bearer pilot:{a["id"]}'}).status_code==403
    assert request('GET','/api/v1/me',LOCAL|{'Authorization':'Bearer '+signed_tokens(sub=str(pilot.marker(ident)))}).status_code==403
    with pg.begin() as db:
        existing=s.one(db,m.work_session,sid)
    payload={k:str(existing[k]) for k in ('site_id','shift_id','session_date')}
    # Join an existing open session without an administrative assignment.
    path='/api/v1/sessions'; key=uuid4().hex
    assert request('GET',f'/api/v1/sessions/{sid}/grippers',h).status_code==403
    for k in (key,key,uuid4().hex):
        r=request('POST',path,h|{'Idempotency-Key':k},json=payload)
        assert r.status_code==200,r.text
        assert r.json()['id']==str(sid)
    assert request('GET',f'/api/v1/sessions/{sid}/grippers',h).status_code==200
    with pg.begin() as db:
        assert db.scalar(select(func.count()).select_from(m.assignment).where(m.assignment.c.session_id==sid,m.assignment.c.user_id==ident))==1
        assert db.scalar(select(func.count()).select_from(m.audit).where(m.audit.c.actor_id==ident,m.audit.c.action=='local_self_enrollment'))==1
    # Create a new session; close remains privileged.
    r=request('POST',path,h|{'Idempotency-Key':uuid4().hex},json=payload|{'session_date':'2026-12-29'})
    assert r.status_code==200,r.text
    created=r.json()['id']
    assert request('POST',f'/api/v1/sessions/{created}/close',h|{'Idempotency-Key':uuid4().hex}).status_code==403
    # Normal authenticated operators still cannot self-enrol.
    with pg.begin() as db:
        normal=s.add(db,m.user,auth_user_id=uuid4(),operator_code=uuid4().hex,display_name='Normal operator',role='operator')
    regular=LOCAL|{'Authorization':'Bearer '+signed_tokens(sub=str(normal['auth_user_id'])),'Idempotency-Key':uuid4().hex}
    assert request('POST',path,regular,json=payload).status_code==403
    monkeypatch.delenv('DROP_LOCAL_PILOT')
    assert request('GET','/api/v1/me',h).status_code==404


def test_handover_start_number_and_bulk_delete(pg,setup):
    a,b,sid,p=setup
    with pg.begin() as db:
        allocation=s.create_allocation(db,a,'handover',sid,dict(prefix='B',umi_left='3',umi_right='4',starting_task_number=25))
    assert allocation['next_task_seq']==25
    req=p|{'allocation_id':allocation['id']}
    tasks=gen(pg,a,sid,req,'handover-generation')['tasks']
    ids=[UUID(t['id']) for t in tasks]
    started=cmd(pg,a,ids[0],'start',{'allocated_seconds':60},'handover-start')
    assert started['provisional_task_id']=='B-25'
    cmd(pg,a,ids[0],'abort',{'reason':'test'},'handover-abort',UUID(started['attempts'][0]['id']))
    with pg.begin() as db:
        result=s.delete_tasks(db,a,'handover-delete',sid,ids)
        assert result['deleted_count']==2
        assert s.one(db,m.allocation,allocation['id'])['next_task_seq']==25
        assert db.scalar(select(func.count()).select_from(m.attempt).where(m.attempt.c.task_id==ids[0]))==1
    assert len(gen(pg,a,sid,req,'handover-regenerate')['tasks'])==2


def test_three_material_generation_saved_preset_operator_scope_and_deletion(pg,setup):
    a,b,sid,p=setup
    p={k:v for k,v in p.items() if k!='operation_id'}
    custom={'name':'Stacking','pattern':'group','group_size':3}
    req=p|{'custom_operation':custom,'materials':['Red','Blue','Green','Yellow']}
    with pg.begin() as db:
        before=db.scalar(select(func.count()).select_from(m.operation))
        assert len(s.generation_plan(db,a,sid,req).created)==4
        assert db.scalar(select(func.count()).select_from(m.operation))==before
    first=gen(pg,a,sid,req,'triple-first')
    assert len(first['tasks'])==4 and not first['skipped']
    assert gen(pg,a,sid,req,'triple-first')==first
    opid=UUID(first['tasks'][0]['operation_id'])
    tid=UUID(first['tasks'][0]['id'])
    with pg.begin() as db:
        assert s.one(db,m.operation,opid)['group_size']==3
        assert len(s.detail(db,tid)['materials'])==3
        assert s.one(db,m.allocation,p['allocation_id'])['next_task_seq']==1
    saved=p|{'operation_id':opid,'materials':['yellow','green','blue','red']}
    duplicate=gen(pg,a,sid,saved,'triple-saved')
    assert not duplicate['tasks'] and len(duplicate['skipped'])==4
    variant=req|{'custom_operation':custom|{'title_template':'{operation} WITH {materials}'}}
    assert len(gen(pg,a,sid,variant,'triple-variant')['skipped'])==4
    other=gen(pg,b,sid,req,'triple-other-operator')
    assert len(other['tasks'])==4 and not other['skipped']
    pair=gen(pg,a,sid,req|{'custom_operation':{'name':'Stacking','pattern':'group'}},'triple-pair')
    assert len(pair['tasks'])==6 and not pair['skipped']
    with pg.begin() as db:
        assert s.one(db,m.operation,UUID(pair['tasks'][0]['operation_id']))['group_size']==2
        s.delete_tasks(db,a,'triple-delete',sid,[tid])
    regenerated=gen(pg,a,sid,saved,'triple-regenerate')
    assert len(regenerated['tasks'])==1 and len(regenerated['skipped'])==3
    selected=UUID(regenerated['tasks'][0]['id'])
    started=cmd(pg,a,selected,'start',{'allocated_seconds':60},'triple-start')
    assert started['provisional_task_id']=='A-01' and started['task_id'] is None
    done=cmd(pg,a,selected,'complete',{},'triple-complete',UUID(started['attempts'][0]['id']))
    assert done['task_id']=='A-01' and len(done['materials'])==3
    assert len(gen(pg,a,sid,saved,'triple-completed-duplicate')['skipped'])==4


def test_repeated_material_preset_quantity_and_duplicate_scope(pg,setup):
    a,b,sid,p=setup
    p={k:v for k,v in p.items() if k!='operation_id'}
    custom={'name':'Stacking','pattern':'group','group_size':3}
    plain=p|{'custom_operation':custom,'materials':['Oreo','Bourbon','Good Day']}
    old=gen(pg,a,sid,plain,'plain-triple')
    req=plain|{'custom_operation':custom|{'allow_repeated_materials':True}}
    with pg.begin() as db:
        plan=s.generation_plan(db,a,sid,req)
        assert len(plan.created)==9 and len(plan.skipped)==1
    first=gen(pg,a,sid,req,'repeated-triple')
    assert len(first['tasks'])==9 and len(first['skipped'])==1
    assert gen(pg,a,sid,req,'repeated-triple')==first
    opid=UUID(first['tasks'][0]['operation_id']); tid=UUID(first['tasks'][0]['id'])
    with pg.begin() as db:
        assert s.one(db,m.operation,opid)['allow_repeated_materials'] is True
        details=s.detail(db,tid)
        assert [(x['name_display'],x['quantity']) for x in details['materials']]==[('Bourbon',3)]
        assert details['task_id'] is None
        dest=s.create_allocation(db,a,'repeat-dest',sid,dict(prefix='B',umi_left='5',umi_right='6'))
        # Cross-gripper repeats copy exact quantities and preserve material identity.
        copied=s.repeat_on_gripper(db,a,'copy-quantity',s.one(db,m.task,tid),dest,{})
        assert copied['materials'][0]['quantity']==3
        assert copied['signature']==details['signature']
    saved=p|{'operation_id':opid,'materials':['good day','bourbon','OREO']}
    duplicate=gen(pg,a,sid,saved,'repeated-saved')
    assert not duplicate['tasks'] and len(duplicate['skipped'])==10
    other=gen(pg,b,sid,req,'repeated-other')
    assert len(other['tasks'])==10
    with pg.begin() as db:
        s.delete_tasks(db,a,'repeated-delete',sid,[tid])
    regenerated=gen(pg,a,sid,saved,'repeated-regenerate')
    assert len(regenerated['tasks'])==1 and len(regenerated['skipped'])==9
    selected=UUID(regenerated['tasks'][0]['id'])
    started=cmd(pg,a,selected,'start',{'allocated_seconds':60},'repeated-start')
    done=cmd(pg,a,selected,'complete',{},'repeated-complete',UUID(started['attempts'][0]['id']))
    assert done['task_id']=='A-01' and done['materials'][0]['quantity']==3
    with pg.begin() as db:
        from app import history
        assert history.history_detail(db,a,selected)['materials'][0]['quantity']==3
    assert len(gen(pg,a,sid,saved,'repeated-completed')['skipped'])==10
