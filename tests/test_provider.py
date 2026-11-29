from types import SimpleNamespace

import pytest

from app.config import Settings
from app.providers import MockProvider, OpenAIProvider
from app.schemas import CreateProject, Plan


class TimeoutProvider(MockProvider):
    name = "openai"

    def complete(self, stage, schema, context, system):
        raise TimeoutError("Sensitive upstream header contents must never be shown")


def test_timeout_retries_are_bounded_reserved_and_sanitized(service):
    service.provider = TimeoutProvider()
    service.settings.openai_api_key = "test-only-placeholder"
    service.settings.live_call_limit = 2
    service.settings.provider_retries = 1
    project_id, _ = service.create(
        CreateProject(idea="Build a task tracker", kind="cli", request_key="timeout-retry-case")
    )
    service.make_plan(service.snapshot(project_id)["run_id"])
    p = service.snapshot(project_id)
    assert p["state"] == "needs_review" and len(p["calls"]) == 2
    assert all(c["outcome"] == "failed" for c in p["calls"])
    assert "Sensitive upstream" not in p["error"]
    service.make_plan(p["run_id"])
    assert len(service.snapshot(project_id)["calls"]) == 2


def test_real_adapter_constructs_json_request_without_implicit_retries(monkeypatch):
    captured = {}
    plan = MockProvider().complete("planning", Plan, {"idea": "Build a task tracker", "kind": "cli"}, "")[0]
    import json

    def fake_client(**kwargs):
        captured["client"] = kwargs

        def complete(**request):
            captured["request"] = request
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(plan)))],
                usage=SimpleNamespace(total_tokens=123),
            )

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))

    monkeypatch.setattr("app.providers.OpenAI", fake_client)
    settings = Settings(_env_file=None, openai_api_key="test-only-placeholder")
    output, usage = OpenAIProvider(settings).complete("planning", Plan, {"idea": "task tracker"}, "Planning")
    assert Plan.model_validate_json(output).kind == "cli" and usage == 123
    assert captured["client"]["max_retries"] == 0
    assert captured["client"]["timeout"] == settings.provider_timeout_seconds
    assert captured["request"]["response_format"] == {"type": "json_object"}
    assert captured["request"]["max_completion_tokens"] == 12000


def test_truncated_json_keeps_received_token_usage_without_storing_raw_response(service):
    class TruncatedProvider(MockProvider):
        def complete(self, stage, schema, context, system):
            return '{"unfinished":', 77

    service.provider = TruncatedProvider()
    project_id, _ = service.create(
        CreateProject(idea="Build a task tracker", kind="cli", request_key="truncated-json")
    )
    service.make_plan(service.snapshot(project_id)["run_id"])
    p = service.snapshot(project_id)
    assert p["state"] == "needs_review"
    assert p["calls"][0]["tokens"] == 77 and p["calls"][0]["outcome"] == "failed"
    assert "unfinished" not in p["error"]


def test_preview_cannot_be_mislabeled_as_a_mysql_fallback():
    import pytest

    with pytest.raises(ValueError, match="SQLite"):
        Settings(_env_file=None, local_preview=True)


def test_installed_sdk_parses_response_with_offline_http_transport(monkeypatch):
    # Exercise actual SDK imports/parsing: a fake SDK cannot detect blocked native DLLs.
    import json
    import httpx
    from openai import OpenAI

    plan = MockProvider().complete("planning", Plan, {"idea": "A task tracker", "kind": "cli"}, "")[0]
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={
            "id": "offline-response", "object": "chat.completion", "created": 0,
            "model": "gpt-4.1-mini",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(plan)},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as transport:
        with OpenAI(api_key="offline-placeholder", http_client=transport, max_retries=0) as sdk:
            monkeypatch.setattr("app.providers.OpenAI", lambda **kwargs: sdk)
            provider = OpenAIProvider(Settings(_env_file=None, openai_api_key="offline-placeholder"))
            output, tokens = provider.complete("planning", Plan, {"idea": "A task tracker"}, "Return JSON")
            assert Plan.model_validate_json(output).kind == "cli" and tokens == 30
    assert len(requests) == 1  # Requests are intercepted; no external network or real credential.


@pytest.mark.parametrize("code", [
    "credit_balance_exhausted", "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded", "organization_usage_limit_exceeded",
])
def test_billing_limit_codes_stop_without_retry_or_raw_details(code):
    import httpx
    from openai import RateLimitError
    from app.providers import provider_failure

    error = RateLimitError("raw sensitive body", response=httpx.Response(
        429, request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"),
    ), body={"code": code, "type": "insufficient_quota"})
    result = provider_failure(error)
    assert not result.retryable and "429" in str(result)
    assert "raw sensitive" not in str(result)


def test_local_sdk_import_error_is_actionable_and_not_retried():
    from app.providers import provider_failure

    error = provider_failure(ImportError("private local path and upstream details"))
    assert not error.retryable and "Local AI SDK" in str(error)
    assert "private local" not in str(error)
