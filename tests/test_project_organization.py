import io
import zipfile

from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas import CreateProject
from test_workflow import approved, planned


def test_display_name_does_not_change_plan_approval_or_artifacts(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    before = service.snapshot(project_id)
    with TestClient(create_app(service.settings, service)) as client:
        response = client.post(f"/api/projects/{project_id}/organize", json={"display_name": "  Team Tracker  "})
        assert response.status_code == 200
        after = response.json()
        assert after["display_name"] == "Team Tracker"
        for field in ["plan", "plan_digest", "approved", "files", "quality", "run_id", "plan_version"]:
            assert after[field] == before[field]
        assert client.get("/api/projects", params={"q": "Team Tracker"}).json()[0]["id"] == project_id
        assert client.post(f"/api/projects/{project_id}/organize", json={"display_name": None}).json()["display_name"] is None


def test_archive_preserves_download_history_and_requires_restore_before_mutation(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    before = service.snapshot(project_id)
    with TestClient(create_app(service.settings, service)) as client:
        archived = client.post(f"/api/projects/{project_id}/organize", json={"archived": True}).json()
        assert archived["archived"] and archived["files"] == before["files"]
        assert client.get("/api/projects").json() == []
        assert client.get("/api/projects", params={"archived": True}).json()[0]["id"] == project_id
        response = client.get(f"/api/projects/{project_id}/download")
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert {"app.py", "USER_GUIDE.md", "APPROVED_PLAN.json"} <= set(archive.namelist())
        for endpoint, body in [
            ("build", {}),
            ("revise", {"version": 1, "feedback": "Change the archived plan"}),
            ("approve", {"version": 1, "digest": before["plan_digest"],
                         "requirements_approved": True, "design_approved": True}),
        ]:
            assert client.post(f"/api/projects/{project_id}/{endpoint}", json=body).status_code == 409
        restored = client.post(f"/api/projects/{project_id}/organize", json={"archived": False}).json()
        assert not restored["archived"] and restored["approved"] and restored["run_id"] == run_id
        assert restored["plan_digest"] == before["plan_digest"] and restored["quality"] == before["quality"]


def test_archive_denies_active_work_without_partially_renaming_project(service):
    project_id, _ = service.create(CreateProject(
        idea="A task tracker still planning", kind="cli", request_key="active-organization",
    ))
    with TestClient(create_app(service.settings, service)) as client:
        # Lifespan recovers stale active state; simulate genuinely active work after startup.
        from app.db import Project, Run
        with service.sessions.begin() as db:
            project = db.get(Project, project_id)
            project.state = db.get(Run, project.active_run).state = "planning"
        response = client.post(f"/api/projects/{project_id}/organize", json={
            "display_name": "Must not partially save", "archived": True,
        })
        assert response.status_code == 409
        result = client.get(f"/api/projects/{project_id}").json()
        assert result["display_name"] is None and not result["archived"]


def test_search_filters_literal_wildcards_and_pagination(service):
    ids = []
    for index in range(30):
        project_id, _ = service.create(CreateProject(
            idea=f"Task tracker example {index}", kind="web" if index % 2 else "cli",
            request_key=f"project-search-{index:02d}",
        ))
        service.make_plan(service.snapshot(project_id)["run_id"])
        ids.append(project_id)
    with TestClient(create_app(service.settings, service)) as client:
        client.post(f"/api/projects/{ids[0]}/organize", json={"display_name": "100%_حقيقي"})
        for query in ["%", "_", "حقيقي"]:
            assert [p["id"] for p in client.get("/api/projects", params={"q": query}).json()] == [ids[0]]
        web = client.get("/api/projects", params={"kind": "web", "state": "awaiting_approval"}).json()
        assert len(web) == 15 and all(p["kind"] == "web" for p in web)
        first = client.get("/api/projects", params={"limit": 25}).json()
        second = client.get("/api/projects", params={"limit": 25, "offset": 25}).json()
        assert len(first) == 25 and len(second) == 5
        assert {p["id"] for p in first}.isdisjoint({p["id"] for p in second})
        assert {p["id"] for p in first + second} == set(ids)


def test_organization_and_query_validation(service):
    project_id = planned(service)
    with TestClient(create_app(service.settings, service)) as client:
        for body in [{}, {"display_name": "   "}, {"display_name": "x" * 161}, {"unknown": "field"}]:
            assert client.post(f"/api/projects/{project_id}/organize", json=body).status_code == 422
        assert client.post("/api/projects/missing/organize", json={"archived": True}).status_code == 404
        for params in [{"offset": -1}, {"limit": 101}, {"kind": "desktop"}, {"state": "fake"}, {"q": "x" * 201}]:
            assert client.get("/api/projects", params=params).status_code == 422
