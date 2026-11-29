from pathlib import Path
import os

import pytest

from app.artifacts import ArtifactStore
from app.config import Settings
from app.providers import MockProvider
from app.sandbox import DockerSandbox
from app.schemas import CodeOutput


def test_sandbox_command_enforces_isolation(tmp_path):
    settings = Settings(_env_file=None)
    command = DockerSandbox(settings).command(tmp_path, "test-container")
    for flag in ["--read-only", "--cap-drop", "--security-opt", "--pids-limit", "--memory", "--cpus"]:
        assert flag in command
    assert command[command.index("--network") + 1] == "none"
    assert command[command.index("--user") + 1] == "65534:65534"
    assert "readonly" in command[command.index("--mount") + 1]
    assert not any("docker.sock" in value or "OPENAI_API_KEY" in value for value in command)


@pytest.mark.docker
@pytest.mark.parametrize("kind", ["cli", "web"])
def test_real_docker_generated_project(tmp_path, kind):
    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Set RUN_DOCKER_TESTS=1 after building the sandbox image")
    settings = Settings(artifact_root=Path(".local/docker-tests"))
    sandbox = DockerSandbox(settings)
    ready, message = sandbox.readiness()
    assert ready, message
    mock = MockProvider()
    plan = mock.complete("planning", None, {"idea": "Build a task tracker", "kind": kind}, "")[0]
    code = CodeOutput.model_validate(mock.complete("development", None, {"plan": plan}, "")[0])
    from app.db import uid

    store = ArtifactStore(settings.artifact_root)
    run_id = uid()
    store.write(run_id, 0, code.files)
    result = sandbox.check(store.directory(run_id, 0))
    assert result.executed and result.status == "passed", result.log


def test_captured_logs_redact_recognisable_credentials_but_keep_domain_values():
    from app.sandbox import redact

    # Fake values are assembled at runtime so the repository secret scanner never sees a credential literal.
    key = 'sk-' + 'A1b2C3d4' * 4
    pem = '-----BEGIN RSA ' + 'PRIVATE KEY-----'
    log = ("E   assert {'password': 'hunter2', 'strength': 'weak'} == {'strength': 'strong'}\n"
           f"leaked {key} and ghp_{'x' * 36} and AKIA{'B' * 16}\n"
           "Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345\n"
           + pem + "\nMIIEow\n-----END RSA " + "PRIVATE KEY-----\n")
    cleaned = redact(log)
    assert "'password': 'hunter2'" in cleaned and "'strength': 'weak'" in cleaned
    for secret in (key, 'ghp_', 'AKIA', 'abcdefghijklmnopqrstuvwxyz012345', 'MIIEow'):
        assert secret not in cleaned
    assert cleaned.count('[REDACTED]') == 5
