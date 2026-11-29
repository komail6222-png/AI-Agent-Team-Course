from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError

from app.main import create_app
from app.providers import ProviderError
from test_api import wait
from test_frontend_recovery import failed_frontend, request as frontend_request
from test_workflow import approved


def reject_submission(*args, **kwargs):
    raise RuntimeError("executor diagnostic for the test only")


@pytest.mark.parametrize("callback_queued", [False, True])
def test_create_can_retry_same_key_after_worker_refuses_submission(service, monkeypatch, callback_queued):
    brief = {"idea": "Build a task tracker", "kind": "cli", "request_key": "retry-dispatch-create"}
    with TestClient(create_app(service.settings, service), raise_server_exceptions=False) as client:
        with monkeypatch.context() as patch:
            submit = service.executor.submit
            def refuse(callback, *args):
                if callback_queued:
                    submit(callback, *args)
                reject_submission()

            patch.setattr(service.executor, "submit", refuse)
            run_job = Mock(wraps=service._job)
            patch.setattr(service, "_job", run_job)
            response = client.post("/api/projects", json=brief)
            assert response.status_code == 503
            assert response.json()["code"] == "worker_unavailable"
            assert "retry" in response.json()["detail"].lower()
            assert "diagnostic" not in response.text
            submit(lambda: None).result(timeout=10)
            run_job.assert_not_called()
            assert client.get("/api/projects").json() == []
            assert not service.pending
        created = client.post("/api/projects", json=brief).json()
        assert created["created"]
        assert client.post("/api/projects", json=brief).json() == {"id": created["id"], "created": False}
        plan = wait(client, created["id"], {"awaiting_approval"})
        assert plan["plan_version"] == 1 and len(plan["calls"]) == 1


def test_rejected_revision_and_build_preserve_current_plan_and_approvals(service, monkeypatch):
    with TestClient(create_app(service.settings, service), raise_server_exceptions=False) as client:
        project = approved(service)
        path = "/api/projects/" + project
        before = service.snapshot(project)
        with monkeypatch.context() as patch:
            patch.setattr(service.executor, "submit", reject_submission)
            revision = {"version": 1, "feedback": "Clarify the instructions for entering a task"}
            assert client.post(path + "/revise", json=revision).status_code == 503
            assert client.post(path + "/build", json={}).status_code == 503
            after = service.snapshot(project)
            for field in ("state", "run_id", "plan_version", "plan_digest", "approved", "calls", "events"):
                assert after[field] == before[field]
            assert not service.pending
        assert client.post(path + "/build", json={}).json() == {"run_id": before["run_id"], "queued": True}
        assert wait(client, project, {"completed"})["repairs"] == 0


def test_rejected_guide_request_keeps_recovery_allowance_and_tested_files(service, monkeypatch):
    with TestClient(create_app(service.settings, service), raise_server_exceptions=False) as client:
        project = approved(service)
        run, _ = service.queue(project)
        with monkeypatch.context() as patch:
            patch.setattr(service.quality, "document", Mock(side_effect=ProviderError("Fixture guide outage")))
            service.execute(run)
        path = f"/api/projects/{project}/resume-documentation"
        before = service.snapshot(project)
        with monkeypatch.context() as patch:
            patch.setattr(service.executor, "submit", reject_submission)
            assert client.post(path, json={}).status_code == 503
            after = service.snapshot(project)
            assert after["state"] == "needs_review" and after["documentation_recoveries_remaining"] == 2
            assert after["calls"] == before["calls"] and after["files"] == before["files"]
        assert client.post(path, json={}).status_code == 200
        assert wait(client, project, {"completed"})["documentation_recoveries_remaining"] == 1
        assert service.sandbox.calls == 1


def test_rejected_frontend_request_keeps_single_retry(service, monkeypatch):
    with TestClient(create_app(service.settings, service), raise_server_exceptions=False) as client:
        provider, project, run, before = failed_frontend(service)
        path = f"/api/projects/{project}/retry-frontend"
        body = vars(frontend_request(before))
        with monkeypatch.context() as patch:
            patch.setattr(service.executor, "submit", reject_submission)
            assert client.post(path, json=body).status_code == 503
            after = service.snapshot(project)
            assert after["frontend_recovery"]["retryable"]
            assert after["backend_quality"] == before["backend_quality"] and after["calls"] == before["calls"]
        provider.broken = False
        assert client.post(path, json=body).json() == {"run_id": run, "queued": True}
        assert wait(client, project, {"completed"})["repairs"] == 0


def test_worker_skips_a_transaction_that_did_not_commit(service, monkeypatch):
    with TestClient(create_app(service.settings, service), raise_server_exceptions=False) as client:
        project = approved(service)
        run_job = Mock(wraps=service._job)
        monkeypatch.setattr(service, "_job", run_job)
        def interrupt_commit(session):
            raise SQLAlchemyError("fixture commit failure")

        event.listen(service.sessions, "before_commit", interrupt_commit)
        try:
            assert client.post(f"/api/projects/{project}/build", json={}).status_code == 503
        finally:
            event.remove(service.sessions, "before_commit", interrupt_commit)
        service.executor.submit(lambda: None).result(timeout=10)
        run_job.assert_not_called()
        assert not service.pending and service.snapshot(project)["state"] == "awaiting_approval"
        assert client.post(f"/api/projects/{project}/build", json={}).status_code == 200
        wait(client, project, {"completed"})
        run_job.assert_called_once()
