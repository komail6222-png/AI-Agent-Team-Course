import hashlib
import json
from typing import Annotated, Literal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FixedFeedback(ValueError):
    """A fixed project-authored validation message that is safe to return to a model on a bounded retry.

    Raise it only with constant text. Never interpolate generated field values, names or provider output.
    """


class State(StrEnum):
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    QUEUED = "queued"
    GENERATING = "generating"
    TESTING = "testing"
    REPAIRING = "repairing"
    DOCUMENTING = "documenting"
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"
    BLOCKED = "blocked"
    SUPERSEDED = "superseded"


TRANSITIONS = {
    State.PLANNING: {State.AWAITING_APPROVAL, State.NEEDS_REVIEW},
    State.AWAITING_APPROVAL: {State.PLANNING, State.QUEUED},
    State.QUEUED: {State.GENERATING, State.TESTING, State.NEEDS_REVIEW},
    State.GENERATING: {State.TESTING, State.NEEDS_REVIEW},
    State.TESTING: {State.GENERATING, State.REPAIRING, State.DOCUMENTING, State.NEEDS_REVIEW, State.BLOCKED},
    State.REPAIRING: {State.TESTING, State.NEEDS_REVIEW},
    State.DOCUMENTING: {State.COMPLETED, State.NEEDS_REVIEW},
    State.BLOCKED: {State.PLANNING, State.QUEUED},
    State.NEEDS_REVIEW: {State.PLANNING, State.QUEUED},
    State.COMPLETED: {State.PLANNING},
}


def assert_transition(before: str, after: str):
    if State(after) not in TRANSITIONS[State(before)]:
        raise ValueError(f"Transition from {before} to {after} is not permitted")


class Requirement(StrictModel):
    id: str = Field(pattern=r"^REQ-[0-9]{2,3}$")
    description: str = Field(min_length=5, max_length=2000)
    acceptance: str = Field(min_length=5, max_length=2000)


class Plan(StrictModel):
    title: str = Field(min_length=3, max_length=160)
    kind: str = Field(pattern=r"^(cli|web)$")
    summary: str = Field(min_length=10, max_length=4000)
    requirements: list[Requirement] = Field(min_length=1, max_length=20)
    design: str = Field(min_length=20, max_length=8000)
    assumptions: list[str] = Field(max_length=20)
    clarifications: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        default_factory=list, max_length=21,
        description="Only unanswered material user decisions. Planning writes visual rationale itself; explicit theme, typography and density are decisions, not questions.")

    @model_validator(mode="after")
    def unique_requirements(self):
        if len({r.id for r in self.requirements}) != len(self.requirements):
            raise ValueError("Requirement IDs must be unique")
        return self

    def digest(self):
        return hashlib.sha256(json.dumps(self.model_dump(), sort_keys=True).encode()).hexdigest()


class SourceFile(StrictModel):
    path: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=150_000)


class ReviseRequirements(StrictModel):
    version: int = Field(ge=1)
    requirements: list[Requirement] = Field(min_length=1,max_length=20)
    assumptions: list[Annotated[str, Field(min_length=1, max_length=1000)]] | None = Field(default=None, max_length=20)


class ClarificationAnswer(StrictModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=8, max_length=1000)

    @field_validator("answer")
    @classmethod
    def meaningful(cls, value):
        if len(value.strip()) < 8:
            raise ValueError("Explain the answer, not just a confirmation")
        return value.strip()


class ResolveClarifications(StrictModel):
    version: int = Field(ge=1)
    answers: list[ClarificationAnswer] = Field(min_length=1, max_length=21)
    confirms_existing_plan: Literal[True]


class CodeOutput(StrictModel):
    files: list[SourceFile] = Field(min_length=2, max_length=40)
    requirement_ids: list[str] = Field(min_length=1, max_length=20)


class Documentation(StrictModel):
    user_guide: str = Field(min_length=40, max_length=20000)
    developer_guide: str = Field(min_length=40, max_length=20000)


class Finding(StrictModel):
    severity: str = Field(pattern=r"^(info|high|critical)$")
    message: str = Field(min_length=1, max_length=16000)


class QualityResult(StrictModel):
    status: str = Field(pattern=r"^(passed|failed|blocked)$")
    executed: bool
    exit_code: int | None = None
    log: str = Field(default="", max_length=16000)
    findings: list[Finding] = Field(default_factory=list)
    backend: str = "docker"

    @model_validator(mode="after")
    def honest_success(self):
        if self.status == "passed" and (
            not self.executed
            or self.exit_code != 0
            or any(f.severity in {"high", "critical"} for f in self.findings)
        ):
            raise ValueError("Passing Quality needs executed checks, exit 0 and no high/critical findings")
        return self


class CreateProject(StrictModel):
    idea: str = Field(min_length=10, max_length=4000)
    kind: str = Field(pattern=r"^(cli|web)$")
    web_profile: str = Field(default='collection', pattern=r'^(collection|storefront|application|custom)$')
    custom_api_contract: bool = False
    custom_planning: Literal['combined','staged','constrained'] = 'combined'
    request_key: str = Field(min_length=8, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")

    @model_validator(mode='after')
    def profile_matches_kind(self):
        if self.custom_planning != 'combined' and not self.custom_api_contract:
            raise ValueError('Staged custom Planning requires the custom API-v2 profile')
        if self.custom_api_contract and (self.kind!='web' or self.web_profile!='custom'):
            raise ValueError('Custom API contract requires the custom web profile')
        if self.kind != 'web' and self.web_profile != 'collection':
            raise ValueError('Storefront requires a web project')
        return self


class ApprovePlan(StrictModel):
    version: int = Field(ge=1)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    requirements_approved: bool
    design_approved: bool


class RunReference(StrictModel):
    run_id: str = Field(pattern=r'^[a-f0-9-]{36}$')
    version: int = Field(ge=1)
    digest: str = Field(pattern=r'^[a-f0-9]{64}$')


class WorkflowRequest(StrictModel):
    checkpoint: RunReference | None = None


class DocumentationRecoveryRequest(WorkflowRequest):
    use_reviewed_guides: bool = False


class RetryFrontendRequest(RunReference):
    review_note: str = Field(min_length=10, max_length=1000)


class QuizBrowserEvidence(StrictModel):
    run_id: str = Field(pattern=r'^[a-f0-9-]{36}$')
    digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    status: Literal['passed', 'failed']
    check: Literal['question', 'score', 'restart', 'all']


class ListBrowserEvidence(StrictModel):
    run_id: str = Field(pattern=r'^[a-f0-9-]{36}$')
    digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    status: Literal['passed', 'failed']
    check: Literal['layout', 'save', 'appearance', 'rejection', 'preservation', 'all']
    mode: Literal['tasks', 'booking', 'create_list']
    requirements: list[str] | None = Field(default=None, max_length=2)


class ReviewBrowserSource(RunReference):
    reviewed_source: Literal[True]


class RevisePlan(StrictModel):
    version: int = Field(ge=1)
    feedback: str = Field(min_length=5, max_length=3000)


class UpdateProject(StrictModel):
    display_name: str | None = Field(default=None, max_length=160)
    archived: bool | None = None

    @field_validator("display_name")
    @classmethod
    def valid_name(cls, value):
        if value is not None and not value.strip():
            raise ValueError("Use a nonempty project name or null to restore the default title")
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def nonempty_update(self):
        if not self.model_fields_set:
            raise ValueError("Choose a name or archive change")
        return self


class PreviewRequest(StrictModel):
    run_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
