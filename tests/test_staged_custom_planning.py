import pytest
from pydantic import ValidationError

from app.custom_api import approved_api
from app.custom_planning import design_schema
from app.schemas import CreateProject, Plan, RevisePlan
from app.service import Conflict
from app.db import uid
from test_custom_api import APIProvider, api, proposed, create


class StagedProvider(APIProvider):
    def complete(self,stage,schema,context,system):
        if stage == 'planning':
            self.stages.append((stage,None))
            return {k:v for k,v in proposed().model_dump().items() if k!='api_contract'},0
        if stage == 'custom_api_design':
            self.stages.append((stage,None))
            assert {r['id'] for r in context['plan']['requirements']} == {'REQ-01','REQ-02','REQ-03'}
            return {'api_contract':api().model_dump()},0
        return super().complete(stage,schema,context,system)


def test_staged_planning_is_explicit_and_retains_only_three_identities(service):
    service.provider = StagedProvider()
    service.settings.local_call_limit = 100
    request = CreateProject(idea='Build a pure quantity scaling website',kind='web',web_profile='custom',
        custom_api_contract=True,custom_planning='staged',request_key=uid())
    project,_ = service.create(request)
    service.make_plan(service.snapshot(project)['run_id'])
    snapshot = service.snapshot(project)
    assert snapshot['state']=='awaiting_approval' and snapshot['custom_planning']=='staged' and not snapshot['approved']
    assert approved_api(snapshot['plan']) == api()
    assert service.provider.stages == [('planning',None),('custom_api_design',None)]
    assert {call['agent'] for call in snapshot['calls']} == {'Planning'}
    assert {item['name'] for item in snapshot['agents']} == {'Planning','Development','Quality'}
    checkpoints=snapshot['planning_checkpoints']
    assert [item['stage'] for item in checkpoints] == ['planning','custom_api_design']
    assert all(item['complete_plan'] is False for item in checkpoints)
    with pytest.raises(Conflict,match='different project input'):
        service.create(request.model_copy(update={'custom_planning':'combined'}))
    service.revise(project,RevisePlan(version=1,feedback='Preserve the API, improve the explanation.'))
    service.make_plan(service.snapshot(project)['run_id'])
    assert service.snapshot(project)['custom_planning']=='staged'


def test_legacy_requests_keep_the_combined_protocol(service):
    project = create(service)
    assert service.snapshot(project)['custom_planning']=='combined'
    assert service.provider.stages == [('planning',None)]
    with pytest.raises(ValidationError):
        CreateProject(idea='Build a small web prototype',kind='web',custom_planning='staged',request_key=uid())


def test_design_schema_enumerates_known_ids_and_rejects_missing_and_invented_targets():
    plan = Plan.model_validate({k:v for k,v in proposed().model_dump().items() if k!='api_contract'})
    schema = design_schema(plan)
    assert schema.model_validate({'api_contract':api().model_dump()})
    bad = api().model_dump()
    bad['browser_requirement_ids']=['REQ-99']
    with pytest.raises(ValidationError):
        schema.model_validate({'api_contract':bad})
    bad = api().model_dump()
    bad['browser_requirement_ids']=[]
    with pytest.raises(ValidationError,match='every existing requirement'):
        schema.model_validate({'api_contract':bad})


def test_keyed_partition_requires_every_known_id_and_preserves_canonical_contract():
    plan = Plan.model_validate({k:v for k,v in proposed().model_dump().items() if k!='api_contract'})
    schema = design_schema(plan, keyed_partition=True)
    original = api()
    wire = original.model_dump(exclude={'version', 'backend_requirement_ids', 'browser_requirement_ids'})
    wire['requirement_targets'] = {
        requirement.id: 'backend' if requirement.id in original.backend_requirement_ids else 'browser'
        for requirement in plan.requirements
    }
    result = schema.model_validate({'api_contract': wire})
    assert result.api_contract.as_contract().model_dump() == original.model_dump()
    incomplete = {**wire, 'requirement_targets': {'REQ-01': 'backend'}}
    with pytest.raises(ValidationError):
        schema.model_validate({'api_contract': incomplete})
    invented = {**wire, 'requirement_targets': {**wire['requirement_targets'], 'REQ-99': 'backend'}}
    with pytest.raises(ValidationError):
        schema.model_validate({'api_contract': invented})
    assert 'backend_requirement_ids' not in schema.model_json_schema()['$defs']['KeyedRequirementsAPI']['properties']


def test_failed_design_retains_partial_requirements_without_unlocking_a_plan(service):
    class Broken(StagedProvider):
        def complete(self,stage,schema,context,system):
            if stage=='custom_api_design':
                bad=api().model_dump()
                bad['browser_requirement_ids']=['REQ-99']
                return {'api_contract':bad},0
            return super().complete(stage,schema,context,system)
    service.provider=Broken()
    service.settings.local_call_limit=100
    project,_=service.create(CreateProject(idea='Build a pure quantity scaling website',kind='web',web_profile='custom',
        custom_api_contract=True,custom_planning='staged',request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    snapshot=service.snapshot(project)
    assert snapshot['state']=='needs_review' and snapshot['plan'] is None and not snapshot['approved']
    checkpoints=snapshot['planning_checkpoints']
    assert len(checkpoints)==1 and checkpoints[0]['stage']=='planning' and not checkpoints[0]['complete_plan']
