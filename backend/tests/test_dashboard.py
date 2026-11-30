import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from app import models as m, dashboard as d, main as api
from app.domain import policy
from app.domain.errors import DomainError
from uuid import uuid4

def test_catalogue_permission_roles():
    for role in ('supervisor','administrator'): policy.authorize('manage_catalogue',role)
    with pytest.raises(DomainError):policy.authorize('manage_catalogue','operator')

def test_catalogue_name_cleanup():
    assert d.clean('  Warehouse   4  ')=='Warehouse 4'
    with pytest.raises(DomainError):d.clean('   ')

def test_site_binding_sql_is_correlated():
    q=select(m.environment).where(d.visible_at(m.environment,m.site_environment,uuid4()))
    sql=str(q.compile(dialect=postgresql.dialect()))
    assert 'NOT (EXISTS' in sql and 'site_environment.site_id' in sql
    assert 'FROM "drop".site_environment, "drop".environment' not in sql

def test_dashboard_openapi_routes():
    schema=api.app.openapi()['paths']
    for route in ('/sites','/environments','/workstations','/shifts'):
        assert 'post' in schema['/api/v1'+route]
    assert 'get' in schema['/api/v1/sessions/{sid}/summary']
    assert {'status','search','environment_id','workstation_id'} <= {p['name'] for p in schema['/api/v1/sessions/{sid}/tasks']['get']['parameters']}
