import json
from hashlib import sha256

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.preview import PreviewManager
from app.sandbox_worker import UnixSandbox, create_worker_app
from app.schemas import QualityResult
from test_docker_safety import actual_sandbox


def through_worker(tmp_path, sandbox):
    settings = Settings(_env_file=None)
    socket = tmp_path / "worker.sock"
    worker = create_worker_app(settings, socket, staging_root=tmp_path, sandbox=sandbox)

    async def unix_scope(scope, receive, send):
        await worker({**scope, "server": (str(socket), None)}, receive, send)

    client = TestClient(unix_scope)

    def forward(request):
        return client.request(request.method, request.url.path, content=request.content)

    return worker, client, UnixSandbox(socket, 60, httpx.MockTransport(forward))


def test_checks_transfer_only_the_recorded_source_and_deny_other_transports(tmp_path):
    class Probe:
        def readiness(self):
            return True, "ready"

        def check(self, directory):
            assert sorted(p.name for p in directory.iterdir()) == ["app.py"]
            assert (directory / "app.py").read_bytes() == b"# checked\n"
            return QualityResult(status="passed", executed=True, exit_code=0)

    worker, client, sandbox = through_worker(tmp_path, Probe())
    assert TestClient(worker).get("/ready").status_code == 403
    assert sandbox.readiness()[0]
    bad = {"files": [{"path": "../credentials.json", "content": "private"}]}
    response = client.post("/jobs", json=bad)
    assert response.status_code == 422 and "private" not in response.text
    assert client.post("/jobs", json={**bad, "command": "unexpected"}).status_code == 422
    assert client.post("/jobs", content=b" " * 6_200_001).status_code == 413
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_bytes(b"# checked\n")
    (source / "unregistered.py").write_text("# Excluded", encoding="utf-8")
    records = [{"path": "app.py", "sha256": sha256(b"# checked\n").hexdigest()}]
    assert sandbox.check_manifest(source, records).executed


def test_unavailable_worker_has_no_local_fallback(tmp_path):
    def unavailable(request):
        raise httpx.ConnectError("Worker not connected", request=request)

    backend = UnixSandbox(tmp_path / "worker.sock", 2, httpx.MockTransport(unavailable))
    assert not backend.readiness()[0]
    (tmp_path / "app.py").write_bytes(b"# fixture\n")
    result = backend.check_manifest(tmp_path, [{"path": "app.py", "sha256": sha256(b"# fixture\n").hexdigest()}])
    assert result.status == "blocked" and not result.executed


@pytest.mark.docker
def test_worker_runs_quality_and_preview_inside_real_docker(tmp_path):
    _, _, worker = through_worker(tmp_path, actual_sandbox())
    source = tmp_path / "source"
    source.mkdir()
    files = {
        "app.py": (
            "import os\n"
            "def application(environ, start_response):\n"
            "    start_response('200 OK', [('Content-Type', 'text/plain')])\n"
            "    return [str(os.getuid()).encode()]\n"
        ),
        "tests/test_app.py": (
            "import os\nfrom pathlib import Path\n"
            "def test_environment():\n"
            "    assert os.getuid() == 65534\n"
            "    assert not Path('/var/run/docker.sock').exists()\n"
        ),
    }
    (source / "tests").mkdir()
    manifest = {}
    for name, content in files.items():
        data = content.encode()
        (source / name).write_bytes(data)
        manifest[name] = sha256(data).hexdigest()
    result = worker.check_manifest(source, [{"path": p, "sha256": digest} for p, digest in manifest.items()])
    assert result.status == "passed" and result.executed, result.log
    previews = PreviewManager(Settings(_env_file=None), worker)
    key = previews.create(source, manifest=manifest)
    status, mime, body, _ = previews.render(key, "GET", "/")
    assert (status, mime, body) == (200, "text/plain", b"65534")
    assert json.dumps(previews.sessions[key]["data"]) == "{}"
