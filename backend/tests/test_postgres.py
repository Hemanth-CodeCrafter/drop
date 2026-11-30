"""Real integration tests. Requires a fresh, disposable PostgreSQL 15+ DB, NOT production."""
import os
from datetime import date,time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
import pytest
from sqlalchemy import create_engine, select, insert, func, text
from sqlalchemy.exc import IntegrityError
from alembic.config import Config
from alembic import command as alembic
from app import models as m, services as s
from app.domain.errors import DomainError

pytestmark=pytest.mark.postgres
@pytest.fixture(scope='module')
def pg():
    url=os.getenv('DROP_TEST_DATABASE_URL')
    if not url: pytest.skip('DROP_TEST_DATABASE_URL not set; PostgreSQL tests not executed')
    engine=create_engine(url)
    with engine.connect() as c:
        assert c.scalar(text("SELECT to_regnamespace('drop') IS NULL")), 'Use an empty disposable DB'
        assert int(c.scalar(text('SHOW server_version_num')))>=150000
    old=os.environ.get('MIGRATION_DATABASE_URL'); os.environ['MIGRATION_DATABASE_URL']=url
    try: alembic.upgrade(Config('alembic.ini'),'head')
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
        p=dict(environment_id=env['id'],operation_id=op['id'],workstation_id=None,materials=['A','B'],role_materials={})
    return a,b,session['id'],p

def gen(pg,a,sid,p,key):
    with pg.begin() as db: return s.command(db,a,key,['gen',sid],p,lambda:s.generate_batch(db,a,key,sid,p))
def cmd(pg,a,tid,action,p,key,aid=None):
    with pg.begin() as db: return s.command(db,a,key,[action,tid,aid],p,lambda:s.task_command(db,a,key,tid,action,p,aid))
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
        assert s.one(db,m.work_session,sid)['next_task_seq']==1
        assert s.one(db,m.task,tid)['status']=='pending'
