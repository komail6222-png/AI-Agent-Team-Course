from hashlib import sha256

from fastapi.testclient import TestClient

from app.main import create_app
from test_api import wait
from test_workflow import planned


def test_authenticated_workspaces_isolate_project_routes_and_worker_results(service):
    async def fixture_owner(request):
        # Fixture application only. Production callers need an authenticated identity provider.
        principal = {"Bearer first": "student-one", "Bearer second": "student-two"}.get(
            request.headers.get("authorization")
        )
        return sha256(principal.encode()).hexdigest() if principal else None

    with TestClient(create_app(service.settings, service, authenticated_owner=fixture_owner)) as client:
        local = planned(service)
        first = {"Authorization": "Bearer first"}
        second = {"Authorization": "Bearer second"}
        payload = {"idea": "Build a task tracker for class projects", "kind": "web", "request_key": "shared-request"}
        assert client.get("/api/projects").status_code == 401
        assert client.get("/api/projects", headers={"X-MS-CLIENT-PRINCIPAL-ID": "student-one"}).status_code == 401
        first_project = client.post("/api/projects", headers=first, json=payload).json()["id"]
        second_project = client.post("/api/projects", headers=second, json=payload).json()["id"]
        assert first_project != second_project
        assert client.post("/api/projects", headers=first, json=payload).json() == {
            "id": first_project, "created": False,
        }
        assert [p["id"] for p in client.get("/api/projects", headers=first).json()] == [first_project]
        assert [p["id"] for p in client.get("/api/projects", headers=second).json()] == [second_project]
        assert client.get(f"/api/projects/{local}", headers=first).status_code == 404
        assert [p["id"] for p in service.list_projects()] == [local]

        client.headers.update(first)
        plan = wait(client, first_project, {"awaiting_approval"})
        path = f"/api/projects/{first_project}"
        approval = {
            "version": 1, "digest": plan["plan_digest"],
            "requirements_approved": True, "design_approved": True,
        }
        assert client.post(path + "/approve", headers=second, json=approval).status_code == 404
        assert client.post(path + "/approve", json=approval).status_code == 200
        assert client.post(path + "/build", json={}).status_code == 200
        completed = wait(client, first_project, {"completed"})
        artifact = "/api/files/" + completed["files"][0]["id"]
        assert client.get(artifact).status_code == 200
        assert client.get(artifact, headers=second).status_code == 404
        assert client.get(path + "/download").status_code == 200
        assert client.get(path + "/download", headers=second).status_code == 404
        preview = client.post(path + "/preview", json={})
        assert preview.status_code == 200
        session = preview.json()["session_id"]
        assert client.post(path + "/preview", headers=second, json={}).status_code == 404
        # Another account cannot read or close the owner's preview session.
        assert client.get(f"/api/previews/{session}/view/", headers=second).status_code == 404
        assert client.post(f"/api/previews/{session}/close", headers=second, json={}).status_code == 404
        assert client.post(f"/api/previews/{session}/close", json={}).status_code == 200
        assert client.post(path + "/delete", headers=second, json={}).status_code == 404

        client.headers.update(second)
        another_plan = wait(client, second_project, {"awaiting_approval"})
        assert another_plan["run_id"] != completed["run_id"]
        assert client.get(f"/api/projects/{second_project}", params={"run_id": completed["run_id"]}).status_code == 404
        assert client.get("/api/previews/unknown/view/").status_code == 404
        assert client.post("/api/previews/unknown/close", json={}).status_code == 404
