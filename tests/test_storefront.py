import os

import pytest
from fastapi.testclient import TestClient

from app.artifacts import ArtifactStore, validate_code
from app.config import Settings
from app.db import uid
from app.preview import PreviewManager, PreviewError
from app.preview_gateway import gateway_app
from app.sandbox import DockerSandbox
from app.schemas import CreateProject
from app.storefront import StorefrontSpec, compile_storefront, storefront_guides


def spec():
    return StorefrontSpec.model_validate(
        {
            "title": "GameVault",
            "tagline": "Discover your next adventure, locally.",
            "hero_title": "Play something extraordinary.",
            "requirement_ids": [f"REQ-00{i}" for i in range(1, 9)],
            "products": [
                {
                    "title": f"Adventure {i}",
                    "description": "An original fictional game with new worlds to discover.",
                    "genre": ["Action", "RPG", "Racing", "Strategy"][i - 1],
                    "platform": ["PC", "PS5", "Xbox", "Switch"][i - 1],
                    "price_cents": i * 4900,
                    "stock": 20,
                    "cover": "violet",
                }
                for i in range(1, 5)
            ],
        }
    )


def plan():
    return {
        "title": "GameVault",
        "requirements": [
            {"id": key, "description": "Store feature", "acceptance": "Verify behaviour"}
            for key in spec().requirement_ids
        ],
    }


def test_storefront_compiler_trace_assets_and_reviewed_guides():
    output = compile_storefront(spec(), plan())
    validate_code(output, set(spec().requirement_ids))
    assert {"app.py", "static/app.js", "static/style.css", "static/index.html", "STORE_SPEC.json"} <= {
        f.path for f in output.files
    }
    context = {
        "files": [f.model_dump() for f in output.files],
        "plan": plan(),
        "quality": {"status": "passed", "executed": True},
        "provider": "ollama",
    }
    assert "No money" in storefront_guides(context).user_guide
    context["files"][0]["content"] += "\n# changed"
    with pytest.raises(ValueError, match="exact tested"):
        storefront_guides(context)


def test_storefront_refuses_unsupported_dropped_requirements_and_wrong_kind():
    with pytest.raises(ValueError):
        compile_storefront(spec().model_copy(update={"unsupported_requirements": ["REQ-001"]}), plan())
    with pytest.raises(ValueError):
        compile_storefront(spec().model_copy(update={"requirement_ids": ["REQ-001"]}), plan())
    with pytest.raises(ValueError):
        CreateProject(
            idea="Interactive game store",
            kind="cli",
            web_profile="storefront",
            request_key="profile-kind-test",
        )


def test_interactive_assets_are_hash_verified_and_controller_origin_refused(tmp_path):
    output = compile_storefront(spec(), plan())
    store = ArtifactStore(tmp_path / "artifacts")
    run = uid()
    records = store.write(run, 0, output.files)
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(store.directory(run, 0), True, {f["path"]: f["sha256"] for f in records})
    with TestClient(gateway_app(manager)) as client:
        response = client.get(f"/sessions/{key}/view/static/app.js")
        assert response.status_code == 200 and response.headers["content-type"].startswith(
            "application/javascript"
        )
        assert "connect-src 'self'" in response.headers["content-security-policy"]
        assert client.get("/api/projects").status_code == 404
        assert (
            client.post(
                f"/sessions/{key}/view/api/cart",
                data={"id": "1", "quantity": 1},
                headers={"Origin": "http://127.0.0.1:8000"},
            ).status_code
            == 403
        )
    with pytest.raises(PreviewError, match="separate preview origin"):
        manager.render(key, "GET", "/")
    (store.directory(run, 0) / "static/app.js").write_text("tampered", encoding="utf-8")
    with pytest.raises(PreviewError, match="integrity"):
        manager.asset(key, "static/app.js")


@pytest.mark.docker
def test_actual_storefront_acceptance_in_restricted_docker(tmp_path):
    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Requires trusted Docker sandbox")
    output = compile_storefront(spec(), plan())
    store = ArtifactStore(tmp_path / "artifacts")
    run = uid()
    store.write(run, 0, output.files)
    result = DockerSandbox(Settings()).check(store.directory(run, 0))
    assert result.executed and result.status == "passed", result.log
    assert "9 acceptance checks passed" in result.log
