"""Local live-call switch; neither reads a credential nor contacts an AI provider."""

import json


def paused(path):
    try:
        if not path.exists():
            return False
        if path.stat().st_size > 4096:
            return True
        value = json.loads(path.read_text(encoding="utf-8"))
        return value.get("paused") is not False
    except (OSError, ValueError, AttributeError):
        return True  # Unreadable/invalid control files fail closed.
