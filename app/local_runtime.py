"""Read-only loopback model diagnostics. Never generates, pulls, warms or forwards requests."""

from threading import Lock
from time import monotonic

import httpx


class LocalRuntime:
    def __init__(self, settings):
        self.settings = settings
        self.lock = Lock()
        self.cached = None
        self.expires = 0

    def inspect(self):
        if self.settings.provider != "ollama":
            return {"state": "not_selected", "message": "Select local Ollama in local configuration.",
                    "generation_requests": 0}
        with self.lock:
            if self.cached is not None and monotonic() < self.expires:
                return self.cached
            result = self._inspect()
            self.cached, self.expires = result, monotonic() + 10
            return result

    def _inspect(self):
        s = self.settings
        result = {"state": "unavailable", "model": s.ollama_model, "local_only": True,
                  "generation_requests": 0, "context_limit": s.ollama_context_tokens,
                  "keep_alive_seconds": s.ollama_keep_alive_seconds, "batch_size": s.ollama_batch_size,
                  "reasoning_enabled": s.ollama_reasoning, "configured_cpu_threads": s.ollama_cpu_threads,
                  "message": "Start the project-owned Ollama service, then refresh."}
        try:
            with httpx.Client(timeout=2, trust_env=False, follow_redirects=False) as client:
                base = s.ollama_url.rstrip("/")
                version = client.get(base + "/api/version").raise_for_status().json()
                tags = client.get(base + "/api/tags").raise_for_status().json()
                models = tags.get("models", [])
                selected = next((m for m in models if m.get("name") == s.ollama_model), None)
                result["server_version"] = str(version.get("version", "unknown"))[:50]
                if selected is None:
                    result.update(state="missing_model", message="Download the configured model with the local setup command.")
                    return result
                metadata = client.post(base + "/api/show", json={"model": s.ollama_model}).raise_for_status().json()
                if metadata.get("remote_host") or metadata.get("remote_model"):
                    result.update(state="rejected", message="Cloud-backed Ollama models are not permitted.")
                    return result
                running = client.get(base + "/api/ps").raise_for_status().json()
                loaded = next((m for m in running.get("models", []) if m.get("name") == s.ollama_model), None)
                details = selected.get("details", {})
                result.update(state="ready", model_available=True, model_loaded=loaded is not None,
                              model_digest=str(selected.get("digest", ""))[:64],
                              parameter_size=str(details.get("parameter_size", "unknown"))[:40],
                              quantization=str(details.get("quantization_level", "unknown"))[:40],
                              size_gb=round(int(selected.get("size", 0)) / 1024**3, 2),
                              message="Local model is installed. It loads on the next authorized build; this check sends no inference.")
                if loaded:
                    total = max(1, int(loaded.get("size", 0)))
                    result["gpu_fraction"] = min(1, max(0, int(loaded.get("size_vram", 0)) / total))
                    result["loaded_context"] = loaded.get("context_length")
            return result
        except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError):
            # Never return upstream bodies/headers, proxy settings or exception strings.
            return result


def release_readiness():
    return {"target": "public_web_later", "public_ready": False, "local_web_ready": True,
            "blockers": [
                "Connect verified sign-in and test project ownership with separate student accounts in the hosted environment.",
                "Place controller and preview behind separate HTTPS origins with reviewed origin/CSP configuration.",
                "Use a dedicated sandbox execution boundary; do not expose a host Docker socket to a public controller.",
                "Verify hosted backups, quotas, abuse controls and the actual deployment environment before release.",
            ]}
