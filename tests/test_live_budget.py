import pytest

from app.config import Settings
from app.providers import MockProvider, OpenAIProvider, ProviderError, live_messages
from app.schemas import CreateProject, Plan
from scripts.activate_live import patch_local, prepare


def test_oversized_live_context_is_rejected_before_sdk_or_reservation(service, monkeypatch):
    service.settings.openai_api_key = "unit-test-placeholder"
    service.settings.live_call_limit = 10
    service.settings.live_input_max_bytes = 1024
    service.provider = OpenAIProvider(service.settings)
    monkeypatch.setattr("app.providers.OpenAI", lambda **kwargs: pytest.fail("SDK must not be constructed"))
    project_id, _ = service.create(CreateProject(
        idea="A large idea " * 100, kind="cli", request_key="oversized-live-context",
    ))
    service.make_plan(service.snapshot(project_id)["run_id"])
    state = service.snapshot(project_id)
    assert state["state"] == "needs_review" and state["calls"] == []
    assert "LIVE_INPUT_MAX_BYTES" in state["error"]
    with pytest.raises(ProviderError, match="LIVE_INPUT_MAX_BYTES"):
        service.provider.complete("planning", Plan, {"idea": "x" * 5000}, "Planning")


def test_message_bound_counts_serialized_schema_and_non_ascii_context():
    context = {"idea": "م" * 2000}
    # 2000 Arabic characters are sent as real UTF-8 text: 4000 bytes, counted as bytes rather than characters.
    limit = len(live_messages(Plan, {"idea": ""}, "Planning", 64000)[0]["content"].encode()) + 2000 + 1000
    with pytest.raises(ProviderError):
        live_messages(Plan, context, "Planning", limit)
    messages = live_messages(Plan, context, "Planning", 64000)
    assert len(messages) == 2 and "JSON schema:" in messages[0]["content"]


def test_first_batch_preview_requires_key_only_for_activation():
    settings = Settings(_env_file=None)
    updates = prepare(settings, 0)
    assert updates == {"PROVIDER": "openai", "LIVE_CALL_LIMIT": "10", "LIVE_INPUT_MAX_BYTES": "64000"}
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        prepare(settings, 0, activate=True)
    settings.openai_api_key = "unit-test-placeholder"
    assert prepare(settings, 0, activate=True) == updates
    with pytest.raises(ValueError, match="Existing live"):
        prepare(settings, 1, activate=True)
    settings.live_call_limit = 10
    with pytest.raises(ValueError, match="already changed"):
        prepare(settings, 0, activate=True)


def test_activation_preserves_credentials_comments_and_line_endings(tmp_path):
    path = tmp_path / ".env"
    original = b"# local config\r\nOPENAI_API_KEY=unit-test-placeholder\r\nMYSQL_PASSWORD=keep-this\r\nPROVIDER=mock\r\nLIVE_CALL_LIMIT=0\r\n"
    path.write_bytes(original)
    updates = prepare(Settings(_env_file=None), 0)
    patch_local(path, updates, original)
    revised = path.read_bytes()
    assert b"OPENAI_API_KEY=unit-test-placeholder\r\nMYSQL_PASSWORD=keep-this\r\n" in revised
    assert b"PROVIDER=openai\r\nLIVE_CALL_LIMIT=10\r\nLIVE_INPUT_MAX_BYTES=64000\r\n" in revised
    assert list(tmp_path.iterdir()) == [path]


def test_activation_refuses_ambiguous_or_concurrently_changed_config(tmp_path):
    path = tmp_path / ".env"
    duplicate = b"PROVIDER=mock\nPROVIDER=openai\n"
    path.write_bytes(duplicate)
    with pytest.raises(ValueError, match="Duplicate"):
        patch_local(path, {"PROVIDER": "openai"}, duplicate)
    assert path.read_bytes() == duplicate
    path.write_bytes(b"# user edit\n")
    with pytest.raises(ValueError, match="changed"):
        patch_local(path, {"PROVIDER": "openai"}, b"# previous version\n")
    assert path.read_bytes() == b"# user edit\n"
    with pytest.raises(ValueError, match="credential"):
        patch_local(path, {"OPENAI_API_KEY": "must-not-write"}, path.read_bytes())


def test_large_mock_context_does_not_consume_live_cap(service):
    service.settings.live_input_max_bytes = 1024
    service.provider = MockProvider()
    project_id, _ = service.create(CreateProject(
        idea="Build a task tracker " * 100, kind="cli", request_key="mock-input-cap-independent",
    ))
    service.make_plan(service.snapshot(project_id)["run_id"])
    assert service.snapshot(project_id)["state"] == "awaiting_approval"
