"""Local Phase 3E.1 validation. Database behavior is tested in test_postgres.py."""
import pytest
from pydantic import ValidationError
from app import main as api, services as s
from app.domain.errors import DomainError


def test_equipment_values_preserve_identifiers_and_multiple_cards():
    assert s.equipment_values(dict(prefix='B',umi_left=' 31 ',umi_right='U-32',trinet=' T113 ',sd_cards=['21',' E4 ','21']))==dict(prefix='B',umi_left='31',umi_right='U-32',trinet='T113',sd_cards=['21','E4'])


@pytest.mark.parametrize('overrides',[
    {'umi_left':'  '}, {'umi_right':'１'}, {'sd_cards':[' ']},
])
def test_invalid_equipment_values(overrides):
    with pytest.raises(DomainError):
        s.equipment_values(dict(prefix='A',umi_left='1',umi_right='2')|overrides)


def test_workspace_schema_requires_name_and_rejects_extra_fields():
    assert api.WorkspaceInput(environment_name='Kitchen').model_dump()=={'environment_name':'Kitchen','workstation_name':None}
    with pytest.raises(ValidationError): api.WorkspaceInput(environment_name='Kitchen',site_id='another-site')
    with pytest.raises(ValidationError): api.WorkspaceInput(environment_name='Kitchen\x00')


def test_equipment_edit_schema_requires_expected_snapshot_and_reason():
    payload=dict(prefix='B',umi_left='31',umi_right='32',trinet='113',sd_cards=['E4'])
    expected=dict(prefix='A',umi_left=None,umi_right=None,trinet=None,sd_cards=None)
    assert api.EquipmentEdit(**payload,expected=expected,reason='Verify legacy equipment').model_dump()['expected']==expected
    with pytest.raises(ValidationError): api.EquipmentEdit(**payload,reason='Missing expected state')
    with pytest.raises(ValidationError): api.EquipmentEdit(**payload,expected=expected,reason='')
    with pytest.raises(ValidationError): api.EquipmentEdit(**payload,expected=expected,reason='Correction',next_task_seq=99)


def test_workspace_and_equipment_routes_are_additive():
    paths=api.app.openapi()['paths']
    for path in ('/api/v1/sessions/{sid}/workspace','/api/v1/sessions/{sid}/grippers/{gid}/edit','/api/v1/sessions/{sid}/generation-previews','/api/v1/sessions/{sid}/generation-batches','/api/v1/environments','/api/v1/workstations'):
        assert 'post' in paths[path]
    assert 'get' in paths['/api/v1/sessions/{sid}/equipment-suggestions']
    assert {'get','post'}<=set(paths['/api/v1/sessions/{sid}/grippers'])
