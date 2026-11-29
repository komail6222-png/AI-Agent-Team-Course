from types import SimpleNamespace

import httpx
import pytest
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)
from sqlalchemy import func, select

from app.config import Settings
from app.db import ProviderCall
from app.providers import OpenAIProvider
from app.schemas import CreateProject
from scripts.provider_preflight import report


def sdk_error(kind):
    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    if kind == "timeout":
        return APITimeoutError(request=request)
    if kind == "connection":
        return APIConnectionError(message="sensitive details must not be shown", request=request)
    classes = {
        "auth": (AuthenticationError, 401),
        "permission": (PermissionDeniedError, 403),
        "model": (NotFoundError, 404),
        "request": (BadRequestError, 400),
        "quota": (RateLimitError, 429),
        "rate": (RateLimitError, 429),
        "server": (APIStatusError, 503),
    }
    cls, status = classes[kind]
    response = httpx.Response(status, request=request)
    return cls(
        "sensitive details must not be shown",
        response=response,
        body={"code": "insufficient_quota" if kind == "quota" else "test_error"},
    )


@pytest.mark.parametrize(
    "kind,message,attempts",
    [
        ("auth", "401", 1),
        ("permission", "403", 1),
        ("model", "404", 1),
        ("request", "400", 1),
        ("quota", "quota", 1),
        ("rate", "rate limit", 2),
        ("server", "temporarily unavailable", 2),
        ("connection", "connect", 2),
        ("timeout", "timed out", 2),
    ],
)
def test_sdk_errors_are_visible_sanitized_bounded_and_never_fall_back(
    service, monkeypatch, kind, message, attempts
):
    calls = []

    def fake_client(**kwargs):
        def fail(**request):
            calls.append(request)
            raise sdk_error(kind)

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fail)))

    monkeypatch.setattr("app.providers.OpenAI", fake_client)
    service.settings.openai_api_key = "offline-test-placeholder"
    service.settings.live_call_limit = 3
    service.provider = OpenAIProvider(service.settings)
    project_id, _ = service.create(
        CreateProject(idea="Build a task tracker", kind="cli", request_key="sdk-error-" + kind)
    )
    service.make_plan(service.snapshot(project_id)["run_id"])
    snapshot = service.snapshot(project_id)
    assert snapshot["state"] == "needs_review" and snapshot["plan"] is None
    assert message in snapshot["error"]
    assert "sensitive details" not in snapshot["error"]
    assert len(calls) == len(snapshot["calls"]) == attempts
    assert snapshot["provider"] == "openai"
    assert all(c["provider"] == "openai" and c["outcome"] == "failed" for c in snapshot["calls"])
    assert snapshot["events"][-1]["message"] == snapshot["error"]
    assert not snapshot["files"]


def test_cap_one_prevents_retry_and_restart_does_not_reset_ledger(service, monkeypatch):
    count = []

    def fake_client(**kwargs):
        def fail(**request):
            count.append(1)
            raise sdk_error("timeout")

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fail)))

    monkeypatch.setattr("app.providers.OpenAI", fake_client)
    service.settings.openai_api_key = "offline-test-placeholder"
    service.settings.live_call_limit = 1
    service.provider = OpenAIProvider(service.settings)
    for request_key in ("cap-first-project", "cap-another-project"):
        project_id, _ = service.create(
            CreateProject(idea="Build a task tracker", kind="cli", request_key=request_key)
        )
        service.make_plan(service.snapshot(project_id)["run_id"])
        assert "budget" in service.snapshot(project_id)["error"]
        if request_key == "cap-first-project":
            assert "timed out" in service.snapshot(project_id)["error"]
        service.recover()
    assert len(count) == 1
    with service.sessions() as db:
        assert db.scalar(select(func.count()).select_from(ProviderCall)) == 1


def test_zero_cap_blocks_before_sdk_client_is_constructed(service, monkeypatch):
    monkeypatch.setattr(
        "app.providers.OpenAI", lambda **kwargs: pytest.fail("Forbidden real/client construction")
    )
    service.settings.openai_api_key = "offline-test-placeholder"
    service.provider = OpenAIProvider(service.settings)
    project_id, _ = service.create(
        CreateProject(idea="Build a task tracker", kind="cli", request_key="zero-paid-cap")
    )
    service.make_plan(service.snapshot(project_id)["run_id"])
    snapshot = service.snapshot(project_id)
    assert "budget" in snapshot["error"] and snapshot["calls"] == []


def test_preflight_and_settings_repr_do_not_reveal_key():
    key = "offline-test-placeholder"
    settings = Settings(_env_file=None, openai_api_key=key)
    result = report(settings, used=3)
    assert key not in str(result) and key not in repr(settings)
    assert result["api_key_configured"] and not result["live_configuration_enabled"]
    assert result["remaining_live_attempts"] == 0 and result["paid_requests_sent_by_preflight"] == 0
