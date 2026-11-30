from uuid import uuid4
from sqlalchemy.schema import CreateIndex
from sqlalchemy.dialects.postgresql import dialect
from fastapi.testclient import TestClient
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
    client=TestClient(app)
    assert client.get('/health').json()=={'status':'ok'}
    paths=client.get('/openapi.json').json()['paths']
    assert '/api/v1/tasks/{tid}/start' in paths
    assert all('cancel' not in p and 'start-again' not in p for p in paths)


def test_unauthenticated_without_database():
    assert TestClient(app).get('/api/v1/me').status_code==401

def test_constraint_names_unique_per_table():
    for table in m.metadata.tables.values():
        names=[c.name for c in table.constraints]
        assert len(names)==len(set(names))
