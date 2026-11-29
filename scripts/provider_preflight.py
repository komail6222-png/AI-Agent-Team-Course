"""Read-only local readiness report. Never constructs a provider client or sends an AI request."""

import argparse
import json
import os

from sqlalchemy import func, select
from app.config import Settings
from app.db import ProviderCall, database
from app.runtime import RuntimeKeeper, wait_database
from app.live_control import paused


def report(settings, used=None, local_used=None):
    return {
        "provider": settings.provider,
        "model": settings.ollama_model if settings.provider == "ollama" else settings.openai_model,
        "local_model": settings.ollama_model,
        "local_call_limit": settings.local_call_limit,
        "used_local_attempts": local_used,
        "local_timeout_seconds": settings.ollama_timeout_seconds,
        "local_context_tokens": settings.ollama_context_tokens,
        "api_key_configured": bool(settings.openai_api_key.strip()),
        "live_call_limit": settings.live_call_limit,
        "live_input_max_bytes": settings.live_input_max_bytes,
        "live_calls_paused": paused(settings.live_control_path),
        "used_live_attempts": used,
        "remaining_live_attempts": max(0, settings.live_call_limit - used) if used is not None else None,
        "request_timeout_seconds": settings.provider_timeout_seconds,
        "additional_retries": settings.provider_retries,
        "max_attempts_per_operation": settings.provider_retries + 1,
        "max_completion_tokens_per_attempt": 12000,
        "paid_requests_sent_by_preflight": 0,
        "environment_overrides": [
            name
            for name in (
                "PROVIDER",
                "OPENAI_API_KEY",
                "OPENAI_MODEL",
                "LIVE_CALL_LIMIT",
                "LIVE_INPUT_MAX_BYTES",
                "PROVIDER_TIMEOUT_SECONDS",
                "PROVIDER_RETRIES",
            )
            if name in os.environ
        ],
        "live_configuration_enabled": settings.provider == "openai"
        and bool(settings.openai_api_key.strip())
        and settings.live_call_limit > 0
        and not paused(settings.live_control_path),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database", action="store_true", help="Read persistent call count from the configured database"
    )
    args = parser.parse_args()
    settings = Settings()
    used = local_used = None
    if args.database:
        keeper = RuntimeKeeper(settings)
        keeper.start()
        engine, sessions = database(settings.database_url)
        try:
            wait_database(engine)
            with sessions() as db:
                used = db.scalar(
                    select(func.count()).select_from(ProviderCall).where(ProviderCall.provider.notin_(["mock", "ollama"]))
                )
                local_used = db.scalar(select(func.count()).select_from(ProviderCall)
                                       .where(ProviderCall.provider == "ollama"))
        except Exception:
            raise SystemExit(
                "Cannot read the call ledger. Check database connectivity/migrations; no AI request was made."
            ) from None
        finally:
            keeper.close()
            engine.dispose()
    print(json.dumps(report(settings, used, local_used), indent=2))


if __name__ == "__main__":
    main()
