import copy

import pytest
from pydantic import ValidationError

from app.constrained_planning import cases_schema, routes_schema
from app.custom_api import approved_api
from app.schemas import ApprovePlan, CreateProject, Plan
from app.db import uid
from app.service import Conflict
from app.traceability import validation_feedback
from tests.test_custom_api import APIProvider, api, proposed


def declarations():
    data=api().model_dump()
    data.pop('cases')
    data.pop('version')
    return data


def example_schema():
    plan=Plan.model_validate({k:v for k,v in proposed().model_dump().items() if k!='api_contract'})
    return cases_schema(routes_schema(plan).model_validate(declarations()))


def test_route_targets_are_required_once_and_compile_to_canonical_lists():
    plan=Plan.model_validate({k:v for k,v in proposed().model_dump().items() if k!='api_contract'})
    schema=routes_schema(plan,keyed_partition=True)
    raw=declarations()
    targets={'REQ-01':'backend','REQ-02':'backend','REQ-03':'browser'}
    wire={'endpoints':raw['endpoints'],'requirement_targets':targets}
    assert schema.model_validate(wire).as_routes().model_dump()==raw
    assert schema.model_validate(raw).as_routes().model_dump()==raw
    for bad in ({'REQ-01':'backend'}, {**targets,'REQ-99':'backend'}, dict.fromkeys(targets,'browser')):
        with pytest.raises(ValidationError):
            schema.model_validate({**wire,'requirement_targets':bad})


@pytest.mark.parametrize('change',['route','method','request','response','trace','type'])
def test_success_cases_cannot_drift_from_validated_route_declarations(change):
    cases=[case.model_dump() for case in api().cases]
    target=cases[1]
    if change=='route':
        target['path']='/api/unknown'
    if change=='method':
        target['method']='GET'
    if change=='request':
        target['values']['invented']='3'
    if change=='response':
        target['expected']={'invented':7}
    if change=='trace':
        target['requirement_ids']=['REQ-03']
    if change=='type':
        target['expected']={'last':'7'}
    with pytest.raises(ValidationError):
        example_schema().model_validate({'cases':cases})


def test_state_requests_are_empty_but_bad_inputs_can_be_tested_explicitly():
    cases=[case.model_dump() for case in api().cases]
    assert example_schema().model_validate({'cases':cases})
    invalid=copy.deepcopy(cases)
    invalid[-1]['values']={'amount':'1'}
    with pytest.raises(ValidationError):
        example_schema().model_validate({'cases':invalid})
    cases[3]['values']['unknown']='invalid by design'
    assert example_schema().model_validate({'cases':cases})


def test_example_retry_reports_exact_missing_route_without_provider_values():
    cases=[case.model_dump() for case in api().cases if case.method=='POST']
    cases[-1]['requirement_ids']=['REQ-01','REQ-02']
    with pytest.raises(ValidationError) as error:
        example_schema().model_validate({'cases':cases})
    assert validation_feedback(error.value)==['Each API route needs at least one successful case']


def test_empty_reads_cannot_change_after_a_rejected_write():
    cases=[case.model_dump() for case in api().cases]
    assert example_schema().model_validate({'cases':cases})  # The successful write changes the read result.
    cases[-1]['expected']={'last':99}
    with pytest.raises(ValidationError,match='Identical empty GET examples'):
        example_schema().model_validate({'cases':cases})


def test_valid_api_field_names_cannot_shadow_schema_methods():
    raw=declarations()
    raw['endpoints'][0]['request'][0]['name']='model_dump'
    for endpoint in raw['endpoints']:
        endpoint['response'][0]['name']='model_config'
    plan=Plan.model_validate({k:v for k,v in proposed().model_dump().items() if k!='api_contract'})
    routes=routes_schema(plan).model_validate(raw)
    cases=[case.model_dump() for case in api().cases]
    for case in cases:
        if 'amount' in case['values']:
            case['values']['model_dump']=case['values'].pop('amount')
        if 'last' in case['expected']:
            case['expected']['model_config']=case['expected'].pop('last')
    result=cases_schema(routes).model_validate({'cases':cases}).model_dump(by_alias=True,exclude_unset=True)
    assert result['cases'][1]['values']['model_dump']=='3.5'
    assert result['cases'][1]['expected']['model_config']==7


def test_constrained_pipeline_keeps_three_agents_and_approval_gates(service):
    class Provider(APIProvider):
        def complete(self,stage,schema,context,system):
            if stage=='planning':
                self.stages.append((stage,None))
                return {k:v for k,v in proposed().model_dump().items() if k!='api_contract'},0
            if stage in {'custom_api_routes','custom_api_cases'}:
                self.stages.append((stage,None))
                return (declarations() if stage=='custom_api_routes' else {'cases':[case.model_dump() for case in api().cases]}),0
            if stage == 'custom_backend_cases':
                from test_quality_cases import new_cases
                return {'cases':new_cases()},0
            if stage == 'custom_source' and context.get('target_file') in {'static/index.html','static/app.js'}:
                from test_frontend_runtime import HTML, BOUND_DRAFT
                path=context['target_file']
                return {'path':path,'content':HTML if path.endswith('.html') else BOUND_DRAFT},0
            return super().complete(stage,schema,context,system)
    service.provider=Provider()
    service.settings.local_call_limit=100
    request=CreateProject(idea='Build a calculation application with persisted quantities',kind='web',web_profile='custom',
        custom_api_contract=True,custom_planning='constrained',request_key=uid())
    project,_=service.create(request)
    service.make_plan(service.snapshot(project)['run_id'])
    snap=service.snapshot(project)
    assert snap['state']=='awaiting_approval',snap['error']
    assert approved_api(snap['plan'])==api() and not snap['approved']
    assert len(snap['planning_checkpoints'])==3
    assert service.provider.stages==[('planning',None),('custom_api_routes',None),('custom_api_cases',None)]
    with pytest.raises(Conflict):
        service.queue(project)
    with pytest.raises(Conflict):
        service.create(request.model_copy(update={'custom_planning':'combined'}))
    service.approve(project,ApprovePlan(version=1,digest=snap['plan_digest'],requirements_approved=True,design_approved=True))
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed',final['error']
    assert {item['name'] for item in final['agents']}=={'Planning','Development','Quality'}
