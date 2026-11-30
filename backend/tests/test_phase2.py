from uuid import uuid4
from sqlalchemy.schema import CreateIndex
from sqlalchemy.dialects.postgresql import dialect
from tests.http_client import Client
from app.main import app
from app import models as m
from app.domain import generation as g, workflow as w
from app.domain.errors import DomainError
import pytest

def test_signatures_unambiguous():
    op=g.OperationSpec('pair','Pair',g.GROUP)
    def sig(names): return g.generate(g.GenerationRequest(op,'env',None,materials=names)).created[0].signature
    assert sig(('a|b','c'))!=sig(('a','b|c'))
    assert sig(('a','B'))==sig(('b','A'))

def test_large_combinations_rejected():
    op=g.OperationSpec('big','Big',g.GROUP,15)
    with pytest.raises(DomainError): g.generate(g.GenerationRequest(op,'env',None,materials=tuple(map(str,range(30)))))

def test_retry_same_start_command():
    result=w.start(w.INCOMPLETE,True)
    assert result.create_attempt and not result.allocate_task_id
    assert w.start_again(w.INCOMPLETE,True)==result.task_state

def test_duplicate_index_nulls_not_distinct():
    idx=next(i for i in m.task.indexes if i.name=='uq_task_duplicate')
    ddl=str(CreateIndex(idx).compile(dialect=dialect()))
    assert 'NULLS NOT DISTINCT' in ddl and 'WHERE' in ddl

def test_api_contract_and_health():
    client=Client(app)
    assert client.get('/health').json()=={'status':'ok'}
    paths=client.get('/openapi.json').json()['paths']
    assert '/api/v1/tasks/{tid}/start' in paths
    assert all('cancel' not in p and 'start-again' not in p for p in paths)


def test_unauthenticated_without_database():
    assert Client(app).get('/api/v1/me').status_code==401

def test_constraint_names_unique_per_table():
    for table in m.metadata.tables.values():
        names=[c.name for c in table.constraints]
        assert len(names)==len(set(names))

@pytest.mark.parametrize('bad', ['a\x00b', '\ud800'])
def test_invalid_text_rejected(bad):
    from app.main import Reason, Device, Generate
    from pydantic import ValidationError
    for model,data in [(Reason,{'reason':bad}),(Device,{'sd_cards':[bad]}),(Generate,{'allocation_id':uuid4(),'environment_id':uuid4(),'operation_id':uuid4(),'materials':[bad]})]:
        with pytest.raises(ValidationError): model.model_validate(data)


def test_valid_signed_jwt(signed_tokens):
    from app.main import token_subject
    from fastapi.security import HTTPAuthorizationCredentials
    subject=uuid4()
    assert token_subject(HTTPAuthorizationCredentials(scheme='Bearer',credentials=signed_tokens(sub=str(subject))))==subject

@pytest.mark.parametrize('claims',[{'aud':'wrong'},{'iss':'https://wrong.example'},{'exp':0},{'sub':'not-uuid'}])
def test_invalid_signed_claims(signed_tokens,claims):
    from app.main import token_subject
    from fastapi.security import HTTPAuthorizationCredentials
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as err:
        token_subject(HTTPAuthorizationCredentials(scheme='Bearer',credentials=signed_tokens(**claims)))
    assert err.value.status_code==401

def test_disallowed_jwt_algorithm_never_fetches_jwks(monkeypatch):
    from app import main as api
    from fastapi.security import HTTPAuthorizationCredentials
    from fastapi import HTTPException
    import jwt
    monkeypatch.setenv('SUPABASE_URL','https://test-project.supabase.co')
    def never(_): pytest.fail('Unsupported algorithm must not fetch JWKS')
    monkeypatch.setattr(api,'jwks',never)
    token=jwt.encode({'sub':str(uuid4())},'x'*32,algorithm='HS256',headers={'kid':'test-key'})
    with pytest.raises(HTTPException) as err: api.token_subject(HTTPAuthorizationCredentials(scheme='Bearer',credentials=token))
    assert err.value.status_code==401

def test_jwks_unavailable_is_503(signed_tokens,monkeypatch):
    import jwt
    from app import main as api
    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials
    def unavailable(_): raise jwt.PyJWKClientConnectionError('offline')
    monkeypatch.setattr(api,'jwks',unavailable)
    with pytest.raises(HTTPException) as err: api.token_subject(HTTPAuthorizationCredentials(scheme='Bearer',credentials=signed_tokens()))
    assert err.value.status_code==503

def test_shift_overlap_below_one_minute():
    from datetime import time
    from app.domain.shifts import ShiftDef,validate_shifts
    validate_shifts([ShiftDef('night',time(20),time(2)),ShiftDef('early',time(2),time(8))])
    with pytest.raises(ValueError): validate_shifts([ShiftDef('a',time(8,0,10),time(8,0,40)),ShiftDef('b',time(8,0,20),time(8,0,50))])
    with pytest.raises(ValueError): validate_shifts([ShiftDef('night',time(20),time(2,0,1)),ShiftDef('early',time(2),time(8))])

def test_empty_generated_title_rejected():
    op=g.OperationSpec('bad','Bad',g.SINGLE,title_template='   ')
    with pytest.raises(DomainError): g.generate(g.GenerationRequest(op,'env',None,materials=('Cup',)))

def test_tampered_signature_rejected(signed_tokens):
    from app.main import token_subject
    from fastapi.security import HTTPAuthorizationCredentials
    from fastapi import HTTPException
    token=signed_tokens(); first,second,sig=token.split('.')
    tampered='.'.join([first,second,('A' if sig[0]!='A' else 'B')+sig[1:]])
    with pytest.raises(HTTPException) as err: token_subject(HTTPAuthorizationCredentials(scheme='Bearer',credentials=tampered))
    assert err.value.status_code==401

def test_validation_error_does_not_echo_input():
    from app.main import validation_error
    from fastapi.exceptions import RequestValidationError
    import json
    error=RequestValidationError([{'type':'value_error','loc':('body','reason'),'msg':'Invalid text','input':'secret\ud800'}])
    response=validation_error(None,error)
    assert response.status_code==422
    assert 'secret' not in response.body.decode()
    assert json.loads(response.body)['detail'][0]['loc']==['body','reason']


def test_uppercase_descriptive_title():
    from app.domain.titles import display_title
    op=g.OperationSpec('wipe','Wiping',g.SINGLE,title_template='{operation} the {workstation} with {materials}')
    result=g.generate(g.GenerationRequest(op,'env','station','Conveyor table',('Yellow napkin',)))
    assert display_title(result.created[0].title_body,'B',53)=='B-53 WIPING THE CONVEYOR TABLE WITH YELLOW NAPKIN'


def test_allocation_required_api_contract():
    from app.main import Generate,Start,Retake
    from pydantic import ValidationError
    for model,body in [(Generate,{'environment_id':uuid4(),'operation_id':uuid4(),'materials':['Cup']}),(Start,{'allocated_seconds':120}),(Retake,{'expected_last':1})]:
        with pytest.raises(ValidationError): model.model_validate(body)
    paths=Client(app).get('/openapi.json').json()['paths']
    assert set(paths['/api/v1/sessions/{sid}/grippers'])=={'get','post'}


def test_workstation_required_when_title_references_it():
    op=g.OperationSpec('wipe','Wiping',g.SINGLE,title_template='{operation} the {workstation} with {materials}')
    with pytest.raises(DomainError): g.generate(g.GenerationRequest(op,'env',None,materials=('Yellow napkin',)))


def test_phase23_pick_and_start_contract():
    from app.main import StartPicked, Leave, AllocationInput
    from pydantic import ValidationError
    paths=Client(app).get('/openapi.json').json()['paths']
    assert '/api/v1/tasks/{tid}/pick' in paths and '/api/v1/tasks/{tid}/leave' in paths
    assert Client(app).post(f'/api/v1/tasks/{uuid4()}/pick').status_code==401
    with pytest.raises(ValidationError): StartPicked(allocation_id=uuid4(),allocated_seconds=60)
    with pytest.raises(ValidationError): Leave()
    assert AllocationInput(prefix='A',umi_left='31',umi_right='32',trinet='17',sd_cards=['21','E4']).sd_cards==['21','E4']


def test_five_then_five_single_batch_isolation():
    op=g.OperationSpec('single','Wiping',g.SINGLE)
    first=g.generate(g.GenerationRequest(op,'env',None,materials=tuple(f'Material {i}' for i in range(5))))
    second=g.generate(g.GenerationRequest(op,'env',None,materials=tuple(f'Material {i}' for i in range(5,10))),{t.dup_key for t in first.created})
    assert len(first.created)==len(second.created)==5 and not second.skipped
    assert all(int(t.materials[0][1].split()[-1])>=5 for t in second.created)


def test_explicit_cross_batch_pairs_only():
    op=g.OperationSpec('pair','Sorting',g.GROUP,2)
    keys=set()
    for materials,expected,skipped in [(('A','B','C'),3,0),(('D','E'),1,0),(('A','B','C','D','E'),6,4)]:
        result=g.generate(g.GenerationRequest(op,'env',None,materials=materials),keys)
        assert len(result.created)==expected and len(result.skipped)==skipped
        keys.update(t.dup_key for t in result.created)
    assert len(keys)==10


def test_kettle_water_role_operation_not_pair_generation():
    op=g.OperationSpec('pour','Pouring',g.ROLES,role_keys=('content','destination'),title_template='POURING {content} INTO THE {destination}')
    req=g.GenerationRequest(op,'env',None,role_materials={'content':('Water',),'destination':('Kettle',)})
    result=g.generate(req)
    assert len(result.created)==1
    assert result.created[0].title_body=='POURING WATER INTO THE KETTLE'
    assert result.created[0].materials==(('content','Water'),('destination','Kettle'))
