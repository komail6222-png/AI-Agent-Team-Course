import json
import os

import pytest
from pydantic import ValidationError

from app.artifacts import ArtifactStore, validate_code
from app.config import Settings
from app.db import uid
from app.experience import Experience
from app.sandbox import DockerSandbox
from app.web_application import ApplicationSpec, SPEC_MARKER, application_design_schema, compile_application
from test_presentation import example, plan


def experience_spec(mode="catalogue"):
    original = example("editorial" if mode == "catalogue" else "service")
    key = original.entities[0].key
    return ApplicationSpec.model_validate({**original.model_dump(), "experience": {
        "mode": mode, "audience": "People sharing a community collection",
        "primary_goal": "Find useful items and keep this collection organized.",
        "home_label": "Discover", "primary_entity": key, "primary_label": "Explore the collection",
        "sections": [{"heading": "A collection for everyone", "body": "Browse what is available and add the next useful item."}],
        "entities": [{"key": key, "singular": "Collection item", "create_label": "Add a collection item",
                      "empty_title": "Your first item belongs here", "empty_body": "Add an item with a clear name to start building the collection."}]
    }})


@pytest.mark.parametrize("mode", ["workspace", "portal", "catalogue"])
def test_new_experiences_keep_domain_choices_and_reviewed_assets_in_approved_output(mode):
    spec = experience_spec(mode)
    approved = {**plan(), "design": plan()["design"] + SPEC_MARKER + spec.model_dump_json(exclude_defaults=True)}
    output = compile_application(spec, approved)
    validate_code(output, {"REQ-01"})
    files = {file.path: file.content for file in output.files}
    saved = json.loads(files["APPLICATION_SPEC.json"])
    assert saved["experience"]["mode"] == mode and saved["experience"]["primary_entity"] == spec.entities[0].key
    assert 'src="static/experience.js" defer' in files["static/index.html"]
    assert "static/experience.js" in files["app.py"] and "test_optional_reviewed_assets_are_served" in files["tests/test_app.py"]
    changed = spec.model_copy(update={"experience": spec.experience.model_copy(update={"mode": "portal" if mode != "portal" else "catalogue"})})
    with pytest.raises(ValueError, match="approved"):
        compile_application(changed, approved)


def test_experience_rejects_missing_targets_duplicate_labels_unapproved_actions_and_scripts():
    original = experience_spec().model_dump()
    for change in [{"primary_entity": "unknown"}, {"entities": []},
                   {"entities": original["experience"]["entities"] * 2},
                   {"primary_action": "pay"}, {"script": "alert(1)"},
                   {"primary_entity": "https://example.com"}]:
        with pytest.raises(ValidationError):
            ApplicationSpec.model_validate({**original, "experience": {**original["experience"], **change}})
    other = dict(original["experience"]["entities"][0], key="unknown")
    with pytest.raises(ValidationError, match="every application entity"):
        ApplicationSpec.model_validate({**original, "experience": {**original["experience"], "entities": [other]}})


def test_new_planning_schema_requires_idea_specific_experience_but_legacy_contracts_remain_valid():
    original = example().model_dump()
    application_design_schema(plan()).model_validate(original)
    with pytest.raises(ValidationError):
        application_design_schema(plan(), with_experience=True).model_validate(original)
    application_design_schema(plan(), with_experience=True).model_validate(experience_spec().model_dump())
    assert isinstance(experience_spec().experience, Experience)
    assert len(compile_application(example(), plan()).files) == 6


@pytest.mark.docker
@pytest.mark.parametrize("mode", ["portal", "catalogue"])
def test_experience_passes_actual_backend_and_all_optional_static_routes(tmp_path, mode):
    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Actual sandbox execution not enabled")
    sandbox = DockerSandbox(Settings())
    ready, message = sandbox.readiness()
    assert ready, message
    store = ArtifactStore(tmp_path / "generated")
    run_id = uid()
    store.write(run_id, 0, compile_application(experience_spec(mode), plan()).files)
    result = sandbox.check(store.directory(run_id, 0))
    assert result.executed and result.status == "passed", result.log
