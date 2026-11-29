"""Start a project-owned loopback Ollama instance without changing Windows script/security policy."""

import json
import os
from pathlib import Path
import socket
import subprocess
import time

import httpx


def main():
    if os.name != "nt":
        raise SystemExit("This launcher is for Windows. Start local Ollama with OLLAMA_NO_CLOUD=1 on your platform.")
    root = Path(__file__).resolve().parents[1]
    local = root / ".local"
    local.mkdir(exist_ok=True)
    executable = Path(os.environ["LOCALAPPDATA"]) / "Programs/Ollama/ollama.exe"
    if not executable.is_file():
        raise SystemExit("Install Ollama for Windows first.")
    pid_file = local / "ollama-project.pid"
    with socket.socket() as probe:
        listening = probe.connect_ex(("127.0.0.1", 11435)) == 0
    if listening:
        # Inspect only process identity; do not stop an existing or unowned listener.
        check = subprocess.run(["powershell", "-NoProfile", "-Command",
            "$taskPid=(Get-NetTCPConnection -LocalPort 11435 -State Listen).OwningProcess; "
            "Get-CimInstance Win32_Process -Filter \"ProcessId=$taskPid\" | "
            "Select-Object ProcessId,ExecutablePath,CommandLine | ConvertTo-Json"],
            capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            process = json.loads(check.stdout)
            owned = (pid_file.read_text().strip() == str(process["ProcessId"])
                     and Path(process["ExecutablePath"]) == executable and "serve" in process["CommandLine"])
        except (OSError, ValueError, KeyError, TypeError):
            owned = False
        if not owned:
            raise SystemExit("Port 11435 is occupied by another process; it was not changed.")
        print("Project Ollama is already listening on 127.0.0.1:11435.")
        return
    environment = os.environ.copy()
    environment.update(OLLAMA_HOST="127.0.0.1:11435", OLLAMA_NO_CLOUD="1", OLLAMA_FLASH_ATTENTION="1",
                       OLLAMA_KV_CACHE_TYPE="q8_0", OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_NUM_PARALLEL="1")
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GH_TOKEN", "GITHUB_TOKEN",
                 "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        environment.pop(name, None)
        environment.pop(name.lower(), None)
    with (local / "ollama-project.stdout.log").open("wb") as output:
        with (local / "ollama-project.stderr.log").open("wb") as errors:
            process = subprocess.Popen([str(executable), "serve"], cwd=root, env=environment,
                stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    pid_file.write_text(str(process.pid), encoding="utf-8")
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=2) as client:
        for _ in range(30):
            if process.poll() is not None:
                break
            try:
                if client.get("http://127.0.0.1:11435/api/version").status_code == 200:
                    print("Project Ollama ready on 127.0.0.1:11435; cloud disabled, q8 cache, one model/worker.")
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
    raise SystemExit("Project Ollama did not become ready. Review its ignored local startup log.")


if __name__ == "__main__":
    main()
