"""Local pilot must be opt-in and reject remote, proxied, and cross-origin requests before DB access."""
import asyncio
from uuid import uuid4
import httpx
import pytest
from app import main as api, pilot, services as s
from app.domain.errors import DomainError


def request(method,path,headers=None,peer='127.0.0.1',host='127.0.0.1:8000',**kw):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app,client=(peer,12345)),base_url=f'http://{host}') as client:
            return await client.request(method,path,headers=headers,**kw)
    return asyncio.run(run())

LOCAL={'Origin':pilot.ORIGIN,'X-DROP-Pilot':'1'}

def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv('DROP_LOCAL_PILOT',raising=False)
    monkeypatch.setattr(api,'engine',lambda:pytest.fail('Database must not be reached'))
    assert request('GET','/api/v1/pilot/operators',LOCAL).status_code==404
    assert request('GET','/api/v1/me',LOCAL|{'Authorization':f'Bearer pilot:{uuid4()}'}).status_code==404

@pytest.mark.parametrize('peer,host,headers',[
    ('192.168.1.10',pilot.HOST,LOCAL),('127.0.0.1','example.com',LOCAL),
    ('127.0.0.1',pilot.HOST,{'X-DROP-Pilot':'1'}),
    ('127.0.0.1',pilot.HOST,LOCAL|{'Origin':'https://evil.example'}),
    ('127.0.0.1',pilot.HOST,LOCAL|{'X-Forwarded-For':'127.0.0.1'}),
    ('127.0.0.1',pilot.HOST,LOCAL|{'Forwarded':'for=127.0.0.1'}),
])
def test_rejects_untrusted_transport(monkeypatch,peer,host,headers):
    monkeypatch.setenv('DROP_LOCAL_PILOT','1')
    monkeypatch.setattr(api,'engine',lambda:pytest.fail('Database must not be reached'))
    assert request('GET','/api/v1/pilot/operators',headers,peer,host).status_code==403
    assert request('GET','/api/v1/me',headers|{'Authorization':f'Bearer pilot:{uuid4()}'},peer,host).status_code==403

def test_roster_requires_custom_header(monkeypatch):
    monkeypatch.setenv('DROP_LOCAL_PILOT','1')
    monkeypatch.setattr(api,'engine',lambda:pytest.fail('Database must not be reached'))
    assert request('POST','/api/v1/pilot/operators',{'Origin':pilot.ORIGIN},json={'name':'A'}).status_code==403

def test_malformed_profile_and_normal_missing_auth(monkeypatch):
    monkeypatch.setenv('DROP_LOCAL_PILOT','1')
    monkeypatch.setattr(api,'engine',lambda:pytest.fail('Database must not be reached'))
    assert request('GET','/api/v1/me',LOCAL|{'Authorization':'Bearer pilot:bad'}).status_code==401
    assert request('GET','/api/v1/me',LOCAL).status_code==401

def test_profile_marker_cannot_match_privileged_or_regular_users():
    ident=uuid4(); row={'id':ident,'auth_user_id':pilot.marker(ident),'operator_code':'PILOT-'+ident.hex,'role':'operator'}
    assert pilot.is_profile(row)
    assert not pilot.is_profile(row|{'role':'administrator'})
    assert not pilot.is_profile(row|{'auth_user_id':uuid4()})
    assert not pilot.is_profile(row|{'operator_code':'OP-001'})

def test_local_capability_is_limited_to_setup():
    actor={'id':uuid4(),'role':'operator','is_active':True,'_local_pilot':True}
    s.permit(None,actor,'open_session');s.permit(None,actor,'manage_catalogue')
    for action in ('manage_users','close_session','reopen_session','recover_selection'):
        with pytest.raises(DomainError):s.permit(None,actor,action)
    with pytest.raises(DomainError):s.permit(None,actor|{'_local_pilot':False},'open_session')
