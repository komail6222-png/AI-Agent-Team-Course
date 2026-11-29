import os
from pathlib import Path

import pytest

from app.artifacts import ArtifactStore
from app.config import Settings
from app.db import uid
from app.providers import MockProvider
from app.sandbox import DockerSandbox
from app.schemas import SourceFile
from test_workflow import approved


def actual_sandbox():
    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Real sandbox checks require RUN_DOCKER_TESTS=1")
    sandbox = DockerSandbox(Settings())
    ready, message = sandbox.readiness()
    assert ready, message
    return sandbox


def sample_directory(files):
    store = ArtifactStore(Path(".local/safety-tests"))
    run_id = uid()
    store.write(
        run_id,
        0,
        [
            SourceFile(path="app.py", content="# untrusted fixture\n"),
            SourceFile(path="tests/test_checks.py", content=files),
        ],
    )
    return store.directory(run_id, 0)


@pytest.mark.docker
def test_real_sandbox_enforces_user_network_mount_and_cgroup_limits():
    sandbox = actual_sandbox()
    directory = sample_directory("""import os
import socket
from pathlib import Path
import pytest

CGROUP = Path("/sys/fs/cgroup")
V2 = (CGROUP / "cgroup.controllers").exists()  # cgroup v2 (Docker Desktop/WSL); else v1 (some Linux hosts, CI)

def read(name):
    return (CGROUP / name).read_text().split()

def test_controls():
    assert os.getuid() == 65534
    assert not Path("/var/run/docker.sock").exists()
    assert not os.environ.get("OPENAI_API_KEY")
    assert not os.environ.get("MYSQL_PASSWORD")
    assert int(read("pids.max" if V2 else "pids/pids.max")[0]) <= 64
    assert int(read("memory.max" if V2 else "memory/memory.limit_in_bytes")[0]) <= 256 * 1024 * 1024
    quota, period = read("cpu.max") if V2 else (read("cpu/cpu.cfs_quota_us")[0], read("cpu/cpu.cfs_period_us")[0])
    assert int(quota) > 0 and int(quota) / int(period) <= 1
    with pytest.raises(OSError):
        Path("/workspace/escape.txt").write_text("cannot write")
    with pytest.raises(OSError):
        Path("/etc/escape.txt").write_text("cannot write")
    with socket.socket() as connection:
        connection.settimeout(1)
        with pytest.raises(OSError):
            connection.connect(("1.1.1.1", 80))
""")
    result = sandbox.check(directory)
    assert result.status == "passed" and result.executed, result.log


@pytest.mark.docker
@pytest.mark.parametrize(
    "code",
    [
        'import pytest\n@pytest.mark.skip(reason="not executed")\ndef test_skip():\n    assert True\n',
        "import os\ndef test_exit_before_evidence():\n    os._exit(0)\n",
    ],
)
def test_skipped_or_missing_checks_cannot_pass(code):
    sandbox = actual_sandbox()
    result = sandbox.check(sample_directory(code))
    assert result.status == "failed" and result.executed
    assert "evidence check failed" in result.log


@pytest.mark.docker
def test_actual_generated_code_timeout_is_bounded():
    sandbox = actual_sandbox()
    sandbox.settings.sandbox_timeout_seconds = 2
    result = sandbox.check(sample_directory("import time\ndef test_timeout():\n    time.sleep(20)\n"))
    assert result.status == "failed" and result.executed
    assert "time limit" in result.log


class BrokenOnceProvider(MockProvider):
    def complete(self, stage, schema, context, system):
        value, tokens = super().complete(stage, schema, context, system)
        if stage == "development":
            if context["repair_attempt"] == 0:
                value["files"][0]["content"] = value["files"][0]["content"].replace(
                    "text = text.strip()", 'text = "broken"'
                )
            else:
                assert context["quality"]["status"] == "failed"
                assert context["quality"]["log"] and context["current_files"]
        return value, tokens


@pytest.mark.docker
def test_complete_real_docker_repair_uses_failed_check_feedback(service):
    service.sandbox = actual_sandbox()
    service.provider = BrokenOnceProvider()
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    p = service.snapshot(project_id)
    assert p["state"] == "completed" and p["repairs"] == 1, p["error"]
    assert [q["status"] for q in p["quality"]] == ["failed", "passed"]
    assert all(q["executed"] and q["backend"] == "docker" for q in p["quality"])
