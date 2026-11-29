"""A bounded internal Planning review, not a fourth agent or a correctness guarantee."""

from pydantic import Field, model_validator
from app.schemas import StrictModel, Plan


SCOPE_EXCLUSION = "The application will not have authentication, permissions, real payments, uploads, notifications, external APIs, interval overlap detection, cross-record arithmetic, production hosting, or arbitrary custom algorithms."


def normalize_scope(plan):
    """Move this exact known scope declaration, intact, to limitations; retain every actual question."""
    declared = [q for q in plan.get("clarifications", []) if q == SCOPE_EXCLUSION]
    return Plan.model_validate(
        {
            **plan,
            "clarifications": [q for q in plan.get("clarifications", []) if q != SCOPE_EXCLUSION],
            "assumptions": list(dict.fromkeys(plan["assumptions"] + declared)),
        }
    )


def normalize_design_rationale(plan, specification):
    """Answer a known Planning-owned request from the typed design, retaining audit text.

    Only these complete, literal requests qualify. A different choice, missing value,
    mixed business question or legacy design remains blocked. This is not a general
    question classifier and never changes the contract or grants approval.
    """
    presentation = specification.presentation
    if presentation is None or not presentation.rationale.strip():
        return Plan.model_validate(plan)
    choices = (f"{specification.theme} theme, {presentation.typography} typography, "
               f"and {presentation.density} density")
    owned = {
        f"What is the audience-specific rationale for the {choices}?",
        f"What is the design rationale for the {choices}?",
    }
    answered = [question for question in plan.get("clarifications", []) if question in owned]
    if not answered:
        return Plan.model_validate(plan)
    notes = [f"Planning answered its design-rationale request: {question} "
             f"Typed presentation rationale: {presentation.rationale}" for question in answered]
    # Respect the existing bound rather than dropping other assumptions to make room.
    assumptions = list(dict.fromkeys(plan["assumptions"] + notes))
    if len(assumptions) > 20:
        return Plan.model_validate(plan)
    return Plan.model_validate({**plan, "assumptions": assumptions,
                               "clarifications": [q for q in plan.get("clarifications", []) if q not in owned]})


class ClarificationResolution(StrictModel):
    question_index: int = Field(ge=0, le=20)
    answer_quote: str = Field(min_length=8, max_length=300)


class PlanReview(StrictModel):
    ready: bool
    questions: list[str] = Field(default_factory=list, max_length=5)
    contradictions: list[str] = Field(default_factory=list, max_length=5)
    unsupported_requirement_ids: list[str] = Field(default_factory=list, max_length=20)
    resolved_questions: list[ClarificationResolution] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def coherent(self):
        issues = self.questions or self.contradictions or self.unsupported_requirement_ids
        if self.ready == bool(issues):
            raise ValueError("A ready review has no unresolved issues; a blocked review explains its issues")
        if any(not value.strip() or len(value) > 500 for value in self.questions + self.contradictions):
            raise ValueError("Review findings must be nonempty and bounded")
        return self


REVIEW_PROMPT = """You are Planning performing an internal acceptance review, not another agent.
Compare the user's idea, latest feedback, proposed requirements, design narrative and displayed experience
copy with the typed application design and actual runtime capabilities.
First compare the intended audience, objects and main action in the original language with the proposed pages.
If the subject or purpose changed, record that mismatch in contradictions even if the plan is internally consistent.
Check requested fields, optionality, numeric bounds, relationships, uniqueness, pages and status choices.
Ask ONLY about material decisions NOT ALREADY ANSWERED in the user's idea or latest feedback.
Do not ask again about explicit date formats, dashboard counts or restricted deletion when specified.
Do not ask the user to justify an explicit visual choice or supply the design rationale: Planning writes
that rationale from the audience and workflow. Presentation-v1 style, typography and density are supported.
Theme, presentation and navigation are Planning defaults when the user leaves them unspecified.
Ask about these only when the user requests a decision or gives conflicting instructions.
Rewordings of the same behavior are NOT contradictions. Do not manufacture a contradiction by restating it.
Identify contradictory acceptance criteria or material missing behavior. Ask a concrete question instead
of inventing an answer. Respect previous decisions unless the latest explicit feedback changes them.
A previous plan is historical context. When explicit feedback replaces a prior detail, compare the
current requirements, design and copy with the new decision. The superseded wording is not a current conflict.
The actual reviewed runtime capabilities are supplied. Excluded accounts/payments/hosting are scope
restrictions, NOT unsupported requests. Quality/controller provide tests, guides, preview and ZIP.
Do not invent dependencies or reject a supported feature merely because it is unfamiliar.
ready=true means no unresolved issue was found by this review, not a proof of correctness.
Use at most five short questions and five contradictions, with existing REQ IDs where applicable.
Only put IDs of genuinely requested unsupported behavior in unsupported_requirement_ids.
When a pending question is explicitly answered in idea or latest feedback, return its zero-based
question_index in resolved_questions with answer_quote copied EXACTLY from that input (8-300 characters).
Do not repeat an answered pending question in questions. Do not resolve a question without a direct
supporting quote; unresolved pending questions stay blocked even if ready=true. Quote, do not paraphrase.
Return JSON only. Never generate code, approve a plan or claim tests ran.
"""


def unresolved_questions(pending, review, idea, feedback):
    resolved = set()
    source = idea + "\n" + feedback
    for resolution in review.resolved_questions:
        if (resolution.question_index >= len(pending) or resolution.question_index in resolved
                or resolution.answer_quote not in source):
            raise ValueError("Clarification resolution lacks exact current user-input evidence")
        resolved.add(resolution.question_index)
    return [question for index, question in enumerate(pending) if index not in resolved]
