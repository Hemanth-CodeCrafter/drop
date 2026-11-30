"""Real integration tests. Requires a fresh, disposable PostgreSQL 15+ DB, NOT production."""
import os
from datetime import date,time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
import pytest
from sqlalchemy import create_engine, select, insert, func, text
from sqlalchemy.exc import IntegrityError, DBAPIError
from alembic.config import Config
from alembic import command as alembic
from app import models as m, services as s
from app.domain.errors import DomainError

pytestmark=pytest.mark.postgres
@pytest.fixture(scope='module')
def pg():
    url=os.getenv('DROP_TEST_DATABASE_URL')
    if not url:
        if os.getenv('DROP_REQUIRE_POSTGRES')=='1': pytest.fail('DROP_REQUIRE_POSTGRES=1 requires DROP_TEST_DATABASE_URL')
        pytest.skip('DROP_TEST_DATABASE_URL not set; PostgreSQL tests not executed')
    engine=create_engine(url,connect_args={"options":"-c statement_timeout=15000 -c lock_timeout=10000"})
    with engine.connect() as c:
        assert c.scalar(text("SELECT to_regnamespace('drop') IS NULL")), 'Use an empty disposable DB'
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
            session=s.session_open(db,actor,'open',dict(site_id=site['id'],shift_id=shift['id'],session_date=date(2026,11,7)))
            env=s.add(db,m.environment,name='migration-baseline',normalized_name='migration-baseline')
            op=s.add(db,m.operation,code='migration-baseline',name='Sorting',pattern='single',title_template='{operation} {materials}')
            # Use reflected old tables: current mappings contain revision 0003 columns.
            from sqlalchemy import MetaData, Table, update
            from hashlib import sha256
            md=MetaData(schema='drop')
            old_batch=Table('generation_batch',md,autoload_with=db)
            old_task=Table('task',md,autoload_with=db)
            bid=uuid4(); tid=uuid4(); stamp=s.now(db)
            db.execute(insert(old_batch).values(id=bid,session_id=session['id'],environment_id=env['id'],operation_id=op['id'],requested_by=actor['id'],request_key='baseline',created_count=1,skipped_count=0))
            db.execute(insert(old_task).values(id=tid,session_id=session['id'],batch_id=bid,environment_id=env['id'],operation_id=op['id'],status='completed',title_body='Sorting Cup',signature='legacy',signature_hash=sha256(b'legacy').hexdigest(),task_prefix='A',task_seq=1,first_started_at=stamp))
            s.add(db,m.attempt,task_id=tid,attempt_number=1,requested_by=actor['id'],performer_id=actor['id'],state='completed',allocated_seconds=180,started_at=stamp,ended_at=stamp,cycles=5)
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
        env=s.add(db,m.environment,name=suffix,normalized_name=suffix)
        op=s.add(db,m.operation,code=suffix,name='Sorting',pattern='single',title_template='{operation} {materials}')
        allocation=s.create_allocation(db,a,'alloc',session['id'],dict(prefix='A',umi_left='1',umi_right='2'))
        p=dict(allocation_id=allocation['id'],environment_id=env['id'],operation_id=op['id'],workstation_id=None,materials=['A','B'],role_materials={})
    return a,b,session['id'],p

def gen(pg,a,sid,p,key):
    with pg.begin() as db: return s.command(db,a,key,['generate',sid],p,lambda:s.generate_batch(db,a,key,sid,p))
def cmd(pg,a,tid,action,p,key,aid=None):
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
    assert sorted([len(x['tasks']),len(y['tasks'])])==[0,2]
def test_start_and_retake(pg,setup):
    a,b,sid,p=setup
    from uuid import UUID
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id'])
    first=cmd(pg,a,tid,'start',{'allocated_seconds':180},'start'); assert first['task_id']=='A-01'
    assert cmd(pg,a,tid,'start',{'allocated_seconds':180},'start')==first
    aid=UUID(first['attempts'][0]['id']); done=cmd(pg,a,tid,'complete',{'cycles':5},'complete',aid)
    assert done['status']=='completed'
    ready=cmd(pg,a,tid,'retake',{'expected_last':1},'retake'); assert ready['attempts'][1]['started_at'] is None
    started=cmd(pg,a,tid,'start',{},'start2'); assert len(started['attempts'])==2 and started['task_id']=='A-01' and started['first_started_at']==first['first_started_at']
    aborted=cmd(pg,a,tid,'abort',{'reason':'mistake'},'abort',UUID(started['attempts'][1]['id'])); assert aborted['status']=='completed' and aborted['effective_attempt_number']==1

def test_simultaneous_start(pg,setup):
    a,b,sid,p=setup
    from uuid import UUID
    t1,t2=[UUID(t['id']) for t in gen(pg,a,sid,p,'g')['tasks']]
    x,y=race(lambda:cmd(pg,a,t1,'start',{'allocated_seconds':180},'s'),lambda:cmd(pg,b,t2,'start',{'allocated_seconds':180},'s'))
    assert {x['task_id'],y['task_id']}=={'A-01','A-02'}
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
        assert (t['status'],session['next_task_seq']) in [('deleted',1),('in_progress',2)]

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
    assert sum(isinstance(v,dict) for v in (x,y))==1
    with pg.begin() as db:
        assert db.scalar(select(func.count()).select_from(m.attempt).where(m.attempt.c.performer_id==a['id'],m.attempt.c.state=='in_progress'))==1
        counters=[s.one(db,m.allocation,i)['next_task_seq'] for i in (p['allocation_id'],second_alloc['id'])]
        assert sorted(counters)==[1,2]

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
        for table,privilege,allowed in [('audit_event','INSERT',True),('audit_event','UPDATE',False),('audit_event','DELETE',False),('task','DELETE',False),('task','UPDATE',False),('task_attempt','UPDATE',False),('app_user','UPDATE',False),('app_user','INSERT',False),('generation_batch','UPDATE',False),('idempotency_record','UPDATE',False)]:
            assert db.scalar(text('SELECT has_table_privilege(:name,:priv)'),{'name':f'"drop".{table}','priv':privilege}) is allowed
        assert not db.scalar(text("SELECT has_schema_privilege('drop','CREATE')"))
        for table,column,allowed in [('task','status',True),('task','title_body',False),('task','signature_hash',False),('task','batch_id',False),('task_attempt','state',True),('task_attempt','task_id',False),('work_session','next_task_seq',False),('gripper_allocation','next_task_seq',True),('work_session','session_date',False)]:
            assert db.scalar(text("SELECT has_column_privilege(:name,:col,'UPDATE')"),{'name':f'"drop".{table}','col':column}) is allowed
        # Run a real command sequence as the restricted role, including row locks.
        actor,_,sid,p=setup
        generated=s.command(db,actor,'grant-g',['generate',sid],p,lambda:s.generate_batch(db,actor,'grant-g',sid,p))
        from uuid import UUID
        tid=UUID(generated['tasks'][0]['id'])
        started=s.command(db,actor,'grant-s',['start',tid,None],{'allocated_seconds':120,'allocation_id':p['allocation_id']},lambda:s.task_command(db,actor,'grant-s',tid,'start',{'allocated_seconds':120,'allocation_id':p['allocation_id']}))
        assert started['task_id']=='A-01'
        aid=UUID(started['attempts'][0]['id'])
        done=s.command(db,actor,'grant-c',['complete',tid,aid],{},lambda:s.task_command(db,actor,'grant-c',tid,'complete',{},aid))
        assert done['status']=='completed'
        # An actual forbidden operation, not just privilege introspection.
        with pytest.raises(DBAPIError) as err:
            with db.begin_nested(): db.execute(text('DELETE FROM "drop".audit_event WHERE false'))
        assert getattr(err.value.orig,'sqlstate',None)=='42501'
        db.execute(text('RESET ROLE'))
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
    assert client.post(f'{base}/tasks/{tid}/start',json={'allocated_seconds':120,'allocation_id':str(p['allocation_id'])},headers=headers(outsider,'s')).status_code==403
    started=client.post(f'{base}/tasks/{tid}/start',json={'allocated_seconds':120,'allocation_id':str(p['allocation_id'])},headers=headers(operator,'s')); assert started.status_code==200,started.text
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
        assert db.scalar(text('SELECT version_num FROM alembic_version'))=='0003_gripper_identity'
        tid=db.scalar(select(m.task.c.id).join(m.batch,m.batch.c.id==m.task.c.batch_id).join(m.user,m.user.c.id==m.batch.c.requested_by).where(m.user.c.operator_code=='migration-baseline'))
        task=s.detail(db,tid)
        assert task['task_id']=='A-01' and task['status']=='completed' and task['title_body']=='Sorting Cup'
        assert task['attempts'][0]['cycles']==5 and task['effective_attempt_number']==1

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
    started=cmd(pg,a,UUID(second['tasks'][0]['id']),'start',{'allocated_seconds':60},'s'); assert started['task_id']=='A-01'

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
    first=cmd(pg,a,ta,'start',{'allocated_seconds':120},'sa'); assert first['task_id']=='A-01'
    cmd(pg,a,ta,'complete',{},'ca',UUID(first['attempts'][0]['id']))
    second=cmd(pg,b,tb,'start',{'allocated_seconds':120},'sb'); assert second['task_id']=='B-01'
    cmd(pg,b,tb,'complete',{},'cb',UUID(second['attempts'][0]['id']))
    third=cmd(pg,a,tb2,'start',{'allocated_seconds':120},'sb2'); assert third['task_id']=='B-02'
    assert third['attempts'][0]['performer_id']==str(a['id'])
    done=cmd(pg,a,tb2,'complete',{'captured_minutes':3},'cb2',UUID(third['attempts'][0]['id']))
    assert done['attempts'][0]['device']['umi_left']=='3'
    with pytest.raises(DomainError): cmd(pg,a,ta,'retake',{'expected_last':1,'allocation_id':other['id']},'wrong-r')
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
    assert {x['task_id'],y['task_id']}=={'A-01','B-01'}


def test_wrong_equipment_completion_rolls_back(pg,setup):
    from uuid import UUID
    a,b,sid,p=setup
    tid=UUID(gen(pg,a,sid,p,'g')['tasks'][0]['id']); started=cmd(pg,a,tid,'start',{'allocated_seconds':120},'s')
    aid=UUID(started['attempts'][0]['id'])
    with pytest.raises(DomainError): cmd(pg,a,tid,'complete',{'device':{'umi_left':'wrong'}},'bad',aid)
    with pg.begin() as db: assert s.one(db,m.attempt,aid)['state']=='in_progress'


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
    assert started['task_id']=='B-01' and started['attempts'][0]['attempt_number']==1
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
    cmd(pg,a,tid,'start',{'allocated_seconds':120},'s')
    with pg.begin() as db:
        with pytest.raises(IntegrityError) as err:
            with db.begin_nested(): db.execute(update(m.task).where(m.task.c.id==tid).values(task_prefix='B'))
        assert err.value.orig.diag.constraint_name=='fk_task_allocation_prefix'
