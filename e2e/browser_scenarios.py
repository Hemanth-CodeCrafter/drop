"""Phase 3H: real built UI -> FastAPI -> restricted PostgreSQL connection.
Run explicitly from backend: python -m pytest -q -ra ../e2e/browser_scenarios.py
Never imported by the production server. The auth provider is synthetic, but
FastAPI's normal JWT validation and user lookup remain in the request path.
"""
from contextlib import contextmanager, ExitStack
from datetime import date, datetime, time, timezone, timedelta
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from uuid import uuid4
import json
import os
import re
import time as wall

import httpx
import jwt
import pytest
import uvicorn
from alembic import command as alembic
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from playwright.sync_api import sync_playwright, expect
from sqlalchemy import create_engine, select, text
from tests.disposable_postgres import disposable_postgres_url

from app import models as m, services as s

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = 'http://127.0.0.1:5173'
API = 'http://127.0.0.1:8001'
AUTH = 'https://drop-e2e.invalid'
ISSUER = AUTH + '/auth/v1'
DAY = date(2026, 11, 30)
PASSWORD = 'e2e-only-password'


@pytest.fixture(scope='session')
def stack():
    url = disposable_postgres_url(os.environ.get('DROP_E2E_DATABASE_URL'), 'drop_e2e', owner='test')
    owner = create_engine(url, pool_pre_ping=True)
    with owner.connect() as db:
        assert db.scalar(text('SELECT current_database()')) == 'drop_e2e'
        assert int(db.scalar(text('SHOW server_version_num'))) >= 150000
        assert db.scalar(text("SELECT to_regnamespace('drop') IS NULL AND to_regclass('public.alembic_version') IS NULL")), 'Use a fresh disposable database, never an existing DROP schema'
        assert not db.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='drop_runtime')")), 'Use an isolated cluster without a pre-existing runtime role'
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    public.update(kid='drop-e2e-key', alg='RS256')
    key = jwt.PyJWK.from_dict(public)
    # No production environment files are written or changed. This role exists
    # only in the disposable service container. Its random password is not logged.
    password = uuid4().hex + uuid4().hex
    runtime_url = url.set(username='drop_runtime', password=password)
    mp = pytest.MonkeyPatch()
    server = None
    thread = None
    api = None
    try:
        mp.setenv('MIGRATION_DATABASE_URL', url.render_as_string(hide_password=False))
        config = Config(str(ROOT / 'backend/alembic.ini'))
        config.set_main_option('script_location', str(ROOT / 'backend/migrations'))
        alembic.upgrade(config, 'head')
        with owner.begin() as db:
            db.exec_driver_sql(f"CREATE ROLE drop_runtime LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT")
            for statement in (ROOT / 'backend/scripts/runtime_grants.sql').read_text().split(';'):
                if statement.strip():
                    db.exec_driver_sql(statement)
        mp.setenv('DATABASE_URL', runtime_url.render_as_string(hide_password=False))
        mp.setenv('SUPABASE_URL', AUTH)
        mp.setenv('DROP_CORS_ORIGINS', FRONTEND)
        from app import main as api
        # Only JWKS retrieval is replaced: token_subject still checks RSA signature,
        # algorithm, kid, issuer, audience, expiration, UUID and DB identity.
        mp.setattr(api, 'jwks', lambda _: SimpleNamespace(get_signing_key_from_jwt=lambda token: key))
        api.engine.cache_clear()
        with api.engine().connect() as db:
            assert db.scalar(text('SELECT current_user')) == 'drop_runtime'
            for table, privilege in [('audit_event','UPDATE'), ('attempt_correction','DELETE'), ('app_user','UPDATE')]:
                assert not db.scalar(text('SELECT has_table_privilege(:name,:privilege)'), {'name': f'"drop".{table}', 'privilege': privilege})
        server = uvicorn.Server(uvicorn.Config(api.app, host='127.0.0.1', port=8001, log_level='warning', access_log=False))
        thread = Thread(target=server.run, daemon=True)
        thread.start()
        deadline = wall.monotonic() + 20
        while wall.monotonic() < deadline:
            if server.started:
                break
            if not thread.is_alive():
                pytest.fail('FastAPI test server exited during startup')
            wall.sleep(.1)
        assert server.started, 'FastAPI test server did not start'
        assert httpx.get(API + '/health', timeout=5).json() == {'status': 'ok'}
        assert httpx.get(FRONTEND, timeout=5).status_code == 200, 'Start the built Vite preview first'
        yield SimpleNamespace(owner=owner, private=private)
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=10)
        if api is not None:
            api.engine().dispose()
            api.engine.cache_clear()
        mp.undo()
        owner.dispose()
        # Do not issue DROP DATABASE/SCHEMA commands. Discard the service container
        # (or your local disposable cluster) after this run.


@pytest.fixture(scope='session')
def browser():
    with sync_playwright() as p:
        path = os.environ.get('DROP_E2E_CHROMIUM_PATH')
        browser = p.chromium.launch(headless=True, **({'executable_path': path} if path else {}))
        yield browser
        browser.close()


def token(stack, user, **overrides):
    stamp = datetime.now(timezone.utc)
    claims = dict(sub=str(user['auth_user_id']), iss=ISSUER, aud='authenticated', role='authenticated',
                  email=user['email'], iat=stamp, exp=stamp + timedelta(hours=1), session_id=str(uuid4()))
    return jwt.encode(claims | overrides, stack.private, algorithm='RS256', headers={'kid': 'drop-e2e-key'})


@pytest.fixture
def world(stack):
    suffix = uuid4().hex[:12]
    with stack.owner.begin() as db:
        users = {}
        for label, role in [('operator', 'operator'), ('other', 'operator'), ('supervisor', 'supervisor'),
                            ('outsider', 'supervisor'), ('admin', 'administrator'), ('inactive', 'operator')]:
            name = f'E2E {label} {suffix}'
            u = s.add(db, m.user, auth_user_id=uuid4(), operator_code=f'{label}-{suffix}', display_name=name,
                      role=role, is_active=label != 'inactive')
            u['email'] = f'{label}-{suffix}@example.invalid'
            users[label] = u
        site = s.add(db, m.site, name='E2E site ' + suffix)
        shift = s.add(db, m.shift, name='E2E shift ' + suffix, start_time=time(20), end_time=time(2))
        s.add(db, m.site_shift, site_id=site['id'], shift_id=shift['id'])
        sid = s.session_open(db, users['supervisor'], 'seed-session', dict(site_id=site['id'], shift_id=shift['id'], session_date=DAY))['id']
        for label in ('operator', 'other'):
            s.add(db, m.assignment, session_id=sid, user_id=users[label]['id'], assigned_by=users['admin']['id'])
        allocations = {}
        for prefix, left, right, trinet in [('A', '31', '32', '113'), ('B', '5', '1', '108')]:
            allocations[prefix] = s.create_allocation(db, users['supervisor'], 'seed-' + prefix, sid,
                dict(prefix=prefix, umi_left=left, umi_right=right, trinet=trinet, sd_cards=['21', 'E4']))
    for user in users.values():
        user['token'] = token(stack, user)
    return SimpleNamespace(users=users, site=site, shift=shift, sid=str(sid), allocations=allocations, stack=stack)


def request(user, method, path, body=None, expected=200, key=None, auth=True):
    headers = {}
    if auth:
        headers['Authorization'] = 'Bearer ' + (user['token'] if isinstance(user, dict) else user)
    if method != 'GET':
        headers['Idempotency-Key'] = key or str(uuid4())
    r = httpx.request(method, API + '/api/v1' + path, headers=headers, json=body, timeout=15)
    assert r.status_code == expected, f'{method} {path}: expected {expected}, got {r.status_code}: {r.text[:1000]}'
    return r.json()


def seed_tasks(world, names, operation='Stacking', prefix='A', environment='Execution area', station='Table 1'):
    user = world.users['operator']
    root = f'/sessions/{world.sid}'
    workspace = request(user, 'POST', root + '/workspace', {'environment_name': environment, 'workstation_name': station})
    body = dict(allocation_id=str(world.allocations[prefix]['id']), environment_id=workspace['environment']['id'],
                workstation_id=workspace['workstation']['id'], custom_operation={'name': operation, 'pattern': 'single'}, materials=names)
    result = request(user, 'POST', root + '/generation-batches', body)
    assert len(result['tasks']) == len(names)
    return result['tasks']


def task(world, tid):
    return request(world.users['operator'], 'GET', '/tasks/' + tid)


@contextmanager
def actor_browser(browser, user, label, *, alternate=None):
    context = browser.new_context(viewport={'width': 1280, 'height': 900})
    context.set_default_timeout(15000)
    errors = []
    context.on('page', lambda page: page.on('pageerror', lambda error: errors.append(str(error))))
    context.on('response', lambda r: errors.append(f'Unexpected server error: {r.status} {r.url}') if r.url.startswith(API) and r.status >= 500 else None)
    # The identity provider is simulated. Fault tests may drop delivery to or from the real API.
    # Use synthetic credentials and signed tokens, no production secrets or data.
    def auth_route(route):
        req = route.request
        headers = {'access-control-allow-origin': FRONTEND, 'access-control-allow-methods': 'GET,POST,OPTIONS',
                   'access-control-allow-headers': req.headers.get('access-control-request-headers', '*')}
        if req.method == 'OPTIONS':
            route.fulfill(status=204, headers=headers)
            return
        if req.method == 'POST' and '/auth/v1/token?grant_type=password' in req.url:
            data = req.post_data_json
            identity = next((actor for actor in (user, alternate) if actor and actor['email'] == data.get('email')), None)
            if not identity or data.get('password') != PASSWORD:
                route.fulfill(status=400, headers=headers, json={'message': 'Invalid login credentials', 'code': 'invalid_credentials'})
                return
            now = datetime.now(timezone.utc).isoformat()
            profile = {'id': str(identity['auth_user_id']), 'aud': 'authenticated', 'role': 'authenticated', 'email': identity['email'],
                       'created_at': now, 'updated_at': now, 'app_metadata': {'provider': 'email', 'providers': ['email']}, 'user_metadata': {}}
            route.fulfill(status=200, headers=headers, json={'access_token': identity['token'], 'token_type': 'bearer',
                'expires_in': 3600, 'expires_at': int(wall.time()) + 3600, 'refresh_token': 'e2e-refresh-' + uuid4().hex, 'user': profile})
        elif req.method == 'POST' and '/auth/v1/logout' in req.url:
            route.fulfill(status=204, headers=headers)
        else:
            route.fulfill(status=400, headers=headers, json={'message': 'Unexpected synthetic auth request'})
            errors.append(f'Unexpected auth request: {req.method} {req.url}')
    context.route(AUTH + '/**', auth_route)
    context.tracing.start(screenshots=True, snapshots=True, sources=False)
    try:
        yield context
        assert not errors, '\n'.join(errors)
    except BaseException:
        artifacts = ROOT / 'e2e-artifacts'
        artifacts.mkdir(exist_ok=True)
        slug = re.sub(r'[^a-zA-Z0-9_-]', '-', label)
        for i, page in enumerate(context.pages):
            try:
                page.screenshot(path=str(artifacts / f'{slug}-{i}.png'), full_page=True, timeout=3000)
            except Exception:
                pass
        context.tracing.stop(path=str(artifacts / f'{slug}.zip'))
        raise
    else:
        context.tracing.stop()
    finally:
        context.close()


def login(context, user, bad_first=False):
    page = context.new_page()
    page.goto(FRONTEND)
    expect(page.get_by_label('Provisioned email')).to_be_visible()
    page.get_by_label('Provisioned email').fill(user['email'])
    if bad_first:
        page.get_by_label('Password', exact=True).fill('wrong-password')
        page.get_by_role('button', name='Sign in', exact=True).click()
        expect(page.get_by_role('alert')).to_contain_text('Sign-in failed')
    page.get_by_label('Password', exact=True).fill(PASSWORD)
    page.get_by_role('button', name='Sign in', exact=True).click()
    expect(page.get_by_role('heading', name='Session workspace')).to_be_visible(timeout=20000)
    expect(page.get_by_text(user['display_name'] + ' · ' + user['role'], exact=True)).to_be_visible()
    return page


def workspace(page, world, prefix='A'):
    page.locator('#site').select_option(str(world.site['id']))
    page.locator('#date').fill(DAY.isoformat())
    page.locator('#shift').select_option(str(world.shift['id']))
    page.locator('#session').select_option(world.sid)
    page.locator('#equipment').select_option(str(world.allocations[prefix]['id']))
    expect(page.get_by_role('heading', name='Generate tasks', exact=True)).to_be_visible()


def preview(page, operation, pattern, materials=None, roles=None, template=None, expected=(1, 0)):
    page.locator('#gen-name').fill(operation)
    page.locator('#gen-pattern').select_option(pattern)
    if pattern == 'roles':
        for i, (role, value) in enumerate(roles):
            page.locator(f'#gen-role-name-{i}').fill(role)
            page.locator(f'#gen-role-{i}').fill(value)
    else:
        page.locator('#gen-materials').fill(materials)
    if template is not None:
        page.get_by_text('Optional task title format', exact=True).click()
        page.locator('#gen-template').fill(template)
    page.get_by_role('button', name='Save workspace & preview tasks').click()
    expect(page.get_by_role('heading', name=f'Preview: {expected[0]} new · {expected[1]} duplicates')).to_be_visible(timeout=15000)


def confirm_generation(page, created, skipped):
    page.get_by_role('button', name='Confirm generation', exact=True).click()
    expect(page.get_by_text(f'Created {created} tasks; skipped {skipped} duplicates.', exact=True)).to_be_visible()


def open_task(context, dashboard, title):
    # target=_blank with noopener is an actual new browser tab. Observe at context level.
    with context.expect_page() as new:
        dashboard.get_by_role('link', name=re.compile(re.escape(title), re.I)).click()
    page = new.value
    expect(page.get_by_role('heading', name=re.compile(re.escape(title), re.I))).to_be_visible(timeout=15000)
    return page


def start(page, minutes='4', seconds='20'):
    expect(page.get_by_role('heading', name='Set countdown')).to_be_visible(timeout=15000)
    page.locator('#timer-min').fill(minutes)
    page.locator('#timer-sec').fill(seconds)
    page.get_by_role('button', name='Start', exact=True).click()
    expect(page.get_by_role('button', name='Finish', exact=True)).to_be_visible(timeout=15000)


def finish(page, default):
    page.get_by_role('button', name='Finish', exact=True).click()
    expect(page.get_by_role('heading', name='Confirm completion')).to_be_visible(timeout=15000)
    expect(page.locator('#cycles')).to_have_value(str(int(float(default) * 2)))
    expect(page.locator('#captured')).to_have_value(default)


def complete(page, minutes, cycles):
    page.locator('#captured').fill(str(minutes))
    page.locator('#cycles').fill(str(cycles))
    page.get_by_role('button', name='Confirm completion', exact=True).click()
    expect(page.get_by_role('button', name='Retake', exact=True)).to_be_visible(timeout=15000)


def accept_dialog(page, button, accept=True):
    page.once('dialog', lambda dialog: dialog.accept() if accept else dialog.dismiss())
    page.get_by_role('button', name=button, exact=True).click()


def test_login_and_authorization(browser, world):
    operator = world.users['operator']
    request(None, 'GET', '/me', expected=401, auth=False)
    request('not-a-valid-jwt', 'GET', '/me', expected=401)
    request(token(world.stack, operator, aud='wrong'), 'GET', '/me', expected=401)
    forged=token(SimpleNamespace(private=rsa.generate_private_key(public_exponent=65537,key_size=2048)),operator)
    request(forged, 'GET', '/me', expected=401)
    request(token(world.stack, operator, exp=datetime.now(timezone.utc)-timedelta(minutes=1)), 'GET', '/me', expected=401)
    request(world.users['inactive'], 'GET', '/me', expected=403)
    request(world.users['outsider'], 'GET', f'/sessions/{world.sid}', expected=403)
    request(world.users['outsider'], 'GET', f'/sessions/{world.sid}/grippers', expected=403)
    request(operator, 'POST', '/sites', {'name': 'Forbidden site'}, expected=403)
    with actor_browser(browser, operator, 'login') as context:
        page = login(context, operator, bad_first=True)
        workspace(page, world)
        expect(page.get_by_text('Site and workspace configuration', exact=True)).to_have_count(0)
        page.get_by_role('button', name='Sign out', exact=True).click()
        expect(page.get_by_label('Provisioned email')).to_be_visible()
        page.reload()
        expect(page.get_by_label('Provisioned email')).to_be_visible()


def test_dynamic_generation_and_equipment(browser, world):
    user = world.users['operator']
    with actor_browser(browser, user, 'generation') as context:
        page = login(context, user)
        workspace(page, world)
        # Register another physical configuration and a separate prefix through the UI.
        page.get_by_text('Register new equipment', exact=True).click()
        for field, value in [('left','81'),('right','82'),('trinet','183'),('cards','61, E9'),('prefix','C')]:
            page.locator('#' + field).fill(value)
        page.get_by_label('Remember physical equipment on this browser for this site').check()
        page.get_by_role('button', name='Save equipment', exact=True).click()
        expect(page.get_by_text('Equipment saved.', exact=True)).to_be_visible()
        new = request(user, 'GET', f'/sessions/{world.sid}/grippers')
        allocation = next(a for a in new if a['prefix']=='C')
        assert allocation['umi_left']=='81' and allocation['sd_cards']==['61','E9']
        expect(page.locator('#equipment')).to_have_value(allocation['id'])
        page.locator('#gen-env').fill('Kitchen E2E')
        page.locator('#gen-station').fill('Counter E2E')
        preview(page, 'Stacking', 'group', 'A\nB\nC', expected=(3,0))
        expect(page.get_by_text('STACKING A AND B ON THE COUNTER E2E', exact=True)).to_be_visible()
        # Preview is non-mutating for tasks (catalogue registration is intentional).
        assert request(user, 'GET', f'/sessions/{world.sid}/tasks?allocation_id={allocation["id"]}') == []
        confirm_generation(page, 3, 0)
        expect(page.locator('#gen-materials')).to_have_value('A\nB\nC')
        page.get_by_role('button', name='Clear materials').click()
        expect(page.locator('#gen-materials')).to_have_value('')
        preview(page, 'Stacking', 'group', 'D\nE', expected=(1,0)); confirm_generation(page, 1,0)
        preview(page, ' stacking ', 'group', 'A\nB\nC\nD\nE', expected=(6,4)); confirm_generation(page,6,4)
        preview(page, 'STACKING', 'group', 'B\nA', expected=(0,1))
        expect(page.get_by_role('button', name='Confirm generation', exact=True)).to_be_disabled()
        preview(page, 'Sorting', 'group', 'A\nB', expected=(1,0)); confirm_generation(page,1,0)
        preview(page, 'Folding', 'single', 'Yellow towel\nYellow cloth', expected=(2,0)); confirm_generation(page,2,0)
        preview(page, 'Pouring', 'roles', roles=[('content','Water'),('destination','Kettle')],
                template='{operation} {content} INTO THE {destination}', expected=(1,0))
        expect(page.get_by_text('POURING WATER INTO THE KETTLE', exact=True)).to_be_visible()
        confirm_generation(page,1,0)
        page.locator('#gen-pattern').select_option('single')
        page.locator('#gen-env').fill(' KITCHEN E2E ')
        page.locator('#gen-station').fill(' counter e2e ')
        preview(page, 'FOLDING', 'single', 'yellow towel', expected=(0,1))
        page.locator('#gen-station').fill('Sink E2E')
        preview(page, 'Folding', 'single', 'Yellow towel', expected=(1,0)); confirm_generation(page,1,0)
        tasks = request(user,'GET',f'/sessions/{world.sid}/tasks?allocation_id={allocation["id"]}')
        assert len(tasks)==15 and all(t['task_seq'] is None and t['status']=='pending' for t in tasks)
        catalogue=request(user,'GET',f'/sites/{world.site["id"]}/catalogue')
        assert len([e for e in catalogue['environment'] if e['name']=='Kitchen E2E'])==1
        assert len([w for w in catalogue['workstation'] if w['name']=='Counter E2E'])==1
        # Three-item combinations coexist with existing pairs, and order is immaterial.
        page.locator('#gen-station').fill('Counter E2E')
        preview(page, 'Stacking', 'group3', 'A\nB\nC\nD', expected=(4,0))
        expect(page.get_by_text('STACKING A, B AND C ON THE COUNTER E2E', exact=True)).to_be_visible()
        confirm_generation(page,4,0)
        preview(page, 'STACKING', 'group3', 'D\nC\nB\nA', expected=(0,4))
        expect(page.get_by_role('button', name='Confirm generation', exact=True)).to_be_disabled()
        triples=request(user,'GET','/catalogue')['operation']
        preset=next(o for o in triples if o['name']=='Stacking' and o['pattern']=='group' and o['group_size']==3)
        page.locator('#gen-op').select_option(preset['id'])
        expect(page.locator('#gen-pattern')).to_have_value('group3')
        page.locator('#gen-materials').fill('A\nB\nC')
        page.get_by_role('button',name='Save workspace & preview tasks').click()
        expect(page.get_by_role('heading',name='Preview: 0 new · 1 duplicates')).to_be_visible(timeout=15000)
        tasks=request(user,'GET',f'/sessions/{world.sid}/tasks?allocation_id={allocation["id"]}')
        assert len(tasks)==19 and all(t['task_seq'] is None and t['status']=='pending' for t in tasks)
        # Enabling repetition extends a previously saved distinct triple preset.
        page.get_by_label('Allow repeated materials').check()
        page.locator('#gen-materials').fill('A\nB\nC')
        page.get_by_role('button',name='Save workspace & preview tasks').click()
        expect(page.get_by_role('heading',name='Preview: 9 new · 1 duplicates')).to_be_visible(timeout=15000)
        expect(page.get_by_text('STACKING 3 × A ON THE COUNTER E2E',exact=True)).to_be_visible()
        confirm_generation(page,9,1)
        repeated_presets=request(user,'GET','/catalogue')['operation']
        repeated=next(o for o in repeated_presets if o['name']=='Stacking' and o['group_size']==3 and o['allow_repeated_materials'])
        page.locator('#gen-op').select_option(repeated['id'])
        expect(page.get_by_label('Allow repeated materials')).to_be_checked()
        page.locator('#gen-materials').fill('A')
        page.get_by_role('button',name='Save workspace & preview tasks').click()
        expect(page.get_by_role('heading',name='Preview: 0 new · 1 duplicates')).to_be_visible(timeout=15000)
        # Recall after reload: only physical identifiers are copied, never prefix/counter.
        page.reload(); workspace(page,world)
        page.get_by_text('Register new equipment', exact=True).click()
        page.get_by_role('button',name='Use my last saved equipment',exact=True).click()
        expect(page.locator('#left')).to_have_value('81')
        expect(page.locator('#right')).to_have_value('82')
        expect(page.locator('#trinet')).to_have_value('183')
        expect(page.locator('#cards')).to_have_value('61, E9')
        expect(page.locator('#prefix')).to_have_value('')
        page.get_by_role('button',name='Forget saved equipment',exact=True).click()
        expect(page.get_by_role('button',name='Use my last saved equipment',exact=True)).to_have_count(0)


def test_finish_confirm_refresh_and_retake(browser, world):
    tid = seed_tasks(world, ['Red cup'])[0]['id']
    with actor_browser(browser,world.users['operator'],'finish-retake') as context:
        dash=login(context,world.users['operator']); workspace(dash,world)
        page=open_task(context,dash,'STACKING RED CUP ON THE TABLE 1')
        expect(page.get_by_role('heading',name='A-01 STACKING RED CUP ON THE TABLE 1')).to_be_visible()
        assert task(world,tid)['task_id'] is None
        expect(page.locator('#timer-min')).to_have_value('4')
        expect(page.locator('#timer-sec')).to_have_value('00')
        start(page)
        running=task(world,tid); a=running['attempts'][0]
        assert a['allocated_seconds']==260 and running['task_id'] is None
        # Simulate a transient network failure at browser level, not a mocked API.
        context.set_offline(True)
        try:
            expect(page.get_by_text(re.compile('Connection unavailable. Showing the last known execution state'))).to_be_visible(timeout=15000)
            expect(page.get_by_role('button',name='Finish',exact=True)).to_be_disabled()
            assert task(world,tid)['attempts'][0]['id']==a['id']
        finally:
            context.set_offline(False)
        expect(page.get_by_role('button',name='Finish',exact=True)).to_be_enabled(timeout=15000)
        page.reload()
        expect(page.get_by_role('button',name='Finish',exact=True)).to_be_visible()
        finish(page,'4')
        frozen=task(world,tid); first=frozen['attempts'][0]
        assert first['finished_at'] and first['state']=='in_progress' and frozen['task_id'] is None
        assert first['started_at']==a['started_at']
        page.reload()
        expect(page.get_by_role('heading',name='Confirm completion')).to_be_visible()
        expect(page.locator('#captured')).to_have_value('4')
        # Form-entry time must not inflate duration, even after reload.
        complete(page,4,8)
        done=task(world,tid); result=done['attempts'][0]
        assert done['task_id']=='A-01' and done['status']=='completed' and done['effective_attempt_number']==1
        assert result['finished_at']==first['finished_at']==result['ended_at'] and result['elapsed_seconds']==first['elapsed_seconds']
        assert float(result['captured_minutes'])==4 and result['cycles']==8
        assert result['device']['umi_left']=='31' and result['device']['sd_cards']==['21','E4']
        page.get_by_role('button',name='Retake',exact=True).click()
        page.get_by_role('button',name='Pick retake',exact=True).click()
        expect(page.get_by_role('heading',name='A-01 STACKING RED CUP ON THE TABLE 1')).to_be_visible()
        start(page,'3','45'); finish(page,'3.5'); complete(page,3.5,9)
        done=task(world,tid)
        assert done['task_id']=='A-01' and done['effective_attempt_number']==2 and len(done['attempts'])==2
        assert float(done['attempts'][0]['captured_minutes'])==4 and float(done['attempts'][1]['captured_minutes'])==3.5
        assert done['attempts'][1]['cycles']==9
        assert done['gripper_allocation']['next_task_seq']==2
        # Cross-equipment repeat creates a new task; source ID and history remain unchanged.
        page.locator('#repeat-equipment').select_option(str(world.allocations['B']['id']))
        page.get_by_role('button',name='Create repeat task',exact=True).click()
        expect(page.get_by_role('heading',name='B-01 STACKING RED CUP ON THE TABLE 1')).to_be_visible(timeout=15000)
        expect(page.get_by_role('heading',name='Set countdown')).to_be_visible()
        repeated=page.url.split('/tasks/')[1].split('?')[0]
        assert repeated!=tid and task(world,repeated)['task_id'] is None
        expect(page.locator('#timer-min')).to_have_value('3')
        expect(page.locator('#timer-sec')).to_have_value('45')
        start(page,'3','25'); finish(page,'3'); complete(page,3,8)
        assert task(world,repeated)['task_id']=='B-01' and task(world,tid)['task_id']=='A-01'


def test_switch_abort_expiry_and_stale_tabs(browser, world):
    tasks=seed_tasks(world,['Alpha','Beta','Gamma'])
    ids={t['title_body'].removeprefix('STACKING ').removesuffix(' ON THE TABLE 1'):t['id'] for t in tasks}
    with actor_browser(browser,world.users['operator'],'switch-abort') as context:
        dash=login(context,world.users['operator']); workspace(dash,world)
        first=open_task(context,dash,'STACKING ALPHA ON THE TABLE 1'); start(first)
        old=task(world,ids['ALPHA']); old_selection=old['selection_id']; old_attempt=old['attempts'][0]['id']
        second=open_task(context,dash,'STACKING BETA ON THE TABLE 1')
        expect(second.get_by_text(re.compile('Previous task aborted.*A-01 released'))).to_be_visible(timeout=15000)
        expect(first.get_by_role('button',name='Finish',exact=True)).to_have_count(0,timeout=15000)
        aborted=task(world,ids['ALPHA']); assert aborted['status']=='incomplete' and aborted['task_id'] is None and aborted['attempts'][0]['state']=='aborted'
        start(second); finish(second,'4')
        third=open_task(context,dash,'STACKING GAMMA ON THE TABLE 1')
        expect(third.get_by_text(re.compile('Previous task aborted.*A-01 released'))).to_be_visible()
        assert task(world,ids['BETA'])['attempts'][0]['state']=='aborted'
        start(third,'0','1')
        expect(third.get_by_text('Time’s up · Overtime',exact=True)).to_be_visible(timeout=10000)
        assert task(world,ids['GAMMA'])['status']=='in_progress' and task(world,ids['GAMMA'])['task_id'] is None
        accept_dialog(third,'Abort',False)
        expect(third.get_by_role('button',name='Finish',exact=True)).to_be_visible()
        accept_dialog(third,'Abort',True)
        expect(third.get_by_role('button',name='Start Again / Pick',exact=True)).to_be_visible()
        assert task(world,ids['GAMMA'])['attempts'][0]['state']=='aborted'
        # Reopen first task in a fresh tab; old tab must not silently control it.
        again=open_task(context,dash,'STACKING ALPHA ON THE TABLE 1')
        expect(again.get_by_role('heading',name='Set countdown')).to_be_visible()
        expect(first.get_by_role('button',name='Recover current selection')).to_be_visible(timeout=15000)
        assert task(world,ids['ALPHA'])['provisional_task_id']=='A-01'
        request(world.users['operator'],'POST',f'/attempts/{old_attempt}/finish',{'selection_id':old_selection},expected=409)
        start(again,'4','20'); finish(again,'4'); complete(again,4,8)
        done=task(world,ids['ALPHA']); assert done['task_id']=='A-01' and done['effective_attempt_number']==2
        assert done['gripper_allocation']['next_task_seq']==2


def test_history_corrections_and_supervisor_recovery(browser, world):
    tasks=seed_tasks(world,['History cup','Abandoned cup'])
    ids={t['title_body']:t['id'] for t in tasks}
    tid=ids['STACKING HISTORY CUP ON THE TABLE 1']; abandoned_id=ids['STACKING ABANDONED CUP ON THE TABLE 1']
    operator=world.users['operator']; supervisor=world.users['supervisor']; other=world.users['other']
    with ExitStack() as contexts:
        context=contexts.enter_context(actor_browser(browser,operator,'history-operator'))
        dash=login(context,operator); workspace(dash,world)
        page=open_task(context,dash,'STACKING HISTORY CUP ON THE TABLE 1'); start(page); finish(page,'4'); complete(page,4,8)
        page.get_by_role('button',name='Retake',exact=True).click()
        page.get_by_role('button',name='Pick retake',exact=True).click(); start(page); accept_dialog(page,'Abort')
        expect(page.get_by_role('button',name='Retake',exact=True)).to_be_visible()
        old=task(world,tid); assert old['effective_attempt_number']==1 and old['attempts'][1]['state']=='aborted'
        dash.get_by_role('link',name='History',exact=True).click()
        dash.get_by_placeholder('Task ID, operation or material').fill('A-01')
        dash.get_by_role('link',name='A-01 STACKING HISTORY CUP ON THE TABLE 1',exact=True).click()
        expect(dash.get_by_text('Effective attempt: 1',exact=True)).to_be_visible()
        expect(dash.get_by_role('heading',name='Attempt 2 · aborted',exact=True)).to_be_visible()
        dash.get_by_role('button',name='Correct measurements',exact=True).click()
        dash.get_by_label('Cycles',exact=True).fill('9')
        dash.get_by_label('Recorded minutes',exact=True).fill('3.5')
        dash.get_by_label('Reason',exact=True).fill('Corrected E2E measurement')
        dash.get_by_role('button',name='Save correction',exact=True).click()
        expect(dash.get_by_text('Correction saved. Original values retained in history.',exact=True)).to_be_visible()
        dash.get_by_text('Correction history (2)',exact=True).click()
        expect(dash.get_by_text(re.compile('Corrected E2E measurement')).first).to_be_visible()
        detail=request(operator,'GET',f'/history/tasks/{tid}')
        a=detail['attempts'][0]; assert a['cycles']==9 and float(a['captured_minutes'])==3.5 and len(a['corrections'])==2
        assert a['started_at']==old['attempts'][0]['started_at'] and a['ended_at']==old['attempts'][0]['ended_at']
        assert detail['task_id']=='A-01'
        # Export the corrected effective result, not the aborted retake or current allocation.
        dash.get_by_role('link',name='← Task history',exact=True).click()
        dash.get_by_role('checkbox',name='Select A-01 for tracker copy',exact=True).check()
        dash.get_by_role('button',name='Prepare tracker copy',exact=True).click()
        expect(dash.get_by_role('heading',name=re.compile('1 row ready'))).to_be_visible()
        dash.get_by_text('Manual copy / TSV text',exact=True).click()
        cells=[DAY.strftime('%d/%m/%Y'),'A-01',detail['time_slot'],operator['display_name'],
               detail['environment_name'],detail['title_body'],detail['materials'][0]['name_display'],
               '3.5','9','31','32','21, E4','113']
        expected_tsv='\t'.join(cells)
        expect(dash.get_by_label('Tracker TSV text')).to_have_value(expected_tsv)
        context.grant_permissions(['clipboard-read','clipboard-write'],origin=FRONTEND)
        dash.bring_to_front()
        dash.get_by_role('button',name='Copy 1 row to clipboard',exact=True).click()
        expect(dash.get_by_text(re.compile('Copied to clipboard. Paste once'))).to_be_visible()
        assert dash.evaluate('navigator.clipboard.readText()')==expected_tsv
        expect(dash.get_by_role('button',name='Copy 1 row to clipboard',exact=True)).to_be_disabled()
        # Successful clipboard writes are marked locally, never as confirmed pastes.
        dash.reload()
        expect(dash.get_by_text('Copied before on this browser — paste not verified.',exact=True)).to_be_visible()
        expect(dash.get_by_role('button',name='Select not previously copied on page',exact=True)).to_be_disabled()
        request(other,'POST',f'/history/tasks/{tid}/attempts/{a["id"]}/correct',
            {'cycles':10,'captured_minutes':4,'reason':'Forbidden edit','expected':{'cycles':9,'captured_minutes':3.5}},expected=403)
        request(world.users['outsider'],'GET',f'/history/tasks/{tid}',expected=403)
        request(world.users['admin'],'GET',f'/history/tasks/{tid}')
        # Leave running task by closing the tab (no abort). Supervisor recovers it.
        dash.get_by_role('link',name='DROP',exact=True).click(); workspace(dash,world)
        work=open_task(context,dash,'STACKING ABANDONED CUP ON THE TABLE 1'); start(work)
        selected=task(world,abandoned_id)['selection_id']; work.close()
        assert task(world,abandoned_id)['status']=='in_progress'
        request(other,'POST',f'/history/tasks/{abandoned_id}/recover',{'selection_id':selected},expected=403)
        sup_context=contexts.enter_context(actor_browser(browser,supervisor,'history-supervisor'))
        sup=login(sup_context,supervisor); sup.get_by_role('link',name='History',exact=True).click()
        sup.get_by_label('Status',exact=True).select_option('selected')
        sup.get_by_role('link',name='STACKING ABANDONED CUP ON THE TABLE 1',exact=True).click()
        accept_dialog(sup,'Recover abandoned selection')
        expect(sup.get_by_text('Selection recovered.',exact=True)).to_be_visible()
        recovered=task(world,abandoned_id)
        assert recovered['status']=='incomplete' and recovered['task_id'] is None and recovered['selection_id'] is None
        assert recovered['attempts'][0]['state']=='aborted' and recovered['gripper_allocation']['next_task_seq']==2


def test_equipment_history_and_session_isolation(browser, world):
    user=world.users['operator']; supervisor=world.users['supervisor']
    tasks=seed_tasks(world,['First cup','Unused tray'])
    tid=next(t['id'] for t in tasks if t['title_body']=='STACKING FIRST CUP ON THE TABLE 1')
    unused=next(t['id'] for t in tasks if t['title_body']=='STACKING UNUSED TRAY ON THE TABLE 1')
    gid=str(world.allocations['A']['id'])
    root=f'/sessions/{world.sid}'
    def current_config():
        allocation=next(x for x in request(user,'GET',root+'/grippers') if x['id']==gid)
        return {k:allocation[k] for k in ('prefix','umi_left','umi_right','trinet','sd_cards')}
    with ExitStack() as contexts:
        context=contexts.enter_context(actor_browser(browser,user,'equipment-session-operator'))
        dash=login(context,user); workspace(dash,world)
        page=open_task(context,dash,'STACKING FIRST CUP ON THE TABLE 1'); start(page)
        # Actual API rejects a hardware replacement while a task is selected/running.
        before=current_config()
        request(user,'POST',root+f'/grippers/{gid}/edit',before|{'umi_right':'45','expected':before,'reason':'Busy allocation test'},expected=409)
        finish(page,'4'); complete(page,4,8)
        dash.get_by_role('button',name='Correct / replace equipment',exact=True).click()
        dash.locator('#right').fill('45'); dash.locator('#equipment-reason').fill('Test component replacement')
        dash.get_by_role('button',name='Save correction',exact=True).click()
        expect(dash.get_by_text('Equipment correction saved. Sequence and previous attempt records are preserved.',exact=True)).to_be_visible()
        after=current_config(); assert after['umi_right']=='45' and after['prefix']=='A'
        request(user,'POST',root+f'/grippers/{gid}/edit',after|{'prefix':'Z','expected':after,'reason':'Forbidden late prefix change'},expected=409)
        first=task(world,tid)
        assert first['gripper_allocation']['next_task_seq']==2 and first['attempts'][0]['device']['umi_right']=='32'
        # Leave before Start, then delete an unstarted task. No attempt or ID is created.
        delete_page=open_task(context,dash,'STACKING UNUSED TRAY ON THE TABLE 1')
        expect(delete_page.get_by_role('heading',name='Set countdown')).to_be_visible()
        accept_dialog(delete_page,'Release selection')
        expect(delete_page.get_by_role('button',name='Pick task',exact=True)).to_be_visible()
        assert task(world,unused)['attempts']==[]
        accept_dialog(delete_page,'Delete uncompleted task')
        expect(delete_page.locator('.status')).to_have_text('deleted')
        expect(delete_page.locator('.recording-equipment')).to_contain_text('Gripper A')
        assert task(world,unused)['status']=='deleted' and task(world,unused)['task_id'] is None
        # Leave another Pending task behind before the next working session.
        pending=seed_tasks(world,['Pending cup'])[0]['id']
        # Supervisor creates a new session through the real UI. Same physical equipment
        # gets a new prefix and starts its own sequence; no tasks carry over.
        sup_context=contexts.enter_context(actor_browser(browser,supervisor,'equipment-session-supervisor'))
        sup=login(sup_context,supervisor)
        sup.locator('#site').select_option(str(world.site['id']))
        next_day=DAY+timedelta(days=1)
        sup.locator('#date').fill(next_day.isoformat())
        sup.locator('#shift').select_option(str(world.shift['id']))
        sup.get_by_role('button',name='Open or retrieve session',exact=True).click()
        expect(sup.get_by_text('Session available.',exact=True)).to_be_visible()
        sessions=request(supervisor,'GET',f'/sessions?site_id={world.site["id"]}&session_date={next_day.isoformat()}')
        assert len(sessions)==1
        sid=sessions[0]['id']; assert sid!=world.sid
        expect(sup.locator('#session')).to_have_value(sid)
        assert request(supervisor,'GET',f'/sessions/{sid}/tasks')==[]
        sup.get_by_text('Register new equipment',exact=True).click()
        # Explicitly select the corrected physical config, never its old prefix.
        options=sup.locator('#equipment-suggestion option').filter(has_text=re.compile(r'Trinet 113 · UMI 31 / 45'))
        expect(options).to_have_count(1)
        value=options.first.get_attribute('value')
        sup.locator('#equipment-suggestion').select_option(value)
        expect(sup.locator('#left')).to_have_value('31'); expect(sup.locator('#right')).to_have_value('45')
        expect(sup.locator('#prefix')).to_have_value('')
        sup.locator('#prefix').fill('D'); sup.get_by_role('button',name='Save equipment',exact=True).click()
        expect(sup.get_by_text('Equipment saved.',exact=True)).to_be_visible()
        expect(sup.get_by_role('heading',name='Generate tasks',exact=True)).to_be_visible()
        sup.locator('#gen-env').fill('Execution area'); sup.locator('#gen-station').fill('Table 1')
        preview(sup,'Stacking','single','First cup',expected=(1,0)); confirm_generation(sup,1,0)
        next_page=open_task(sup_context,sup,'STACKING FIRST CUP ON THE TABLE 1')
        expect(next_page.get_by_role('heading',name='D-01 STACKING FIRST CUP ON THE TABLE 1')).to_be_visible()
        start(next_page,'4','0'); finish(next_page,'4'); complete(next_page,4,8)
        new_tid=next_page.url.split('/tasks/')[1].split('?')[0]
        new=request(supervisor,'GET',f'/tasks/{new_tid}')
        assert new['task_id']=='D-01' and new['attempts'][0]['device']['umi_right']=='45'
        assert task(world,tid)['task_id']=='A-01' and task(world,pending)['status']=='pending'
        request(supervisor,'POST',root+'/close')
        assert not task(world,pending)['available_to_pick']
        request(user,'POST',f'/tasks/{pending}/pick',expected=409)
        # Operator is not implicitly enrolled in a supervisor's new session.
        request(user,'GET',f'/sessions/{sid}/grippers',expected=403)


def test_workspace_survives_continuous_recording(browser, world):
    operator = world.users['operator']
    allocation = str(world.allocations['A']['id'])
    task_path = f'/sessions/{world.sid}/tasks?allocation_id={allocation}'
    materials = '\n'.join(f'Sample {i:02d}' for i in range(1, 21))

    with actor_browser(browser, operator, 'workspace-recovery') as context:
        dashboard = login(context, operator)
        workspace(dashboard, world)
        dashboard.locator('#gen-env').fill('Recovery workbench')
        preview(dashboard, 'Inspecting', 'single', materials, expected=(20, 0))
        dashboard.get_by_role('button', name='Confirm generation', exact=True).click()
        expect(dashboard.get_by_text(re.compile(r'Created 20 tasks; skipped 0 duplicates\.'))).to_be_visible()
        tasks_before = request(operator, 'GET', task_path)
        assert len(tasks_before) == 20
        original_ids = {row['id'] for row in tasks_before}

        for index in range(1, 21):
            execution = open_task(context, dashboard, f'INSPECTING SAMPLE {index:02d}')
            start(execution)
            finish(execution, '4')
            complete(execution, 4, 8)
            if index == 1:
                execution.get_by_role('link', name='DROP', exact=True).click()
                expect(execution.locator('#session')).to_have_value(world.sid)
                expect(execution.locator('#equipment')).to_have_value(allocation)
                expect(execution.locator('#gen-materials')).to_have_value(materials)
                expect(execution.get_by_role('link', name=re.compile('INSPECTING SAMPLE 02', re.I))).to_be_visible()
            execution.close()
            expect(dashboard.locator('#equipment')).to_have_value(allocation)

        dashboard.reload()
        expect(dashboard.locator('#equipment')).to_have_value(allocation)
        expect(dashboard.locator('#gen-materials')).to_have_value(materials)
        tasks_after = request(operator, 'GET', task_path)
        assert {row['id'] for row in tasks_after} == original_ids
        assert {row['status'] for row in tasks_after} == {'completed'}
        details = [task(world, row['id']) for row in tasks_after]
        assert {row['task_id'] for row in details} == {f'A-{i:02d}' for i in range(1, 21)}
        assert all(len(row['attempts']) == 1 for row in details)
        assert all(row['gripper_allocation']['next_task_seq'] == 21 for row in details)


@pytest.mark.parametrize('committed', [False, True], ids=['request-lost', 'response-lost'])
def test_confirmation_recovery_after_reload(browser, world, committed):
    user = world.users['operator']
    allocation = str(world.allocations['A']['id'])
    task_path = f'/sessions/{world.sid}/tasks?allocation_id={allocation}'

    def intercept_once(page, url):
        sent = []

        def intercept(route):
            if route.request.method != 'POST':
                route.continue_()
                return
            sent.append((route.request.headers['idempotency-key'], route.request.post_data_json))
            if len(sent) > 1:
                route.continue_()
                return
            if committed:
                # Execute against real FastAPI/PostgreSQL and lose only the browser response.
                assert route.fetch().ok
            route.abort()
        page.route(url, intercept)
        return sent

    with actor_browser(browser, user, f'confirm-recovery-{committed}') as context:
        dashboard = login(context, user)
        workspace(dashboard, world)
        dashboard.locator('#gen-env').fill('Confirmation workbench')
        preview(dashboard, 'Inspecting', 'single', 'Recovery sample')
        batch_requests = intercept_once(dashboard, '**/generation-batches')
        dashboard.get_by_role('button', name='Confirm generation', exact=True).click()
        expect(dashboard.get_by_role('alert')).to_contain_text('Unable to load')
        before_retry = request(user, 'GET', task_path)
        assert len(before_retry) == int(committed)

        dashboard.reload()
        dashboard.get_by_role('button', name='Retry confirmation', exact=True).click()
        expect(dashboard.get_by_text('Created 1 tasks; skipped 0 duplicates.', exact=True)).to_be_visible()
        rows = request(user, 'GET', task_path)
        assert len(rows) == 1
        tid = rows[0]['id']
        if committed:
            assert before_retry[0]['id'] == tid
        assert len(batch_requests) == 2 and batch_requests[0] == batch_requests[1]

        execution = open_task(context, dashboard, 'INSPECTING RECOVERY SAMPLE')
        start(execution)
        finish(execution, '4')
        execution.locator('#captured').fill('2.5')
        execution.locator('#cycles').fill('13')
        completion_requests = intercept_once(execution, '**/attempts/*/complete')
        with execution.expect_event('requestfailed', predicate=lambda req: req.url.endswith('/complete')):
            execution.get_by_role('button', name='Confirm completion', exact=True).click()
        execution.reload()
        if not committed:
            expect(execution.locator('#captured')).to_have_value('2.5')
            expect(execution.locator('#cycles')).to_have_value('13')
            execution.get_by_role('button', name='Retry completion', exact=True).click()
            assert len(completion_requests) == 2 and completion_requests[0] == completion_requests[1]
        expect(execution.get_by_role('button', name='Retake', exact=True)).to_be_visible()
        result = task(world, tid)
        assert result['task_id'] == 'A-01'
        assert len(result['attempts']) == 1
        assert result['attempts'][0]['cycles'] == 13
        assert float(result['attempts'][0]['captured_minutes']) == 2.5
        assert result['gripper_allocation']['next_task_seq'] == 2
        assert len(completion_requests) == (1 if committed else 2)


def test_operator_switch_isolates_drafts_and_old_tabs(browser, world):
    operator = world.users['operator']
    other = world.users['other']
    with actor_browser(browser, operator, 'operator-switch', alternate=other) as context:
        dashboard = login(context, operator)
        workspace(dashboard, world)
        dashboard.locator('#gen-env').fill('Original operator draft')
        old_tab = context.new_page()
        old_tab.goto(FRONTEND)
        expect(old_tab.locator('#gen-env')).to_have_value('Original operator draft')
        dashboard.get_by_role('button', name='Sign out', exact=True).click()
        expect(old_tab.get_by_label('Provisioned email')).to_be_visible()

        second = login(context, other)
        workspace(second, world)
        expect(second.locator('#gen-env')).to_have_value('')
        second.locator('#gen-env').fill('Second operator draft')
        expect(old_tab.locator('#site')).to_have_value('')
        second.get_by_role('button', name='Sign out', exact=True).click()
        restored = login(context, operator)
        expect(restored.locator('#gen-env')).to_have_value('Original operator draft')


def test_two_tabs_cannot_complete_one_attempt_twice(browser, world):
    operator = world.users['operator']
    tid = seed_tasks(world, ['Concurrent sample'])[0]['id']
    with ExitStack() as contexts:
        first_context = contexts.enter_context(actor_browser(browser, operator, 'concurrency-first'))
        second_context = contexts.enter_context(actor_browser(browser, operator, 'concurrency-second'))
        dashboard = login(first_context, operator)
        workspace(dashboard, world)
        first = open_task(first_context, dashboard, 'STACKING CONCURRENT SAMPLE ON THE TABLE 1')
        start(first)
        finish(first, '4')
        second = login(second_context, operator)
        second.goto(f'{FRONTEND}/tasks/{tid}')
        expect(second.get_by_role('heading', name='Confirm completion')).to_be_visible()

        held = []
        pattern = '**/attempts/*/complete'

        def hold(route):
            if route.request.method == 'POST':
                held.append(route)
            else:
                route.continue_()

        first.route(pattern, hold)
        second.route(pattern, hold)
        with first.expect_request(lambda req: req.url.endswith('/complete') and req.method == 'POST'):
            first.get_by_role('button', name='Confirm completion', exact=True).click()
        with second.expect_request(lambda req: req.url.endswith('/complete') and req.method == 'POST'):
            second.get_by_role('button', name='Confirm completion', exact=True).click()
        assert len(held) == 2
        assert held[0].request.headers['idempotency-key'] != held[1].request.headers['idempotency-key']
        for route in held:
            route.continue_()
        expect(first.get_by_role('button', name='Retake', exact=True)).to_be_visible(timeout=15000)
        expect(second.get_by_role('button', name='Retake', exact=True)).to_be_visible(timeout=15000)

        result = task(world, tid)
        assert result['task_id'] == 'A-01'
        assert result['gripper_allocation']['next_task_seq'] == 2
        assert len(result['attempts']) == 1
        assert result['attempts'][0]['state'] == 'completed'
        assert result['attempts'][0]['performer_id'] == str(operator['id'])


def test_mounted_workspace_rejects_replaced_session_credentials(browser, world):
    operator = world.users['operator']
    other = world.users['other']
    with actor_browser(browser, operator, 'stale-auth-client') as context:
        page = login(context, operator)
        workspace(page, world)
        page.locator('#gen-env').fill('Stale operator environment')
        page.locator('#gen-name').fill('Inspecting')
        page.locator('#gen-materials').fill('Synthetic sample')
        # Model the interval before an auth change reaches the mounted workspace.
        page.evaluate("""({id, token}) => {
            const key = 'sb-drop-e2e-auth-token';
            const session = JSON.parse(localStorage.getItem(key));
            session.user.id = id;
            session.access_token = token;
            localStorage.setItem(key, JSON.stringify(session));
        }""", {'id': str(other['auth_user_id']), 'token': other['token']})
        page.get_by_role('button', name='Save workspace & preview tasks').click()
        expect(page.get_by_role('alert').filter(has_text='Sign in required.').first).to_be_visible()
        with world.stack.owner.connect() as db:
            assert db.scalar(select(m.environment.c.id).where(m.environment.c.name == 'Stale operator environment')) is None


def test_owned_tasks_shared_counter_and_switch_gripper(browser, world):
    operator, other = world.users['operator'], world.users['other']
    allocation = str(world.allocations['A']['id'])
    replacement = str(world.allocations['B']['id'])
    queue = f'/sessions/{world.sid}/tasks?allocation_id={allocation}'
    summary = f'/sessions/{world.sid}/summary?allocation_id={allocation}'
    tasks = {row['title_body']: row['id'] for row in seed_tasks(world, ['Move sample', 'First owner sample'])}
    moved = tasks['STACKING MOVE SAMPLE ON THE TABLE 1']
    first = tasks['STACKING FIRST OWNER SAMPLE ON THE TABLE 1']
    assert request(other, 'GET', queue) == []
    assert request(other, 'GET', summary)['total'] == 0
    for path in (f'/tasks/{moved}', f'/history/tasks/{moved}'):
        request(other, 'GET', path, expected=403)
    request(other, 'POST', f'/tasks/{moved}/pick', {}, expected=403)
    request(other, 'POST', f'/sessions/{world.sid}/tasks/delete', {'task_ids': [moved]}, expected=403)
    request(other, 'POST', f'/tasks/{moved}/switch-gripper', {'allocation_id': replacement}, expected=403)

    with actor_browser(browser, operator, 'owned-gripper-switch') as context:
        dashboard = login(context, operator)
        workspace(dashboard, world)
        execution = open_task(context, dashboard, 'STACKING MOVE SAMPLE ON THE TABLE 1')
        start(execution)
        request(operator, 'POST', f'/tasks/{moved}/switch-gripper', {'allocation_id': replacement}, expected=409)
        accept_dialog(execution, 'Abort')
        expect(execution.get_by_role('button', name='Switch gripper', exact=True)).to_be_visible()
        execution.locator('#switch-gripper').select_option(replacement)
        expect(execution.locator('#switch-gripper option:checked')).to_contain_text('Next ID B-01')
        accept_dialog(execution, 'Switch gripper')
        expect(execution.get_by_role('button', name='Pick task', exact=True)).to_be_visible()
        new_id = execution.url.rsplit('/', 1)[-1]
        assert task(world, moved)['replacement_task_id'] == new_id
        assert task(world, moved)['attempts'][0]['device']['umi_left'] == '31'
        assert task(world, new_id)['generated_by'] == str(operator['id'])
        execution.get_by_role('button', name='Pick task', exact=True).click()
        start(execution)
        finish(execution, '4')
        complete(execution, 4, 8)
        assert task(world, new_id)['task_id'] == 'B-01'

        execution = open_task(context, dashboard, 'STACKING FIRST OWNER SAMPLE ON THE TABLE 1')
        start(execution)
        finish(execution, '4')
        complete(execution, 4, 8)
        assert task(world, first)['task_id'] == 'A-01'

    with actor_browser(browser, other, 'owned-other-operator') as context:
        dashboard = login(context, other)
        workspace(dashboard, world)
        expect(dashboard.get_by_text('A-01 STACKING FIRST OWNER SAMPLE ON THE TABLE 1', exact=True)).to_have_count(0)
        dashboard.locator('#gen-env').fill('Second operator equipment test')
        preview(dashboard, 'Inspecting', 'single', 'Second owner sample')
        confirm_generation(dashboard, 1, 0)
        [row] = request(other, 'GET', queue)
        execution = open_task(context, dashboard, 'INSPECTING SECOND OWNER SAMPLE')
        start(execution)
        finish(execution, '4')
        complete(execution, 4, 8)
        result = request(other, 'GET', f'/tasks/{row["id"]}')
        assert result['task_id'] == 'A-02'
        assert result['attempts'][0]['performer_id'] == str(other['id'])
        assert {x['id'] for x in request(other, 'GET', '/history')['items']} == {row['id']}
        assert row['id'] not in {x['id'] for x in request(operator, 'GET', '/history')['items']}
        assert {x['id'] for x in request(world.users['supervisor'], 'GET', '/history')['items']} >= {first, row['id'], new_id}


def test_operator_layout_on_narrow_screen(browser, world):
    material = 'Mobile sample with an unusually long task label for monochrome camera framing'
    [sample] = seed_tasks(world, [material])
    with actor_browser(browser, world.users['operator'], 'narrow-operator-layout') as context:
        dashboard = login(context, world.users['operator'])
        dashboard.set_viewport_size({'width': 390, 'height': 844})
        workspace(dashboard, world)
        setup = dashboard.get_by_role('region', name='Current recording setup')
        expect(setup).to_contain_text('A-01')
        expect(setup.get_by_role('link', name='Change setup')).to_be_visible()
        assert dashboard.evaluate('document.documentElement.scrollWidth <= innerWidth')

        execution = open_task(context, dashboard, f'STACKING {material.upper()} ON THE TABLE 1')
        execution.set_viewport_size({'width': 390, 'height': 844})
        expect(execution.get_by_text('Ready to start', exact=True)).to_be_visible()
        execution.evaluate("""() => {
          window.dropFullscreenRequests = 0;
          Element.prototype.requestFullscreen = () => {
            window.dropFullscreenRequests += 1;
            return Promise.reject(new Error('Fullscreen unavailable in this test'));
          };
        }""")
        execution.get_by_label('Try landscape when starting').check()
        start(execution, '4', '50')
        assert execution.evaluate('window.dropFullscreenRequests') == 1
        expect(execution.get_by_text('Rotate your phone for landscape.', exact=True)).to_be_visible()
        expect(execution.get_by_role('link', name='History', exact=True)).to_be_hidden()
        execution.set_viewport_size({'width': 740, 'height': 360})
        expect(execution.get_by_text('Rotate your phone for landscape.', exact=True)).to_be_hidden()
        title = execution.locator('.slate-frame h1')
        expect(title).to_contain_text(material.upper())
        expect(title).to_have_css('color', 'rgb(0, 0, 0)')
        expect(execution.locator('.slate-screen')).to_have_css('background-color', 'rgb(255, 255, 255)')
        execution.wait_for_function("""() => {
          const heading = document.querySelector('.slate-frame h1');
          return heading && heading.scrollHeight <= heading.parentElement.clientHeight;
        }""")
        execution.get_by_role('button', name='Compact title').click()
        expect(execution.get_by_role('button', name='Compact title')).to_have_attribute('aria-pressed', 'true')
        expect(execution.get_by_role('button', name='Finish', exact=True)).to_have_text('■')
        expect(execution.get_by_text('Recording', exact=True)).to_be_visible()
        execution.evaluate("""() => {
          let fullscreen = null;
          Object.defineProperty(document, 'fullscreenElement', {get: () => fullscreen});
          Element.prototype.requestFullscreen = async function () {
            fullscreen = this;
            document.dispatchEvent(new Event('fullscreenchange'));
          };
          document.exitFullscreen = async () => {
            fullscreen = null;
            document.dispatchEvent(new Event('fullscreenchange'));
          };
          screen.orientation.lock = async value => { window.dropOrientation = value; };
          screen.orientation.unlock = () => { window.dropOrientation = null; };
        }""")
        execution.get_by_role('button', name='Fullscreen landscape').click()
        expect(execution.get_by_role('button', name='Exit fullscreen')).to_be_visible()
        execution.wait_for_function("window.dropOrientation === 'landscape'")
        finish(execution, '4.5')
        expect(execution.locator('#cycles')).to_have_value('9')
        expect(execution.get_by_text('Awaiting confirmation', exact=True)).to_be_visible()
        execution.wait_for_function("document.fullscreenElement === null && window.dropOrientation === null")
        expect(execution.get_by_role('link', name='History', exact=True)).to_be_visible()
        assert execution.evaluate('document.documentElement.scrollWidth <= innerWidth')
        complete(execution, 4.5, 10)
        assert task(world, sample['id'])['attempts'][0]['cycles'] == 10
        expect(execution.get_by_text('completed', exact=True).first).to_be_visible()


def test_history_filters_and_workspace_settings_on_mobile(browser, world):
    seed_tasks(world, ['History layout sample'])
    with actor_browser(browser, world.users['operator'], 'history-layout') as context:
        dashboard = login(context, world.users['operator'])
        dashboard.set_viewport_size({'width': 320, 'height': 844})
        workspace(dashboard, world)
        setup = dashboard.get_by_role('region', name='Workspace setup')
        expect(setup.get_by_role('button', name='Forget saved workspace')).to_be_visible()
        dashboard.get_by_role('link', name='History', exact=True).click()
        expect(dashboard.get_by_role('heading', name='Task history', exact=True)).to_be_visible()
        dashboard.get_by_label('Status', exact=True).select_option('pending')
        dashboard.get_by_text('More filters', exact=True).click()
        dashboard.get_by_label('Equipment assignment', exact=True).select_option(str(world.allocations['A']['id']))
        expect(dashboard.get_by_text('More filters (1 active)', exact=True)).to_be_visible()
        record = dashboard.get_by_role('link', name='STACKING HISTORY LAYOUT SAMPLE ON THE TABLE 1', exact=True)
        expect(record).to_be_visible()
        assert dashboard.evaluate('document.documentElement.scrollWidth <= innerWidth')
        record.click()
        expect(dashboard.get_by_role('heading', name='Attempt history')).to_be_visible()
        expect(dashboard.get_by_text('No visible attempts.', exact=True)).to_be_visible()
        dashboard.get_by_role('link', name='← Task history', exact=True).click()
        dashboard.get_by_role('button', name='Reset filters', exact=True).click()
        expect(dashboard.get_by_label('Status', exact=True)).to_have_value('completed')
