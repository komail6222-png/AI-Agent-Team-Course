import pytest
from pydantic import ValidationError
from app.agents import PlanningAgent
from app.plan_review import PlanReview, normalize_scope, normalize_design_rationale, SCOPE_EXCLUSION, unresolved_questions
from app.schemas import ApprovePlan, CreateProject, Plan, RevisePlan, ReviseRequirements, ResolveClarifications
from app.service import Conflict
from test_web_application import plan, spec
from app.brief_contract import validate_brief, requested_context, plan_contract_findings


def test_design_rationale_is_planning_work_and_material_questions_remain_blocked():
    from app.presentation import Presentation

    contract = spec("calendar").model_copy(update={"presentation": Presentation(
        style="service", typography="humanist", rationale="Readable scheduling for a small service team.")})
    question = "What is the audience-specific rationale for the teal theme, humanist typography, and comfortable density?"
    material = ["Which appointment status values are needed?",
                question + " Also, should duplicate bookings be rejected?",
                "What is the audience-specific rationale for the amber theme, humanist typography, and comfortable density?",
                "Should we use teal or amber?"]
    original = {**plan(), "clarifications": [question] + material}
    result = normalize_design_rationale(original, contract)
    assert result.clarifications == material
    assert question in result.assumptions[-1] and contract.presentation.rationale in result.assumptions[-1]
    assert original["clarifications"] == [question] + material
    assert normalize_design_rationale(original, spec("calendar")).clarifications == original["clarifications"]
    full = {**original, "assumptions": [f"Existing assumption {index}" for index in range(20)]}
    assert normalize_design_rationale(full, contract).clarifications == full["clarifications"]


def test_contract_revision_resolves_only_typed_rationale_without_ai_or_changing_history(service):
    from app.presentation import Presentation
    from app.web_application import ReviseApplicationContract
    from test_web_application import application_project

    identity = application_project(service)
    original = service.snapshot(identity)
    question = "What is the audience-specific rationale for the violet theme, humanist typography, and comfortable density?"
    # Simulate an old persisted, blocked plan; normalization must never rewrite it.
    from sqlalchemy import select
    from app.db import PlanRecord
    with service.sessions.begin() as db:
        record = db.scalar(select(PlanRecord).where(PlanRecord.project_id == identity))
        revised = Plan.model_validate({**record.output, "clarifications": [question]})
        record.output, record.digest = revised.model_dump(), revised.digest()
    contract = spec().model_copy(update={"presentation": Presentation(
        style="product", typography="humanist", rationale="Readable work management for a small project team.")})
    service.revise_application_contract(identity, ReviseApplicationContract(version=1, specification=contract))
    current = service.snapshot(identity)
    assert current["plan_version"] == 2 and not current["plan"]["clarifications"]
    assert not current["approved"] and not current["files"] and not current["calls"]
    assert service.snapshot(identity, original["run_id"])["plan"]["clarifications"] == [question]
    with pytest.raises(Conflict, match="Approve"):
        service.queue(identity)


def test_initial_and_internal_review_rationale_requests_use_typed_design_evidence():
    from app.presentation import Presentation

    contract = spec("calendar").model_copy(update={"presentation": Presentation(
        style="service", typography="humanist", rationale="Readable scheduling for a small service team.")})
    question = "What is the audience-specific rationale for the teal theme, humanist typography, and comfortable density?"

    def call(agent, stage, schema, context, prompt):
        if schema is Plan:
            return Plan.model_validate({**plan(), "clarifications": [question]})
        if schema is PlanReview:
            assert context["pending_questions"] == []
            return PlanReview(ready=False, questions=[question, "Which booking statuses are needed?"])
        return contract

    result = PlanningAgent().execute(call, {"build_strategy": "application", "idea": "Manage appointments"})
    assert result.clarifications == ["Which booking statuses are needed?"]
    assert len(result.assumptions) == 1 and contract.presentation.rationale in result.assumptions[0]


def test_explicit_human_clarification_review_preserves_plan_history_and_needs_fresh_approval(service):
    from sqlalchemy import select
    from app.db import PlanRecord
    from test_web_application import application_project
    identity = application_project(service)
    with service.sessions.begin() as db:
        record = db.scalar(select(PlanRecord).where(PlanRecord.project_id == identity))
        blocked = Plan.model_validate({**record.output, 'clarifications': ['Which workflow is intended?', 'Which fields are optional?']})
        record.output, record.digest = blocked.model_dump(), blocked.digest()
    old = service.snapshot(identity)
    service.resolve_clarifications(identity, ResolveClarifications(version=1, confirms_existing_plan=True,
        answers=[{'question': 'Which fields are optional?', 'answer': 'The current design already marks all optional fields correctly.'}]))
    new = service.snapshot(identity)
    assert new['plan_version'] == 2 and new['plan_digest'] != old['plan_digest']
    assert new['plan']['clarifications'] == ['Which workflow is intended?']
    assert new['plan']['requirements'] == old['plan']['requirements'] and new['plan']['design'] == old['plan']['design']
    assert not new['approved'] and not new['calls'] and not new['files']
    assert any(event.get('clarification_answers') for event in new['events'])
    assert service.snapshot(identity, old['run_id'])['plan'] == old['plan']
    with pytest.raises(Conflict, match='clarification'):
        service.approve(identity, ApprovePlan(version=2, digest=new['plan_digest'], requirements_approved=True, design_approved=True))
    for version, answers in [(1, [{'question':'Which workflow is intended?', 'answer':'The existing board is the reviewed intended workflow.'}]),
                             (2, [{'question':'An old or invented question?', 'answer':'This must never clear a current question.'}]),
                             (2, [{'question':'Which workflow is intended?', 'answer':'The existing board is correct.'}] * 2)]:
        with pytest.raises(Conflict):
            service.resolve_clarifications(identity, ResolveClarifications(version=version, confirms_existing_plan=True, answers=answers))
    with pytest.raises(ValidationError):
        ResolveClarifications(version=2, confirms_existing_plan=False, answers=[{'question':'Which workflow is intended?', 'answer':'Reviewed current workflow.'}])


def test_human_answers_cannot_clear_deterministic_requirement_contract_conflicts(service):
    from sqlalchemy import select
    from app.db import PlanRecord
    from app.web_application import approved_application_spec
    from test_web_application import application_project
    identity = application_project(service)
    with service.sessions.begin() as db:
        record = db.scalar(select(PlanRecord).where(PlanRecord.project_id == identity))
        data = {**record.output, 'requirements': [{**record.output['requirements'][0],
                  'description': 'Projects must have a unique name'}]}
        findings = plan_contract_findings(approved_application_spec(data), data)
        blocked = Plan.model_validate({**data, 'clarifications': findings})
        record.output, record.digest = blocked.model_dump(), blocked.digest()
    with pytest.raises(Conflict, match='conflicting'):
        service.resolve_clarifications(identity, ResolveClarifications(version=1, confirms_existing_plan=True,
            answers=[{'question': findings[0], 'answer': 'I want to bypass this contradictory uniqueness finding.'}]))
    assert service.snapshot(identity)['plan_version'] == 1


def test_answered_questions_need_exact_user_evidence_and_valid_indexes():
    pending = ["Why choose this visual direction?", "Which booking status values are needed?"]
    feedback = "Teal communicates a clean service and humanist type supports readable scheduling."
    review = PlanReview(ready=True, resolved_questions=[{"question_index": 0, "answer_quote": "Teal communicates a clean service"}])
    assert unresolved_questions(pending, review, "", feedback) == [pending[1]]
    assert unresolved_questions(pending, PlanReview(ready=True), "", feedback) == pending
    for resolution in [{"question_index": 4, "answer_quote": feedback},
                       {"question_index": 0, "answer_quote": "The user said something they never wrote"}]:
        with pytest.raises(ValueError, match="evidence"):
            unresolved_questions(pending, PlanReview(ready=True, resolved_questions=[resolution]), "", feedback)


def test_planning_review_asks_questions_and_blocks_both_approval_and_build(service):
    stages = []

    def call(agent, stage, schema, context, prompt):
        stages.append((agent, stage))
        if schema is Plan:
            return Plan.model_validate(plan())
        if schema is PlanReview:
            assert context["design_narrative"] == plan()["design"]
            return PlanReview(
                ready=False, questions=["REQ-01: Which date should be used for the appointment?"]
            )
        return spec()

    result = PlanningAgent().execute(call, {"build_strategy": "application", "idea": "Manage appointments"})
    assert stages == [
        ("Planning", "planning"),
        ("Planning", "application_design"),
        ("Planning", "planning_review"),
    ]
    assert result.clarifications
    service.provider.name = "ollama"
    service.planning.execute = lambda *args: result
    identity, _ = service.create(
        CreateProject(
            idea="Manage appointments in a local app",
            kind="web",
            web_profile="application",
            request_key="review-question-fixture",
        )
    )
    service.make_plan(service.snapshot(identity)["run_id"])
    current = service.snapshot(identity)
    with pytest.raises(Conflict, match="clarification"):
        service.approve(
            identity,
            ApprovePlan(
                version=1, digest=current["plan_digest"], requirements_approved=True, design_approved=True
            ),
        )
    with pytest.raises(Conflict, match="clarification"):
        service.queue(identity)
    assert not service.snapshot(identity)["files"]


def test_revision_memory_preserves_previous_plan_and_bounded_prior_messages(service):
    identity, _ = service.create(
        CreateProject(
            idea="Build a simple local task tracker", kind="web", request_key="revision-memory-fixture"
        )
    )
    service.make_plan(service.snapshot(identity)["run_id"])
    captured = []

    def execute(call, context):
        captured.append(context)
        return Plan.model_validate(context["previous_plan"])

    service.planning.execute = execute
    previous = service.snapshot(identity)["plan"]
    for version in range(1, 6):
        run = service.revise(
            identity, RevisePlan(version=version, feedback=f"Keep prior choices and clarify change {version}")
        )
        service.make_plan(run)
    assert captured[0]["previous_plan"] == previous
    assert captured[-1]["feedback"].endswith("change 5")
    assert len(captured[-1]["revision_history"]) == 3
    assert captured[-1]["revision_history"][-1]["feedback"].endswith("change 4")
    result = service.snapshot(identity)
    assert len(result["conversation"]) == 6 and result["conversation"][-1]["version"] == 6
    assert not result["approved"] and not result["files"]


@pytest.mark.parametrize(
    "data",
    [
        {"ready": False},
        {"ready": True, "questions": ["Which date?"]},
        {"ready": False, "questions": [""]},
        {"ready": False, "questions": ["x" * 501]},
    ],
)
def test_review_outputs_are_coherent_and_bounded(data):
    with pytest.raises(ValidationError):
        PlanReview.model_validate(data)


def test_explicit_brief_choices_and_uniqueness_are_checked_independently_of_model_plan():
    original = spec()
    validate_brief(original, "Status choice (Backlog, Done)", "")
    with pytest.raises(ValueError, match="Choice fields"):
        validate_brief(original, "Status (choice Booked, Washing, Ready)", "")
    wrong = spec("calendar")
    with pytest.raises(ValueError, match="Extra uniqueness"):
        validate_brief(
            wrong,
            "Reject duplicate resource+day+title combinations. Do not add any other uniqueness rules.",
            "",
        )
    new = requested_context(plan(), "Use a teal theme", "Change to an amber theme")
    assert "teal theme" not in new["summary"] and "amber theme" in new["summary"]


def test_only_literal_scope_declaration_moves_to_assumptions_questions_are_never_discarded():
    original = {**plan(), "clarifications": [SCOPE_EXCLUSION, "Should authentication be included?"]}
    result = normalize_scope(original)
    assert result.clarifications == ["Should authentication be included?"]
    assert SCOPE_EXCLUSION in result.assumptions and original["clarifications"][0] == SCOPE_EXCLUSION


def test_direct_requirement_edit_preserves_history_requires_approval_and_no_model_call(service):
    from test_web_application import application_project

    identity = application_project(service)
    original = service.snapshot(identity)
    requirements = [
        {**r, "acceptance": r["acceptance"] + "; invalid references must preserve data."}
        for r in original["plan"]["requirements"]
    ]
    assumptions = ['Generated Python uses only standard-library WSGI; the controller is separate.']
    service.revise_requirements(identity, ReviseRequirements(version=1, requirements=requirements, assumptions=assumptions))
    new = service.snapshot(identity)
    assert new["plan_version"] == 2 and not new["approved"] and not new["calls"] and not new["files"]
    assert new["plan"]["design"] == original["plan"]["design"]
    assert new["plan"]["assumptions"] == assumptions
    assert service.snapshot(identity, original["run_id"])["plan"] == original["plan"]
    with pytest.raises(Conflict, match="current"):
        service.revise_requirements(identity, ReviseRequirements(version=1, requirements=requirements))
    requirements[0]["id"] = "REQ-99"
    with pytest.raises(Conflict, match="IDs"):
        service.revise_requirements(identity, ReviseRequirements(version=2, requirements=requirements))


def test_composed_brief_uses_purpose_for_planning_and_brand_for_display():
    brief = ("Build gatcha, a web prototype for متجر لبيع الملابس.\nMain outcome: تصفح الملابس والأسعار."
             "\nRequired actions and rules: اختر المقاس واللون.")
    def call(agent, stage, schema, context, prompt):
        assert "gatcha" not in context["idea"]
        assert "متجر لبيع الملابس" in context["idea"] and "المقاس" in context["idea"]
        if schema is Plan:
            return Plan.model_validate(plan())
        if schema is PlanReview:
            return PlanReview(ready=True)
        return spec()

    result = PlanningAgent().execute(call, {"build_strategy": "application", "idea": brief})
    assert result.title == "gatcha"
