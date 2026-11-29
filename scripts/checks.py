"""Run tests with a new workspace-local temporary directory and safe evidence paths."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from app.config import Settings
from app.db import database
from app.runtime import RuntimeKeeper, wait_database

parser = argparse.ArgumentParser()
parser.add_argument("--mysql", action="store_true", help="Reset ONLY the separate agent_team_test database")
parser.add_argument("--docker", action="store_true", help="Run real disposable-container checks")
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
temporary = (root / ".local" / "test-temp" / uuid4().hex).resolve()
if root not in temporary.parents or temporary.exists():
    raise SystemExit("Unsafe or reused test temporary directory")
temporary.parent.mkdir(parents=True, exist_ok=True)
env = os.environ.copy()
env.pop("TEST_DATABASE_URL", None)
env["RUN_DOCKER_TESTS"] = "1" if args.docker else "0"
settings = Settings()
keeper = RuntimeKeeper(settings)
keeper.start()
if args.mysql:
    from sqlalchemy.engine import make_url

    url = make_url(settings.database_url).set(database="agent_team_test")
    env["TEST_DATABASE_URL"] = url.render_as_string(hide_password=False)
    engine, _ = database(settings.database_url)
    wait_database(engine)
    engine.dispose()
suite = "mysql" if args.mysql else "unit"
if args.docker:
    suite += "-docker"
(root / "test-results").mkdir(exist_ok=True)
command = [
    sys.executable,
    "-m",
    "pytest",
    "-q",
    "--tb=short",
    f"--basetemp={temporary}",
    f"--junitxml={root / 'test-results' / (suite + '.xml')}",
]
if not args.docker:
    command += ["-m", "not docker"]
try:
    result = subprocess.call(command, cwd=root, env=env)
finally:
    keeper.close()
raise SystemExit(result)
