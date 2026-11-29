import io
import json
import os
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.artifacts import ArtifactValidationError, validate_code
from app.main import create_app
from app.preview import PreviewManager, SafeHTML
from app.providers import MockProvider, OllamaProvider, ProviderError, parse_local_files
from app.schemas import CodeOutput, CreateProject, Plan
from test_workflow import approved


@pytest.mark.parametrize("url", ["https://example.com", "http://127.0.0.1:11434/remote", "http://user@localhost:11434"])
def test_local_provider_rejects_remote_or_credential_urls(url):
    with pytest.raises(ValueError):
        Settings(_env_file=None, ollama_url=url)


def test_ollama_cloud_models_are_not_local_inference():
    with pytest.raises(ValueError, match="cloud models"):
        Settings(_env_file=None, ollama_model="gpt-oss:120b-cloud")


def test_local_adapter_uses_schema_and_never_sends_cloud_key(monkeypatch):
    plan = MockProvider().complete("planning", Plan, {"idea": "Task tracker", "kind": "cli"}, "")[0]
    received = []
    original = httpx.Client

    def respond(request):
        received.append(request)
        return httpx.Response(200, json={"done": True, "message": {"content": json.dumps(plan)},
                                        "prompt_eval_count": 12, "eval_count": 24})

    monkeypatch.setattr("app.providers.httpx.Client", lambda **kw: original(
        **kw, transport=httpx.MockTransport(respond)))
    settings = Settings(_env_file=None, openai_api_key="cloud-test-placeholder")
    result, tokens = OllamaProvider(settings).complete("planning", Plan, {"idea": "Task tracker"}, "Planning")
    assert Plan.model_validate_json(result).kind == "cli" and tokens == 36
    assert str(received[0].url) == "http://127.0.0.1:11434/api/show"
    assert str(received[-1].url) == "http://127.0.0.1:11434/api/chat"
    assert all("authorization" not in request.headers for request in received)
    body = json.loads(received[-1].content)
    assert body["format"] == Plan.model_json_schema() and body["stream"] is False
    assert all("cloud-test-placeholder" not in request.content.decode() for request in received)


def test_local_ledger_is_bounded_and_independent_of_paused_cloud(service):
    class LocalFixture(MockProvider):
        name = "ollama"

    service.provider = LocalFixture()
    service.settings.local_call_limit = 1
    service.settings.live_call_limit = 0
    service.settings.live_control_path.write_text('{"paused": true}')
    first, _ = service.create(CreateProject(idea="Build task tracker", kind="cli", request_key="local-ledger-first"))
    service.make_plan(service.snapshot(first)["run_id"])
    assert service.snapshot(first)["state"] == "awaiting_approval"
    second, _ = service.create(CreateProject(idea="Build task tracker", kind="cli", request_key="local-ledger-second"))
    service.make_plan(service.snapshot(second)["run_id"])
    assert service.snapshot(second)["state"] == "needs_review"
    assert service.snapshot(second)["calls"] == []


def test_local_file_transport_preserves_indentation_and_quote_characters(monkeypatch):
    original = httpx.Client
    wire = ('```json\n{"requirement_ids":["REQ-01"]}\n```\n'
            '### FILE: app.py\n```python\ndef application(environ, start_response):\n'
            '    return [b"<h1>Test</h1>"]\n```\n'
            '### FILE: tests/test_app.py\n```python\ndef test_real():\n    assert 1 == 1\n```\n')
    monkeypatch.setattr("app.providers.httpx.Client", lambda **kw: original(**kw,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
            "done": True, "message": {"content": wire}, "eval_count": 20}))))
    output, tokens = OllamaProvider(Settings(_env_file=None)).complete("development", CodeOutput, {}, "Development")
    source = CodeOutput.model_validate_json(output)
    assert source.files[0].content == 'def application(environ, start_response):\n    return [b"<h1>Test</h1>"]\n'
    assert tokens == 20


@pytest.mark.parametrize("tail", ["### FILE: app.py\n```python\npass", "Unrecognized outside text"])
def test_incomplete_local_source_never_becomes_an_accepted_file(tail):
    with pytest.raises(ValueError):
        parse_local_files('```json\n{"requirement_ids":["REQ-01"]}\n```\n' + tail)


@pytest.mark.parametrize("heading", ["### FILE: app.py", "### File: app.py", "## `app.py`", "**app.py**"])
def test_explicit_filename_variations_preserve_the_complete_handoff(heading):
    content = ('{"requirement_ids":["REQ-01"]}\n' + heading + '\n```python\npass\n```\n'
               '### tests/test_app.py\n```python\ndef test_ok(): assert True\n```\n')
    assert parse_local_files(content).files[0].content == "pass\n"


def test_complete_structured_json_is_an_equivalent_file_transport():
    output = CodeOutput.model_validate({"files": [{"path": "app.py", "content": "pass\n"},
        {"path": "tests/test_app.py", "content": "def test_ok(): assert True\n"}], "requirement_ids": ["REQ-01"]})
    assert parse_local_files(output.model_dump_json()) == output


def test_missing_local_model_stops_explicitly_without_mock(monkeypatch):
    original = httpx.Client
    requests = []
    def respond(request):
        requests.append(request)
        return httpx.Response(404, json={"error": "sensitive untrusted upstream text"})
    monkeypatch.setattr("app.providers.httpx.Client", lambda **kw: original(**kw,
        transport=httpx.MockTransport(respond)))
    with pytest.raises(ProviderError, match="Local model is missing") as error:
        OllamaProvider(Settings(_env_file=None)).complete("planning", Plan, {}, "Planning")
    assert "sensitive" not in str(error.value) and len(requests) == 1


def test_invalid_requirement_trace_is_actionable_and_never_accepted(service):
    project_id = approved(service)
    class WrongTrace(MockProvider):
        def complete(self, stage, schema, context, system):
            value, tokens = super().complete(stage, schema, context, system)
            if stage == "development":
                value["requirement_ids"] = ["REQ-99"]
            return value, tokens
    service.provider = WrongTrace()
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    snapshot = service.snapshot(project_id)
    assert snapshot["state"] == "needs_review" and not snapshot["files"]
    assert "does not trace every approved requirement" in snapshot["error"]


def test_local_context_overflow_stops_before_request(monkeypatch):
    def forbidden_client(**kwargs):
        raise AssertionError("No request should be constructed")
    monkeypatch.setattr("app.providers.httpx.Client", forbidden_client)
    provider = OllamaProvider(Settings(_env_file=None, ollama_context_tokens=2048))
    with pytest.raises(ProviderError, match="no context was silently truncated"):
        provider.complete("planning", Plan, {"idea": "x" * 3000}, "Planning")


def test_verified_tokenizer_sizes_context_without_dropping_input(monkeypatch):
    original = httpx.Client
    captured = []
    plan = MockProvider().complete("planning", Plan, {"idea": "Task tracker", "kind": "cli"}, "")[0]
    def respond(request):
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"done": True, "message": {"content": json.dumps(plan)}})
    monkeypatch.setattr("app.providers.count_local_tokens", lambda *args: 100)
    monkeypatch.setattr("app.providers.httpx.Client", lambda **kw: original(**kw,
        transport=httpx.MockTransport(respond)))
    idea = "x" * 9000
    output, _ = OllamaProvider(Settings(_env_file=None, ollama_context_tokens=8192)).complete(
        "planning", Plan, {"idea": idea}, "Planning")
    assert Plan.model_validate_json(output).kind == "cli"
    assert idea in captured[-1]["messages"][1]["content"]
    assert captured[-1]["options"]["num_ctx"] == 4096


def test_local_model_alias_cannot_forward_to_cloud(monkeypatch):
    original = httpx.Client
    requests = []
    def respond(request):
        requests.append(str(request.url))
        return httpx.Response(200, json={'remote_host':'https://external.invalid','remote_model':'hidden-alias'})
    monkeypatch.setattr('app.providers.httpx.Client', lambda **kw: original(**kw, transport=httpx.MockTransport(respond)))
    with pytest.raises(ProviderError, match='Cloud-backed'):
        OllamaProvider(Settings(_env_file=None,ollama_model='innocent-alias')).complete('planning',Plan,{},'Planning')
    assert requests == ['http://127.0.0.1:11434/api/show']


def test_local_completion_limit_retains_usage_and_never_accepts_output(service, monkeypatch):
    original = httpx.Client
    monkeypatch.setattr("app.providers.httpx.Client", lambda **kw: original(**kw,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
            "done": True, "done_reason": "length", "message": {"content": "{}"},
            "prompt_eval_count": 10, "eval_count": 22}))))
    service.provider = OllamaProvider(service.settings)
    service.settings.local_call_limit = 1
    project_id, _ = service.create(CreateProject(idea="Build a task tracker", kind="cli", request_key="local-length-cap"))
    service.make_plan(service.snapshot(project_id)["run_id"])
    snapshot = service.snapshot(project_id)
    assert snapshot["state"] == "needs_review" and not snapshot["plan"]
    assert len(snapshot["calls"]) == 1 and snapshot["calls"][0]["tokens"] == 32


@pytest.mark.parametrize("path", ["WORKFLOW_STATUS.json", "APPROVED_PLAN.json", "AGENT_EVIDENCE.json"])
def test_development_cannot_replace_delivery_evidence(path):
    output = CodeOutput.model_validate({"files": [{"path": "app.py", "content": "pass"},
        {"path": "tests/test_app.py", "content": "def test_ok(): assert True"},
        {"path": path, "content": "{}"}], "requirement_ids": ["REQ-01"]})
    with pytest.raises(ArtifactValidationError, match="reserved"):
        validate_code(output, {"REQ-01"})


def test_three_agent_evidence_matches_run_and_is_exported(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    snapshot = service.snapshot(project_id)
    assert [agent["name"] for agent in snapshot["agents"]] == ["Planning", "Development", "Quality"]
    assert all(agent["event_count"] > 0 for agent in snapshot["agents"])
    with zipfile.ZipFile(io.BytesIO(service.download(project_id))) as archive:
        evidence = json.loads(archive.read("AGENT_EVIDENCE.json"))
    assert evidence["run_id"] == run_id and len(evidence["agents"]) == 3


def test_preview_removes_scripts_and_external_actions():
    parser = SafeHTML("/api/previews/session/view", "/")
    parser.feed('<script>alert(1)</script><form action="/add" onsubmit="evil()"><input name="title"></form>'
                '<a href="https://evil.example">External</a><iframe src="/api/projects"></iframe>')
    output = "".join(parser.parts)
    assert "script" not in output and "iframe" not in output and "onsubmit" not in output
    assert 'action="/api/previews/session/view/add"' in output and 'href="#"' in output


def test_preview_refuses_unapproved_or_cli_projects(service):
    project_id = approved(service)
    with TestClient(create_app(settings=service.settings, service=service)) as client:
        response = client.post(f"/api/projects/{project_id}/preview", json={})
        assert response.status_code == 409


@pytest.mark.docker
def test_actual_preview_keeps_json_state_and_security_controls(tmp_path):
    from hashlib import sha256

    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Requires the trusted sandbox image")
    source = tmp_path / "preview-source"
    source.mkdir()
    (source / "app.py").write_text('''import json, os, socket
from pathlib import Path
def application(environ, start_response):
    assert os.getuid() == 65534
    assert not os.environ.get("OPENAI_API_KEY")
    assert not Path("/workspace/unregistered.txt").exists()
    try:
        Path("/workspace/host-write.txt").write_text("unsafe")
        raise AssertionError("source writable")
    except OSError:
        pass
    state = Path("count.json")
    value = json.loads(state.read_text()) if state.exists() else 0
    if environ["REQUEST_METHOD"] == "POST":
        value += 1
        state.write_text(json.dumps(value))
    start_response("200 OK", [("Content-Type", "text/html")])
    return [("<h1>Count: " + str(value) + "</h1><form action='/add' method='post'></form>").encode()]
''', encoding="utf-8")
    (source / 'unregistered.txt').write_text('Not in the tested manifest', encoding='utf-8')
    manager = PreviewManager(Settings())
    key = manager.create(source, manifest={'app.py': sha256((source / 'app.py').read_bytes()).hexdigest()})
    assert b"Count: 0" in manager.render(key, "GET", "/")[2]
    assert b"Count: 1" in manager.render(key, "POST", "/add")[2]
    assert b"Count: 1" in manager.render(key, "GET", "/")[2]
    assert not (source / "host-write.txt").exists() and not (source / "count.json").exists()
    manager.close(key)
