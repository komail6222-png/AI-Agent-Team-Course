"""Human API edits create fresh approval boundaries without inference or changing historical output."""
import copy
import io
import zipfile

from fastapi.testclient import TestClient
import pytest

from app.custom_api import ReviseCustomContract, approved_api, clarify_contract
from app.main import create_app
from app.schemas import ApprovePlan, CreateProject, ReviewBrowserSource, UpdateProject
from app.service import Conflict
from app.db import uid
from test_custom_api import api, create, proposed
from test_custom_web import FixtureProvider


def edit(snapshot):
    contract = approved_api(snapshot['plan']).model_dump()
    contract['cases'][1]['values']['factor'] = '3'
    contract['cases'][1]['expected']['last'] = 10.5
    for case in contract['cases'][2:]:
        if case['status'] == 200:
            case['expected']['last'] = 10.5
    requirements = copy.deepcopy(snapshot['plan']['requirements'])
    requirements[0]['acceptance'] = '3.5 multiplied by 3 returns 10.5; invalid quantities are rejected.'
    return ReviseCustomContract(version=snapshot['plan_version'], digest=snapshot['plan_digest'],
        api_contract=contract, requirements=requirements,
        design_narrative='Python computes the reviewed quantity scaling, with a labelled browser form and JSON state.')


def test_human_contract_edit_preserves_old_approval_and_requires_new_approvals_without_calls(service):
    project = create(service)
    before = service.snapshot(project)
    request = edit(before)
    run = service.revise_custom_contract(project, request)
    after = service.snapshot(project)
    assert after['plan_version'] == 2 and after['run_id'] == run and after['state'] == 'awaiting_approval'
    assert not after['approved'] and not after['files'] and not after['quality']
    assert before['calls'] == after['calls'] and service.provider.stages == [('planning',None)]
    assert approved_api(after['plan']).cases[1].expected == {'last':10.5}
    history = service.snapshot(project, before['run_id'])
    assert history['state'] == 'superseded' and history['plan'] == before['plan']
    assert history['approved'] and history['plan_digest'] == before['plan_digest']
    with pytest.raises(Conflict, match='Approve the current'):
        service.queue(project)
    with pytest.raises(Conflict):
        service.approve(project, ApprovePlan(version=1,digest=before['plan_digest'],requirements_approved=True,design_approved=True))
    service.approve(project, ApprovePlan(version=2,digest=after['plan_digest'],requirements_approved=True,design_approved=True))
    assert service.snapshot(project)['approved']


def test_completed_sources_and_source_review_are_not_reused_for_new_contract(service):
    project = create(service)
    run, _ = service.queue(project)
    service.execute(run)
    before = service.snapshot(project)
    assert before['state'] == 'completed'
    service.review_browser_source(project, ReviewBrowserSource(run_id=run,version=1,
        digest=before['browser_source_review']['digest'],reviewed_source=True))
    before = service.snapshot(project)
    old_zip = service.download(project)
    calls = len(before['calls'])
    service.revise_custom_contract(project, edit(before))
    after = service.snapshot(project)
    assert len(after['calls']) == calls and not after['browser_source_review']['reviewed']
    assert after['repairs'] == 0 and not after['files'] and not after['quality']
    assert service.snapshot(project,run)['files'] == before['files']
    # Export status correctly becomes superseded; the original tested source and guides stay byte-identical.
    with zipfile.ZipFile(io.BytesIO(old_zip)) as original, zipfile.ZipFile(io.BytesIO(service.download(project,run))) as retained:
        for item in before['files']:
            assert original.read(item['path']) == retained.read(item['path'])


def test_stale_digest_duplicate_edit_and_noop_cannot_create_versions(service):
    project = create(service)
    before = service.snapshot(project)
    with pytest.raises(Conflict, match='Plan changed'):
        service.revise_custom_contract(project, edit(before).model_copy(update={'digest':'0'*64}))
    with pytest.raises(Conflict, match='No plan changes'):
        service.revise_custom_contract(project, ReviseCustomContract(version=1,digest=before['plan_digest'],api_contract=api()))
    request = edit(before)
    service.revise_custom_contract(project,request)
    with pytest.raises(Conflict, match='current plan version'):
        service.revise_custom_contract(project,request)
    assert service.snapshot(project)['plan_version'] == 2


def test_changed_ids_and_embedded_contract_are_rejected_without_state_change(service):
    project = create(service)
    before = service.snapshot(project)
    request = edit(before)
    requirements = [item.model_dump() for item in request.requirements]
    requirements[0]['id'] = 'REQ-99'
    bad = request.model_copy(update={'requirements':[type(request.requirements[0]).model_validate(r) for r in requirements]})
    for invalid in [bad, request.model_copy(update={'design_narrative':before['plan']['design']})]:
        with pytest.raises(Conflict, match='Invalid custom design'):
            service.revise_custom_contract(project, invalid)
    assert service.snapshot(project)['plan'] == before['plan'] and service.snapshot(project)['approved']


def test_questions_survive_exact_edits_and_corrected_deterministic_findings_clear():
    from app.custom_api import embed
    from app.custom_web import plan_findings
    current = embed(proposed()).model_dump()
    current['design'] = current['design'].replace(current['design'].split('\n\nCustom API')[0], 'Python is used. POST /scale computes the quantity.')
    question = 'Should the result use two or four decimal places?'
    current['clarifications'] = [question,*plan_findings(current)]
    request = edit({'plan':current,'plan_version':1,'plan_digest':'1'*64})
    result = clarify_contract(current,request)
    assert result.clarifications == [question] and not plan_findings(result.model_dump())


def test_api_editor_rejects_active_archived_and_legacy_projects(service):
    project = create(service)
    snapshot = service.snapshot(project)
    service.queue(project)
    with pytest.raises(Conflict, match='idle'):
        service.revise_custom_contract(project, edit(snapshot))
    service.execute(snapshot['run_id'])
    service.update_project(project,UpdateProject(archived=True))
    with pytest.raises(Conflict, match='archived|Archive|archive'):
        service.revise_custom_contract(project,edit(service.snapshot(project)))
    service.provider = FixtureProvider()
    legacy,_ = service.create(CreateProject(idea='Build a pure scaling web prototype',kind='web',web_profile='custom',request_key=uid()))
    service.make_plan(service.snapshot(legacy)['run_id'])
    with pytest.raises(Conflict, match='API-v2'):
        service.revise_custom_contract(legacy,edit(snapshot))


def test_http_contract_edit_returns_fresh_approval_without_scheduling_inference(service):
    project = create(service)
    before = service.snapshot(project)
    with TestClient(create_app(service.settings,service)) as client:
        response = client.post(f'/api/projects/{project}/revise-custom-contract',json=edit(before).model_dump())
        assert response.status_code == 200 and response.json()['ai_calls'] == 0 and response.json()['needs_approval']
        assert not service.pending and service.snapshot(project)['plan_version'] == 2
