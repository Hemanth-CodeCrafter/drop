import asyncio

import pytest

from app import main as api
from tests.disposable_postgres import disposable_postgres_url


def start():
    async def startup():
        async with api.lifespan(api.app):
            pass
    asyncio.run(startup())


def test_missing_database_url_fails_during_startup(monkeypatch):
    monkeypatch.delenv('DATABASE_URL', raising=False)
    with pytest.raises(RuntimeError, match='DATABASE_URL is required'):
        start()


def test_invalid_database_url_does_not_echo_value(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'malformed-secret-value')
    with pytest.raises(RuntimeError, match='valid PostgreSQL') as error:
        start()
    assert 'malformed-secret-value' not in str(error.value)


def test_pilot_requires_browser_origin(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'postgresql+psycopg://test@127.0.0.1:5432/drop_test')
    monkeypatch.setenv('DROP_LOCAL_PILOT', '1')
    monkeypatch.setattr(api, 'origins', [])
    with pytest.raises(RuntimeError, match='DROP_CORS_ORIGINS'):
        start()
    monkeypatch.setattr(api, 'origins', [api.pilot.ORIGIN])
    start()


def test_authenticated_mode_requires_https_issuer(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'postgresql+psycopg://test@127.0.0.1:5432/drop_test')
    monkeypatch.delenv('DROP_LOCAL_PILOT', raising=False)
    monkeypatch.delenv('SUPABASE_URL', raising=False)
    with pytest.raises(RuntimeError, match='SUPABASE_URL'):
        start()
    monkeypatch.setenv('SUPABASE_URL', 'https://drop-test.invalid')
    start()


@pytest.mark.parametrize('address', [
    'db.example.invalid:5432/drop_test',
    '127.0.0.1:5432/postgres',
    '127.0.0.1/drop_test',
    '127.0.0.1:5432/drop_test?hostaddr=192.0.2.1',
])
def test_disposable_database_rejects_unsafe_targets(address):
    with pytest.raises(ValueError, match='fresh local PostgreSQL') as error:
        disposable_postgres_url(f'postgresql+psycopg://test:mock-secret@{address}', 'drop_test')
    assert 'mock-secret' not in str(error.value)


def test_disposable_database_rejects_libpq_routing_overrides(monkeypatch):
    target = 'postgresql+psycopg://test@127.0.0.1:5432/drop_test'
    monkeypatch.delenv('PGSERVICE', raising=False)
    monkeypatch.delenv('PGHOSTADDR', raising=False)
    assert disposable_postgres_url(target, 'drop_test').database == 'drop_test'
    monkeypatch.setenv('PGHOSTADDR', '192.0.2.1')
    with pytest.raises(ValueError, match='PGHOSTADDR'):
        disposable_postgres_url(target, 'drop_test')
