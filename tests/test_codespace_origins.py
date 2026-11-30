import pytest
from fastapi.testclient import TestClient

from app.codespace import forwarded_origin
from app.main import create_app
from app.preview_gateway import gateway_app


@pytest.fixture
def forwarded_ports(monkeypatch):
    monkeypatch.setenv("CODESPACES", "true")
    monkeypatch.setenv("CODESPACE_NAME", "agent-team-test")
    monkeypatch.setenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
    return (
        "https://agent-team-test-8000.app.github.dev",
        "https://agent-team-test-8002.app.github.dev",
    )


def test_controller_checks_the_forwarded_host_and_origin(service, forwarded_ports):
    workspace, preview = forwarded_ports
    with TestClient(create_app(service.settings, service), base_url=workspace.replace("https", "http")) as client:
        home = client.get("/")
        assert home.status_code == 200 and f"frame-src 'self' {preview};" in home.headers["content-security-policy"]
        payload = {"idea": "Build a task tracker for the class", "kind": "cli", "request_key": "codespace-planning"}
        assert client.post("/api/projects", headers={"Origin": preview}, json=payload).status_code == 403
        assert client.post("/api/projects", headers={"Origin": workspace}, json=payload).status_code == 201
        assert client.get("/", headers={"Host": "other-8000.app.github.dev"}).status_code == 400


def test_forwarded_preview_can_only_be_embedded_by_its_controller(forwarded_ports):
    class Manager:
        def render(self, *args):
            return 200, "application/json", b"{}", None

    workspace, preview = forwarded_ports
    with TestClient(gateway_app(Manager()), base_url=preview) as client:
        path = "/sessions/example/view/api/edit"
        response = client.post(path, headers={"Origin": preview})
        assert response.status_code == 200
        assert f"frame-ancestors {workspace};" in response.headers["content-security-policy"]
        assert client.post(path, headers={"Origin": workspace}).status_code == 403
        assert client.get("/api/projects").status_code == 404


def test_other_forwarding_domains_are_rejected(monkeypatch, forwarded_ports):
    monkeypatch.setenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "example.com")
    with pytest.raises(RuntimeError, match="invalid GitHub Codespaces"):
        forwarded_origin(8000)
