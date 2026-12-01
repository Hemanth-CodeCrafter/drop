from decimal import Decimal
from uuid import uuid4
from datetime import date
import pytest
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import dialect
from app import history as h, main as api
from app.domain import policy
from app.domain.errors import DomainError
from tests.http_client import Client


def test_history_correction_policy_own_attempt():
    policy.authorize('correct_attempt','operator',is_attempt_performer=True)
    with pytest.raises(DomainError): policy.authorize('correct_attempt','operator')
    for role in ('supervisor','administrator'): policy.authorize('correct_attempt',role)
    with pytest.raises(DomainError):policy.authorize('recover_selection','operator')


def test_history_measurement_contract():
    body={'cycles':9,'captured_minutes':'3.5','reason':'Mistyped','expected':{'cycles':8,'captured_minutes':'4.000'}}
    parsed=api.CorrectionInput.model_validate(body)
    assert parsed.captured_minutes==Decimal('3.5') and parsed.expected.captured_minutes==Decimal('4')
    for invalid in [body|{'captured_minutes':'NaN'},body|{'captured_minutes':'3.1234'},body|{'cycles':-1},body|{'finished_at':'2026-12-01T00:00:00Z'},body|{'reason':'bad\x00'}]:
        with pytest.raises(ValidationError):api.CorrectionInput.model_validate(invalid)
    assert api.CorrectionInput.model_validate(body|{'expected':{'cycles':None,'captured_minutes':None}}).expected.cycles is None


def test_history_openapi_and_authentication():
    client=Client(api.app)
    paths=client.get('/openapi.json').json()['paths']
    for path in ('/history','/history/filters','/history/tasks/{tid}'):
        assert 'get' in paths['/api/v1'+path]
    for path in ('/history/tasks/{tid}/attempts/{aid}/correct','/history/tasks/{tid}/recover'):
        assert 'post' in paths['/api/v1'+path]
    assert client.get('/api/v1/history').status_code==401
    assert client.get('/api/v1/history/filters').status_code==401
    assert client.get(f'/api/v1/history/tasks/{uuid4()}').status_code==401


class CaptureDB:
    def __init__(self): self.queries=[]
    def execute(self,query):
        self.queries.append(str(query.compile(dialect=dialect())))
        return self
    def mappings(self): return []


def test_history_queries_compile_with_correlated_security_scope():
    for role in ('operator','supervisor','administrator'):
        actor={'id':uuid4(),'role':role,'is_active':True}
        db=CaptureDB()
        assert h.history_list(db,actor,{'status':'aborted','performer_id':uuid4(),'search':'a%_'},50,0)=={'items':[],'has_more':False}
        options=h.filter_options(db,actor)
        assert set(options)=={'site','shift','environment','workstation','operation','performer','allocation'}
        assert 'LATERAL' in db.queries[0] and 'ORDER BY' in db.queries[0]
        if role!='administrator':
            assert 'session_assignment.session_id = "drop".task.session_id' in db.queries[0]
            assert 'FROM "drop".session_assignment, "drop".task' not in db.queries[0]
        if role=='operator':assert 'effective.performer_id' in db.queries[0]


def test_history_date_range_validation():
    actor={'id':uuid4(),'role':'administrator','is_active':True}
    with pytest.raises(DomainError) as err:h.history_list(CaptureDB(),actor,{'date_from':date(2026,12,2),'date_to':date(2026,12,1)},50,0)
    assert err.value.code=='INVALID_REQUEST'
