from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.auth import COOKIE, hash_password, verify_password
from app.config import Settings
from app.db import ProviderCall, User
from app.main import create_app
from test_api import wait

INVITE = "class-code-2026"
PASSWORD = "Correct horse 42!"


def accounts_app(service, **changes):
    service.settings = service.settings.model_copy(update={
        "auth_mode": "accounts", "registration": "invite", "registration_code": INVITE, **changes})
    return create_app(service.settings, service)


def register(client, name, password=PASSWORD, code=INVITE):
    return client.post("/api/auth/register", json={"username": name, "password": password, "invite_code": code})


def test_password_hashes_are_salted_and_verified():
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second and first.startswith("scrypt$") and PASSWORD not in first
    assert verify_password(PASSWORD, first) and not verify_password(PASSWORD + "x", first)
    assert not verify_password(PASSWORD, "garbage")


def test_settings_require_an_invite_code():
    with pytest.raises(ValueError):
        Settings(_env_file=None, local_preview=True, database_url="sqlite://", auth_mode="accounts",
                 registration="invite", registration_code="short")


def test_unauthenticated_requests_reach_only_sign_in(service):
    with TestClient(accounts_app(service)) as client:
        home = client.get("/", follow_redirects=False)
        assert home.status_code == 303 and home.headers["location"] == "/login"
        assert client.get("/login").status_code == 200
        assert client.get("/static/login.js").status_code == 200
        for path in ["/api/projects", "/api/meta", "/api/provider-status", "/api/studio", "/api/files/x"]:
            assert client.get(path).status_code == 401, path
        assert client.get("/docs", follow_redirects=False).status_code == 303
        assert client.get("/openapi.json", follow_redirects=False).status_code == 303
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/auth/config").json() == {"accounts": True, "registration": "invite"}
        assert client.post("/api/projects", json={"idea": "Build a task tracker", "kind": "web"}).status_code == 401
        assert client.get("/login").headers["x-frame-options"] == "DENY"


def test_registration_rules_and_cookie_flags(service):
    with TestClient(accounts_app(service)) as client:
        assert register(client, "student1", code="wrong-code").status_code == 403
        assert register(client, "student1", password="short").status_code == 400
        assert register(client, "student1", password="student1-password").status_code == 400
        assert register(client, "x").status_code == 400
        created = register(client, "Student1")
        assert created.status_code == 201 and created.json() == {"username": "student1"}
        cookie = created.headers["set-cookie"].lower()
        assert COOKIE in cookie and "httponly" in cookie and "samesite=strict" in cookie
        assert client.get("/api/auth/me").json() == {"accounts": True, "username": "student1"}
        assert client.get("/login", follow_redirects=False).status_code == 303
        assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404
        assert register(TestClient(client.app), "student1").status_code == 409
        with service.sessions() as db:
            stored = db.scalar(select(User).where(User.username == "student1"))
            assert PASSWORD not in stored.password_hash and len(stored.owner_key) == 64


def test_closed_registration_and_cross_origin_sign_in(service):
    with TestClient(accounts_app(service, registration="closed")) as client:
        assert register(client, "student1").status_code == 403
        attempt = client.post("/api/auth/login", headers={"Origin": "https://evil.example"},
                              json={"username": "a", "password": "b"})
        assert attempt.status_code == 403


def test_sign_in_lockout_and_sign_out(service):
    with TestClient(accounts_app(service)) as client:
        register(client, "student1")
        client.post("/api/auth/logout")
        client.cookies.clear()
        assert client.get("/api/projects").status_code == 401
        for _ in range(5):
            assert client.post("/api/auth/login", json={"username": "student1", "password": "wrong password!"}).status_code == 401
        locked = client.post("/api/auth/login", json={"username": "student1", "password": PASSWORD})
        assert locked.status_code == 429
        other = TestClient(accounts_app(service))
        with other:
            assert register(other, "student2").status_code == 201
            unknown = other.post("/api/auth/login", json={"username": "nobody", "password": PASSWORD})
            assert unknown.status_code == 401 and unknown.json()["detail"] == "Incorrect username or password."
            stolen = other.cookies.get(COOKIE)
            assert other.post("/api/auth/logout").status_code == 200
            replay = TestClient(other.app)
            replay.cookies.set(COOKIE, stolen)
            assert replay.get("/api/projects").status_code == 401


def test_each_account_sees_only_its_own_projects(service):
    app = accounts_app(service)
    with TestClient(app) as first, TestClient(app) as second:
        register(first, "student1")
        register(second, "student2")
        payload = {"idea": "Build a task tracker for class projects", "kind": "web", "request_key": "same-key"}
        mine = first.post("/api/projects", json=payload).json()["id"]
        theirs = second.post("/api/projects", json=payload).json()["id"]
        assert mine != theirs
        assert [p["id"] for p in first.get("/api/projects").json()] == [mine]
        assert [p["id"] for p in second.get("/api/projects").json()] == [theirs]
        path = f"/api/projects/{mine}"
        plan = wait(first, mine, {"awaiting_approval"})
        approval = {"version": 1, "digest": plan["plan_digest"], "requirements_approved": True, "design_approved": True}
        assert second.get(path).status_code == 404
        assert second.post(path + "/approve", json=approval).status_code == 404
        assert first.post(path + "/approve", json=approval).status_code == 200
        assert first.post(path + "/build", json={}).status_code == 200
        done = wait(first, mine, {"completed"})
        artifact = "/api/files/" + done["files"][0]["id"]
        assert first.get(artifact).status_code == 200 and second.get(artifact).status_code == 404
        assert first.get(path + "/download").status_code == 200
        assert second.get(path + "/download").status_code == 404
        assert second.post(path + "/organize", json={"archived": True}).status_code == 404
        assert second.post(path + "/delete", json={}).status_code == 404
        status = first.get("/api/provider-status").json()
        assert status["account"]["attempt_limit"] == service.settings.user_call_limit


def test_account_attempt_allowance_blocks_new_ai_projects(service):
    app = accounts_app(service, user_call_limit=1)
    with TestClient(app) as client:
        register(client, "student1")
        project = client.post("/api/projects", json={"idea": "Build a reading list for a book club", "kind": "web", "request_key": "reading-list"}).json()["id"]
        wait(client, project, {"awaiting_approval"})
        with service.sessions.begin() as db:
            db.add(ProviderCall(project_id=project, agent="Planning", provider="ollama", model="m", outcome="validated"))
        service.provider.name = "ollama"
        try:
            blocked = client.post("/api/projects", json={"idea": "Build a gym attendance tracker", "kind": "web", "request_key": "gym-tracker"})
            assert blocked.status_code == 409 and "allowance" in blocked.json()["detail"]
        finally:
            service.provider.name = "mock"


def test_assigned_legacy_projects_do_not_use_the_new_account_allowance(service):
    from datetime import timedelta
    from app.db import ProjectOwner, now as db_now
    app = accounts_app(service, user_call_limit=2)
    with TestClient(app) as client:
        legacy = service.create(__import__("app.schemas", fromlist=["CreateProject"]).CreateProject(
            idea="Build a legacy reading tracker", kind="web", request_key="legacy-project"))[0]
        with service.sessions.begin() as db:
            for _ in range(5):  # Attempts recorded before the account existed.
                db.add(ProviderCall(project_id=legacy, agent="Planning", provider="ollama", model="m",
                                    outcome="validated", created_at=db_now() - timedelta(days=1)))
        register(client, "admin1")
        with service.sessions.begin() as db:
            owner = db.scalar(select(User).where(User.username == "admin1")).owner_key
            db.add(ProjectOwner(project_id=legacy, owner_key=owner))
        assert [p["id"] for p in client.get("/api/projects").json()] == [legacy]
        account = client.get("/api/provider-status").json()["account"]
        assert account == {"attempts_used": 0, "attempt_limit": 2, "attempts_remaining": 2}
        with service.sessions.begin() as db:
            db.add(ProviderCall(project_id=legacy, agent="Planning", provider="ollama", model="m", outcome="validated"))
        assert client.get("/api/provider-status").json()["account"]["attempts_used"] == 1
