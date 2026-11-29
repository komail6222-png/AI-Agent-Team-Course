"""Use the configured native/WSL Docker CLI without embedding secrets or shell commands."""

import subprocess
import sys
from app.config import Settings
from app.sandbox import DockerSandbox

if len(sys.argv) < 2:
    raise SystemExit("Usage: uv run python -m scripts.docker <docker arguments>")
raise SystemExit(subprocess.call(DockerSandbox(Settings()).cli() + sys.argv[1:]))
