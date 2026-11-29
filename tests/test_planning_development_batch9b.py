"""Offline regressions for Planning decisions and runtime-assisted Development handoffs."""

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agents import PlanningAgent
from app.brief_contract import requested_context
from app.db import PlanRecord, QualityRecord
from app.main import create_app
from app.plan_review import PlanReview
from app.providers import MockProvider, ProviderError
from app.schemas import ApprovePlan, CreateProject, Plan, RunReference
from app.service import Conflict
from app.web_application import ApplicationSpec, ReviseApplicationContract, approved_application_spec, application_design_schema
from conftest import SimulatedSandbox
from test_web_application import application_project, plan, spec


def test_terminal_store_failure_stops_without_correction_or_fallback():
    calls = []
    failure = ProviderError('Terminal quota failure', retryable=False)

    def call(*args):
        calls.append(args[1])
        raise failure

    with pytest.raises(ProviderError, match='Terminal quota failure'):
        PlanningAgent().execute(call, {'build_strategy': 'storefront', 'idea': 'Build a clothing store for shirts'})
    assert calls == ['store_catalogue']


def test_disabled_allowance_cannot_return_starter_store_plan(service):
    service.provider.name = 'ollama'  # Still the deterministic mock object; no actual inference.
    project, _ = service.create(CreateProject(idea='Build a clothing store for shirts', kind='web',
                                              web_profile='storefront', request_key='batch9b-store-limit'))
    service.make_plan(service.snapshot(project)['run_id'])
    snapshot = service.snapshot(project)
    assert snapshot['state'] == 'needs_review'
    assert snapshot['plan'] is None and snapshot['calls'] == []
    assert 'attempt limit' in snapshot['error']


def test_design_and_review_receive_bounded_previous_contract_context():
    previous = PlanningAgent().clarify_application(plan(), spec()).model_dump()
    original = deepcopy(previous)
    history = [{'version': i, 'feedback': f'Preserve decisions from version {i}'} for i in range(1, 7)]
    captured = {}

    def call(agent, stage, schema, context, prompt):
        captured[stage] = deepcopy(context)
        if schema is Plan:
            return Plan.model_validate(previous)
        if schema is PlanReview:
            return PlanReview(ready=True)
        return spec()

    PlanningAgent().execute(call, {'build_strategy': 'application', 'idea': 'Manage related records',
        'feedback': 'Change the title only', 'previous_plan': previous, 'revision_history': history})
    for stage in ('application_design', 'planning_review'):
        assert captured[stage]['previous_plan'] == previous
        assert captured[stage]['revision_history'] == history[-3:]
    assert previous == original


def test_title_only_revision_retains_latest_theme_and_choice_decisions():
    raw = spec().model_dump()
    raw['theme'] = 'teal'
    raw['entities'][1]['fields'][-1]['choices'] = ['Queued', 'Done']
    contract = ApplicationSpec.model_validate(raw)
    previous = PlanningAgent().clarify_application(plan(), contract).model_dump()

    def call(agent, stage, schema, context, prompt):
        if schema is Plan:
            return Plan.model_validate({**plan(), 'title': 'Renamed project workspace'})
        if schema is PlanReview:
            return PlanReview(ready=True)
        assert schema.model_fields['theme'].annotation.__args__ == ('teal',)
        return contract

    result = PlanningAgent().execute(call, {'build_strategy': 'application',
        'idea': 'Manage related records with a violet theme and status choices (Backlog, Done)',
        'feedback': 'Change the title only', 'previous_plan': previous,
        'revision_history': [{'version': 2, 'feedback': 'Use a teal theme and status choices (Queued, Done)'}]})
    assert approved_application_spec(result.model_dump()) == contract
    assert result.title == 'Renamed project workspace'


def test_revision_cannot_silently_drop_previous_unresolved_question():
    question = 'Which review status should the team use?'
    previous = PlanningAgent().clarify_application({**plan(), 'clarifications': [question]}, spec()).model_dump()

    def call(agent, stage, schema, context, prompt):
        if schema is Plan:
            return Plan.model_validate(plan())  # Model omits the unanswered prior question.
        if schema is PlanReview:
            return PlanReview(ready=True)
        return spec()

    result = PlanningAgent().execute(call, {'build_strategy': 'application', 'idea': 'Manage related records',
        'feedback': 'Change the title only', 'previous_plan': previous})
    assert result.clarifications == [question]


def test_carried_question_can_be_resolved_only_with_current_explicit_evidence():
    question = 'Which review status should the team use?'
    answer = 'Use the existing Backlog and Done statuses.'
    previous = PlanningAgent().clarify_application({**plan(), 'clarifications': [question]}, spec()).model_dump()

    def call(agent, stage, schema, context, prompt):
        if schema is Plan:
            return Plan.model_validate(plan())
        if schema is PlanReview:
            assert context['pending_questions'] == [question]
            return PlanReview(ready=True, resolved_questions=[{'question_index': 0, 'answer_quote': answer}])
        return spec()

    result = PlanningAgent().execute(call, {'build_strategy': 'application', 'idea': 'Manage related records',
        'feedback': answer, 'previous_plan': previous})
    assert result.clarifications == []
    assert previous['clarifications'] == [question]


def test_latest_explicit_visual_override_does_not_erase_conflicts():
    from app.presentation import Presentation
    prior = spec().model_copy(update={'theme': 'teal', 'presentation': Presentation(
        style='service', typography='humanist', density='compact', rationale='Readable tools for the team workflow.')})
    requested = requested_context(plan(), 'Use a violet theme and serif typography',
                                  'amber theme with geometric typography', prior)
    schema = application_design_schema(requested)
    assert schema.model_fields['theme'].annotation.__args__ == ('amber',)
    visual = schema.model_fields['presentation'].annotation
    assert visual.model_fields['typography'].annotation.__args__ == ('geometric',)
    assert visual.model_fields['density'].annotation.__args__ == ('compact',)
    with pytest.raises(ValueError, match='Conflicting explicit presentation'):
        application_design_schema(requested_context(plan(), 'Use a violet theme',
            'Use serif typography and geometric typography', prior))


def test_contract_edit_removes_only_resolved_owned_findings():
    material = 'Which review status should the team use?'
    requirement = {'id': 'REQ-01', 'description': 'Projects require a unique name', 'acceptance': 'Reject duplicate names'}
    blocked = PlanningAgent().clarify_application({**plan(), 'requirements': [requirement], 'clarifications': [material]}, spec())
    raw = spec().model_dump()
    raw['entities'][0]['unique_together'] = [['name']]
    corrected = PlanningAgent().clarify_application(blocked.model_dump(), ApplicationSpec.model_validate(raw))
    assert corrected.clarifications == [material]
    assert len(blocked.clarifications) == 2  # Historical plan stays unchanged.


def test_corrected_contract_requires_fresh_approval_and_can_proceed(service):
    project = application_project(service)
    with service.sessions.begin() as db:
        record = db.scalar(select(PlanRecord).where(PlanRecord.project_id == project))
        requirement = {'id': 'REQ-01', 'description': 'Projects require a unique name', 'acceptance': 'Reject duplicate names'}
        blocked = PlanningAgent().clarify_application({**record.output, 'requirements': [requirement]}, spec())
        record.output, record.digest = blocked.model_dump(), blocked.digest()
    before = service.snapshot(project)
    raw = spec().model_dump()
    raw['entities'][0]['unique_together'] = [['name']]
    service.revise_application_contract(project, ReviseApplicationContract(version=1, specification=ApplicationSpec.model_validate(raw)))
    after = service.snapshot(project)
    assert after['plan']['clarifications'] == []
    assert after['plan_version'] == 2 and not after['approved']
    assert service.snapshot(project, before['run_id'])['plan'] == before['plan']
    with pytest.raises(Conflict):
        service.queue(project)
    service.approve(project, ApprovePlan(version=2, digest=after['plan_digest'], requirements_approved=True, design_approved=True))
    assert service.queue(project)[1] is True


class RuntimeReviewProvider(MockProvider):
    name = 'ollama'

    def complete(self, stage, schema, context, system):
        if stage == 'application_build_review':
            return {'ready': True, 'requirement_ids': ['REQ-01'], 'blockers': []}, 0
        return super().complete(stage, schema, context, system)


def application_waiting_for_guides(service):
    service.provider = RuntimeReviewProvider()
    project = application_project(service)
    approved = service.snapshot(project)
    service.approve(project, ApprovePlan(version=1, digest=approved['plan_digest'],
                                      requirements_approved=True, design_approved=True))
    service.settings.local_call_limit = 1
    run, _ = service.queue(project)
    service.execute(run)
    stalled = service.snapshot(project)
    assert stalled['state'] == 'needs_review' and stalled['quality'][-1]['status'] == 'passed'
    assert 'attempt limit' in stalled['error'] and not stalled['delivery_ready']
    checkpoint = RunReference(run_id=run, version=1, digest=stalled['plan_digest'])
    return project, stalled, checkpoint


def test_reviewed_application_guides_recover_at_zero_allowance(service):
    from test_api import wait

    project, stalled, checkpoint = application_waiting_for_guides(service)
    with TestClient(create_app(service.settings, service)) as client:
        route = f'/api/projects/{project}/resume-documentation'
        assert client.post(route, json={'use_reviewed_guides': True}).status_code == 409
        response = client.post(route, json={'use_reviewed_guides': True, 'checkpoint': checkpoint.model_dump()})
        assert response.status_code == 200
        done = wait(client, project, {'completed', 'needs_review'})
        assert done['state'] == 'completed' and done['delivery_ready'], done['error']
        assert done['run_id'] == stalled['run_id'] and done['plan_digest'] == stalled['plan_digest']
        assert done['calls'] == stalled['calls'] and done['quality'] == stalled['quality']
        assert [file for file in done['files'] if file['attempt'] == 0] == stalled['files']
        assert service.sandbox.calls == 1
        provenance = next(event['guide_provenance'] for event in done['events'] if 'guide_provenance' in event)
        assert provenance['method'] == 'reviewed_application' and provenance['model_calls'] == 0
        assert client.get(f'/api/projects/{project}/download').status_code == 200


def test_reviewed_recovery_requires_original_test_manifest(service):
    project, stalled, checkpoint = application_waiting_for_guides(service)
    with service.sessions.begin() as db:
        quality = db.scalar(select(QualityRecord).where(QualityRecord.run_id == stalled['run_id']))
        quality.result = {**quality.result, 'defect_report': {**quality.result['defect_report'], 'artifacts': []}}
    with pytest.raises(Conflict, match='tested file hashes'):
        service.queue_documentation(project, checkpoint=checkpoint, use_reviewed_guides=True)
    assert service.snapshot(project)['documentation_recoveries_remaining'] == 2


def test_reviewed_recovery_stops_if_tested_source_changes_after_queueing(service):
    project, stalled, checkpoint = application_waiting_for_guides(service)
    run = service.queue_documentation(project, checkpoint=checkpoint, use_reviewed_guides=True)
    (service.store.directory(run, 0) / 'app.py').write_text('# changed fixture source', encoding='utf-8')
    service._job(run, False, documentation=True)
    failed = service.snapshot(project)
    assert failed['state'] == 'needs_review' and 'integrity' in failed['error']
    assert failed['calls'] == stalled['calls'] and failed['guide_attempt'] is None
    assert not failed['delivery_ready'] and not any('guide_provenance' in event for event in failed['events'])


class RevisionFixtureProvider(RuntimeReviewProvider):
    """Deterministic model-shaped responses; no HTTP or inference."""

    def __init__(self):
        self.theme, self.statuses, self.title = 'violet', ['Backlog', 'Done'], 'Project workspace'
        self.contexts = []

    def complete(self, stage, schema, context, system):
        self.contexts.append((stage, deepcopy(context)))
        if stage == 'planning':
            return {**plan(), 'title': self.title}, 0
        if stage in {'application_design', 'application_design_correction'}:
            raw = spec().model_dump()
            raw.update(theme=self.theme, title=self.title, traces=[{'requirement_id': 'REQ-01', 'targets': [
                {'capability': 'crud', 'entity': 'resources'}, {'capability': 'crud', 'entity': 'records'}]}],
                experience={'mode': 'workspace', 'audience': 'A small project team',
                    'primary_goal': 'Keep project records organized and track their status.',
                    'home_label': 'Overview', 'primary_entity': 'records', 'primary_label': 'Open records',
                    'entities': [{'key': key, 'singular': 'Project item', 'create_label': 'Add an item',
                                  'empty_title': 'No items yet', 'empty_body': 'Add the first item to get started.'}
                                 for key in ('resources', 'records')]})
            raw['entities'][1]['fields'][-1]['choices'] = list(self.statuses)
            return raw, 0
        if stage == 'planning_review':
            return {'ready': True}, 0
        return super().complete(stage, schema, context, system)


def test_api_successive_revisions_preserve_decisions_and_gate_runtime_failure(service):
    from test_api import wait
    provider = RevisionFixtureProvider()
    service.provider = provider
    service.settings.local_call_limit = 100
    with TestClient(create_app(service.settings, service)) as client:
        response = client.post('/api/projects', json={'idea': 'Manage related records with a violet theme and status choices (Backlog, Done)',
            'kind': 'web', 'web_profile': 'application', 'request_key': 'batch9b-api-revision'})
        assert response.status_code == 201
        project = response.json()['id']
        first = wait(client, project, {'awaiting_approval', 'needs_review'})
        assert first['state'] == 'awaiting_approval', first['error']
        first_approval = dict(version=1, digest=first['plan_digest'], requirements_approved=True, design_approved=True)
        assert client.post(f'/api/projects/{project}/approve', json=first_approval).status_code == 200
        provider.theme, provider.statuses = 'teal', ['Queued', 'Done']
        assert client.post(f'/api/projects/{project}/revise', json={'version': 1,
            'feedback': 'Use a teal theme and status choices (Queued, Done)'}).status_code == 200
        second = wait(client, project, {'awaiting_approval', 'needs_review'})
        assert second['state'] == 'awaiting_approval', second['error']
        assert not second['approved']
        provider.title = 'Renamed project workspace'
        assert client.post(f'/api/projects/{project}/revise', json={'version': 2, 'feedback': 'Change the title only'}).status_code == 200
        third = wait(client, project, {'awaiting_approval', 'needs_review'})
        assert third['state'] == 'awaiting_approval', third['error']
        prior = approved_application_spec(second['plan'])
        latest = approved_application_spec(third['plan'])
        assert latest.theme == 'teal' and latest.entities == prior.entities
        assert latest.title == provider.title
        for stage, context in provider.contexts[-3:]:
            if stage in {'application_design', 'planning_review'}:
                assert context['previous_plan'] == second['plan']
                assert len(context['revision_history']) <= 3
        assert client.post(f'/api/projects/{project}/approve', json=first_approval).status_code == 409
        assert client.post(f'/api/projects/{project}/build', json={}).status_code == 409
        assert client.post(f'/api/projects/{project}/approve', json=dict(version=3, digest=third['plan_digest'],
            requirements_approved=True, design_approved=True)).status_code == 200
        service.sandbox = SimulatedSandbox(['failed'])
        assert client.post(f'/api/projects/{project}/build', json={}).status_code == 200
        final = wait(client, project, {'needs_review', 'completed'})
        assert final['state'] == 'needs_review' and final['repairs'] == 0
        assert 'reviewed runtime' in final['error'].lower()
        assert service.sandbox.calls == 1
        assert {f['attempt'] for f in final['files']} == {0}
        assert final['quality'][0]['status'] == 'failed'
        assert client.get(f'/api/projects/{project}?run_id={first["run_id"]}').json()['plan'] == first['plan']


def test_runtime_infrastructure_block_remains_retryable_without_repair(service):
    service.provider = RuntimeReviewProvider()
    service.settings.local_call_limit = 100
    service.sandbox = SimulatedSandbox(['blocked', 'passed'])
    project = application_project(service)
    snapshot = service.snapshot(project)
    service.approve(project, ApprovePlan(version=1, digest=snapshot['plan_digest'], requirements_approved=True, design_approved=True))
    run, _ = service.queue(project)
    service.execute(run)
    assert service.snapshot(project)['state'] == 'blocked'
    service.queue(project)
    service.execute(run)
    after = service.snapshot(project)
    assert after['state'] == 'completed', after['error']
    assert after['repairs'] == 0 and service.sandbox.calls == 2
    assert len([c for c in after['calls'] if c['agent'] == 'Development']) == 1


def test_runtime_assisted_failure_stops_identical_repair_loop(service):
    service.provider = RuntimeReviewProvider()
    service.settings.local_call_limit = 100
    service.sandbox = SimulatedSandbox(['failed'])
    project = application_project(service)
    snapshot = service.snapshot(project)
    service.approve(project, ApprovePlan(version=1, digest=snapshot['plan_digest'], requirements_approved=True, design_approved=True))
    run, _ = service.queue(project)
    service.execute(run)
    after = service.snapshot(project)
    assert after['state'] == 'needs_review'
    assert after['repairs'] == 0 and service.sandbox.calls == 1
    assert len([c for c in after['calls'] if c['agent'] == 'Development']) == 1
    assert {f['attempt'] for f in after['files']} == {0}
    assert after['quality'][0]['status'] == 'failed'
    assert 'reviewed runtime' in after['error'].lower()
