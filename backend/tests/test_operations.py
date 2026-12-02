import pytest
from app.domain.operations import custom_spec,signature_key
from app.domain.generation import generate,GenerationRequest
from app.domain.errors import DomainError
from app.main import Generate,generation_payload
from uuid import uuid4


def test_normalized_operation_preset_identity():
    assert custom_spec({'name':'Stacking','pattern':'group'}).code==custom_spec({'name':' ＳＴＡＣＫＩＮＧ ','pattern':'group'}).code
    assert custom_spec({'name':'Stacking','pattern':'single'}).code!=custom_spec({'name':'Stacking','pattern':'group'}).code
    assert custom_spec({'name':'Sorting','pattern':'group'}).code!=custom_spec({'name':'Stacking','pattern':'group'}).code


def test_role_template_and_reordered_signatures():
    spec=custom_spec({'name':'Pouring','pattern':'roles','role_keys':['Content','Destination'],'title_template':'{operation} {content} into the {destination}'})
    result=generate(GenerationRequest(spec,'env',None,role_materials={'content':('Water',),'destination':('Kettle',)}))
    assert result.created[0].title_body=='POURING WATER INTO THE KETTLE'
    assert signature_key(result.created[0].signature)==signature_key('["roles",[["destination","kettle"],["content","water"]]]')
    assert signature_key(result.created[0].signature)!=signature_key('["roles",[["destination","water"],["content","kettle"]]]')


@pytest.mark.parametrize('data',[{'name':' ','pattern':'single'},{'name':'Stacking','pattern':'roles','role_keys':['content','CONTENT']},{'name':'Stacking','pattern':'roles','role_keys':['operation','destination']},{'name':'Stacking','pattern':'single','title_template':'{operation.__class__} {materials}'},{'name':'Stacking','pattern':'single','title_template':'{operation}'},{'name':'Stacking','pattern':'group','role_keys':['top','base']}])
def test_invalid_operation_presets(data):
    with pytest.raises(DomainError): custom_spec(data)


def test_legacy_generation_payload_unchanged():
    data={'allocation_id':uuid4(),'environment_id':uuid4(),'operation_id':uuid4(),'workstation_id':None,'materials':['Cup'],'role_materials':{}}
    assert generation_payload(Generate(**data))==data


def test_default_title_includes_workstation_without_changing_identity():
    spec=custom_spec({'name':'Sorting','pattern':'group'})
    result=generate(GenerationRequest(spec,'env','ws','Sorting Table',materials=('Green biscuits','Red biscuits')))
    task=result.created[0]
    assert task.title_body=='SORTING GREEN BISCUITS AND RED BISCUITS ON THE SORTING TABLE'
    assert not generate(GenerationRequest(spec,'env','ws','Sorting Table',materials=('Red biscuits','Green biscuits')),{task.dup_key}).created
    assert generate(GenerationRequest(spec,'env',None,materials=('Green biscuits','Red biscuits'))).created[0].title_body=='SORTING GREEN BISCUITS AND RED BISCUITS'


def test_biscuit_title_template():
    spec=custom_spec({'name':'Stacking','pattern':'group','title_template':'{operation} THE BISCUITS ON THE {workstation} USING {materials}'})
    task=generate(GenerationRequest(spec,'env','ws','Sorting Table',materials=('Violet','Gold'))).created[0]
    assert task.title_body=='STACKING THE BISCUITS ON THE SORTING TABLE USING GOLD AND VIOLET'
