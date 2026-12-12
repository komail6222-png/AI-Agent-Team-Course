"""Hosted pilot entry point: team password accounts in front of the unchanged controller.

The browser reaches this server only through the signed Netlify proxy (see ``deploy/netlify``). Each
signed-in account becomes a stable owner key, so the existing ownership scope separates projects, runs,
files, downloads and previews between accounts. Local and Codespaces runs keep using ``app.main``.

Start it with one worker on loopback, behind the HTTPS reverse proxy:

    uv run --locked python -m uvicorn app.hosted:create_hosted_app --factory --host 127.0.0.1 --port 8000 --workers 1
"""

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response

from app.codespace import hosted_origin
from app.edge_signature import HEADER as EDGE_HEADER, EdgeSignature
from app.config import Settings
from app.main import create_app

COOKIE = "__Host-aat_session"
SESSION_SECONDS = 12 * 60 * 60
USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{1,31}")
MIN_PASSWORD_LENGTH = 10
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1
SCRYPT_MAXMEM = 64 * 1024 * 1024
MAX_FORM_BYTES = 4096
USER_FAILURES, ADDRESS_FAILURES, LOCK_SECONDS = 5, 20, 15 * 60
PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; form-action 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password, salt=None):
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Passwords need at least {MIN_PASSWORD_LENGTH} characters")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                            maxmem=SCRYPT_MAXMEM, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password, encoded):
    try:
        scheme, n, r, p, salt, digest = encoded.split("$")
        n, r, p = int(n), int(r), int(p)
        if scheme != "scrypt" or n > 2**17 or r > 16 or p > 4:
            return False
        expected = _unb64(digest)
        actual = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=n, r=r, p=p,
                                maxmem=SCRYPT_MAXMEM, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


# Compared against when an account does not exist, so unknown names cost the same as wrong passwords.
_ABSENT_ACCOUNT = hash_password("absent-account-placeholder", salt=b"\0" * 16)


def owner_key(username):
    return hashlib.sha256(f"ai-agent-team/hosted-account/{username}".encode()).hexdigest()


class Accounts:
    """Reads ``{"accounts": {"name": "scrypt$..."}}``; edits apply without restarting the server."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock = Lock()
        self.version = None
        self.entries = {}

    def load(self):
        stat = self.path.stat()
        version = (stat.st_mtime_ns, stat.st_size)
        with self.lock:
            if version != self.version:
                self.entries = self.parse(self.path.read_text("utf-8"))
                self.version = version
            return self.entries

    @staticmethod
    def parse(text):
        data = json.loads(text) if text.strip() else {}
        entries = data.get("accounts", {}) if isinstance(data, dict) else None
        if not isinstance(entries, dict):
            raise ValueError("The accounts file must contain an 'accounts' object")
        for name, encoded in entries.items():
            if not USERNAME.fullmatch(name) or not isinstance(encoded, str) or not encoded.startswith("scrypt$"):
                raise ValueError(f"Invalid account entry: {name!r}")
        return dict(entries)

    def get(self, username):
        try:
            return self.load().get(username)
        except (OSError, ValueError):
            return None  # An unreadable accounts file signs everyone out rather than failing open.

    def save(self, entries):
        self.parse(json.dumps({"accounts": entries}))
        temporary = self.path.with_name(self.path.name + ".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump({"accounts": dict(sorted(entries.items()))}, handle, indent=2)
            handle.write("\n")
        os.replace(temporary, self.path)


class Sessions:
    """Signed cookie: account, expiry and nonce. A password change or removal ends existing sessions."""

    def __init__(self, secret, accounts):
        self.secret = secret
        self.accounts = accounts

    def _mac(self, body, encoded):
        return _b64(hmac.new(self.secret, f"{body}|{encoded}".encode(), hashlib.sha256).digest())

    def issue(self, username, now=None):
        encoded = self.accounts.get(username)
        if encoded is None:
            raise ValueError("Unknown account")
        expiry = int(time.time() if now is None else now) + SESSION_SECONDS
        body = f"{username}:{expiry}:{secrets.token_urlsafe(12)}"
        return f"{body}:{self._mac(body, encoded)}"

    def verify(self, token, now=None):
        if not token or len(token) > 256 or token.count(":") != 3:
            return None
        username, expiry, nonce, mac = token.split(":")
        if not USERNAME.fullmatch(username) or not expiry.isdigit():
            return None
        if int(expiry) < (time.time() if now is None else now):
            return None
        encoded = self.accounts.get(username)
        if encoded is None or not hmac.compare_digest(mac, self._mac(f"{username}:{expiry}:{nonce}", encoded)):
            return None
        return username


class Throttle:
    def __init__(self):
        self.lock = Lock()
        self.failures = {}

    def blocked(self, keys, now):
        with self.lock:
            for key, limit in keys:
                count, since = self.failures.get(key, (0, now))
                if now - since > LOCK_SECONDS:
                    self.failures.pop(key, None)
                elif count >= limit:
                    return True
        return False

    def fail(self, keys, now):
        with self.lock:
            for key, _ in keys:
                count, since = self.failures.get(key, (0, now))
                self.failures[key] = (count + 1, since if now - since <= LOCK_SECONDS else now)

    def clear(self, keys):
        with self.lock:
            for key, _ in keys:
                self.failures.pop(key, None)


LOGIN_CSS = """
:root{color-scheme:light dark;font-family:system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f5f7;color:#1d2330}
main{width:min(380px,calc(100vw - 32px));background:#fff;border:1px solid #dde1e8;border-radius:14px;
padding:28px 26px;box-shadow:0 8px 30px rgba(20,30,50,.08)}
h1{font-size:1.35rem;margin:0 0 4px}p{margin:0 0 18px;color:#5b6475;line-height:1.5}
label{display:block;font-weight:600;margin:14px 0 6px}
input{width:100%;box-sizing:border-box;padding:10px 12px;border:1px solid #c7cdd8;border-radius:8px;font:inherit}
button{margin-top:20px;width:100%;padding:11px;border:0;border-radius:8px;background:#2453d6;color:#fff;
font:inherit;font-weight:600;cursor:pointer}button:focus-visible,input:focus-visible{outline:3px solid #8fb0ff}
.error{background:#fdecec;color:#9b1c1c;border-radius:8px;padding:10px 12px}.note{font-size:.85rem;margin-top:18px}
@media (prefers-color-scheme:dark){body{background:#12151c;color:#e8ebf2}main{background:#1b2029;border-color:#2c3340}
p{color:#a5adbd}input{background:#12151c;color:inherit;border-color:#3a4252}.error{background:#3a1717;color:#ffc9c9}}
"""


def page(title, body, status=200):
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} · AI Agent Team</title><link rel="stylesheet" href="/auth/login.css"></head>
<body><main>{body}</main></body></html>"""
    return Response(document, status_code=status, media_type="text/html", headers=PAGE_HEADERS)


def login_page(error=None):
    message = ('<p class="error" role="alert">Sign-in failed. Check the name and password, or wait a few '
               'minutes after repeated attempts.<br><span lang="ar" dir="rtl">تعذّر تسجيل الدخول.</span></p>'
               if error else "")
    return page("Sign in", f"""<h1>AI Agent Team</h1>
<p>Sign in with the account your team gave you.<br><span lang="ar" dir="rtl">سجّل دخولك بحساب الفريق.</span></p>
{message}<form method="post" action="/auth/login">
<label for="username">Account name</label>
<input id="username" name="username" autocomplete="username" autocapitalize="none" spellcheck="false" required maxlength="32">
<label for="password">Password</label>
<input id="password" name="password" type="password" autocomplete="current-password" required maxlength="256">
<button type="submit">Sign in</button></form>
<p class="note">Projects are private to each account. Use sample data only.</p>""", 401 if error else 200)


class HostedApp:
    def __init__(self, controller, *, accounts, sessions, edge, origin, open_access=False, delegate=False):
        self.controller = controller
        self.open_access = open_access
        # delegate: the controller itself requires sign-in (AUTH_MODE=accounts); this wrapper only checks
        # the proxy signature.
        self.delegate = delegate
        self.accounts = accounts
        self.sessions = sessions
        self.edge = edge
        self.origin = origin
        self.throttle = Throttle()
        self.routes = {
            ("GET", "/login"): self.login_form,
            ("GET", "/auth/login.css"): self.stylesheet,
            ("POST", "/auth/login"): self.login,
            ("GET", "/logout"): self.logout_form,
            ("POST", "/auth/logout"): self.logout,
            ("GET", "/auth/me"): self.me,
        }

    def user(self, request):
        return None if self.open_access or self.delegate else self.sessions.verify(request.cookies.get(COOKIE))

    def address(self, request):
        if self.edge is not None:
            forwarded = request.headers.get("x-nf-client-connection-ip", "").strip()
            if forwarded:
                return forwarded[:64]
        return request.client.host if request.client else "unknown"

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            await self.controller(scope, receive, send)
            return
        if self.edge is not None and not self.edge.valid(Headers(scope=scope).get(EDGE_HEADER)):
            response = PlainTextResponse("Requests must arrive through the hosted proxy", status_code=403)
            await response(scope, receive, send)
            return
        if self.delegate:
            await self.controller(scope, receive, send)
            return
        if self.open_access:
            # Open pilot: one shared workspace without accounts; the proxy signature still applies.
            if scope["type"] == "http" and scope["path"] in {"/login", "/logout"}:
                await RedirectResponse("/", status_code=303)(scope, receive, send)
                return
            await self.controller(scope, receive, send)
            return
        if scope["type"] == "http":
            method = "GET" if scope["method"] == "HEAD" else scope["method"]
            route = self.routes.get((method, scope["path"]))
            if route is None and scope["path"] in {path for _, path in self.routes}:
                await PlainTextResponse("Method not allowed", status_code=405)(scope, receive, send)
                return
            if route is not None:
                await (await route(Request(scope, receive)))(scope, receive, send)
                return
            if method == "GET" and scope["path"] == "/" and self.user(Request(scope)) is None:
                await RedirectResponse("/login", status_code=303)(scope, receive, send)
                return
        await self.controller(scope, receive, send)

    def same_origin(self, request):
        return request.headers.get("origin") == self.origin

    async def form(self, request):
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_FORM_BYTES:
                return None
        if not request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
            return None
        try:
            fields = parse_qs(raw.decode("utf-8"), max_num_fields=4)
        except (UnicodeDecodeError, ValueError):
            return None
        return {key: values[0] for key, values in fields.items()}

    async def login_form(self, request):
        if self.user(request):
            return RedirectResponse("/", status_code=303)
        return login_page(error=request.query_params.get("error") == "1")

    async def stylesheet(self, request):
        return Response(LOGIN_CSS, media_type="text/css", headers={**PAGE_HEADERS, "Cache-Control": "max-age=300"})

    async def login(self, request):
        if not self.same_origin(request):
            return JSONResponse({"detail": "Cross-origin sign-in is not permitted"}, status_code=403)
        fields = await self.form(request)
        if fields is None:
            return JSONResponse({"detail": "Invalid sign-in form"}, status_code=400)
        username = fields.get("username", "").strip().lower()
        password = fields.get("password", "")
        now = time.monotonic()
        keys = [(f"user:{username}", USER_FAILURES), (f"address:{self.address(request)}", ADDRESS_FAILURES)]
        if self.throttle.blocked(keys, now):
            return RedirectResponse("/login?error=1", status_code=303)
        encoded = self.accounts.get(username) if USERNAME.fullmatch(username) else None
        valid = verify_password(password[:256], encoded or _ABSENT_ACCOUNT) and encoded is not None
        if not valid:
            self.throttle.fail(keys, now)
            return RedirectResponse("/login?error=1", status_code=303)
        self.throttle.clear(keys[:1])
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, self.sessions.issue(username), max_age=SESSION_SECONDS, path="/",
                            secure=True, httponly=True, samesite="lax")
        return response

    async def logout_form(self, request):
        user = self.user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        return page("Sign out", f"""<h1>Sign out</h1>
<p>Signed in as <strong>{html.escape(user)}</strong>.</p>
<form method="post" action="/auth/logout"><button type="submit">Sign out</button></form>
<p class="note"><a href="/">Back to the workspace</a></p>""")

    async def logout(self, request):
        if not self.same_origin(request):
            return JSONResponse({"detail": "Cross-origin sign-out is not permitted"}, status_code=403)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return response

    async def me(self, request):
        user = self.user(request)
        if user is None:
            return JSONResponse({"detail": "Authentication required"}, status_code=401, headers=PAGE_HEADERS)
        return JSONResponse({"username": user}, headers=PAGE_HEADERS)


def create_hosted_app(settings=None, service=None):
    origin = hosted_origin(8000)
    if not origin:
        raise RuntimeError("PUBLIC_WORKSPACE_ORIGIN is required for the hosted pilot")
    edge = EdgeSignature.from_environment()
    if edge is None and os.environ.get("HOSTED_ALLOW_UNSIGNED") != "true":
        raise RuntimeError("NETLIFY_PROXY_SECRET is required so direct requests cannot bypass the proxy")
    settings = settings or Settings()
    if settings.auth_mode == "accounts":
        # Database accounts with invitation-code registration and per-account limits (deploy/accounts.md).
        return HostedApp(create_app(settings, service), accounts=None, sessions=None, edge=edge,
                         origin=origin, delegate=True)
    if os.environ.get("HOSTED_OPEN_ACCESS") == "true":
        # Explicit operator choice: anyone with the link shares one unauthenticated workspace.
        return HostedApp(create_app(settings, service), accounts=None, sessions=None, edge=edge,
                         origin=origin, open_access=True)
    secret = os.environ.get("HOSTED_SESSION_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("HOSTED_SESSION_SECRET must contain at least 32 random characters")
    path = os.environ.get("HOSTED_ACCOUNTS_FILE", "")
    if not path:
        raise RuntimeError("HOSTED_ACCOUNTS_FILE must name the team accounts file")
    accounts = Accounts(path)
    accounts.load()  # Fail at startup on a missing or malformed file.
    sessions = Sessions(secret.encode(), accounts)

    async def authenticated_owner(request):
        username = sessions.verify(request.cookies.get(COOKIE))
        return owner_key(username) if username else None

    controller = create_app(settings, service, authenticated_owner=authenticated_owner)
    return HostedApp(controller, accounts=accounts, sessions=sessions, edge=edge, origin=origin)
