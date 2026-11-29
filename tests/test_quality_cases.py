import ast
import json
import os
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.artifacts import ArtifactStore
from app.config import Settings
from app.constrained_planning import cases_schema
from app.custom_api import APICase, APIPlan, contract_tests, embed
from app.custom_v2 import base_files, generate_piece
from app.db import uid
from app.providers import ProviderError
from app.quality_cases import (
    approved_repair_cases, backend_repair_cases, compile_independent_tests, generate_independent_tests,
    independent_cases, new_input_suggestions,
)
from app.sandbox import DockerSandbox
from app.schemas import SourceFile
from test_custom_api import api, proposed
from test_custom_web import DOMAIN


def new_cases():
    data=[case.model_dump() for case in api().cases]
    for case in data:
        if case['status']<300 and case['method']=='POST':
            case['values']={'amount':'4.5','factor':'2'}
        if case['expected'].get('last')==7:
            case['expected']['last']=9
    return data


def plan():
    return embed(proposed()).model_dump()


@pytest.mark.parametrize('mode', ['staged', 'constrained'])
def test_backend_generation_compiles_independent_cases_for_focused_planning(mode):
    from app.custom_v2 import backend_tests
    stages = []

    def call(agent, stage, schema, context, prompt):
        stages.append((agent, stage))
        assert 'domain_source' not in context
        return schema.model_validate({'cases': new_cases()})

    output = SimpleNamespace(files=[])
    backend_tests(call, {'custom_planning': mode, 'plan': plan()}, output)
    assert stages == [('Quality', 'custom_backend_cases')]
    assert output.files[0].path == 'tests/test_app.py'
    assert 'test_independent_API_sequence' in output.files[0].content


def test_oracle_has_no_approved_expected_values_or_development_source_and_preserves_data():
    seen=[]
    def call(agent,stage,schema,context,prompt):
        seen.append((agent,stage))
        assert set(context)=={'requirements','approved_design','endpoints','backend_requirement_ids','success_statuses','approved_success_inputs','new_input_suggestions'}
        assert 'Custom API contract (custom-api-v2)' not in context['approved_design']
        assert all(set(item)=={'method','path','values'} for item in context['new_input_suggestions'])
        assert all(set(item)=={'method','path','values'} for item in context['approved_success_inputs'])
        assert context['requirements']==plan()['requirements']
        assert 'domain_source' not in context and 'cases' not in context
        return schema.model_validate({'cases':new_cases()})
    original=plan()
    source=generate_independent_tests(call,original)
    assert original==plan() and seen==[('Quality','custom_backend_cases')]
    assert 'test_independent_API_sequence' in source.content
    assert 'quality-cases-v3' in source.content  # v3 reports every mismatch for oracle review
    # Inspect generated data without importing or executing generated Python on the host.
    assignments={node.targets[0].id:node.value for node in ast.parse(source.content).body if isinstance(node,ast.Assign)}
    data=json.loads(ast.literal_eval(assignments['CASES'].args[0]))
    assert data==new_cases()


def test_repeated_approved_success_inputs_get_exactly_one_fixed_correction():
    stages=[]
    def call(agent,stage,schema,context,prompt):
        stages.append(stage)
        if stage.endswith('correction'):
            assert 'choose new successful input' in context['quality_finding']
            assert 'previous_file' not in context
            return schema.model_validate({'cases':new_cases()})
        return schema.model_validate({'cases':[case.model_dump() for case in api().cases]})
    generate_independent_tests(call,plan())
    assert stages==['custom_backend_cases','custom_backend_cases_correction']


def test_independent_conflict_uses_the_approved_key_and_its_own_sequence():
    proposed_plan = proposed().model_dump()
    contract = proposed_plan['api_contract']
    contract['endpoints'][0]['request'][0] = {'name': 'amount', 'type': 'string'}
    approved_write = contract['cases'][1]
    contract['cases'].append({**approved_write, 'status': 409, 'expected': {}})
    proposed_plan['design'] += '\nQuality conflict key: POST /api/scale amount'
    approved_plan = embed(APIPlan.model_validate(proposed_plan)).model_dump()
    cases = new_cases()
    same_key_other_input = {'amount': '4.5', 'factor': '3'}
    cases.append({**cases[1], 'values': same_key_other_input, 'status': 409, 'expected': {}})
    # An approved success does not occupy a key in the independent suite.
    wrong = {**cases[-1], 'values': {'amount': '3.5', 'factor': '3'}}
    stages = []

    def call(agent, stage, schema, context, prompt):
        stages.append(stage)
        assert 'track only amount for uniqueness' in prompt
        if stage.endswith('_correction'):
            assert 'same amount in this sequence' in context['quality_finding']
            assert context['rejected_sequence'][-1]['values'] == wrong['values']
            return schema.model_validate({'cases': cases})
        return schema.model_validate({'cases': [*cases[:-1], wrong]})

    source = generate_independent_tests(call, approved_plan)
    assert independent_cases(source.content) == cases
    assert stages == ['custom_backend_cases', 'custom_backend_cases_correction']


def test_duplicate_oracle_is_rejected_without_weakening_expected_values():
    stages=[]
    def call(agent,stage,schema,context,prompt):
        stages.append(stage)
        return schema.model_validate({'cases':[case.model_dump() for case in api().cases]})
    with pytest.raises(ProviderError,match='new successful input'):
        generate_independent_tests(call,plan())
    assert len(stages)==2


def test_reference_examples_are_allowed_alongside_a_new_independent_success():
    cases=new_cases()+[api().cases[1].model_dump()]
    original=plan()
    before=json.dumps(original,sort_keys=True)
    def call(agent,stage,schema,context,prompt):
        assert stage=='custom_backend_cases'
        return schema.model_validate({'cases':cases})
    source=generate_independent_tests(call,original)
    assert 'quality-cases-v3' in source.content
    assert json.dumps(original,sort_keys=True)==before


def test_numeric_reformatting_is_not_independent_input_coverage():
    from app.custom_api import CustomAPI
    from app.quality_cases import _independent
    cases=new_cases()
    for case in cases:
        if case['status']<300 and case['method']=='POST':
            case['values']={'amount':'03.500','factor':'2.0'}
    independent=CustomAPI.model_validate({**api().model_dump(),'cases':cases})
    with pytest.raises(ProviderError,match='numeric reformatting'):
        _independent(api(),independent)


def test_each_parameterized_route_needs_new_successful_input():
    from app.custom_api import CustomAPI
    from app.quality_cases import _independent
    original=api().model_dump()
    original['endpoints'].append({**original['endpoints'][0],'path':'/api/repeat'})
    known={**original['cases'][1],'path':'/api/repeat','values':{'amount':'1','factor':'2'},'expected':{'last':2}}
    original['cases'].append(known)
    approved=CustomAPI.model_validate(original)
    independent=CustomAPI.model_validate({**original,'cases':new_cases()+[known]})
    with pytest.raises(ProviderError,match='every parameterized route'):
        _independent(approved,independent)


def test_input_suggestions_respect_bounds_without_changing_or_copying_expected_answers():
    approved=api()
    approved.endpoints[0].request[0].maximum=3.5
    before=approved.model_dump_json()
    suggestions=new_input_suggestions(approved)
    assert suggestions==[{'method':'POST','path':'/api/scale','values':{'amount':'2.5','factor':'2'}}]
    assert approved.model_dump_json()==before
    approved.cases[1].expected['last']=999
    assert new_input_suggestions(approved)==suggestions


def test_date_input_suggestions_are_valid_new_dates_and_contain_no_oracle():
    approved=api()
    for field in approved.endpoints[0].request:
        field.type='string'
        field.minimum=None
        field.maximum=None
    approved.cases[1].values={'amount':'2024-02-28','factor':'2024-03-01'}
    suggestions=new_input_suggestions(approved)
    assert suggestions==[{'method':'POST','path':'/api/scale','values':{'amount':'2024-03-06','factor':'2024-03-08'}}]
    assert all(set(item)=={'method','path','values'} for item in suggestions)
    approved.cases[1].expected['last']=12345
    assert new_input_suggestions(approved)==suggestions


def test_rejected_quality_data_is_retained_inert_without_becoming_accepted_tests(service):
    from app.schemas import ApprovePlan, CreateProject
    from tests.test_constrained_planning import declarations
    from tests.test_custom_api import APIProvider
    class Repeating(APIProvider):
        def complete(self,stage,schema,context,system):
            if stage=='planning':
                return {k:v for k,v in proposed().model_dump().items() if k!='api_contract'},0
            if stage=='custom_api_routes':
                return declarations(),0
            if stage in {'custom_api_cases','custom_backend_cases','custom_backend_cases_correction'}:
                return {'cases':[case.model_dump() for case in api().cases]},0
            return super().complete(stage,schema,context,system)
    service.provider=Repeating()
    service.settings.local_call_limit=100
    project,_=service.create(CreateProject(idea='A calculation tool with persistent state',kind='web',
        web_profile='custom',custom_api_contract=True,custom_planning='constrained',request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    snapshot=service.snapshot(project)
    service.approve(project,ApprovePlan(version=1,digest=snapshot['plan_digest'],requirements_approved=True,design_approved=True))
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='needs_review' and not final['files'] and service.sandbox.calls==0
    retained=json.loads(service.store.read(run,200,'REJECTED_QUALITY_CASES.json'))
    assert retained['cases']==[case.model_dump() for case in api().cases]
    assert 'not accepted tests' in retained['classification']
    assert not service.store.directory(run,300).exists()


def test_created_status_is_conveyed_without_approved_expected_results_and_wrong_guess_is_corrected():
    proposal=proposed()
    proposal.api_contract.cases[1].status=201
    stages=[]
    def call(agent,stage,schema,context,prompt):
        stages.append(stage)
        assert {'method':'POST','path':'/api/scale','statuses':[201]} in context['success_statuses']
        cases=new_cases()
        if stage.endswith('correction'):
            assert 'do not guess' in context['quality_finding']
            cases[1]['status']=201
        return schema.model_validate({'cases':cases})
    result=generate_independent_tests(call,embed(proposal).model_dump())
    assert result.path=='tests/test_app.py' and len(stages)==2


def test_compiler_preserves_literal_data_without_long_lines():
    contract=api()
    contract.cases[1].expected['last']=7
    source=compile_independent_tests(contract)
    assert max(map(len,source.splitlines()))<600


def test_invented_error_body_gets_one_fixed_correction_before_test_acceptance():
    stages=[]
    def call(agent,stage,schema,context,prompt):
        stages.append(stage)
        cases=new_cases()
        if stage=='custom_backend_cases':
            cases[3]['expected']={'error':'Invented exact text'}
            # Exercise the defense-in-depth guard if a provider bypasses schema validation.
            return SimpleNamespace(cases=[APICase.model_validate(case) for case in cases])
        else:
            assert 'Independent invalid cases must use expected={}' in context['quality_finding']
            assert 'Invented exact text' not in context['quality_finding']
        return schema.model_validate({'cases':cases})
    result=generate_independent_tests(call,plan())
    assert 'Invented exact text' not in result.content
    assert stages==['custom_backend_cases','custom_backend_cases_correction']


def test_repeated_invented_error_body_is_rejected_before_docker_or_compilation(monkeypatch):
    import app.quality_cases as module
    stages=[]
    def no_compile(*args):
        pytest.fail('Invalid independent oracle must never be compiled or accepted')
    monkeypatch.setattr(module,'compile_independent_tests',no_compile)
    def call(agent,stage,schema,context,prompt):
        stages.append(stage)
        cases=new_cases()
        cases[3]['expected']={'error':'Invented exact text'}
        return SimpleNamespace(cases=[APICase.model_validate(case) for case in cases])
    with pytest.raises(ProviderError,match='Independent invalid cases must use expected='):
        generate_independent_tests(call,plan())
    assert len(stages)==2


def test_quality_schema_forbids_error_fields_but_planning_default_and_approved_examples_preserved():
    cases=new_cases()
    cases[3]['expected']={'error':'Planning can explicitly propose an exact error'}
    cases_schema(api()).model_validate({'cases':cases})
    with pytest.raises(ValidationError):
        cases_schema(api(),empty_invalid_expected=True).model_validate({'cases':cases})
    cases[3]['expected']={}
    assert cases_schema(api(),empty_invalid_expected=True).model_validate({'cases':cases})


def test_approved_exact_error_expectations_remain_in_original_immutable_suite():
    proposal=proposed()
    proposal.api_contract.cases[3].expected={'error':'Enter positive finite numbers'}
    approved_before=proposal.api_contract.model_dump_json()
    original_suite=contract_tests(proposal.api_contract)
    def call(agent,stage,schema,context,prompt):
        return schema.model_validate({'cases':new_cases()})
    independent=generate_independent_tests(call,embed(proposal).model_dump())
    assert proposal.api_contract.model_dump_json()==approved_before
    assert contract_tests(proposal.api_contract)==original_suite
    assert 'Enter positive finite numbers' in original_suite
    assert 'Enter positive finite numbers' not in independent.content


@pytest.mark.docker
@pytest.mark.parametrize('defect',[False,True,'rejection'])
def test_independent_typed_oracle_runs_in_restricted_docker_and_detects_wrong_domain(tmp_path,defect):
    if os.environ.get('RUN_DOCKER_TESTS')!='1':
        pytest.skip('Requires restricted Docker')
    def call(agent,stage,schema,context,prompt):
        return schema.model_validate({'cases':new_cases()})
    # The defect only affects Quality's novel 4.5 input. Approved 3.5 examples still pass.
    domain=DOMAIN.replace('amount * factor','amount * factor + (1 if amount == 4.5 else 0)') if defect else DOMAIN
    if defect=='rejection':
        domain=DOMAIN.replace('            result = amount * factor',
            "            if amount == 4.5: return 400, {'error': 'Domain-specific rejection'}\n            result = amount * factor")
    files=base_files(plan())+[SourceFile(path='domain.py',content=domain),
                               generate_independent_tests(call,plan())]
    store,run=ArtifactStore(tmp_path/'artifacts'),uid()
    store.write(run,300,files)
    result=DockerSandbox(Settings()).check(store.directory(run,300))
    assert result.executed and result.status==('failed' if defect else 'passed'),result.log
    if defect:
        assert '1 failed, 1 passed' in result.log,result.log
    if defect=='rejection':
        assert 'actual_body' in result.log and 'Domain-specific rejection' in result.log


@pytest.mark.docker
def test_booking_repair_receives_the_previous_write_from_each_original_suite(tmp_path):
    if os.environ.get('RUN_DOCKER_TESTS') != '1':
        pytest.skip('Requires restricted Docker')
    route = {'method': 'POST', 'path': '/api/book'}
    requirements = ['REQ-01']
    approved = {
        'endpoints': [{**route, 'request': [{'name': name, 'type': 'string'} for name in ('name', 'time')],
                       'response': [{'name': 'message', 'type': 'string'}]}],
        'backend_requirement_ids': requirements,
        'cases': [
            {**route, 'status': 200, 'values': {'name': 'Sara', 'time': '09:00'},
             'expected': {'message': 'Booked'}, 'requirement_ids': requirements},
            {**route, 'status': 409, 'values': {'name': 'Omar', 'time': '09:00'},
             'requirement_ids': requirements},
        ],
    }
    booking = APIPlan.model_validate({
        'kind': 'web', 'title': 'Appointments', 'summary': 'Book by time slot',
        'design': 'Store bookings by time.', 'assumptions': [],
        'requirements': [{'id': 'REQ-01', 'description': 'Reserve a slot once.',
                          'acceptance': 'A duplicate time returns 409, regardless of name.'}],
        'api_contract': approved,
    })
    approved_plan = embed(booking).model_dump()
    independent_cases_api = booking.api_contract.model_copy(update={'cases': [
        APICase.model_validate({**case, 'values': {'name': name, 'time': '10:00'}})
        for case, name in zip(approved['cases'], ('Noor', 'Yasir'), strict=True)
    ]})
    independent = SourceFile(path='tests/test_app.py', content=compile_independent_tests(independent_cases_api))
    fixed = """def handle(method, path, values, state):
    if method == 'POST' and path == '/api/book':
        slot = values['time']
        if slot in state:
            return 409, {'error': 'Slot unavailable'}
        state[slot] = values['name']
        return 200, {'message': 'Booked'}
    return 404, {'error': 'Unknown route'}
"""
    broken = SourceFile(path='domain.py', content=fixed.replace("slot = values['time']", "slot = values['name']"))
    files = base_files(approved_plan) + [independent]
    store, run = ArtifactStore(tmp_path / 'artifacts'), uid()
    sandbox = DockerSandbox(Settings())
    store.write(run, 300, [*files, broken])
    failure = sandbox.check(store.directory(run, 300))
    assert failure.executed and failure.status == 'failed', failure.log
    findings = approved_repair_cases(approved_plan, failure.log) + backend_repair_cases(independent.content, failure.log)

    def repair(agent, stage, schema, task, prompt):
        assert (agent, stage) == ('Development', 'custom_source')
        assert 'replay prior_cases in order' in prompt
        report = task['quality']['failed_backend_cases']
        assert [item['suite'] for item in report] == ['approved', 'independent']
        sequence = zip(report, ('Sara', 'Noor'), ('Omar', 'Yasir'), ('09:00', '10:00'), strict=True)
        for item, first_name, second_name, time in sequence:
            assert item['prior_cases'] == [{**route, 'case': 0, 'inputs': {'name': first_name, 'time': time},
                                            'expected_status': 200}]
            assert item['case'] == 1 and item['inputs'] == {'name': second_name, 'time': time}
            assert (item['expected'], item['actual']) == (409, 200)
        return schema.model_validate({'path': 'domain.py', 'content': fixed})

    generate_piece(repair, {
        'plan': approved_plan, 'repair_attempt': 1, 'current_files': [broken.model_dump()],
        'quality': {**failure.model_dump(), 'failed_backend_cases': findings},
    }, files, 'domain.py', booking.api_contract)
    store.write(run, 301, files)
    for path in ('tests/test_api_contract.py', 'tests/test_app.py'):
        assert store.read(run, 300, path) == store.read(run, 301, path)
    passed = sandbox.check(store.directory(run, 301))
    assert passed.executed and passed.status == 'passed', passed.log
