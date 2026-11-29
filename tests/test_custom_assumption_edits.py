import pytest

from app.custom_api import ReviseCustomContract, approved_api, clarify_contract
from app.db import Project, Run, uid
from app.schemas import ApprovePlan
from app.service import Conflict
from test_custom_api import create


@pytest.mark.parametrize('replacement',[[],['Latest successful state is persisted through the reviewed JSON envelope.']])
def test_explicit_assumption_edits_create_fresh_unapproved_versions_without_inference(service,replacement):
    project=create(service)
    before=service.snapshot(project)
    calls=list(service.provider.stages)
    request=ReviseCustomContract(version=before['plan_version'],digest=before['plan_digest'],
                                api_contract=approved_api(before['plan']),assumptions=replacement)
    service.revise_custom_contract(project,request)
    after=service.snapshot(project)
    assert after['plan']['assumptions']==replacement
    assert after['plan_version']==before['plan_version']+1 and not after['approved']
    assert after['plan_digest']!=before['plan_digest'] and service.provider.stages==calls
    assert [r['id'] for r in after['plan']['requirements']]==[r['id'] for r in before['plan']['requirements']]
    with pytest.raises(Conflict):
        service.approve(project,ApprovePlan(version=before['plan_version'],digest=before['plan_digest'],
                                           requirements_approved=True,design_approved=True))


def test_omitting_assumption_edits_preserves_original_draft(service):
    project=create(service)
    before=service.snapshot(project)
    request=ReviseCustomContract(version=before['plan_version'],digest=before['plan_digest'],api_contract=approved_api(before['plan']))
    result=clarify_contract(before['plan'],request)
    assert result.assumptions==before['plan']['assumptions']
    assert before['plan']['assumptions']==service.snapshot(project)['plan']['assumptions']


def test_manual_revision_rejects_success_fields_under_error_status(service):
    project=create(service)
    before=service.snapshot(project)
    contract=approved_api(before['plan']).model_dump()
    original=next(case for case in contract['cases'] if case['method']=='POST' and case['status']==200)
    contract['cases'].extend(({**original,'status':400},{**original,'status':422}))
    request=dict(version=before['plan_version'],digest=before['plan_digest'])
    with pytest.raises(Conflict,match='error status: 6, 7'):
        service.revise_custom_contract(project,ReviseCustomContract(**request,api_contract=contract))
    assert service.snapshot(project)['plan_version']==before['plan_version']
    for case in contract['cases'][-2:]:
        case['status']=200
    service.revise_custom_contract(project,ReviseCustomContract(**request,api_contract=contract))
    saved=service.snapshot(project)
    assert saved['plan_version']==before['plan_version']+1 and not saved['approved']
    assert any(case.status==400 and case.expected=={} for case in approved_api(saved['plan']).cases)


def test_failed_revision_can_edit_last_valid_api_without_reusing_approval(service):
    project_id=create(service)
    before=service.snapshot(project_id)
    with service.sessions.begin() as db:
        project=db.get(Project,project_id)
        project.plan_version+=1
        project.active_run=uid()
        project.state='needs_review'
        db.add(Run(id=project.active_run,project_id=project_id,plan_version=project.plan_version,
                   state='needs_review',provider=service.provider.name))
    failed=service.snapshot(project_id)
    assert failed['plan'] is None and failed['api_edit_base']['plan_digest']==before['plan_digest']
    request=ReviseCustomContract(version=failed['plan_version'],digest=before['plan_digest'],
                                api_contract=approved_api(before['plan']),assumptions=[])
    service.revise_custom_contract(project_id,request)
    current=service.snapshot(project_id)
    assert current['state']=='awaiting_approval' and not current['approved']
    assert current['plan_version']==failed['plan_version']+1
    assert service.snapshot(project_id,before['run_id'])['plan_digest']==before['plan_digest']
