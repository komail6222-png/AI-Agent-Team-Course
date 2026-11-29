"""Prepare the first small live batch without sending an AI request or displaying credentials."""

import argparse
import json
import os
from pathlib import Path
import re
import tempfile
from time import sleep

from sqlalchemy import func, select

from app.config import Settings
from app.db import ProviderCall, database
from app.runtime import RuntimeKeeper, wait_database


MANAGED = {"PROVIDER", "LIVE_CALL_LIMIT", "LIVE_INPUT_MAX_BYTES", "LOCAL_CALL_LIMIT",
           "OLLAMA_MODEL", "OLLAMA_URL", "OLLAMA_CONTEXT_TOKENS", "OLLAMA_TIMEOUT_SECONDS", "WEB_BUILD_MODE"}


def prepare(settings, used, *, activate=False):
    if settings.openai_model != "gpt-4.1-mini":
        raise ValueError("The first batch requires the reviewed gpt-4.1-mini model.")
    if settings.provider != "mock" or settings.live_call_limit != 0:
        raise ValueError("Live configuration is already changed. Review its ledger before increasing limits.")
    if used:
        raise ValueError("Existing live reservations need review before preparing another experiment batch.")
    if activate and not settings.openai_api_key.strip():
        raise ValueError("Enter OPENAI_API_KEY in the ignored local .env first; do not send it in chat.")
    return {"PROVIDER": "openai", "LIVE_CALL_LIMIT": "10", "LIVE_INPUT_MAX_BYTES": "64000"}


def patch_local(path, updates, original):
    """Preserve unrelated bytes, including credentials; refuse ambiguous or concurrent edits."""
    revised = original
    for name, value in updates.items():
        if name not in MANAGED:
            raise ValueError("Refusing to edit a credential or unmanaged setting.")
        pattern = rb"(?m)^[ \t]*(?:export[ \t]+)?" + name.encode() + rb"[ \t]*=[^\r\n]*"
        if len(re.findall(pattern, revised)) > 1:
            raise ValueError("Duplicate managed settings in .env need local review.")
        line = f"{name}={value}".encode()
        if re.search(pattern, revised):
            revised = re.sub(pattern, lambda _: line, revised)
        else:
            newline = b"\r\n" if b"\r\n" in revised else b"\n"
            if revised and not revised.endswith(b"\n"):
                revised += newline
            revised += line + newline
    if path.read_bytes() != original:
        raise ValueError("Local settings changed during preparation; retry after finishing your edit.")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".env.activation-", dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(revised)
        for attempt in range(4):
            if path.read_bytes() != original:
                raise ValueError("Local settings changed; existing file was preserved.")
            try:
                os.replace(temp_path, path)
                break
            except PermissionError:
                if attempt == 3:
                    raise
                sleep(0.1 * (attempt + 1))  # Short bounded retry for Windows/OneDrive file locks.
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--activate", action="store_true", help="Enable the first batch after local key entry")
    args = parser.parse_args()
    path = Path(".env")
    if not path.is_file():
        raise SystemExit("Existing local .env is required; database settings will not be regenerated.")
    original = path.read_bytes()
    overrides = MANAGED | {"OPENAI_MODEL", "OPENAI_API_KEY"}
    if any(name in os.environ for name in overrides):
        raise SystemExit("Environment overrides are present; resolve them locally before activation.")
    settings = Settings()
    keeper = RuntimeKeeper(settings)
    keeper.start()
    engine, sessions = database(settings.database_url)
    try:
        wait_database(engine)
        with sessions() as db:
            used = db.scalar(select(func.count()).select_from(ProviderCall).where(ProviderCall.provider.notin_(["mock", "ollama"])))
        updates = prepare(settings, used, activate=args.activate)
        if args.activate:
            patch_local(path, updates, original)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit("Local preparation failed; no AI request was sent and credentials were not displayed.") from None
    finally:
        engine.dispose()
        keeper.close()
    print(json.dumps({
        "activated": args.activate, "approved_budget_sar": 200, "initial_live_attempt_cap": 10,
        "input_max_bytes": 64000, "completion_max_tokens": 12000,
        "model": settings.openai_model, "key_present": bool(settings.openai_api_key.strip()),
        "paid_requests_sent": 0,
        "next_step": "Restart the single server and review a new live plan." if args.activate
        else "Enter the key locally, then run this command with --activate.",
    }, indent=2))


if __name__ == "__main__":
    main()
