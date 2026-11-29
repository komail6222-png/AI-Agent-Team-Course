import os

import pytest

from app.config import Settings
from app.db import Base, database
from app.schemas import QualityResult
from app.service import ProjectService


class SimulatedSandbox:
    """Only a controller test double. It never executes or claims to verify generated code."""

    def __init__(self, results=None):
        self.results = list(results or ["passed"])
        self.calls = 0

    def readiness(self):
        return True, "Controller test double; no sandbox execution"

    def check(self, directory):
        self.calls += 1
        status = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        return QualityResult(
            status=status,
            executed=status != "blocked",
            exit_code=0 if status == "passed" else 1,
            log="SIMULATED controller evidence; generated code was not executed.",
            backend="test-double",
        )


@pytest.fixture
def service(tmp_path, monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL", "sqlite:///" + str(tmp_path / "test.db"))
    if not url.startswith("sqlite") and not url.rsplit("/", 1)[-1].endswith("_test"):
        raise RuntimeError("Test database name must end with _test; refusing to reset any other database")
    settings = Settings(
        _env_file=None,
        database_url=url,
        local_preview=url.startswith("sqlite"),
        artifact_root=tmp_path / "artifacts",
        live_control_path=tmp_path / "live-control.json",
    )
    engine, sessions = database(url)
    if not url.startswith("sqlite"):
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    controller = ProjectService(sessions, settings, SimulatedSandbox())
    monkeypatch.setattr("app.service.sleep", lambda seconds: None)
    yield controller
    controller.close()
    engine.dispose()
