import os
import json

import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient

from app.agents import DevelopmentAgent, PlanningAgent
from app.artifacts import ArtifactStore, validate_code
from app.config import Settings
from app.db import uid
from app.main import create_app
from app.providers import ProviderError
from app.plan_review import PlanReview
from app.service import Conflict
from app.sandbox import DockerSandbox
from app.schemas import ApprovePlan, CreateProject, Plan
from app.web_application import (
    ApplicationSpec,
    ApplicationField,
    ApplicationBuildReview,
    ReviseApplicationContract,
    SPEC_MARKER,
    application_design_schema,
    application_guides,
    compile_application,
)


def plan():
    return {
        "title": "Different applications",
        "kind": "web",
        "summary": "A local multi-page prototype",
        "design": "Reviewed local WSGI backend and JavaScript frontend.",
        "assumptions": [],
        "requirements": [
            {
                "id": "REQ-01",
                "description": "Manage related records with configured duplicate prevention",
                "acceptance": "Relationships are checked",
            }
        ],
    }


def spec(kind="board"):
    group = (
        {"name": "status", "label": "Status", "type": "choice", "choices": ["Backlog", "Done"]}
        if kind == "board"
        else {"name": "day", "label": "Day", "type": "date"}
    )
    return ApplicationSpec.model_validate(
        {
            "title": "LaunchDesk" if kind == "board" else "StudioBook",
            "tagline": "A workspace designed around this particular idea.",
            "home_title": "Bring your work together",
            "theme": "violet" if kind == "board" else "teal",
            "requirement_ids": ["REQ-01"],
            "entities": [
                {
                    "key": "resources",
                    "label": "Projects" if kind == "board" else "Services",
                    "description": "Manage available resources.",
                    "title_field": "name",
                    "layout": "cards",
                    "fields": [
                        {"name": "name", "label": "Name"},
                        {"name": "price", "label": "Price", "type": "number", "maximum": 5000},
                    ],
                },
                {
                    "key": "records",
                    "label": "Tasks" if kind == "board" else "Appointments",
                    "description": "Manage related workflow records.",
                    "title_field": "title",
                    "layout": kind,
                    "group_field": group["name"],
                    "fields": [
                        {"name": "title", "label": "Title"},
                        {
                            "name": "resource",
                            "label": "Resource",
                            "type": "reference",
                            "reference": "resources",
                        },
                        group,
                    ],
                    "unique_together": [["resource", group["name"]]] if kind == "calendar" else [],
                },
            ],
        }
    )


def test_different_ideas_produce_different_entities_layouts_rules_and_assets():
    board, booking = spec(), spec("calendar")
    assert board.entities[1].layout != booking.entities[1].layout
    assert board.entities[0].label != booking.entities[0].label
    assert not board.entities[1].unique_together and booking.entities[1].unique_together
    for value in (board, booking):
        output = compile_application(value, plan())
        validate_code(output, {"REQ-01"})
        files = {f.path: f.content for f in output.files}
        assert "STORE_SPEC.json" not in files and "APPLICATION_SPEC.json" in files
        context = {
            "files": [f.model_dump() for f in output.files],
            "plan": plan(),
            "quality": {"status": "passed", "executed": True},
            "provider": "controller-test-only",
        }
        assert value.entities[0].label in application_guides(context).user_guide
        context["files"][0]["content"] += "\n# edited"
        with pytest.raises(ValueError, match="exact reviewed"):
            application_guides(context)


def test_unsupported_requirements_missing_trace_cli_and_cyclic_relations_are_rejected():
    for update in ({"unsupported_requirements": ["REQ-01"]}, {"requirement_ids": ["REQ-02"]}):
        with pytest.raises(ValueError):
            compile_application(spec().model_copy(update=update), plan())
    with pytest.raises(ValueError):
        compile_application(spec(), {**plan(), "kind": "cli"})
    with pytest.raises(ValidationError):
        CreateProject(
            idea="Build a small tool",
            kind="cli",
            web_profile="application",
            request_key="invalid-cli-profile",
        )
    raw = spec().model_dump()
    raw["entities"].reverse()
    with pytest.raises(ValidationError, match="earlier entity"):
        ApplicationSpec.model_validate(raw)
    raw = spec().model_dump()
    raw["entities"][1]["group_field"] = "title"
    with pytest.raises(ValidationError, match="grouping"):
        ApplicationSpec.model_validate(raw)


def test_agents_select_general_prompt_without_legacy_no_js_constraint():
    seen = []

    def call(*args):
        seen.append(args)
        if args[2] is PlanReview:
            return PlanReview(ready=True)
        return Plan.model_validate(plan()) if args[2] is Plan else spec()

    approved = PlanningAgent().execute(call, {"build_strategy": "application"})
    assert "No authentication" in seen[0][-1]
    assert "server-rendered HTML forms." not in seen[0][-1]
    assert "different application" in seen[0][-1]
    assert SPEC_MARKER in approved.design and seen[1][0] == "Planning"
    review = ApplicationBuildReview(ready=True, requirement_ids=["REQ-01"])
    output = DevelopmentAgent().execute(
        lambda *args: review, {"build_strategy": "application", "plan": approved.model_dump()}
    )
    assert any(f.path == "APPLICATION_SPEC.json" for f in output.files)
    with pytest.raises(ProviderError, match="clarification.*Unsupported behavior"):
        DevelopmentAgent().execute(
            lambda *args: review.model_copy(update={"blockers": ["Unsupported behavior"]}),
            {"build_strategy": "application", "plan": approved.model_dump()},
        )


def test_planning_revision_rebuilds_copied_old_contract_without_mutating_prior_plan():
    original = spec()
    previous = {**plan(), "design": plan()["design"] + SPEC_MARKER + original.model_dump_json(exclude_defaults=True)}
    changed = original.model_copy(update={"tagline": "A deliberate revised design with retained domain decisions."})
    stages = []

    def call(agent, stage, schema, context, prompt):
        stages.append(stage)
        if schema is Plan:
            return Plan.model_validate(previous)  # Reproduce the actual local model's copied-contract behavior.
        if schema is PlanReview:
            return PlanReview(ready=True)
        return changed

    revised = PlanningAgent().execute(call, {"build_strategy": "application", "previous_plan": previous})
    assert revised.design.count(SPEC_MARKER) == 1
    assert json.loads(revised.design.split(SPEC_MARKER)[1])["tagline"] == changed.tagline
    assert previous["design"].endswith(original.model_dump_json(exclude_defaults=True))
    assert stages == ["planning", "application_design", "planning_review"]


@pytest.mark.parametrize("choice", ["", " ", " Leading", "Trailing ", "x" * 201])
def test_unusable_choice_values_are_rejected_before_approval(choice):
    with pytest.raises(ValidationError, match="trimmed, nonempty"):
        ApplicationField(name="status", label="Status", type="choice", choices=[choice])
    assert ApplicationField(name="status", label="Status", type="choice", choices=["In progress", "x" * 200])


def test_numeric_contract_bounds_match_runtime_precision():
    with pytest.raises(ValidationError, match="six decimal places"):
        ApplicationField(name="price", label="Price", type="number", minimum=0.0000001, maximum=0.0000001)
    assert ApplicationField(name="price", label="Price", type="number", minimum=-0.000001, maximum=0.000001)


def test_approved_application_contract_prevents_hidden_changes_and_invented_rules():
    original = spec()
    contract = {
        **plan(),
        "design": plan()["design"] + SPEC_MARKER + original.model_dump_json(exclude_defaults=True),
    }
    compile_application(original, contract)
    with pytest.raises(ValueError, match="approved application contract"):
        compile_application(original.model_copy(update={"theme": "teal"}), contract)
    with pytest.raises(ValueError, match="theme"):
        compile_application(original, {**plan(), "summary": "Use a teal theme for this prototype"})
    no_unique = {
        **plan(),
        "requirements": [
            {
                "id": "REQ-01",
                "description": "Create and update related records",
                "acceptance": "All valid records can be created",
            }
        ],
    }
    with pytest.raises(ValueError, match="Unrequested uniqueness"):
        compile_application(spec("calendar"), no_unique)
    raw = original.model_dump()
    raw["entities"][0]["seed_rows"] = [["Seed name", "20"]]
    with pytest.raises(ValueError, match="Seed data"):
        compile_application(
            ApplicationSpec.model_validate(raw), {**plan(), "assumptions": ["No seed records"]}
        )
    assert json.loads(contract["design"].split(SPEC_MARKER)[1])["theme"] == "violet"


def test_model_schema_locks_explicit_theme_no_seeds_and_no_uniqueness():
    constrained = {
        **plan(),
        "summary": "Build using a teal theme",
        "assumptions": ["No seed records", "No uniqueness constraints"],
    }
    schema = application_design_schema(constrained)
    raw = spec().model_dump()
    with pytest.raises(ValidationError):
        schema.model_validate(raw)
    raw["theme"] = "teal"
    parsed = schema.model_validate(raw)
    compile_application(parsed, constrained)
    raw["entities"][1]["unique_together"] = [["title"]]
    with pytest.raises(ValidationError):
        schema.model_validate(raw)
    with pytest.raises(ValueError, match="Unrequested uniqueness"):
        compile_application(ApplicationSpec.model_validate(raw), constrained)
    raw["entities"][1]["unique_together"] = []
    raw["entities"][0]["seed_rows"] = [["Initial name", "10"]]
    with pytest.raises(ValidationError):
        schema.model_validate(raw)


def test_planning_contract_correction_is_bounded_and_remains_planning():
    requested = {**plan(), "summary": "Use a teal theme for this application"}
    calls = []

    def call(*args):
        calls.append(args)
        return Plan.model_validate(requested) if args[2] is Plan else spec()

    with pytest.raises(ProviderError, match="theme"):
        PlanningAgent().execute(call, {"build_strategy": "application"})
    assert [c[1] for c in calls] == ["planning", "application_design", "application_design_correction"]
    assert all(c[0] == "Planning" for c in calls)


def test_explicit_optional_fields_cannot_be_made_required():
    raw = spec().model_dump()
    raw["entities"][1]["fields"].append({"name": "due_date", "label": "Due Date", "type": "date"})
    requested = {**plan(), "summary": "Build this with an optional due date"}
    with pytest.raises(ValueError, match="Optional fields"):
        compile_application(ApplicationSpec.model_validate(raw), requested)
    raw["entities"][1]["fields"][-1]["required"] = False
    compile_application(ApplicationSpec.model_validate(raw), requested)


def application_project(service):
    service.provider.name = "ollama"
    project, _ = service.create(
        CreateProject(
            idea="Create a related-record web app",
            kind="web",
            web_profile="application",
            request_key="contract-edit-example",
        )
    )
    proposed = service.planning.clarify_application(plan(), spec())
    service.planning.execute = lambda call, context: proposed
    service.make_plan(service.snapshot(project)["run_id"])
    return project


def test_human_contract_edit_versions_plan_invalidates_approval_and_preserves_history(service):
    project = application_project(service)
    original = service.snapshot(project)
    service.approve(
        project,
        ApprovePlan(
            version=1, digest=original["plan_digest"], requirements_approved=True, design_approved=True
        ),
    )
    changed = spec().model_copy(update={"tagline": "An exact design clarified by the human reviewer."})
    run = service.revise_application_contract(
        project, ReviseApplicationContract(version=1, specification=changed)
    )
    revised = service.snapshot(project)
    assert revised["run_id"] == run and revised["plan_version"] == 2 and not revised["approved"]
    assert revised["state"] == "awaiting_approval" and not revised["files"] and not revised["calls"]
    assert revised["plan_digest"] != original["plan_digest"]
    prior = service.snapshot(project, original["run_id"])
    assert prior["state"] == "superseded" and prior["plan"] == original["plan"] and prior["approved"]
    with pytest.raises(Conflict, match="Approve"):
        service.queue(project)
    with pytest.raises(Conflict, match="current version"):
        service.revise_application_contract(
            project, ReviseApplicationContract(version=1, specification=changed)
        )
    invalid = changed.model_copy(update={"requirement_ids": ["REQ-02"]})
    with pytest.raises(ValueError):
        service.revise_application_contract(
            project, ReviseApplicationContract(version=2, specification=invalid)
        )
    assert service.snapshot(project)["plan_version"] == 2


def test_contract_editor_http_rejects_bad_specs_and_requires_new_approval(service):
    project = application_project(service)
    with TestClient(create_app(service.settings, service)) as client:
        path = f"/api/projects/{project}/revise-application-contract"
        assert client.post(path, json={"version": 1, "specification": {}}).status_code == 422
        response = client.post(path, json={"version": 1, "specification": spec().model_dump()})
        assert response.status_code == 200 and response.json()["needs_approval"] is True
        assert client.post(path, json={"version": 1, "specification": spec().model_dump()}).status_code == 409
        assert client.post(f"/api/projects/{project}/build").status_code == 409
    assert not service.snapshot(project)["calls"]


def test_application_profile_never_falls_back_to_mock_and_idempotency_includes_profile(service):
    request = CreateProject(
        idea="Build a local booking workspace",
        kind="web",
        web_profile="application",
        request_key="general-profile-test",
    )
    with pytest.raises(Conflict, match="mock"):
        service.create(request)
    service.provider.name = "ollama"  # No inference: exercise persistence/selection only.
    project, created = service.create(request)
    assert created and service.snapshot(project)["web_profile"] == "application"
    assert service.create(request) == (project, False)
    with pytest.raises(Conflict):
        service.create(request.model_copy(update={"web_profile": "collection"}))
    assert (
        CreateProject(
            idea="Legacy compatibility record", kind="web", request_key="legacy-profile-test"
        ).web_profile
        == "collection"
    )


@pytest.mark.parametrize(
    "change",
    [{"name": "action"}, {"name": "password"}, {"minimum": float("nan")}, {"minimum": 20, "maximum": 10}],
)
def test_invalid_or_sensitive_field_contracts_are_rejected(change):
    raw = spec().model_dump()
    raw["entities"][0]["fields"][1].update(change)
    with pytest.raises(ValidationError):
        ApplicationSpec.model_validate(raw)


@pytest.mark.docker
@pytest.mark.parametrize("kind", ["board", "calendar"])
def test_actual_distinct_applications_in_restricted_docker(tmp_path, kind):
    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Requires trusted Docker sandbox")
    output = compile_application(spec(kind), plan())
    store = ArtifactStore(tmp_path / "artifacts")
    run = uid()
    store.write(run, 0, output.files)
    result = DockerSandbox(Settings()).check(store.directory(run, 0))
    assert result.executed and result.status == "passed", result.log
    assert "9 acceptance checks passed" in result.log
