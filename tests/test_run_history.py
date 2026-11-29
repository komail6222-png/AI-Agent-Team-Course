import io
import json
import zipfile

from fastapi.testclient import TestClient

from app.main import create_app
from app.db import Event
from app.schemas import CreateProject, ListBrowserEvidence, RevisePlan
from test_custom_api import create as create_custom
from test_workflow import approved


def test_history_retains_plan_checks_files_guides_without_authorizing_new_version(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    original = service.snapshot(project_id)
    new_id = service.revise(project_id, RevisePlan(version=1, feedback="Clarify the revised plan"))
    service.make_plan(new_id)

    with TestClient(create_app(service.settings, service)) as client:
        latest = client.get(f"/api/projects/{project_id}").json()
        old = client.get(f"/api/projects/{project_id}", params={"run_id": run_id}).json()
        assert latest["plan_version"] == 2 and latest["is_current"] and not latest["approved"]
        assert old["plan_version"] == 1 and not old["is_current"] and old["state"] == "superseded"
        assert old["plan"] == original["plan"] and old["approved"]
        assert old["files"] == original["files"] and old["quality"] == original["quality"]
        assert old["events"] == original["events"]
        assert all("Revision requested" not in e["message"] for e in old["events"])
        assert client.post(f"/api/projects/{project_id}/build", json={}).status_code == 409
        assert client.post(
            f"/api/projects/{project_id}/approve",
            json={"version": 1, "digest": old["plan_digest"],
                  "requirements_approved": True, "design_approved": True},
        ).status_code == 409
        response = client.get(f"/api/projects/{project_id}/download", params={"run_id": run_id})
        assert response.status_code == 200 and run_id in response.headers["content-disposition"]
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("USER_GUIDE.md")
            assert json.loads(archive.read("APPROVED_PLAN.json")) == original["plan"]
            status = json.loads(archive.read("WORKFLOW_STATUS.json"))
            assert status["state"] == "superseded" and status["plan_version"] == 1


def test_history_rejects_missing_or_other_project_run(service):
    project_id = approved(service)
    other, _ = service.create(CreateProject(
        idea="A separate task tracker", kind="web", request_key="other-history-project",
    ))
    other_run = service.snapshot(other)["run_id"]
    with TestClient(create_app(service.settings, service)) as client:
        for run_id in ["missing-run", other_run]:
            assert client.get(f"/api/projects/{project_id}", params={"run_id": run_id}).status_code == 404
            assert client.get(
                f"/api/projects/{project_id}/download", params={"run_id": run_id}
            ).status_code == 404


def test_superseded_unbuilt_plan_cannot_download_or_claim_checks(service):
    project_id = approved(service)
    run_id = service.snapshot(project_id)["run_id"]
    next_id = service.revise(project_id, RevisePlan(version=1, feedback="Make a fresh plan version"))
    service.make_plan(next_id)
    with TestClient(create_app(service.settings, service)) as client:
        old = client.get(f"/api/projects/{project_id}", params={"run_id": run_id}).json()
        assert old["files"] == [] and old["quality"] == []
        assert client.get(
            f"/api/projects/{project_id}/download", params={"run_id": run_id}
        ).status_code == 409


def test_download_binds_browser_evidence_and_filename_to_one_reviewed_run(service, monkeypatch):
    project = create_custom(service)
    run, _ = service.queue(project)
    service.execute(run)
    initial = service.snapshot(project)
    assert initial['delivery_ready'] and not initial['browser_source_review']['reviewed']
    digest = initial['browser_source_review']['digest']
    current = {'run_id': run, 'digest': digest}
    path = f'/api/projects/{project}'
    with TestClient(create_app(service.settings, service)) as client:
        reported = {**current, 'status': 'failed', 'check': 'score'}
        assert client.post(path + '/quiz-browser-evidence', json=reported).status_code == 409
        assert client.post(path + '/review-browser-source', json={
            **current, 'version': 1, 'reviewed_source': True,
        }).status_code == 200
        assert client.post(path + '/quiz-browser-evidence', json=reported).status_code == 200
        result = ListBrowserEvidence(**current, mode='tasks', status='passed', check='all')
        service.record_browser_evidence(project, result, 'list_browser_evidence', workspace_runner=True)

        with service.sessions.begin() as db:
            db.add(Event(project_id=project, run_id=run, agent='Controller', message='Earlier source fixture',
                         output={'list_browser_evidence': {**result.model_dump(), 'digest': '0' * 64}}))

        original_snapshot = service.snapshot
        observed = []

        def snapshot(*args, **kwargs):
            result = original_snapshot(*args, **kwargs)
            observed.append(result['run_id'])
            return result

        monkeypatch.setattr(service, 'snapshot', snapshot)
        response = client.get(path + '/download')
        assert response.status_code == 200 and f'project-{run}.zip' in response.headers['content-disposition']
        assert observed == [run]

        def read_evidence(content):
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                exported = json.loads(archive.read('AGENT_EVIDENCE.json'))
                assert exported['run_id'] == run and exported['plan_digest'] == initial['plan_digest']
                return exported['browser_acceptance']

        evidence = read_evidence(response.content)
        assert evidence['scope'] == 'original_tested_source'
        assert evidence['source_review'] == {'digest': digest, 'reviewed': True}
        assert evidence['list_check']['digest'] == digest and evidence['list_check']['origin'] == 'workspace_chromium'
        assert evidence['list_check']['recorded_at'].endswith('Z')
        assert evidence['quiz_check']['status'] == 'failed' and evidence['quiz_check']['origin'] == 'external_report'
        mobile = client.get(path + '/mobile-download')
        assert mobile.status_code == 200
        assert read_evidence(mobile.content) == evidence

        service.revise(project, RevisePlan(version=1, feedback='Clarify the layout in a separate version.'))
        assert client.get(path).json()['list_browser_evidence'] is None
        historical = client.get(path + '/download', params={'run_id': run})
        assert historical.status_code == 200 and read_evidence(historical.content) == evidence
