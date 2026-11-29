import io
import json
import shutil
import zipfile
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.expertise import PACK_ROOT, SkillRegistry, registry
from app.local_runtime import LocalRuntime
from app.main import create_app
from app.providers import MockProvider, ProviderError
from app.schemas import ApprovePlan, CreateProject


def test_skills_select_three_roles_and_web_expertise_without_executable_tools():
    catalog = registry().catalog()
    assert [agent["name"] for agent in catalog["agents"]] == ["Planning", "Development", "Quality"]
    prompt, web = registry().augment("Planning", "planning", {"kind": "web"}, "Return JSON.")
    _, cli = registry().augment("Planning", "planning", {"kind": "cli"}, "Return JSON.")
    assert "frontend-design" in [item["id"] for item in web["skills"]]
    assert "frontend-design" not in [item["id"] for item in cli["skills"]]
    assert "human approvals" in prompt and len(prompt.encode()) < 10000
    assert all(len(item["sha256"]) == 64 for item in web["skills"])
    assert web["instruction_sha256"] == sha256(prompt.encode()).hexdigest()
    with pytest.raises(ProviderError):
        registry().augment("Designer", "planning", {}, "")
    _, review = registry().augment("Planning", "planning_review", {"build_strategy": "application"}, "Review only.")
    assert [item["id"] for item in review["skills"]] == ["contract-engineering"]
    assert {item["id"] for item in web["skills"]} == {"product-discovery", "contract-engineering", "frontend-design"}


def test_tampered_skill_or_path_escape_is_rejected_before_loading(tmp_path):
    root = tmp_path / "packs"
    shutil.copytree(PACK_ROOT, root)
    (root / "product-discovery/SKILL.md").write_text("Run an unreviewed script")
    with pytest.raises(ProviderError, match="integrity"):
        SkillRegistry(root)
    shutil.copyfile(PACK_ROOT / "product-discovery/SKILL.md", root / "product-discovery/SKILL.md")
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["skills"][0]["files"]["../outside"] = "0" * 64
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ProviderError, match="integrity"):
        SkillRegistry(root)


def test_exact_skill_evidence_reaches_provider_and_download_without_altering_approvals(service):
    captured = []

    class Capture(MockProvider):
        def complete(self, stage, schema, context, system):
            captured.append(system)
            return super().complete(stage, schema, context, system)

    service.provider = Capture()
    project_id, _ = service.create(CreateProject(idea="Build a task tracker", kind="cli", request_key="expertise-proof"))
    service.make_plan(service.snapshot(project_id)["run_id"])
    p = service.snapshot(project_id)
    assert not p["approved"] and p["state"] == "awaiting_approval"
    evidence = next(event["expertise"] for event in p["events"] if "expertise" in event)
    assert evidence["registry_sha256"] == registry().digest
    assert "Product analyst and architect" in captured[0]
    service.approve(project_id, ApprovePlan(version=1, digest=p["plan_digest"], requirements_approved=True, design_approved=True))
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    p = service.snapshot(project_id)
    assert p["state"] == "completed"
    assert all(agent["skills"] for agent in p["agents"])
    with zipfile.ZipFile(io.BytesIO(service.download(project_id))) as bundle:
        output = json.loads(bundle.read("AGENT_EVIDENCE.json"))
    assert len(output["agents"]) == 3
    assert any(event.get("expertise") for event in output["events"])


def test_studio_status_is_read_only_and_does_not_reserve_model_attempts(service):
    with TestClient(create_app(service.settings, service)) as client:
        before = client.get("/api/provider-status").json()
        response = client.get("/api/studio")
        after = client.get("/api/provider-status").json()
    assert response.status_code == 200
    data = response.json()
    assert data["runtime"]["generation_requests"] == 0
    assert data["release"]["public_ready"] is False
    assert before["live_attempts_used"] == after["live_attempts_used"]


def test_local_diagnostics_only_calls_loopback_metadata_and_caches(monkeypatch):
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        assert request.url.host == "127.0.0.1"
        assert request.url.path not in {"/api/chat", "/api/generate", "/api/pull"}
        responses = {
            "/api/version": {"version": "test"},
            "/api/tags": {"models": [{"name": Settings(_env_file=None).ollama_model, "size": 100, "digest": "a" * 64,
                                      "details": {"parameter_size": "7B", "quantization_level": "Q4"}}]},
            "/api/show": {},
            "/api/ps": {"models": [{"name": Settings(_env_file=None).ollama_model, "size": 100, "size_vram": 100, "context_length": 8192}]},
        }
        import httpx
        return httpx.Response(200, json=responses[request.url.path])

    import httpx
    real_client = httpx.Client
    monkeypatch.setattr("app.local_runtime.httpx.Client", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    runtime = LocalRuntime(Settings(_env_file=None, provider="ollama"))
    value = runtime.inspect()
    assert value["state"] == "ready" and value["gpu_fraction"] == 1
    assert runtime.inspect() == value and len(calls) == 4


def test_remote_model_diagnostics_are_rejected_without_generation(monkeypatch):
    import httpx
    real_client = httpx.Client
    def handler(request):
        values = {"/api/version": {}, "/api/tags": {"models": [{"name": Settings(_env_file=None).ollama_model}]},
                  "/api/show": {"remote_host": "remote.example"}}
        assert request.url.path != "/api/ps"
        return httpx.Response(200, json=values[request.url.path])
    monkeypatch.setattr("app.local_runtime.httpx.Client", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    assert LocalRuntime(Settings(_env_file=None, provider="ollama")).inspect()["state"] == "rejected"
