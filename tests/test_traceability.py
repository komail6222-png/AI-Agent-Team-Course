import io
import json
import os
import zipfile

import pytest
from pydantic import ValidationError

from app.artifacts import ArtifactStore, validate_code
from app.config import Settings
from app.db import uid
from app.providers import ProviderError
from app.sandbox import DockerSandbox
from app.schemas import ApprovePlan, CreateProject
from app.traceability import traceability_report, trace_validation_feedback
from app.web_application import ApplicationSpec, SPEC_MARKER, application_design_schema, compile_application
from test_web_application import plan, spec


def traced_spec():
    return ApplicationSpec.model_validate({**spec().model_dump(), 'traces': [
        {'requirement_id': 'REQ-01', 'targets': [
            {'capability': 'relationships', 'entity': 'records', 'fields': ['resource']},
            {'capability': 'filter', 'entity': 'records', 'fields': ['status']},
            {'capability': 'crud', 'entity': 'resources'},
        ]}
    ]})


@pytest.mark.parametrize('target', [
    {'capability': 'sort', 'entity': 'resources', 'fields': ['status']},
    {'capability': 'filter', 'entity': 'resources', 'fields': ['price']},
    {'capability': 'filter', 'entity': 'resources', 'fields': ['name']},
    {'capability': 'filter', 'entity': 'records', 'fields': []},
    {'capability': 'relationships', 'entity': 'records', 'fields': ['title']},
    {'capability': 'uniqueness', 'entity': 'records', 'fields': ['resource', 'status']},
    {'capability': 'crud', 'entity': 'missing'},
    {'capability': 'download', 'entity': 'resources'},
    {'capability': 'sort', 'entity': 'records', 'fields': ['title', 'title']},
    {'capability': 'unsupported'},
])
def test_invalid_cross_collection_or_unsupported_capabilities_fail_closed(target):
    data = traced_spec().model_dump()
    data['traces'][0]['targets'] = [target]
    with pytest.raises(ValidationError):
        ApplicationSpec.model_validate(data)


def test_trace_ids_cover_exactly_the_requirements_and_correct_unique_rules_are_supported():
    data = traced_spec().model_dump()
    for traces in [[], data['traces'] * 2, [{'requirement_id': 'REQ-99', 'targets': [{'capability': 'tests'}]}]]:
        with pytest.raises(ValidationError):
            ApplicationSpec.model_validate({**data, 'traces': traces})
    calendar = spec('calendar').model_dump()
    calendar['traces'] = [{'requirement_id': 'REQ-01', 'targets': [
        {'capability': 'uniqueness', 'entity': 'records', 'fields': ['day', 'resource']}]}]
    ApplicationSpec.model_validate(calendar)
    calendar['unsupported_requirements'] = ['REQ-01']
    calendar['traces'][0]['targets'] = [{'capability': 'unsupported'}]
    blocked = ApplicationSpec.model_validate(calendar)
    with pytest.raises(ValueError, match='Unsupported'):
        compile_application(blocked, plan())


def test_mapping_is_immutable_exported_and_legacy_source_is_unchanged():
    value = traced_spec()
    approved = {**plan(), 'design': plan()['design'] + SPEC_MARKER + value.model_dump_json(exclude_defaults=True)}
    code = compile_application(value, approved)
    validate_code(code, {'REQ-01'})
    files = {file.path: file.content for file in code.files}
    report = json.loads(files['REQUIREMENT_TRACEABILITY.json'])
    assert report == traceability_report(value) and report['status'] == 'structurally_validated'
    assert report['requirements'][0]['targets'][1]['verification_target'] == 'browser journey'
    assert report['requirements'][0]['targets'][0]['verification_target'] == 'tests/test_app.py'
    changed = value.model_dump()
    changed['traces'][0]['targets'][1]['fields'] = ['resource']
    with pytest.raises(ValueError, match='approved'):
        compile_application(ApplicationSpec.model_validate(changed), approved)
    legacy = {file.path: file.content for file in compile_application(spec(), plan()).files}
    for path in ['app.py', 'tests/test_app.py', 'static/app.js', 'static/style.css', 'static/index.html']:
        assert files[path] == legacy[path]
    assert 'traces' not in json.loads(legacy['APPLICATION_SPEC.json'])
    assert traceability_report(spec())['status'] == 'not_recorded'
    with pytest.raises(ValidationError):
        application_design_schema(plan(), with_traces=True).model_validate(spec().model_dump())


def test_arbitrary_validation_input_is_never_forwarded_as_retry_feedback():
    data = traced_spec().model_dump()
    data['theme'] = 'PRIVATE_RESPONSE_SENTINEL'
    with pytest.raises(ValidationError) as caught:
        ApplicationSpec.model_validate(data)
    assert trace_validation_feedback(caught.value) == []


def test_bounded_schema_retry_gets_safe_actionable_feedback_and_retains_usage(service):
    captured = []

    class LocalDouble:
        name, model = 'ollama', 'controller-test-double'

        def complete(self, stage, schema, context, system):
            captured.append(context)
            data = traced_spec().model_dump()
            if len(captured) == 1:
                data['traces'][0]['targets'][0]['fields'] = ['not_a_field_PRIVATE_RESPONSE_TEXT']
            return json.dumps(data), 17

    service.provider = LocalDouble()
    service.settings.local_call_limit = 2
    identity, _ = service.create(CreateProject(idea='Build an organized project workspace', kind='web', web_profile='application', request_key='trace-feedback-fixture'))
    call = service._call(identity)
    result = call('Planning', 'application_design', ApplicationSpec, {'build_strategy': 'application'}, 'Return the specification.')
    assert result == traced_spec()
    assert 'validation_feedback' not in captured[0]
    assert captured[1]['validation_feedback'] == ['Trace fields must belong to their target collection']
    assert 'PRIVATE_RESPONSE_TEXT' not in json.dumps(captured[1])
    calls = service.snapshot(identity)['calls']
    assert [item['outcome'] for item in calls] == ['failed', 'validated'] and all(item['tokens'] == 17 for item in calls)
    with pytest.raises(ProviderError, match='limit'):
        call('Planning', 'application_design', ApplicationSpec, {}, 'Return JSON.')


def test_detailed_trace_and_evidence_reach_download_after_approval(service):
    from test_web_application import application_project
    identity = application_project(service)
    service.settings.local_call_limit = 1  # One documentation call to the explicit provider test double.
    from app.web_application import ReviseApplicationContract
    service.revise_application_contract(identity, ReviseApplicationContract(version=1, specification=traced_spec()))
    current = service.snapshot(identity)
    assert not current['approved'] and not current['files']
    service.approve(identity, ApprovePlan(version=2, digest=current['plan_digest'], requirements_approved=True, design_approved=True))
    # The controller fixture's Development handoff uses the real reviewed compiler.
    service.development.execute = lambda call, context: compile_application(traced_spec(), context['plan'])
    run_id, _ = service.queue(identity)
    service.execute(run_id)
    assert service.snapshot(identity)['state'] == 'completed', service.snapshot(identity)['error']
    with zipfile.ZipFile(io.BytesIO(service.download(identity))) as archive:
        assert json.loads(archive.read('REQUIREMENT_TRACEABILITY.json'))['requirements'][0]['requirement_id'] == 'REQ-01'


def test_explicit_architecture_correction_is_versioned_and_cannot_smuggle_another_contract(service):
    from test_web_application import application_project
    from app.web_application import ReviseApplicationContract
    identity = application_project(service)
    before = service.snapshot(identity)
    narrative = 'Reviewed WSGI backend stores JSON in the isolated writable directory; browser localStorage is not used.'
    service.revise_application_contract(identity, ReviseApplicationContract(version=1, specification=traced_spec(), design_narrative=narrative))
    after = service.snapshot(identity)
    assert after['plan']['design'].split(SPEC_MARKER)[0] == narrative
    assert after['plan_version'] == 2 and not after['approved'] and not after['calls'] and not after['files']
    assert service.snapshot(identity, before['run_id'])['plan'] == before['plan']
    with pytest.raises(ValueError, match='another application contract'):
        service.revise_application_contract(identity, ReviseApplicationContract(version=2, specification=traced_spec(), design_narrative=narrative + SPEC_MARKER + '{}'))
    assert service.snapshot(identity)['plan_version'] == 2


@pytest.mark.docker
def test_traced_application_runs_real_isolated_acceptance(tmp_path):
    if os.environ.get('RUN_DOCKER_TESTS') != '1':
        pytest.skip('Actual sandbox execution not enabled')
    sandbox = DockerSandbox(Settings())
    ready, message = sandbox.readiness()
    assert ready, message
    store, run_id = ArtifactStore(tmp_path / 'generated'), uid()
    store.write(run_id, 0, compile_application(traced_spec(), plan()).files)
    result = sandbox.check(store.directory(run_id, 0))
    assert result.executed and result.status == 'passed', result.log
