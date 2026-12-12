"""Username/password accounts with server-side sessions for the hosted workspace.

Passwords are hashed with scrypt (standard library). Session cookies carry a random token; the database stores
only its SHA-256. Each account has a random owner key used by the existing project-ownership scope.
"""

import hmac
import re
import secrets
from collections import defaultdict, deque
from datetime import timedelta
from hashlib import scrypt, sha256
from threading import Lock
from time import monotonic

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.db import User, UserSession, now

COOKIE = "aat_session"
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,31}")
_N, _R, _P = 2 ** 14, 8, 1


class AuthError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        kind, n, r, p, salt, expected = stored.split("$")
        if kind != "scrypt":
            return False
        digest = scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


_DUMMY = hash_password(secrets.token_hex(16))


def normalize_username(value):
    name = (value or "").strip().lower()
    if not USERNAME.fullmatch(name):
        raise AuthError("Username must be 3–32 characters: letters, numbers, dot, dash or underscore.")
    return name


def check_password(password, username):
    if not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise AuthError("Password must be 10–128 characters.")
    lowered = password.lower()
    if username in lowered or len(set(password)) < 5:
        raise AuthError("Choose a less predictable password that does not contain your username.")


class RateLimiter:
    """Sliding-window counter kept in memory for the single controller process."""

    def __init__(self, limit, window_seconds):
        self.limit, self.window = limit, window_seconds
        self.hits = defaultdict(deque)
        self.lock = Lock()

    def blocked(self, key):
        with self.lock:
            queue = self.hits[key]
            cutoff = monotonic() - self.window
            while queue and queue[0] < cutoff:
                queue.popleft()
            return len(queue) >= self.limit

    def hit(self, key):
        with self.lock:
            self.hits[key].append(monotonic())
            if len(self.hits) > 10000:
                cutoff = monotonic() - self.window
                for stale in [k for k, q in self.hits.items() if not q or q[-1] < cutoff]:
                    del self.hits[stale]

    def clear(self, key):
        with self.lock:
            self.hits.pop(key, None)


class Accounts:
    def __init__(self, settings, sessions):
        self.settings = settings
        self.sessions = sessions
        self.failed_by_name = RateLimiter(5, 15 * 60)
        self.failed_by_client = RateLimiter(20, 15 * 60)
        self.registrations = RateLimiter(5, 60 * 60)

    def client(self, request):
        if self.settings.trust_proxy_headers:
            # Netlify overwrites x-nf-client-connection-ip; X-Forwarded-For is the fallback for other proxies.
            forwarded = (request.headers.get("x-nf-client-connection-ip", "").strip()
                         or request.headers.get("x-forwarded-for", "").split(",")[0].strip())
            if forwarded:
                return forwarded[:64]
        return request.client.host if request.client else "unknown"

    # Identity ---------------------------------------------------------------
    def user_for(self, request):
        token = request.cookies.get(COOKIE, "")
        if not token or len(token) > 128:
            return None
        key = sha256(token.encode()).hexdigest()
        with self.sessions() as db:
            row = db.get(UserSession, key)
            if row is None or row.expires_at <= now():
                return None
            user = db.get(User, row.user_id)
            if user is None or user.disabled:
                return None
            return user

    async def owner(self, request):
        user = self.user_for(request)
        return user.owner_key if user else None

    # Account actions --------------------------------------------------------
    def register(self, request, username, password, invite_code):
        policy = self.settings.registration
        if policy == "closed":
            raise AuthError("New accounts are created by the team administrator.", 403)
        client = self.client(request)
        if self.registrations.blocked(client):
            raise AuthError("Too many accounts were created from this connection. Try again later.", 429)
        if policy == "invite" and not hmac.compare_digest(
                (invite_code or "").encode(), self.settings.registration_code.encode()):
            self.registrations.hit(client)
            raise AuthError("The invitation code is not correct.", 403)
        name = normalize_username(username)
        check_password(password, name)
        user = User(username=name, password_hash=hash_password(password), owner_key=secrets.token_hex(32))
        try:
            with self.sessions.begin() as db:
                db.add(user)
        except IntegrityError:
            raise AuthError("That username is already taken.", 409) from None
        self.registrations.hit(client)
        return self.start_session(user)

    def login(self, request, username, password):
        client = self.client(request)
        name = (username or "").strip().lower()[:64]
        if self.failed_by_name.blocked(name) or self.failed_by_client.blocked(client):
            raise AuthError("Too many failed sign-in attempts. Wait 15 minutes and try again.", 429)
        with self.sessions() as db:
            user = db.scalar(select(User).where(User.username == name)) if USERNAME.fullmatch(name) else None
        valid = verify_password(password or "", user.password_hash if user else _DUMMY)
        if not (user and valid and not user.disabled):
            self.failed_by_name.hit(name)
            self.failed_by_client.hit(client)
            raise AuthError("Incorrect username or password.", 401)
        self.failed_by_name.clear(name)
        return self.start_session(user)

    def start_session(self, user):
        token = secrets.token_urlsafe(32)
        with self.sessions.begin() as db:
            db.execute(delete(UserSession).where(UserSession.expires_at <= now()))
            db.add(UserSession(id=sha256(token.encode()).hexdigest(), user_id=user.id,
                               expires_at=now() + timedelta(hours=self.settings.session_hours)))
        return token, user

    def logout(self, request):
        token = request.cookies.get(COOKIE, "")
        if token:
            with self.sessions.begin() as db:
                db.execute(delete(UserSession).where(UserSession.id == sha256(token.encode()).hexdigest()))

    def set_cookie(self, response, token):
        response.set_cookie(COOKIE, token, max_age=self.settings.session_hours * 3600, httponly=True,
                            secure=self.settings.session_cookie_secure, samesite="strict", path="/")

    def clear_cookie(self, response):
        response.delete_cookie(COOKIE, path="/", httponly=True, secure=self.settings.session_cookie_secure,
                               samesite="strict")


def set_password(sessions, username, password):
    """Administrator reset; ends every session of that account."""
    name = normalize_username(username)
    check_password(password, name)
    with sessions.begin() as db:
        user = db.scalar(select(User).where(User.username == name))
        if user is None:
            raise AuthError("No such user.", 404)
        user.password_hash = hash_password(password)
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
