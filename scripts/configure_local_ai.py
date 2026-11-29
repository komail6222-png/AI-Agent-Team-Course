"""Enable downloaded local inference while preserving cloud credentials, pause and allowance."""

import argparse
from pathlib import Path

import httpx
from sqlalchemy import func, select

from app.config import Settings
from app.db import ProviderCall, database
from app.runtime import RuntimeKeeper, wait_database
from scripts.activate_live import patch_local


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--additional-attempts", type=int, default=20)
    parser.add_argument("--model", help="Select an already downloaded model explicitly; never a fallback")
    parser.add_argument("--keep-limit", action="store_true", help="Preserve the current local cap when changing model")
    parser.add_argument("--url", help="Explicit loopback server address, such as the project server on port 11435")
    parser.add_argument("--web-build-mode", choices=["guided", "direct"], help="Explicit web generation strategy")
    args = parser.parse_args()
    if not 1 <= args.additional_attempts <= 20:
        raise SystemExit("Use between 1 and 20 additional local attempts per experiment batch.")
    settings = Settings(ollama_url=args.url) if args.url else Settings()
    path = Path(".env")
    original = path.read_bytes()
    with httpx.Client(trust_env=False, timeout=10, follow_redirects=False) as client:
        try:
            result = client.get(settings.ollama_url.rstrip("/") + "/api/tags").raise_for_status().json()
        except (httpx.HTTPError, ValueError):
            raise SystemExit("Ollama is unavailable; existing local settings were preserved.") from None
    models = [m.get("name") for m in result.get("models", [])]
    selected_model = args.model or settings.ollama_model
    if selected_model not in models:
        raise SystemExit("Download the configured Ollama model first; no cloud fallback is used.")
    with httpx.Client(trust_env=False, timeout=10, follow_redirects=False) as client:
        details = client.post(settings.ollama_url.rstrip("/") + "/api/show", json={"model": selected_model})
        details.raise_for_status()
        model_details = details.json()
    if model_details.get("remote_host") or model_details.get("remote_model") or "cloud" in selected_model.lower():
        raise SystemExit("Cloud-backed Ollama models are not authorized for local inference.")
    keeper = RuntimeKeeper(settings)
    keeper.start()
    engine, sessions = database(settings.database_url)
    try:
        wait_database(engine)
        with sessions() as db:
            used = db.scalar(select(func.count()).select_from(ProviderCall).where(ProviderCall.provider == "ollama"))
        limit = settings.local_call_limit if args.keep_limit else used + args.additional_attempts
        if limit <= used:
            raise SystemExit("Local attempt limit is exhausted; review the ledger before granting another batch.")
        updates = {"PROVIDER": "ollama", "OLLAMA_MODEL": selected_model,
                   "OLLAMA_URL": settings.ollama_url, "LOCAL_CALL_LIMIT": str(limit)}
        if args.web_build_mode:
            updates["WEB_BUILD_MODE"] = args.web_build_mode
        patch_local(path, updates, original)
    finally:
        engine.dispose()
        keeper.close()
    print(f"Configured local model {selected_model}; {limit - used} remaining local attempts. "
          "No generation request sent; cloud key, pause and allowance were preserved.")


if __name__ == "__main__":
    main()
