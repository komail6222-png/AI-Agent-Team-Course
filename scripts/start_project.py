"""Start the local project workspace without changing configuration or sending AI requests."""

import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic, sleep
import webbrowser

import httpx

from app.config import Settings
from app.runtime import RuntimeKeeper


def start_service(label, command, root):
    """Report bounded startup without exposing subprocess output or local configuration."""
    print(f'Starting {label} (up to 60 seconds)...', flush=True)
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, timeout=60,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise SystemExit(f'{label} startup timed out after 60 seconds. Check the service and retry; configuration was preserved.') from None
    except OSError:
        raise SystemExit(f'{label} could not launch. Check the required executable and retry; configuration was preserved.') from None
    if result.returncode:
        raise SystemExit(f'{label} startup failed. Check the service using the README; configuration was preserved.')
    print(f'{label} startup command completed.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open", action="store_true", help="Open the workspace in your default browser")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--local-ai", action="store_true", help="Plan from your brief using local Ollama and separate SQLite storage")
    modes.add_argument("--demo", action="store_true", help="Use an isolated SQLite workspace and the fixed mock provider")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    if args.demo or args.local_ai:
        demo = root / ".local" / ("local-ai" if args.local_ai else "demo")
        demo.mkdir(parents=True, exist_ok=True)
        os.environ.update(LOCAL_PREVIEW="true", DATABASE_URL=f"sqlite:///{demo / 'workspace.db'}",
                          PROVIDER="ollama" if args.local_ai else "mock", ARTIFACT_ROOT=str(demo / "artifacts"), DOCKER_BACKEND="native")
    if args.local_ai:
        os.environ.setdefault("LOCAL_CALL_LIMIT", "30")
    settings = Settings()
    url = "http://127.0.0.1:8000"
    with socket.socket() as probe:
        listening = probe.connect_ex(("127.0.0.1", 8000)) == 0
    if listening:
        with httpx.Client(trust_env=False, timeout=25) as client:
            try:
                response = client.get(url + "/api/meta")
                response.raise_for_status()
                value = response.json()
                if not isinstance(value, dict) or not {"provider", "database", "repair_limit", "sandbox_ready"} <= value.keys():
                    raise ValueError("Unexpected service")
            except (httpx.HTTPError, ValueError):
                raise SystemExit(
                    "Port 8000 is occupied by an unrecognized or unavailable service. It was not changed."
                ) from None
        expected_database = "SQLite local preview" if settings.local_preview else "MySQL"
        if value["provider"] != settings.provider or value["database"] != expected_database:
            raise SystemExit("Port 8000 is running a different workspace. Close it before starting the selected mode.")
        print("Workspace already running:", url)
        if args.open:
            webbrowser.open(url)
        return
    keeper = RuntimeKeeper(settings)
    keeper.start()
    try:
        commands = []
        if settings.docker_backend == "wsl" and os.name != "nt":
            raise SystemExit("Select DOCKER_BACKEND=native on macOS or Linux.")
        if settings.docker_backend == "wsl":
            commands.append(('Docker in WSL', ["wsl", "-u", "root", "-e", "/usr/sbin/service", "docker", "start"]))
        if not settings.local_preview:
            commands.append(
                ('MySQL', [sys.executable, "-m", "scripts.docker", "compose", "up", "-d", "--wait", "mysql"])
            )
        if os.name == "nt" and settings.provider == "ollama" and settings.ollama_url.rstrip("/") == "http://127.0.0.1:11435":
            commands.append(('Local Ollama', [sys.executable, "-m", "scripts.start_local_ai"]))
        for label, command in commands:
            start_service(label, command, root)
        local = root / ".local"
        local.mkdir(exist_ok=True)
        with (
            (local / "server.stdout.log").open("wb") as output,
            (local / "server.stderr.log").open("wb") as errors,
        ):
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:create_app",
                    "--factory",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                    "--workers",
                    "1",
                ],
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=errors,
                creationflags=(subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0,
                start_new_session=os.name != "nt",
            )
        (local / "server-launcher.pid").write_text(str(process.pid), encoding="utf-8")
        deadline = monotonic() + 40
        with httpx.Client(trust_env=False, timeout=2) as client:
            while monotonic() < deadline and process.poll() is None:
                try:
                    if client.get(url).status_code == 200:
                        print("Workspace ready:", url)
                        print("One local worker; configuration unchanged; no AI request sent.")
                        if args.open:
                            webbrowser.open(url)
                        return
                except httpx.HTTPError:
                    pass
                sleep(0.3)
        if process.poll() is None:
            raise SystemExit(
                "Server is still initializing after 40 seconds. Review .local/server.stderr.log and retry this "
                "launcher to check the existing process; do not start a second worker."
            )
        raise SystemExit("Server exited during startup. Review .local/server.stderr.log before retrying.")
    finally:
        keeper.close()


if __name__ == "__main__":
    main()
