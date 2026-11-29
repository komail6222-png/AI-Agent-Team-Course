from time import monotonic, sleep

from fastapi.testclient import TestClient

from app.main import create_app
from app.providers import ProviderError


def wait(client, project_id, terminal):
    deadline = monotonic() + 15
    while monotonic() < deadline:
        p = client.get("/api/projects/" + project_id).json()
        if p["state"] in terminal:
            return p
        sleep(0.05)
    raise AssertionError("Workflow did not reach expected state")


def test_http_approval_build_download_and_ui(service):
    with TestClient(create_app(service.settings, service)) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert all(f'id="{name}"' in home.text for name in ('idea-form', 'agent-evidence', 'next-step'))
        assert "frame-ancestors 'none'" in home.headers["content-security-policy"]
        assert client.get("/api/meta").json()["provider"] == "mock"
        project_id = client.post(
            "/api/projects",
            json={"idea": "Build a task tracker", "kind": "cli", "request_key": "http-journey-test"},
        ).json()["id"]
        p = wait(client, project_id, {"awaiting_approval"})
        assert client.post(f"/api/projects/{project_id}/build", json={}).status_code == 409
        assert (
            client.post(
                f"/api/projects/{project_id}/approve",
                json={
                    "version": 1,
                    "digest": p["plan_digest"],
                    "requirements_approved": True,
                    "design_approved": True,
                },
            ).status_code
            == 200
        )
        assert client.post(f"/api/projects/{project_id}/build", json={}).status_code == 200
        p = wait(client, project_id, {"completed", "needs_review"})
        assert p["state"] == "completed", p["error"]
        archive = client.get(f"/api/projects/{project_id}/download")
        assert archive.status_code == 200 and archive.content.startswith(b"PK")
        assert client.get("/api/files/" + p["files"][0]["id"]).status_code == 200


def test_missing_project_validation_and_cross_origin(service):
    with TestClient(create_app(service.settings, service)) as client:
        assert client.get("/api/projects/missing").status_code == 404
        assert (
            client.post("/api/projects", json={"idea": "x", "kind": "cli", "request_key": "tiny"}).status_code
            == 422
        )
        assert (
            client.post("/api/projects", json={}, headers={"Origin": "https://untrusted.invalid"}).status_code
            == 403
        )


def test_build_and_documentation_recovery_reject_the_checkpoint_from_a_stale_tab(service, monkeypatch):
    from test_workflow import approved

    with TestClient(create_app(service.settings, service)) as client:
        project = approved(service)
        path = f'/api/projects/{project}'
        old = service.snapshot(project)
        previous = {'checkpoint': {'run_id': old['run_id'], 'version': old['plan_version'], 'digest': old['plan_digest']}}
        assert client.post(path + '/revise', json={'version': 1, 'feedback': 'Make the task names easier to understand'}).status_code == 200
        current = wait(client, project, {'awaiting_approval'})
        target = {'checkpoint': {'run_id': current['run_id'], 'version': 2, 'digest': current['plan_digest']}}
        approval = {'version': 2, 'digest': current['plan_digest'], 'requirements_approved': True, 'design_approved': True}
        assert client.post(path + '/approve', json=approval).status_code == 200
        assert client.post(path + '/build', json=previous).status_code == 409
        assert client.post(path + '/build', json={'checkpoint': {'run_id': current['run_id']}}).status_code == 422
        assert service.snapshot(project)['state'] == 'awaiting_approval' and service.sandbox.calls == 0

        with monkeypatch.context() as patch:
            def pause_guides(*args, **kwargs):
                raise ProviderError('Guide generation unavailable during fixture run')

            patch.setattr(service.quality, 'document', pause_guides)
            assert client.post(path + '/build', json=target).status_code == 200
            failed = wait(client, project, {'needs_review'})
            assert 'Guide generation unavailable' in failed['error']
        service.executor.submit(lambda: None).result(timeout=10)

        assert client.post(path + '/resume-documentation', json=previous).status_code == 409
        assert service.snapshot(project)['documentation_recoveries_remaining'] == 2
        assert client.post(path + '/resume-documentation', json=target).status_code == 200
        recovered = wait(client, project, {'completed'})
        assert service.sandbox.calls == 1
        assert [file for file in recovered['files'] if file['attempt'] == 0] == failed['files']
