"""Browser origins for the owner's GitHub-authenticated private forwarded ports."""

import os
import re


def forwarded_origin(port):
    if os.environ.get("CODESPACES") != "true":
        return None
    name = os.environ.get("CODESPACE_NAME", "")
    domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,55}[a-z0-9])?", name) or domain != "app.github.dev":
        raise RuntimeError("Missing or invalid GitHub Codespaces forwarding configuration")
    return f"https://{name}-{port}.{domain}"
