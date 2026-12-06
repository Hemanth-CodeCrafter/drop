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


def test_triple_preset_identity_and_legacy_payload():
    from hashlib import sha256
    import json
    pair={'name':'Stacking','pattern':'group'}
    legacy=json.dumps(['stacking','group',[], '{operation} {materials}'],ensure_ascii=False,separators=(',',':'))
    assert custom_spec(pair).code=='CUSTOM_'+sha256(legacy.encode()).hexdigest()
    assert custom_spec(pair|{'group_size':2})==custom_spec(pair)
    triple=custom_spec(pair|{'group_size':3})
    assert triple.group_size==3 and triple.code!=custom_spec(pair).code
    assert triple.code==custom_spec({'name':' ＳＴＡＣＫＩＮＧ ','pattern':'group','group_size':3}).code
    base={'allocation_id':uuid4(),'environment_id':uuid4(),'materials':['A','B','C']}
    legacy_payload=generation_payload(Generate(**base,custom_operation=pair))
    assert 'group_size' not in legacy_payload['custom_operation']
    assert generation_payload(Generate(**base,custom_operation=pair|{'group_size':2}))==legacy_payload
    assert generation_payload(Generate(**base,custom_operation=pair|{'group_size':3}))['custom_operation']['group_size']==3


@pytest.mark.parametrize('pattern,size',[('group',1),('group',4),('group',True),('group',3.0),('group','3'),('single',3),('roles',2)])
def test_invalid_custom_group_size(pattern,size):
    with pytest.raises(DomainError): custom_spec({'name':'Stacking','pattern':pattern,'group_size':size})


def test_triple_combinations_current_batch_and_duplicate_normalization():
    spec=custom_spec({'name':'Stacking','pattern':'group','group_size':3,'title_template':'{operation} THE CUPS ON THE {workstation} USING {materials}'})
    def plan(names,existing=frozenset()):
        return generate(GenerationRequest(spec,'env','ws','Sorting Table',materials=tuple(names)),existing)
    first=plan(['Red','Blue','Green',' RED ','Ｂｌｕｅ'])
    assert len(first.created)==1 and len(first.collapsed_inputs)==2
    task=first.created[0]
    assert task.title_body=='STACKING THE CUPS ON THE SORTING TABLE USING BLUE, GREEN AND RED'
    existing={task.dup_key}
    reordered=plan(['green','red','blue'],existing)
    assert not reordered.created and len(reordered.skipped)==1
    second=plan(['Gold','Violet','Yellow'],existing)
    assert len(second.created)==1 and not second.skipped
    combined=plan(['Red','Blue','Green','Gold','Violet','Yellow'],existing|{second.created[0].dup_key})
    assert len(combined.created)==18 and len(combined.skipped)==2
    assert all(len(t.materials)==3 for t in combined.created)
    assert len({t.signature for t in combined.created})==18
    assert len(plan(['A','B','C','D','E']).created)==10


def test_triple_distinct_minimum_and_batch_limit():
    spec=custom_spec({'name':'Stacking','pattern':'group','group_size':3})
    def plan(names): return generate(GenerationRequest(spec,'env',None,materials=tuple(names)))
    with pytest.raises(DomainError): plan(['Red',' RED ','Blue'])
    assert len(plan([str(i) for i in range(15)]).created)==455
    with pytest.raises(DomainError): plan([str(i) for i in range(16)])


@pytest.mark.parametrize('size,n,expected',[(2,1,1),(2,2,3),(3,1,1),(3,2,4),(3,3,10),(3,4,20),(3,13,455)])
def test_repeated_material_counts(size,n,expected):
    spec=custom_spec({'name':'Stacking','pattern':'group','group_size':size,'allow_repeated_materials':True})
    tasks=generate(GenerationRequest(spec,'env',None,materials=tuple(f'Brand {i}' for i in range(n)))).created
    assert len(tasks)==expected and len({t.signature for t in tasks})==expected
    assert all(len(t.materials)==size for t in tasks)


def test_repeated_material_signatures_and_titles():
    import json
    data={'name':'Stacking','pattern':'group','group_size':3,'title_template':'{operation} THE BISCUITS ON THE {workstation} USING {materials}'}
    distinct=custom_spec(data)
    repeated=custom_spec(data|{'allow_repeated_materials':True})
    assert distinct.code!=repeated.code
    def plan(spec,materials): return generate(GenerationRequest(spec,'env','ws','Sorting Table',materials=tuple(materials)))
    first=plan(repeated,['Oreo','Bourbon',' ＯＲＥＯ '])
    assert len(first.created)==4 and len(first.collapsed_inputs)==1
    assert {t.title_body for t in first.created}=={f'STACKING THE BISCUITS ON THE SORTING TABLE USING {s}' for s in ['3 × BOURBON','2 × BOURBON AND 1 × OREO','1 × BOURBON AND 2 × OREO','3 × OREO']}
    assert {t.signature for t in first.created}=={t.signature for t in plan(repeated,['Bourbon','Oreo']).created}
    old=plan(distinct,['Oreo','Bourbon','Good Day']).created[0]
    assert old.signature in {t.signature for t in plan(repeated,['Oreo','Bourbon','Good Day']).created}
    assert json.loads(first.created[0].signature)==['group',['bourbon','bourbon','bourbon']]
    assert plan(repeated,['Oreo']).created[0].title_body.endswith('3 × OREO')


def test_repetition_request_fingerprint_and_limits():
    pair={'name':'Stacking','pattern':'group'}
    base={'allocation_id':uuid4(),'environment_id':uuid4(),'materials':['Oreo']}
    assert generation_payload(Generate(**base,custom_operation=pair))==generation_payload(Generate(**base,custom_operation=pair|{'allow_repeated_materials':False}))
    assert generation_payload(Generate(**base,custom_operation=pair|{'allow_repeated_materials':True}))['custom_operation']['allow_repeated_materials'] is True
    assert custom_spec(pair|{'allow_repeated_materials':False})==custom_spec(pair)
    for bad in [{'pattern':'single','allow_repeated_materials':True},{'pattern':'roles','allow_repeated_materials':True},{'allow_repeated_materials':'true'}]:
        with pytest.raises(DomainError): custom_spec(pair|bad)
    triple=custom_spec(pair|{'group_size':3,'allow_repeated_materials':True})
    for materials in [(),tuple(str(i) for i in range(14))]:
        with pytest.raises(DomainError): generate(GenerationRequest(triple,'env',None,materials=materials))
