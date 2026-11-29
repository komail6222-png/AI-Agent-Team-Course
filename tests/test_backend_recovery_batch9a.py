"""Controller fixtures for source viewing and backend-only infrastructure recovery."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select
from sqlalchemy.exc import SQLAlchemyError

from app.db import Approval, Event, Run
from app.main import create_app
from app.providers import MockProvider
from app.service import Conflict
from conftest import SimulatedSandbox
from test_custom_api import APIProvider, create
from test_workflow import approved


def test_file_api_rejects_changed_source(service):
    with TestClient(create_app(service.settings, service)) as client:
        project = approved(service)
        run, _ = service.queue(project)
        service.generate(run)
        source = next(f for f in service.snapshot(project)['files'] if f['path'] == 'app.py')
        endpoint = '/api/files/' + source['id']
        assert client.get(endpoint).status_code == 200
        (service.store.directory(run, 0) / 'app.py').write_text('# altered source', encoding='utf-8')
        response = client.get(endpoint)
        assert response.status_code == 409
        assert 'integrity' in response.json()['detail'].lower()
        assert '# altered source' not in response.text


@pytest.mark.parametrize('when', ['before', 'during'])
def test_backend_integrity_failure_cannot_authorize_frontend(service, monkeypatch, when):
    provider = APIProvider()
    project = create(service, provider)
    if when == 'before':
        write = service.store.write

        def mutate(run, attempt, files):
            records = write(run, attempt, files)
            if attempt == 300:
                (service.store.directory(run, attempt) / 'domain.py').write_text('# altered', encoding='utf-8')
            return records

        monkeypatch.setattr(service.store, 'write', mutate)
    else:
        check = service.sandbox.check

        def mutate(directory):
            result = check(directory)
            (directory / 'domain.py').write_text('# altered', encoding='utf-8')
            return result

        monkeypatch.setattr(service.sandbox, 'check', mutate)
    run, _ = service.queue(project)
    service.execute(run)
    snapshot = service.snapshot(project)
    assert snapshot['state'] == 'needs_review'
    assert service.sandbox.calls == (0 if when == 'before' else 1)
    assert not any(path and path.startswith('static/') for stage, path in provider.stages)
    assert snapshot['backend_quality'] == []


def test_blocked_backend_resumes_same_checkpoint_then_completes(service):
    provider = APIProvider()
    service.sandbox = SimulatedSandbox(['blocked', 'passed', 'passed'])
    # TestClient starts recovery only before this run exists.
    with TestClient(create_app(service.settings, service)) as client:
        project = create(service, provider)
        run, _ = service.queue(project)
        service.execute(run)
        before = service.snapshot(project)
        assert before['state'] == 'blocked'
        assert before['recovery']['phase'] == 'backend'
        assert before['recovery']['retryable'] is True
        assert not before['files'] and not before['quality']
        checkpoint = before['backend_quality'][0]['files']
        stages = list(provider.stages)

        def guard(stage, context):
            if stage == 'custom_source' and context['target_file'].startswith('static/'):
                assert service.sandbox.calls == 2
                assert service.snapshot(project)['backend_quality'][-1]['status'] == 'passed'

        provider.guard = guard
        response = client.post(f'/api/projects/{project}/build', json={})
        assert response.status_code == 200
        from test_api import wait
        after = wait(client, project, {'completed', 'needs_review', 'blocked'})
        assert after['state'] == 'completed', after['error']
        assert after['repairs'] == 0
        assert [q['status'] for q in after['backend_quality']] == ['blocked', 'passed']
        assert after['backend_quality'][-1]['files'] == checkpoint
        added = provider.stages[len(stages):]
        assert not any(stage == 'custom_backend_tests' or path == 'domain.py' for stage, path in added)
        assert service.sandbox.calls == 3
        assert after['quality'][0]['status'] == 'passed'
        assert after['quality'][0]['browser_executed'] is False
        assert after['browser_source_review']['reviewed'] is False
        assert client.get(f'/api/projects/{project}/download').status_code == 200


def test_repeated_infrastructure_block_does_not_infer_or_spend_repairs(service):
    provider = APIProvider()
    project = create(service, provider)
    service.sandbox = SimulatedSandbox(['blocked'])
    run, _ = service.queue(project)
    service.execute(run)
    before = service.snapshot(project)
    assert before['state'] == 'blocked'
    stages = list(provider.stages)
    service.settings.local_call_limit = 0
    service.queue(project)  # Pure retest needs no model allowance.
    service.execute(run)
    after = service.snapshot(project)
    assert after['state'] == 'blocked'
    assert after['repairs'] == 0
    assert provider.stages == stages
    assert len(after['backend_quality']) == 2
    assert after['backend_quality'][0]['files'] == after['backend_quality'][1]['files']


@pytest.mark.parametrize(('outcome', 'allowance', 'state'), [
    ('passed', 100, 'completed'),
    ('failed', 100, 'needs_review'),
    ('passed', 0, 'needs_review'),
])
def test_final_backend_repair_can_be_retested_after_docker_block(service, outcome, allowance, state):
    provider = APIProvider()
    project = create(service, provider)
    service.sandbox = SimulatedSandbox(['failed', 'failed', 'blocked', outcome, 'passed'])
    run, _ = service.queue(project)
    service.execute(run)
    before = service.snapshot(project)
    assert before['state'] == 'blocked' and before['repairs'] == 2
    assert before['recovery']['retryable'] is True
    checkpoint = before['backend_quality'][-1]['files']
    stages = list(provider.stages)

    service.settings.local_call_limit = allowance
    assert service.queue(project) == (run, True)
    service.execute(run)
    after = service.snapshot(project)
    assert after['state'] == state, after['error']
    assert after['repairs'] == 2
    assert after['backend_quality'][-1]['status'] == outcome
    assert after['backend_quality'][-1]['files'] == checkpoint
    if state == 'completed':
        assert service.sandbox.calls == 5 and after['delivery_ready']
        assert not any(stage == 'custom_backend_tests' or path == 'domain.py' for stage, path in provider.stages[len(stages):])
    else:
        assert service.sandbox.calls == 4 and provider.stages == stages
        assert not after['files'] and not after['delivery_ready']
        assert after['frontend_recovery']['retryable'] == (outcome == 'passed')


@pytest.mark.parametrize('reason', [
    'approval', 'changed', 'extra', 'wrong_attempt', 'interrupted', 'executed_failure', 'legacy', 'wrong_digest'
])
def test_unsafe_backend_recovery_is_rejected_without_execution_or_inference(service, reason):
    provider = APIProvider()
    project = create(service, provider)
    service.sandbox = SimulatedSandbox(['blocked'])
    run, _ = service.queue(project)
    service.execute(run)
    stages = list(provider.stages)
    if reason in {'changed', 'extra'}:
        path = 'domain.py' if reason == 'changed' else 'tests/test_extra.py'
        (service.store.directory(run, 300) / path).write_text('# unrecorded change', encoding='utf-8')
    elif reason == 'interrupted':
        with service.sessions.begin() as db:
            db.get(Run, run).state = 'testing'
        service.recover()
    else:
        with service.sessions.begin() as db:
            if reason == 'approval':
                db.execute(delete(Approval).where(Approval.project_id == project, Approval.stage == 'design'))
            elif reason == 'wrong_attempt':
                db.get(Run, run).repairs = 2
            else:
                row = next(e for e in db.scalars(select(Event).where(Event.run_id == run)) if 'backend_quality' in e.output)
                check = dict(row.output['backend_quality'])
                if reason == 'executed_failure':
                    check.update(status='failed', executed=True)
                elif reason == 'legacy':
                    check.pop('retryable_backend')
                else:
                    check['plan_digest'] = '0' * 64
                row.output = {'backend_quality': check}
    with pytest.raises(ValueError):
        service.queue(project)
    assert service.sandbox.calls == 1
    assert provider.stages == stages
    snapshot = service.snapshot(project)
    if snapshot['state'] == 'blocked':
        assert snapshot['recovery']['retryable'] is False


@pytest.mark.parametrize('damage', ['approval', 'changed', 'provider'])
def test_queued_backend_retry_revalidates_before_execution(service, damage):
    provider = APIProvider()
    project = create(service, provider)
    service.sandbox = SimulatedSandbox(['blocked'])
    run, _ = service.queue(project)
    service.execute(run)
    stages = list(provider.stages)
    assert service.queue(project) == (run, True)
    assert service.queue(project) == (run, False)
    if damage == 'approval':
        with service.sessions.begin() as db:
            db.execute(delete(Approval).where(Approval.project_id == project))
    elif damage == 'changed':
        (service.store.directory(run, 300) / 'domain.py').write_text('# changed after queuing', encoding='utf-8')
    else:
        service.provider = MockProvider()
    service.execute(run)
    assert service.snapshot(project)['state'] == 'needs_review'
    assert service.sandbox.calls == 1
    assert provider.stages == stages


def test_block_on_repair_resumes_backend_instead_of_old_full_source(service):
    provider = APIProvider()
    project = create(service, provider)
    service.sandbox = SimulatedSandbox(['passed', 'failed', 'blocked', 'passed', 'passed'])
    run, _ = service.queue(project)
    service.execute(run)
    before = service.snapshot(project)
    assert before['state'] == 'blocked' and before['repairs'] == 1
    assert {f['attempt'] for f in before['files']} == {0}
    stages = list(provider.stages)
    service.queue(project)
    service.execute(run)
    after = service.snapshot(project)
    assert after['state'] == 'completed', after['error']
    assert after['repairs'] == 1
    assert [(q['attempt'], q['status']) for q in after['backend_quality']] == [(0, 'passed'), (1, 'blocked'), (1, 'passed')]
    assert [q['status'] for q in after['quality']] == ['failed', 'passed']
    assert not any(stage == 'custom_backend_tests' or path == 'domain.py' for stage, path in provider.stages[len(stages):])
    assert after['backend_quality'][-1]['files'] == before['backend_quality'][-1]['files']


def test_failed_retest_uses_development_repair_not_same_source_retry(service, monkeypatch):
    provider = APIProvider()
    project = create(service, provider)
    service.sandbox = SimulatedSandbox(['blocked', 'failed', 'passed', 'passed'])
    checked = []
    check = service.sandbox.check

    def record(directory):
        checked.append(directory.name)
        return check(directory)

    monkeypatch.setattr(service.sandbox, 'check', record)
    run, _ = service.queue(project)
    service.execute(run)
    service.queue(project)
    service.execute(run)
    after = service.snapshot(project)
    assert after['state'] == 'completed', after['error']
    assert after['repairs'] == 1
    assert checked == ['300', '300', '301', '1']
    assert sum(path == 'domain.py' for stage, path in provider.stages) == 2
    assert sum(stage == 'custom_backend_tests' for stage, path in provider.stages) == 1


def test_backend_evidence_save_failure_is_not_retryable_infrastructure_block(service):
    provider = APIProvider()
    project = create(service, provider)
    service.sandbox = SimulatedSandbox(['blocked'])

    def fail_backend_event(mapper, connection, target):
        if 'backend_quality' in target.output:
            raise SQLAlchemyError('Injected backend evidence transaction failure')

    event.listen(Event, 'after_insert', fail_backend_event)
    run, _ = service.queue(project)
    try:
        service.execute(run)
    finally:
        event.remove(Event, 'after_insert', fail_backend_event)
    snapshot = service.snapshot(project)
    assert snapshot['state'] == 'needs_review'
    assert snapshot['backend_quality'] == [] and snapshot['recovery'] is None
    with pytest.raises(Conflict):
        service.queue(project)
