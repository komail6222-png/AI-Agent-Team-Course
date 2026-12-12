import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from app.edge_signature import EdgeSignature, encode_signature
from app.hosted import (COOKIE, Accounts, Sessions, create_hosted_app, hash_password, owner_key,
                        verify_password)
from test_api import wait

WORKSPACE = "https://agent-team.example.netlify.app"
PREVIEW = "https://agent-team-preview.example.netlify.app"
PROXY_SECRET = "proxy-secret-for-tests-only-0123456789"


def signed(secret=PROXY_SECRET, **claims):
    return {"x-nf-sign": encode_signature(secret, {"iss": "netlify", "exp": int(time.time()) + 300, **claims})}


@pytest.fixture
def hosted(service, tmp_path, monkeypatch):
    accounts = tmp_path / "accounts.json"
    accounts.write_text(json.dumps({"accounts": {
        "ali": hash_password("first-password-123"),
        "bandar": hash_password("second-password-456"),
    }}))
    monkeypatch.setenv("PUBLIC_WORKSPACE_ORIGIN", WORKSPACE)
    monkeypatch.setenv("PUBLIC_PREVIEW_ORIGIN", PREVIEW)
    monkeypatch.setenv("HOSTED_SESSION_SECRET", "session-secret-for-tests-only-0123456789")
    monkeypatch.setenv("HOSTED_ACCOUNTS_FILE", str(accounts))
    monkeypatch.setenv("NETLIFY_PROXY_SECRET", PROXY_SECRET)
    return create_hosted_app(service.settings, service), accounts


def client_for(app, **headers):
    client = TestClient(app, base_url=WORKSPACE, follow_redirects=False)
    client.headers.update({**signed(), **headers})
    return client


def sign_in(client, username, password):
    return client.post("/auth/login", headers={"Origin": WORKSPACE},
                       data={"username": username, "password": password})


def test_passwords_are_salted_scrypt_hashes():
    first, second = hash_password("correct horse battery"), hash_password("correct horse battery")
    assert first != second and first.startswith("scrypt$")
    assert verify_password("correct horse battery", first)
    assert not verify_password("wrong horse battery", first)
    assert not verify_password("anything", "plain$text")
    with pytest.raises(ValueError):
        hash_password("short")


def test_proxy_signature_requires_the_shared_secret_and_a_current_expiry():
    edge = EdgeSignature(PROXY_SECRET)
    now = time.time()
    assert edge.valid(signed()["x-nf-sign"], now)
    assert not edge.valid(signed(secret="another-secret-0123456789-0123456789")["x-nf-sign"], now)
    assert not edge.valid(encode_signature(PROXY_SECRET, {"iss": "netlify", "exp": int(now) - 600}), now)
    assert not edge.valid(encode_signature(PROXY_SECRET, {"iss": "someone", "exp": int(now) + 60}), now)
    header, payload, _ = signed()["x-nf-sign"].split(".")
    assert not edge.valid(f"{header}.{payload}.", now)
    assert not edge.valid(None, now) and not edge.valid("not-a-token", now)
    with pytest.raises(RuntimeError):
        EdgeSignature("too-short")


def test_hosted_app_requires_its_configuration(service, monkeypatch, tmp_path):
    monkeypatch.delenv("PUBLIC_WORKSPACE_ORIGIN", raising=False)
    with pytest.raises(RuntimeError, match="PUBLIC_WORKSPACE_ORIGIN"):
        create_hosted_app(service.settings, service)
    monkeypatch.setenv("PUBLIC_WORKSPACE_ORIGIN", "http://insecure.example")
    with pytest.raises(RuntimeError, match="HTTPS origin"):
        create_hosted_app(service.settings, service)
    monkeypatch.setenv("PUBLIC_WORKSPACE_ORIGIN", WORKSPACE)
    monkeypatch.setenv("NETLIFY_PROXY_SECRET", PROXY_SECRET)
    monkeypatch.setenv("HOSTED_SESSION_SECRET", "short")
    with pytest.raises(RuntimeError, match="HOSTED_SESSION_SECRET"):
        create_hosted_app(service.settings, service)
    monkeypatch.setenv("HOSTED_SESSION_SECRET", "session-secret-for-tests-only-0123456789")
    accounts = tmp_path / "accounts.json"
    accounts.write_text('{"accounts": {}}')
    monkeypatch.setenv("HOSTED_ACCOUNTS_FILE", str(accounts))
    monkeypatch.delenv("NETLIFY_PROXY_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="NETLIFY_PROXY_SECRET"):
        create_hosted_app(service.settings, service)


def test_requests_outside_the_signed_proxy_are_refused(hosted):
    app, _ = hosted
    with TestClient(app, base_url=WORKSPACE, follow_redirects=False) as direct:
        assert direct.get("/login").status_code == 403
        assert direct.get("/api/projects").status_code == 403
        forged = signed(secret="guessed-secret-0123456789-0123456789")
        assert direct.get("/login", headers=forged).status_code == 403
        assert direct.get("/login", headers=signed()).status_code == 200


def test_sign_in_sessions_and_sign_out(hosted):
    app, _ = hosted
    with client_for(app) as client:
        home = client.get("/")
        assert home.status_code == 303 and home.headers["location"] == "/login"
        assert client.get("/api/projects").status_code == 401
        assert client.get("/static/app.js").status_code == 401
        login = client.get("/login")
        assert login.status_code == 200 and 'action="/auth/login"' in login.text
        assert "frame-ancestors 'none'" in login.headers["content-security-policy"]

        assert client.post("/auth/login", data={"username": "ali", "password": "first-password-123"}).status_code == 403
        refused = sign_in(client, "ali", "wrong-password-000")
        assert refused.headers["location"] == "/login?error=1" and COOKIE not in refused.cookies
        assert sign_in(client, "nobody", "first-password-123").headers["location"] == "/login?error=1"

        accepted = sign_in(client, "ALI", "first-password-123")
        assert accepted.status_code == 303 and accepted.headers["location"] == "/"
        cookie = accepted.headers["set-cookie"]
        assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
        assert client.get("/").status_code == 200
        assert client.get("/api/projects").json() == []
        assert client.get("/auth/me").json() == {"username": "ali"}
        assert client.get("/login").headers["location"] == "/"

        assert client.post("/auth/logout").status_code == 403
        assert client.post("/auth/logout", headers={"Origin": WORKSPACE}).headers["location"] == "/login"
        assert client.get("/api/projects").status_code == 401


def test_repeated_failures_lock_the_account_for_a_while(hosted):
    app, _ = hosted
    with client_for(app) as client:
        for _ in range(5):
            sign_in(client, "bandar", "not-the-password")
        assert sign_in(client, "bandar", "second-password-456").headers["location"] == "/login?error=1"
        assert sign_in(client, "ali", "first-password-123").headers["location"] == "/"


def test_password_change_or_removal_ends_existing_sessions(tmp_path):
    path = tmp_path / "accounts.json"
    accounts = Accounts(path)
    accounts.save({"ali": hash_password("first-password-123")})
    sessions = Sessions(b"s" * 32, accounts)
    token = sessions.issue("ali")
    assert sessions.verify(token) == "ali"
    assert sessions.verify(token, now=time.time() + 13 * 3600) is None
    assert sessions.verify(token.replace("ali:", "bob:", 1)) is None
    time.sleep(0.01)
    accounts.save({"ali": hash_password("changed-password-789")})
    assert sessions.verify(token) is None
    fresh = sessions.issue("ali")
    time.sleep(0.01)
    accounts.save({})
    assert sessions.verify(fresh) is None
    if os.name != "nt":  # POSIX permission bits; Windows reports ACL-derived modes.
        assert (path.stat().st_mode & 0o777) == 0o600


def test_accounts_see_only_their_own_projects_and_previews(hosted):
    app, _ = hosted
    payload = {"idea": "Build a task tracker for class projects", "kind": "web", "request_key": "shared-request"}
    with client_for(app) as first, client_for(app) as second:
        assert sign_in(first, "ali", "first-password-123").status_code == 303
        assert sign_in(second, "bandar", "second-password-456").status_code == 303
        mine = first.post("/api/projects", headers={"Origin": WORKSPACE}, json=payload).json()["id"]
        theirs = second.post("/api/projects", headers={"Origin": WORKSPACE}, json=payload).json()["id"]
        assert mine != theirs
        assert [p["id"] for p in first.get("/api/projects").json()] == [mine]
        assert second.get(f"/api/projects/{mine}").status_code == 404

        plan = wait(first, mine, {"awaiting_approval"})
        path = f"/api/projects/{mine}"
        approval = {"version": 1, "digest": plan["plan_digest"],
                    "requirements_approved": True, "design_approved": True}
        assert first.post(path + "/approve", headers={"Origin": WORKSPACE}, json=approval).status_code == 200
        assert first.post(path + "/build", headers={"Origin": WORKSPACE}, json={}).status_code == 200
        wait(first, mine, {"completed"})

        session = first.post(path + "/preview", headers={"Origin": WORKSPACE}, json={})
        assert session.status_code == 200, session.text
        key = session.json()["session_id"]
        assert second.post(path + "/preview", headers={"Origin": WORKSPACE}, json={}).status_code == 404
        assert second.get(f"/api/previews/{key}/view/").status_code == 404
        assert second.post(f"/api/previews/{key}/close", headers={"Origin": WORKSPACE}, json={}).status_code == 404
        assert first.post(f"/api/previews/{key}/close", headers={"Origin": WORKSPACE}, json={}).json() == {"closed": True}
        assert first.post(f"/api/previews/{key}/close", headers={"Origin": WORKSPACE}, json={}).status_code == 404


def test_owner_keys_are_stable_and_distinct():
    assert owner_key("ali") == owner_key("ali") != owner_key("bandar")
    assert len(owner_key("ali")) == 64


def test_hosted_preview_origin_requires_the_proxy_and_frames_only_into_the_workspace(monkeypatch):
    from app.preview_gateway import gateway_app

    class Manager:
        def render(self, *args):
            return 200, "application/json", b"{}", None

    monkeypatch.setenv("PUBLIC_WORKSPACE_ORIGIN", WORKSPACE)
    monkeypatch.setenv("PUBLIC_PREVIEW_ORIGIN", PREVIEW)
    monkeypatch.setenv("NETLIFY_PROXY_SECRET", PROXY_SECRET)
    with TestClient(gateway_app(Manager()), base_url=PREVIEW) as client:
        path = "/sessions/example/view/api/edit"
        assert client.post(path, headers={"Origin": PREVIEW}).status_code == 403
        response = client.post(path, headers={"Origin": PREVIEW, **signed()})
        assert response.status_code == 200
        assert f"frame-ancestors {WORKSPACE};" in response.headers["content-security-policy"]
        assert client.post(path, headers={"Origin": WORKSPACE, **signed()}).status_code == 403


def test_open_access_shares_one_workspace_but_still_requires_the_proxy(service, monkeypatch):
    monkeypatch.setenv("PUBLIC_WORKSPACE_ORIGIN", WORKSPACE)
    monkeypatch.setenv("PUBLIC_PREVIEW_ORIGIN", PREVIEW)
    monkeypatch.setenv("NETLIFY_PROXY_SECRET", PROXY_SECRET)
    monkeypatch.setenv("HOSTED_OPEN_ACCESS", "true")
    monkeypatch.delenv("HOSTED_SESSION_SECRET", raising=False)
    monkeypatch.delenv("HOSTED_ACCOUNTS_FILE", raising=False)
    app = create_hosted_app(service.settings, service)
    payload = {"idea": "Build a task tracker for class projects", "kind": "web", "request_key": "open-request"}
    with client_for(app) as first, client_for(app) as second:
        direct = TestClient(app, base_url=WORKSPACE, follow_redirects=False)
        assert direct.get("/").status_code == 403
        assert direct.get("/api/projects").status_code == 403
        assert first.get("/").status_code == 200
        assert first.get("/login").headers["location"] == "/"
        created = first.post("/api/projects", headers={"Origin": WORKSPACE}, json=payload)
        assert created.status_code == 201, created.text
        project = created.json()["id"]
        assert [p["id"] for p in second.get("/api/projects").json()] == [project]
        assert first.post("/api/projects", headers={"Origin": PREVIEW}, json=payload).status_code == 403


def test_accounts_mode_behind_the_proxy_uses_database_accounts(service, monkeypatch):
    monkeypatch.setenv("PUBLIC_WORKSPACE_ORIGIN", WORKSPACE)
    monkeypatch.setenv("PUBLIC_PREVIEW_ORIGIN", PREVIEW)
    monkeypatch.setenv("NETLIFY_PROXY_SECRET", PROXY_SECRET)
    monkeypatch.setenv("HOSTED_OPEN_ACCESS", "true")  # AUTH_MODE=accounts must take precedence.
    service.settings = service.settings.model_copy(update={
        "auth_mode": "accounts", "registration": "invite", "registration_code": "class-code-2026",
        "session_cookie_secure": True, "trust_proxy_headers": True})
    app = create_hosted_app(service.settings, service)
    unsigned = TestClient(app, base_url=WORKSPACE, follow_redirects=False)
    assert unsigned.get("/login").status_code == 403
    first, second = client_for(app), client_for(app)
    assert first.get("/").headers["location"] == "/login"
    assert first.get("/api/projects").status_code == 401
    body = {"password": "Correct horse 42!", "invite_code": "class-code-2026"}
    for client, name in [(first, "ali"), (second, "bandar")]:
        created = client.post("/api/auth/register", headers={"Origin": WORKSPACE}, json={"username": name, **body})
        assert created.status_code == 201 and "secure" in created.headers["set-cookie"].lower()
    assert first.post("/api/auth/register", headers={"Origin": "https://evil.example"},
                      json={"username": "mallory", **body}).status_code == 403
    payload = {"idea": "Build a task tracker for class projects", "kind": "web", "request_key": "hosted-key"}
    mine = first.post("/api/projects", headers={"Origin": WORKSPACE}, json=payload).json()["id"]
    assert [p["id"] for p in first.get("/api/projects").json()] == [mine]
    assert second.get("/api/projects").json() == []
    assert second.get(f"/api/projects/{mine}").status_code == 404
    wait(first, mine, {"awaiting_approval"})
