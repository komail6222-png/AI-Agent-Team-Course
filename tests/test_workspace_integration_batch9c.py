"""Offline workspace/API behavior; fixtures never execute generated code or inference."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agents import PlanningAgent
from app.main import create_app
from app.schemas import CreateProject, Finding, QualityResult
from conftest import SimulatedSandbox
from test_custom_api import APIProvider, create as custom_project
from test_planning_development_batch9b import RuntimeReviewProvider
from test_web_application import plan, spec


class CriticalSandbox(SimulatedSandbox):
    def check(self, directory):
        self.calls += 1
        return QualityResult(status='failed', executed=True, exit_code=1, backend='test-double',
                             findings=[Finding(severity='critical', message='C9-INDEPENDENT-DEFECT')],
                             log='SIMULATED failure evidence; generated code was not executed.')


def application_project(service, questions=(), conflict=False):
    service.provider = RuntimeReviewProvider()
    service.settings.local_call_limit = 100
    project, _ = service.create(CreateProject(idea='Manage related project records', kind='web',
                                              web_profile='application', request_key=uuid4().hex))
    raw = {**plan(), 'clarifications': list(questions)}
    if conflict:
        raw['requirements'] = [{'id': 'REQ-01', 'description': 'Projects require a unique name',
                                'acceptance': 'Reject duplicate names'}]
    proposed = PlanningAgent().clarify_application(raw, spec())
    original = service.planning.execute
    service.planning.execute = lambda *args: proposed
    try:
        service.make_plan(service.snapshot(project)['run_id'])
    finally:
        service.planning.execute = original
    return project


def test_planning_failure_does_not_imply_later_progress(service):
    service.provider.name = 'ollama'
    project, _ = service.create(CreateProject(idea='Manage related project records', kind='web',
                                              web_profile='application', request_key=uuid4().hex))
    service.make_plan(service.snapshot(project)['run_id'])
    snapshot = service.snapshot(project)
    assert snapshot['state'] == 'needs_review' and snapshot['plan'] is None
    assert snapshot['progress'] == {'phase': 'planning', 'completed': [], 'scope': 'none'}
    assert [a['name'] for a in snapshot['agents']] == ['Planning', 'Development', 'Quality']


def test_unanswered_plan_is_not_ready_and_clarification_eligibility_is_explicit(service):
    question = 'Which review status should the team use?'
    project = application_project(service, [question], conflict=True)
    snapshot = service.snapshot(project)
    assert snapshot['agents'][0]['status'] == 'needs_review'
    assert snapshot['progress']['phase'] == 'planning'
    questions = snapshot['clarification_review']['questions']
    assert next(q for q in questions if q['question'] == question)['reviewable'] is True
    assert [q['reviewable'] for q in questions if q['question'] != question] == [False]
    with TestClient(create_app(service.settings, service)) as client:
        response = client.post(f'/api/projects/{project}/resolve-clarifications', json={'version': 1,
            'confirms_existing_plan': True, 'answers': [{'question': question, 'answer': 'Use the status values already shown in this design.'}]})
        assert response.status_code == 200
        after = client.get(f'/api/projects/{project}').json()
        assert len(after['plan']['clarifications']) == 1 and not after['approved']
        assert client.post(f'/api/projects/{project}/build', json={}).status_code == 409


def test_backend_only_progress_does_not_claim_full_source_is_ready(service):
    project = custom_project(service)
    service.sandbox = SimulatedSandbox(['blocked'])
    run, _ = service.queue(project)
    service.execute(run)
    snapshot = service.snapshot(project)
    assert snapshot['progress'] == {'phase': 'quality', 'completed': ['planning', 'approval'], 'scope': 'backend_only'}
    assert snapshot['agents'][1]['status'] == 'partial'
    assert 'frontend pending' in snapshot['agents'][1]['output']
    assert snapshot['agents'][2]['status'] == 'blocked'


@pytest.mark.parametrize('retry_result', ['blocked', 'passed'])
def test_full_acceptance_retry_needs_no_model_allowance(service, retry_result):
    provider = APIProvider()
    service.sandbox = SimulatedSandbox(['passed', 'blocked'])
    with TestClient(create_app(service.settings, service)):
        project = custom_project(service, provider)
        run, _ = service.queue(project)
        service.execute(run)
        before = service.snapshot(project)
        assert before['state'] == 'blocked' and before['recovery']['phase'] == 'acceptance'
        service.settings.local_call_limit = 0
        service.sandbox.results = [retry_result]
        stages = list(provider.stages)
        assert service.queue(project) == (run, True)
        service.execute(run)
        after = service.snapshot(project)
        assert service.sandbox.calls == 3 and after['repairs'] == 0
        assert provider.stages == stages
        assert after['files'] == before['files']
        assert after['state'] == ('blocked' if retry_result == 'blocked' else 'needs_review')
        assert after['quality'][-1]['status'] == retry_result
        assert not any(f['attempt'] >= 100 for f in after['files'])


@pytest.mark.parametrize('damage', ['source', 'approval'])
def test_full_acceptance_retry_rejects_invalid_checkpoint_or_approval(service, damage):
    from sqlalchemy import delete
    from app.db import Approval
    project = custom_project(service)
    service.sandbox = SimulatedSandbox(['passed', 'blocked'])
    run, _ = service.queue(project)
    service.execute(run)
    if damage == 'source':
        (service.store.directory(run, 0) / 'domain.py').write_text('# changed', encoding='utf-8')
    else:
        with service.sessions.begin() as db:
            db.execute(delete(Approval).where(Approval.project_id == project))
    with pytest.raises(ValueError):
        service.queue(project)
    assert service.sandbox.calls == 2
    assert service.snapshot(project)['recovery']['retryable'] is False


@pytest.mark.parametrize('reason', ['executed_failure', 'legacy_execution_unknown', 'interrupted', 'provider_changed'])
def test_full_acceptance_retry_requires_explicit_current_infrastructure_evidence(service, reason):
    from sqlalchemy import select
    from app.db import QualityRecord, Run, Project
    project = custom_project(service)
    service.sandbox = SimulatedSandbox(['passed', 'blocked'])
    run, _ = service.queue(project)
    service.execute(run)
    with service.sessions.begin() as db:
        quality = db.scalar(select(QualityRecord).where(QualityRecord.run_id == run))
        evidence = dict(quality.result)
        if reason == 'executed_failure':
            evidence.update(status='failed', executed=True)
        elif reason == 'legacy_execution_unknown':
            evidence.pop('executed')
        elif reason == 'interrupted':
            db.get(Run, run).state = db.get(Project, project).state = 'testing'
        else:
            service.provider.name = 'mock'
        quality.result = evidence
    if reason == 'interrupted':
        service.recover()
    stages = list(getattr(service.provider, 'stages', []))
    with pytest.raises(ValueError):
        service.queue(project)
    assert service.sandbox.calls == 2 and list(getattr(service.provider, 'stages', [])) == stages
    assert service.snapshot(project)['repairs'] == 0


def test_queued_acceptance_retry_revalidates_checkpoint_before_execution(service):
    project = custom_project(service)
    service.sandbox = SimulatedSandbox(['passed', 'blocked'])
    run, _ = service.queue(project)
    service.execute(run)
    service.queue(project)
    (service.store.directory(run, 0) / 'domain.py').write_text('# changed after queue', encoding='utf-8')
    service.execute(run)
    assert service.sandbox.calls == 2
    snapshot = service.snapshot(project)
    assert snapshot['state'] == 'needs_review' and snapshot['quality'][0]['status'] == 'blocked'
