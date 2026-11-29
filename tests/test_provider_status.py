import json

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import RateLimitError

from app.db import ProviderCall
from app.live_control import paused
from app.main import create_app
from app.providers import OpenAIProvider, provider_failure
from app.schemas import CreateProject


def live(service):
    service.settings.openai_api_key = "offline-key-placeholder"
    service.settings.live_call_limit = 10
    service.provider = OpenAIProvider(service.settings)


def record(service, outcome):
    project_id, _ = service.create(CreateProject(
        idea="Build a task tracker", kind="cli", request_key="status-evidence-project",
    ))
    with service.sessions.begin() as db:
        db.add(ProviderCall(project_id=project_id, agent="Planning", provider="openai",
                            model=service.provider.model, outcome=outcome))
    return project_id


def test_status_reads_ledger_without_constructing_sdk_or_revealing_key(service, monkeypatch):
    live(service)
    monkeypatch.setattr("app.providers.OpenAI", lambda **kwargs: pytest.fail("SDK is forbidden"))
    with TestClient(create_app(service.settings, service)) as client:
        response = client.get("/api/provider-status")
        assert response.status_code == 200
        status = response.json()
        assert status["state"] == "unverified" and status["can_call"]
        assert status["live_attempts_remaining"] == 10
        assert status["paid_requests_sent_by_status"] == 0
        assert "offline-key-placeholder" not in response.text


@pytest.mark.parametrize("outcome,state,allowed", [
    ("failed", "last_request_failed", True),
    ("reserved", "in_progress", False),
    ("validated", "response_received", True),
])
def test_status_distinguishes_actual_evidence_from_configuration(service, outcome, state, allowed):
    live(service)
    record(service, outcome)
    status = service.provider_status()
    assert status["state"] == state and status["can_call"] is allowed
    assert status["live_attempts_used"] == 1 and status["live_attempts_remaining"] == 9
    assert status["validated_responses"] == (1 if outcome == "validated" else 0)
    service.settings.live_call_limit = 1
    assert service.provider_status()["state"] == "exhausted"


def test_pause_blocks_requests_before_reservation_and_resume_preserves_ledger(service, monkeypatch):
    live(service)
    project_id = record(service, "failed")
    path = service.settings.live_control_path
    path.write_text(json.dumps({"paused": True}))
    monkeypatch.setattr("app.providers.OpenAI", lambda **kwargs: pytest.fail("No paid request allowed"))
    service.make_plan(service.snapshot(project_id)["run_id"])
    snapshot = service.snapshot(project_id)
    assert snapshot["state"] == "needs_review" and "paused" in snapshot["error"]
    assert len(snapshot["calls"]) == 1  # Only the original failure remains; no new reservation.
    assert service.provider_status()["state"] == "paused"
    path.write_text(json.dumps({"paused": False}))
    assert not paused(path) and service.provider_status()["live_attempts_used"] == 1


@pytest.mark.parametrize("content", ["not-json", "null", "[]", "{}", '{"paused":"false"}'])
def test_invalid_control_file_fails_closed(tmp_path, content):
    path = tmp_path / "control.json"
    path.write_text(content)
    assert paused(path)


def test_mock_remains_available_while_live_is_paused(service):
    service.settings.live_control_path.write_text('{"paused":true}')
    assert service.provider_status()["state"] == "mock" and service.provider_status()["can_call"]


@pytest.mark.parametrize("header,delay,retryable", [("3", 3, True), ("90", 2, False), ("NaN", 2, False)])
def test_rate_limit_wait_respects_header_or_requires_later_review(header, delay, retryable):
    error = RateLimitError("raw secret details", response=httpx.Response(
        429, headers={"Retry-After": header}, request=httpx.Request("POST", "https://api.openai.com"),
    ), body={"code": "rate_limit_exceeded"})
    result = provider_failure(error)
    assert result.retryable is retryable and result.retry_delay_seconds == delay
    assert "raw secret" not in str(result)


def test_bounded_application_retry_wait_occurs_between_reserved_attempts(service, monkeypatch):
    from test_provider import TimeoutProvider

    live(service)
    service.provider = TimeoutProvider()
    service.settings.live_call_limit = 2
    delays = []
    monkeypatch.setattr("app.service.sleep", delays.append)
    project_id, _ = service.create(CreateProject(
        idea="Build a task tracker", kind="cli", request_key="retry-wait-project",
    ))
    service.make_plan(service.snapshot(project_id)["run_id"])
    assert delays == [2] and len(service.snapshot(project_id)["calls"]) == 2


def test_pause_during_retry_wait_prevents_next_reservation(service, monkeypatch):
    from test_provider import TimeoutProvider

    live(service)
    service.provider = TimeoutProvider()
    monkeypatch.setattr("app.service.sleep", lambda seconds: service.settings.live_control_path.write_text(
        '{"paused":true}',
    ))
    project_id, _ = service.create(CreateProject(
        idea="Build a task tracker", kind="cli", request_key="pause-during-retry",
    ))
    service.make_plan(service.snapshot(project_id)["run_id"])
    result = service.snapshot(project_id)
    assert len(result["calls"]) == 1 and "paused" in result["error"]


def test_interrupted_reservation_does_not_permanently_block_reviewed_recovery(service):
    live(service)
    record(service, "reserved")
    assert service.provider_status()["state"] == "in_progress"
    service.recover()
    status = service.provider_status()
    assert status["state"] == "interrupted" and status["can_call"]
    assert status["live_attempts_used"] == 1 and status["validated_responses"] == 0
