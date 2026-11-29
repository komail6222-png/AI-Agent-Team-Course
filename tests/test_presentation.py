import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.artifacts import ArtifactStore, validate_code
from app.config import Settings
from app.db import uid
from app.presentation import Presentation
from app.sandbox import DockerSandbox
from app.web_application import ApplicationSpec, SPEC_MARKER, application_design_schema, compile_application


def example(style=None):
    data = {"title": "LensLibrary" if style == "editorial" else "WashPilot",
            "tagline": "A considered workspace for this particular audience.",
            "home_title": "Find the right collection" if style == "editorial" else "Keep each visit organized",
            "theme": "teal", "requirement_ids": ["REQ-01"],
            "entities": [{"key": "books" if style == "editorial" else "services",
                          "label": "Books" if style == "editorial" else "Wash services",
                          "description": "Maintain the available catalogue with complete details.",
                          "title_field": "name", "layout": "cards", "fields": [{"name": "name", "label": "Name"}]}]}
    if style:
        data["presentation"] = {"style": style, "typography": "serif" if style == "editorial" else "humanist",
                                "rationale": "The presentation supports the reading or service workflow."}
    return ApplicationSpec.model_validate(data)


def plan():
    return {"kind": "web", "design": "Reviewed WSGI application with independent checks.",
            "requirements": [{"id": "REQ-01", "description": "Manage catalogue records", "acceptance": "Valid CRUD persists"}],
            "assumptions": []}


def test_existing_application_serialization_and_runtime_are_unchanged():
    legacy = example()
    files = {file.path: file.content for file in compile_application(legacy, plan()).files}
    expected = legacy.model_dump()
    expected.pop("presentation")
    expected.pop("experience")
    expected.pop("traces")
    assert files["APPLICATION_SPEC.json"] == json.dumps(expected, indent=2, ensure_ascii=False)
    assert "presentation" not in files["APPLICATION_SPEC.json"]
    assert files["static/index.html"] == Path("app/templates/application/index.html").read_text(encoding="utf-8")
    assert len(files) == 6 and "static/presentation.css" not in files


def test_different_approved_ideas_produce_distinct_reviewed_presentations():
    reading, washing = example("editorial"), example("service")
    outputs = [{file.path: file.content for file in compile_application(spec, plan()).files} for spec in [reading, washing]]
    assert outputs[0]["static/presentation.css"] != outputs[1]["static/presentation.css"]
    assert "Georgia" in outputs[0]["static/presentation.css"]
    assert "Segoe UI" in outputs[1]["static/presentation.css"]
    assert "static/presentation.css" in outputs[0]["static/index.html"]
    assert "Wash services" in outputs[1]["APPLICATION_SPEC.json"] and "Books" in outputs[0]["APPLICATION_SPEC.json"]
    for spec in [reading, washing]:
        validate_code(compile_application(spec, plan()), {"REQ-01"})


def test_presentation_changes_cannot_override_an_approved_contract():
    spec = example("service")
    approved = {**plan(), "design": plan()["design"] + SPEC_MARKER + spec.model_dump_json(exclude_defaults=True)}
    compile_application(spec, approved)
    changed = spec.model_copy(update={"presentation": Presentation(style="playful", typography="geometric", rationale="A different direction must require a new approval.")})
    with pytest.raises(ValueError, match="approved"):
        compile_application(changed, approved)
    with pytest.raises(ValidationError):
        Presentation(style="url(https://remote.example)", typography="humanist", rationale="No arbitrary CSS or remote assets are permitted.")


def test_explicit_visual_choices_constrain_new_ai_design_without_rewriting_legacy():
    requested = {**plan(), "design": "Use service presentation with humanist typography and comfortable density."}
    schema = application_design_schema(requested)
    with pytest.raises(ValidationError):
        schema.model_validate(example().model_dump())
    schema.model_validate(example("service").model_dump())
    with pytest.raises(ValidationError):
        schema.model_validate(example("editorial").model_dump())
    # Legacy approved bundles without the new object still compile exactly as before.
    assert len(compile_application(example(), requested).files) == 6


@pytest.mark.docker
@pytest.mark.parametrize("style", ["editorial", "service"])
def test_presentation_application_passes_actual_isolated_acceptance(tmp_path, style):
    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Actual sandbox execution not enabled")
    settings = Settings()
    sandbox = DockerSandbox(settings)
    ready, message = sandbox.readiness()
    assert ready, message
    store = ArtifactStore(tmp_path / "generated")
    run_id = uid()
    code = compile_application(example(style), plan())
    store.write(run_id, 0, code.files)
    result = sandbox.check(store.directory(run_id, 0))
    assert result.executed and result.status == "passed", result.log
