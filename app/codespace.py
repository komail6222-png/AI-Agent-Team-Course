"""Browser origins for forwarded or hosted deployments.

Local runs have no forwarded origin. GitHub Codespaces derives both origins from its private forwarded
ports. The hosted pilot names its public HTTPS origins explicitly, because the browser reaches the
controller and the preview gateway through separate proxy sites rather than their loopback ports.
"""

import os
import re
from urllib.parse import urlsplit

HOSTED_ORIGIN_VARIABLES = {8000: "PUBLIC_WORKSPACE_ORIGIN", 8002: "PUBLIC_PREVIEW_ORIGIN"}


def hosted_origin(port):
    variable = HOSTED_ORIGIN_VARIABLES.get(port)
    value = os.environ.get(variable, "").strip() if variable else ""
    if not value:
        return None
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.path not in {"", "/"} or parts.query
            or parts.fragment or parts.username or parts.password):
        raise RuntimeError(f"{variable} must be an HTTPS origin such as https://example.netlify.app")
    return f"https://{parts.netloc.lower()}"


def forwarded_origin(port):
    hosted = hosted_origin(port)
    if hosted:
        return hosted
    if os.environ.get("CODESPACES") != "true":
        return None
    name = os.environ.get("CODESPACE_NAME", "")
    domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,55}[a-z0-9])?", name) or domain != "app.github.dev":
        raise RuntimeError("Missing or invalid GitHub Codespaces forwarding configuration")
    return f"https://{name}-{port}.{domain}"
