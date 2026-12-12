"""Verify that a hosted request arrived through the project's signed Netlify proxy.

Netlify signs every proxied request with an HS256 JSON Web Signature in the ``x-nf-sign`` header when
the redirect rule names a secret (``signed = "NETLIFY_PROXY_SECRET"``). The hosted pilot rejects requests
without a valid signature, so the origin server cannot be used directly to bypass the proxy and its HTTPS
front door. The signature proves the proxy path only; user identity still comes from the sign-in session.
"""

import base64
import hashlib
import hmac
import json
import os
import time

HEADER = "x-nf-sign"
CLOCK_SKEW_SECONDS = 60


def _decode(segment):
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def encode_signature(secret, claims):
    """Create a Netlify-compatible signature. Used by tests and local proxy rehearsals only."""
    def part(value):
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    signing_input = f"{part({'alg': 'HS256', 'typ': 'JWT'})}.{part(claims)}"
    mac = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{base64.urlsafe_b64encode(mac).rstrip(b'=').decode()}"


class EdgeSignature:
    def __init__(self, secret):
        if not secret or len(secret) < 32:
            raise RuntimeError("NETLIFY_PROXY_SECRET must contain at least 32 characters")
        self.secret = secret.encode()

    @classmethod
    def from_environment(cls, environ=None):
        """Return a verifier, or None when the deployment does not use the signed proxy."""
        secret = (environ if environ is not None else os.environ).get("NETLIFY_PROXY_SECRET", "")
        return cls(secret) if secret else None

    def valid(self, token, now=None):
        if not token or token.count(".") != 2 or len(token) > 4096:
            return False
        header, payload, signature = token.split(".")
        try:
            expected = hmac.new(self.secret, f"{header}.{payload}".encode(), hashlib.sha256).digest()
            if not hmac.compare_digest(expected, _decode(signature)):
                return False
            if json.loads(_decode(header)).get("alg") != "HS256":
                return False
            claims = json.loads(_decode(payload))
        except (ValueError, TypeError, AttributeError):
            return False
        if not isinstance(claims, dict) or claims.get("iss") != "netlify":
            return False
        expiry = claims.get("exp")
        current = time.time() if now is None else now
        return isinstance(expiry, (int, float)) and expiry + CLOCK_SKEW_SECONDS >= current
