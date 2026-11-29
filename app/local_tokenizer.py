"""Optional exact token counting through this project's owned offline native model engine."""

import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

import httpx


def count_local_tokens(settings, model, messages):
    url = urlsplit(settings.ollama_url)
    if os.name != "nt" or url.hostname not in {"localhost", "127.0.0.1"} or url.port != 11435:
        return None
    try:
        root = Path(__file__).resolve().parents[1]
        parent = int((root / ".local/ollama-project.pid").read_text().strip())
        if not 0 < parent < 2**32:
            return None
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=3) as client:
            models = client.get(settings.ollama_url.rstrip("/") + "/api/ps").raise_for_status().json()
            if not any(item.get("name") == model for item in models.get("models", [])):
                return None
            command = (f"Get-CimInstance Win32_Process -Filter \"ParentProcessId={parent} AND "
                       "Name='llama-server.exe'\" | Select-Object ExecutablePath,CommandLine | ConvertTo-Json")
            process = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                capture_output=True, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW)
            record = json.loads(process.stdout)
            expected = Path(os.environ["LOCALAPPDATA"]) / "Programs/Ollama/lib/ollama/llama-server.exe"
            if not isinstance(record, dict) or Path(record["ExecutablePath"]) != expected:
                return None
            arguments = record["CommandLine"]
            port = re.search(r"--port\s+(\d+)\b", arguments)
            if not port or "--offline" not in arguments or not re.search(r"--host\s+127\.0\.0\.1\b", arguments):
                return None
            address = f"http://127.0.0.1:{int(port.group(1))}/tokenize"
            total = 0
            for message in messages:
                response = client.post(address, json={"content": message["content"], "add_special": False,
                                                     "parse_special": False, "with_pieces": False})
                ids = response.raise_for_status().json()["tokens"]
                if not isinstance(ids, list) or not all(isinstance(value, int) for value in ids):
                    return None
                total += len(ids)
            return total
    except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError, subprocess.TimeoutExpired):
        return None  # Fail safely to a conservative byte bound; never truncate or change provider.
