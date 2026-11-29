import ast
import json
import os

import pytest

from app.artifacts import ArtifactStore
from app.bound_quality import MARKER, generate
from app.config import Settings
from app.custom_api import CustomAPI, embed
from app.custom_v2 import base_files
from app.db import uid
from app.providers import ProviderError
from app.quality_cases import generate_independent_tests, independent_cases, review_disputed_oracle
from app.sandbox import DockerSandbox
from app.schemas import SourceFile
from tests.test_custom_api import api, proposed
from tests.test_custom_web import DOMAIN


def plan():
    proposal=proposed()
    proposal.design+='\n'+MARKER
    return embed(proposal).model_dump()


def independent_answer(agent,stage,schema,context,prompt):
    assert (agent,stage)==('Quality','custom_backend_expected')
    assert set(context)=={'requirements','endpoint','fixed_input','approved_design'}
    assert context['fixed_input']=={'amount':'4.5','factor':'2'}
    return schema.model_validate({'input_is_valid':True,'expected':{'last':9}})


def test_fixed_new_inputs_cannot_be_replaced_with_old_examples_and_answers_remain_independent():
    original=plan()
    before=json.dumps(original,sort_keys=True)
    source=generate_independent_tests(independent_answer,original)
    tree=ast.parse(source.content)
    assignment=next(n for n in tree.body if isinstance(n,ast.Assign) and n.targets[0].id=='CASES')
    cases=json.loads(ast.literal_eval(assignment.value.args[0]))
    assert cases[0]['values']=={'amount':'4.5','factor':'2'}
    assert cases[0]['expected']==cases[1]['expected']==cases[3]['expected']=={'last':9}
    assert cases[2]['status']==400 and cases[2]['expected']=={}
    assert json.dumps(original,sort_keys=True)==before
    assert 'quality-bound-inputs-v1' in source.content
    assert independent_cases(source.content)==cases


def test_bound_prefix_keeps_blind_oracle_review_available_without_rewriting_tests():
    source=generate(independent_answer,plan())
    cases=independent_cases(source.content)
    before=source.content
    log='FAILED tests/test_app.py::test_independent_API_sequence\nIndependent Quality expected results failed: '+json.dumps([
        {'case':0,'kind':'expected','field':'last','actual':10}])
    def recheck(agent,stage,schema,context,prompt):
        assert stage=='custom_backend_cases_recheck'
        assert 'domain_source' not in context and 'actual' not in str(context['cases_to_recompute'])
        return schema.model_validate({'cases':cases})
    review=review_disputed_oracle(recheck,plan(),source.content,log)
    assert review['decision']=='implementation_defect' and source.content==before


def test_stateless_bound_input_has_no_invented_state_requests():
    proposal=proposed()
    data=proposal.api_contract.model_dump()
    data['endpoints']=[e for e in data['endpoints'] if e['method']=='POST']
    data['cases']=[c for c in data['cases'] if c['method']=='POST']
    for case in data['cases']:
        case['requirement_ids']=data['backend_requirement_ids']
    proposal.api_contract=CustomAPI.model_validate(data)
    cases=independent_cases(generate(independent_answer,embed(proposal).model_dump()).content)
    assert [(case['method'],case['status']) for case in cases]==[('POST',200),('POST',400)]
    assert cases[0]['values']=={'amount':'4.5','factor':'2'} and cases[0]['expected']=={'last':9}


def test_quality_can_reject_a_suggestion_without_forcing_the_implementation_to_accept_it():
    calls=[]
    def invalid(agent,stage,schema,context,prompt):
        calls.append(stage)
        return schema.model_validate({'input_is_valid':False,'expected':None})
    with pytest.raises(ProviderError,match='human validity review'):
        generate(invalid,plan())
    assert calls==['custom_backend_expected']


def test_protocol_requires_evidence_of_approved_save_then_restore_before_inference():
    proposal=proposed()
    for case in proposal.api_contract.cases:
        if case.method=='GET' and case.expected.get('last')==7:
            case.expected['last']=3
    def forbidden(*args):
        pytest.fail('Unsupported state relation must be reviewed before any inference')
    with pytest.raises(ProviderError,match='approved save/restore'):
        generate(forbidden,embed(proposal).model_dump())


def test_protocol_refuses_to_invent_requirement_traces():
    proposal=proposed()
    proposal.api_contract.cases[2].requirement_ids=['REQ-01']
    def forbidden(*args):
        pytest.fail('Missing trace coverage must not be invented')
    with pytest.raises(ProviderError,match='requirement IDs'):
        generate(forbidden,embed(proposal).model_dump())


def test_protocol_refuses_unsupported_extra_routes():
    proposal=proposed()
    data=api().model_dump()
    data['endpoints'].append({**data['endpoints'][1],'path':'/api/other'})
    data['cases'].append({**data['cases'][0],'path':'/api/other'})
    proposal.api_contract=CustomAPI.model_validate(data)
    with pytest.raises(ProviderError,match='one parameterized POST'):
        generate(lambda *args:pytest.fail('No inference on unsupported protocol'),embed(proposal).model_dump())


@pytest.mark.docker
@pytest.mark.parametrize('defect',[False,True])
def test_bound_oracle_executes_in_docker_and_catches_a_new_input_only_defect(tmp_path,defect):
    if os.environ.get('RUN_DOCKER_TESTS')!='1':
        pytest.skip('Requires restricted Docker')
    source=DOMAIN.replace('amount * factor','amount * factor + (1 if amount == 4.5 else 0)') if defect else DOMAIN
    files=base_files(plan())+[SourceFile(path='domain.py',content=source),generate(independent_answer,plan())]
    store,run=ArtifactStore(tmp_path/'artifacts'),uid()
    store.write(run,300,files)
    result=DockerSandbox(Settings()).check(store.directory(run,300))
    assert result.executed and result.status==('failed' if defect else 'passed'),result.log
    if defect:
        assert '1 failed, 1 passed' in result.log
