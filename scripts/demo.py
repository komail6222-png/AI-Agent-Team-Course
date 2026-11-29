"""Real HTTP + MySQL + Docker demonstration. Never executes generated source on the host."""

import argparse
import hashlib
import io
import json
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4
import zipfile

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("--url", default="http://127.0.0.1:8000")
parser.add_argument("--kind", choices=["cli", "web"], default="cli")
parser.add_argument("--local-preview", action="store_true", help="Verify the explicit SQLite demo workspace")
args = parser.parse_args()
client = httpx.Client(base_url=args.url, timeout=30)


def request(method, path, **kwargs):
    response = client.request(method, path, **kwargs)
    response.raise_for_status()
    return response


def wait(project_id, terminal):
    deadline = monotonic() + 240
    while monotonic() < deadline:
        snapshot = request("GET", "/api/projects/" + project_id).json()
        if snapshot["state"] in terminal:
            return snapshot
        sleep(0.5)
    raise RuntimeError("Demo exceeded the workflow timeout")


meta = request("GET", "/api/meta").json()
assert meta["provider"] == "mock", "This controlled demonstration requires PROVIDER=mock"
expected_database = "SQLite local preview" if args.local_preview else "MySQL"
assert meta["database"] == expected_database, f"This demonstration requires {expected_database}"
assert meta["sandbox_ready"], meta["sandbox_message"]
project_id = request(
    "POST",
    "/api/projects",
    json={
        "idea": "A task tracker for our university team: add tasks and list them in order.",
        "kind": args.kind,
        "request_key": uuid4().hex,
    },
).json()["id"]
p = wait(project_id, {"awaiting_approval", "needs_review"})
assert p["state"] == "awaiting_approval", p["error"]
denied = client.post(f"/api/projects/{project_id}/build", json={})
assert denied.status_code == 409, "Code generation was not blocked before approval"
request(
    "POST",
    f"/api/projects/{project_id}/approve",
    json={
        "version": p["plan_version"],
        "digest": p["plan_digest"],
        "requirements_approved": True,
        "design_approved": True,
    },
)
request("POST", f"/api/projects/{project_id}/build", json={})
p = wait(project_id, {"completed", "needs_review", "blocked"})
assert p["state"] == "completed", p["error"]
assert p["quality"][-1]["executed"] and p["quality"][-1]["backend"] == "docker"
data = request("GET", f"/api/projects/{project_id}/download").content
with zipfile.ZipFile(io.BytesIO(data)) as archive:
    assert {"app.py", "USER_GUIDE.md", "DEVELOPER_GUIDE.md", "QUALITY.json"} <= set(archive.namelist())
    paths = archive.namelist()
output = Path(".local/demos")
output.mkdir(parents=True, exist_ok=True)
(output / f"{args.kind}-{project_id}.zip").write_bytes(data)
evidence = {
    "kind": args.kind,
    "project_id": project_id,
    "run_id": p["run_id"],
    "state": p["state"],
    "provider": p["provider"],
    "database": meta["database"],
    "live_provider_verified": False,
    "plan_version": p["plan_version"],
    "preapproval_build_status": denied.status_code,
    "repair_cycles": p["repairs"],
    "quality": p["quality"],
    "archive_paths": paths,
    "archive_sha256": hashlib.sha256(data).hexdigest(),
    "provider_calls": p["calls"],
}
evidence_root = output if args.local_preview else Path("docs/evidence")
evidence_root.mkdir(parents=True, exist_ok=True)
(evidence_root / f"demo-{args.kind}.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
print(f"Demo passed: {args.kind}, {expected_database}, deterministic mock, real Docker checks, guides and ZIP download.")
print(f"Evidence: {evidence_root}/demo-{args.kind}.json")
print(f"Project: {args.url}/ (select the saved project in the sidebar)")
