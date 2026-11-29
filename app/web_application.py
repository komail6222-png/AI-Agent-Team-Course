"""General multi-entity application specifications, not a game-store selection."""

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, create_model, model_validator

from app.schemas import CodeOutput, Documentation, FixedFeedback, SourceFile, StrictModel
from app.presentation import Presentation, presentation_css
from app.experience import Experience
from app.traceability import RequirementTrace, repair_traces, validate_traces, traceability_report


class ApplicationField(StrictModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")
    label: str = Field(min_length=1, max_length=60)
    type: Literal["text", "longtext", "number", "date", "choice", "reference"] = "text"
    required: bool = True
    choices: list[str] = Field(default_factory=list, max_length=12)
    reference: str = Field(default="", max_length=30)
    minimum: float = Field(default=0.0, ge=-1e9, le=1e9)
    maximum: float = Field(default=1e9, ge=-1e9, le=1e9)

    @model_validator(mode="after")
    def coherent(self):
        if self.name in {"id", "action", "password", "secret", "api_key", "token"}:
            raise FixedFeedback("Reserved or sensitive field")
        if self.minimum > self.maximum:
            raise FixedFeedback("Invalid numeric bounds")
        if self.type == "number" and any(
            Decimal(str(bound)) != Decimal(str(bound)).quantize(Decimal("0.000001"))
            for bound in (self.minimum, self.maximum)
        ):
            raise FixedFeedback("Numeric bounds support at most six decimal places")
        if self.type == "choice" and (not self.choices or len(set(self.choices)) != len(self.choices)):
            raise FixedFeedback("Choices must be nonempty and unique")
        if any(not choice or choice != choice.strip() or len(choice) > 200 for choice in self.choices):
            raise FixedFeedback("Choices must be trimmed, nonempty and at most 200 characters")
        if (self.type == "reference") != bool(self.reference):
            raise FixedFeedback("Only reference fields specify a target")
        return self


class ApplicationEntity(StrictModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")
    label: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=10, max_length=240)
    title_field: str = Field(max_length=30)
    layout: Literal["table", "cards", "board", "calendar"] = "table"
    group_field: str = Field(default="", max_length=30)
    fields: list[ApplicationField] = Field(min_length=1, max_length=8)
    unique_together: list[list[str]] = Field(default_factory=list, max_length=3)
    seed_rows: list[list[str]] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def coherent(self):
        if self.key in {"home", "api", "static"}:
            raise FixedFeedback("Reserved application page key")
        names = [f.name for f in self.fields]
        fields = {f.name: f for f in self.fields}
        if len(set(names)) != len(names) or self.title_field not in fields:
            raise FixedFeedback("Unique fields and a valid title field are required")
        if fields[self.title_field].type != "text" or not fields[self.title_field].required:
            raise FixedFeedback("The display title must be required text")
        if self.layout in {"board", "calendar"}:
            expected = "choice" if self.layout == "board" else "date"
            if self.group_field not in fields or fields[self.group_field].type != expected:
                raise FixedFeedback("Board/calendar grouping must use a choice/date field")
        elif self.group_field:
            raise FixedFeedback("Only board/calendar layouts use grouping")
        for group in self.unique_together:
            if not group or len(group) != len(set(group)) or not set(group) <= set(names):
                raise FixedFeedback("Unique rules must reference existing fields")
        if any(len(row) != len(names) for row in self.seed_rows):
            raise FixedFeedback("Seed values must follow field order")
        return self


def repair_entities(data):
    """Unambiguous entity repairs; every result is visible in the design for human approval.

    A missing display-title field (e.g. patient_name on a record with only references, dates and
    choices) is added as required text. A table/cards entity grouped by a date or choice field
    becomes the agenda (calendar) or board layout that grouping implies. Entities with seed rows,
    a full field list or other contradictions are left to fail closed.
    """
    if not isinstance(data, dict) or not isinstance(data.get("entities"), list):
        return data
    entities = []
    for entity in data["entities"]:
        if isinstance(entity, dict) and isinstance(entity.get("fields"), list) and isinstance(entity.get("title_field"), str):
            name, fields = entity["title_field"], entity["fields"]
            if (re.fullmatch(r"[a-z][a-z0-9_]{0,29}", name) and len(fields) < 8 and not entity.get("seed_rows")
                    and all(isinstance(f, dict) and f.get("name") != name for f in fields)):
                entity = {**entity, "fields": [{"name": name, "label": name.replace("_", " ").capitalize(),
                                                "type": "text", "required": True}] + fields}
            grouped = next((f for f in entity["fields"] if isinstance(f, dict) and entity.get("group_field")
                            and f.get("name") == entity.get("group_field")), None)
            if grouped and entity.get("layout", "table") in {"table", "cards"}:
                layout = {"date": "calendar", "choice": "board"}.get(grouped.get("type", "text"))
                if layout:
                    entity = {**entity, "layout": layout}
        entities.append(entity)
    return {**data, "entities": entities}


class ApplicationSpec(StrictModel):
    version: Literal["application-v1"] = "application-v1"
    title: str = Field(min_length=3, max_length=80)
    tagline: str = Field(min_length=10, max_length=180)
    home_title: str = Field(min_length=5, max_length=100)
    theme: Literal["violet", "teal", "amber", "slate"]
    presentation: Presentation | None = None
    experience: Experience | None = None
    traces: list[RequirementTrace] | None = Field(default=None, min_length=1, max_length=20)
    entities: list[ApplicationEntity] = Field(min_length=1, max_length=4)
    requirement_ids: list[str] = Field(min_length=1, max_length=20)
    unsupported_requirements: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="before")
    @classmethod
    def repairable_traces(cls, data):
        return repair_traces(repair_entities(data))

    @model_validator(mode="after")
    def coherent(self):
        earlier = set()
        for entity in self.entities:
            if entity.key in earlier:
                raise FixedFeedback("Unique entity keys required")
            for field in entity.fields:
                if field.type == "reference" and field.reference not in earlier:
                    raise FixedFeedback("Relations must target an earlier entity; cycles are unsupported")
            earlier.add(entity.key)
        if self.experience is not None:
            if self.experience.primary_entity not in earlier:
                raise FixedFeedback("Experience primary action must target an existing entity")
            if {entry.key for entry in self.experience.entities} != earlier:
                raise FixedFeedback("Experience must label every application entity exactly once")
        validate_traces(self.entities, self.requirement_ids, self.traces, self.unsupported_requirements)
        return self


APPLICATION_CAPABILITIES = """General application profile: build a different application from the user's idea,
not a game store or a renamed task tracker. Select 1-4 entity collections and 1-8 typed fields per entity,
with required text, longtext, bounded number, ISO date, choice and references to earlier entities.
Declare each collection key once. Put all fields and actions for the same collection in one entry.
Generate a home dashboard and a separate navigable page for each entity. Choose table, cards, Kanban
board (group_field must be choice), or date-grouped agenda/calendar (group_field must be date).
Provide real create/edit/delete and server validation. Search is case-insensitive across all
fields in the current collection. The filter selects one choice/reference field value at a time
or shows all records. Free-text, number and date fields cannot be filtered. Sorting is limited
to fields in the current collection. The Python backend stores JSON for each preview session.
Refreshing the same preview retains records; a new preview starts from the approved seed data.
The browser does not store the records. CSV exports all records in the current collection.
Other capabilities include counters, referential integrity with restricted deletion,
and unique_together rules (e.g. resource+date+time prevents exact-slot duplicate bookings).
Select branding and violet/teal/amber/slate theme. This is AI-designed data/layout/rules compiled
through a reviewed JavaScript frontend and standard-library Python WSGI runtime, not arbitrary code.
No authentication, permissions, real payments, uploads, notifications, external APIs, interval
overlap detection, cross-record arithmetic, production hosting or arbitrary custom algorithms.
Domain-specific labels may be Arabic. The runtime has English built-in controls and no RTL
layout option. Flag a fully Arabic RTL interface as unsupported during Planning and ask the
user to confirm the acceptable scope before approval.
Do not silently replace unsupported requests: retain them as explicit limitations for review.
An agenda groups records by date; do not claim a full drag-and-drop calendar.
New designs may include an optional presentation-v1 contract: style editorial/service/product/playful,
typography humanist/serif/geometric, density comfortable/compact and a short audience-specific rationale.
This uses reviewed local CSS variants, not arbitrary styling. Explicit user choices take precedence.
An optional experience-v1 contract selects workspace/portal/catalogue navigation, an actual
collection browse/create primary action, domain-specific labels/empty states and informational
home sections. It does not add business operations, accounts or arbitrary links/scripts.
New designs also map every requirement to concrete capabilities, collections and fields in traces.
Only choice/reference fields support filtering; mappings cannot refer to another collection's fields.
"""

APPLICATION_PROMPT = (
    """You are Development, one of exactly three application agents.
Translate the human-approved requirements AND design into application-v1 JSON only.
"""
    + APPLICATION_CAPABILITIES
    + """
Use every approved requirement ID exactly once in requirement_ids; put any unsupported ID in
unsupported_requirements (this blocks delivery for human review). Never claim an unsupported feature.
Every entity has a required text title_field. Order referenced entities before dependents.
seed_rows are OPTIONAL (prefer empty); when supplied, values must follow fields order, references
are valid increasing integer IDs from earlier entities, dates YYYY-MM-DD and numbers within bounds.
Use unique_together for specified uniqueness, not merely prose. Avoid sensitive data.
NEVER invent a unique_together constraint that the approved plan did not request. Multiple tasks
may share the same project and status. Select the EXACT approved theme, never a default substitute.
When no seed records are requested or preferred, seed_rows MUST be empty for every entity.
Scope exclusions such as NO login, NO real payment and NO hosting are supported restrictions,
NOT unsupported functionality. Automated tests, final guides, preview isolation and ZIP delivery
are provided by the platform/Quality stage: do NOT mark their requirement IDs unsupported.
Exact duplicate combinations, foreign-key deletion restrictions and numeric ranges are supported.
Return a compact spec with meaningful distinct entity/page choices matching this particular idea.
"""
)


SPEC_MARKER = "\n\nApplication design contract (application-v1):\n"


class ApplicationBuildReview(StrictModel):
    ready: bool
    requirement_ids: list[str] = Field(min_length=1, max_length=20)
    blockers: list[str] = Field(default_factory=list, max_length=20)


class ReviseApplicationContract(StrictModel):
    version: int = Field(ge=1)
    specification: ApplicationSpec
    design_narrative: str | None = Field(default=None, min_length=20, max_length=8000)


class ApplicationDesignError(ValueError):
    """Fixed review findings suitable for logs; never includes generated values."""


def approved_application_spec(plan):
    if plan["design"].count(SPEC_MARKER) != 1:
        raise ApplicationDesignError(
            "General applications require a versioned application contract in the approved design"
        )
    return ApplicationSpec.model_validate_json(plan["design"].split(SPEC_MARKER, 1)[1])


def application_constraints(plan):
    """Apply only explicit narrative constraints; the versioned contract is checked separately."""
    narrative = json.dumps(
        {**plan, "design": plan.get("design", "").split(SPEC_MARKER)[0]}, ensure_ascii=False
    ).lower()
    themes = set(re.findall(r"\b(violet|teal|amber|slate)\s+theme\b", narrative))
    no_unique = bool(
        re.search(r"\b(?:no|without)\s+(?:any\s+)?uniqueness\s+(?:constraints|rules)", narrative)
    )
    mentions_unique = bool(re.search(r"\b(unique|uniqueness|duplicate|duplicates)\b", narrative)
                           or re.search(r"مرتين|تكرار|يتكرر|مكرر|فريد|مزدوج|ازدواج", narrative))
    no_seeds = bool(re.search(r"no seed|without seed|not have[^.]*seed", narrative))
    return themes, no_unique or not mentions_unique, no_seeds


def optional_application_fields(plan):
    narrative = json.dumps({**plan, "design": plan.get("design", "").split(SPEC_MARKER)[0]}).lower()
    names = re.findall(r"\boptional\s+([a-z][a-z0-9_]*(?:\s+(?:date|time|name|number))?)", narrative)
    return {re.sub(r"[^a-z0-9]", "", name) for name in names}


def presentation_constraints(plan):
    narrative = json.dumps({**plan, "design": plan.get("design", "").split(SPEC_MARKER)[0]}, ensure_ascii=False).lower()
    patterns = {"style": r"\b(editorial|service|product|playful)\s+(?:presentation|style)\b",
                "typography": r"\b(humanist|serif|geometric)\s+typography\b",
                "density": r"\b(comfortable|compact)\s+density\b"}
    return {field: set(re.findall(pattern, narrative)) for field, pattern in patterns.items()}


def application_design_schema(plan, *, with_experience=False, with_traces=False):
    """Constrain the model's schema to the requested theme and prohibited optional rules."""
    themes, no_unique, no_seeds = application_constraints(plan)
    fields = {}
    if no_unique:
        fields["unique_together"] = (list[list[str]], Field(default_factory=list, max_length=0))
    if no_seeds:
        fields["seed_rows"] = (list[list[str]], Field(default_factory=list, max_length=0))
    entity = create_model("PlannedApplicationEntity", __base__=ApplicationEntity, **fields)
    spec_fields = {"entities": (list[entity], Field(min_length=1, max_length=4))}
    if with_experience:
        spec_fields["experience"] = (Experience, ...)
    if with_traces:
        spec_fields["traces"] = (list[RequirementTrace], Field(min_length=1, max_length=20))
    if len(themes) == 1:
        theme = next(iter(themes))
        spec_fields["theme"] = (Literal[theme], ...)
    visual = presentation_constraints(plan)
    if any(visual.values()):
        if any(len(values) > 1 for values in visual.values()):
            raise ApplicationDesignError("Conflicting explicit presentation choices require clarification")
        visual_fields = {field: (Literal[next(iter(values))], ...) for field, values in visual.items() if values}
        typed = create_model("RequestedPresentation", __base__=Presentation, **visual_fields)
        spec_fields["presentation"] = (typed, ...)
    return create_model("PlannedApplicationSpec", __base__=ApplicationSpec, **spec_fields)


def compile_application(spec, plan):
    spec = ApplicationSpec.model_validate(spec.model_dump())
    visual = presentation_constraints(plan)
    if any(visual.values()) and spec.presentation is not None:
        if any(len(values) > 1 or getattr(spec.presentation, field) not in values
               for field, values in visual.items() if values):
            raise ApplicationDesignError("Application presentation contradicts the approved request")
    ids = {r["id"] for r in plan["requirements"]}
    if plan["kind"] != "web" or set(spec.requirement_ids) != ids or len(spec.requirement_ids) != len(ids):
        raise ApplicationDesignError("Every approved web requirement must be traced exactly once")
    if spec.unsupported_requirements:
        reported = sorted(set(spec.unsupported_requirements) & ids)
        raise ApplicationDesignError(
            "Unsupported approved requirements require human review"
            + (": " + ", ".join(reported) if reported else "")
        )
    themes, no_unique, no_seeds = application_constraints(plan)
    if themes and (len(themes) != 1 or spec.theme not in themes):
        raise ApplicationDesignError("Application theme contradicts the approved plan")
    if any(e.unique_together for e in spec.entities) and no_unique:
        raise ApplicationDesignError("Unrequested uniqueness rules contradict the approved plan")
    if no_seeds and any(e.seed_rows for e in spec.entities):
        raise ApplicationDesignError("Seed data contradicts the approved plan")
    optional = optional_application_fields(plan)
    if any(
        field.required
        and {re.sub(r"[^a-z0-9]", "", field.name.lower()), re.sub(r"[^a-z0-9]", "", field.label.lower())}
        & optional
        for entity in spec.entities
        for field in entity.fields
    ):
        raise ApplicationDesignError("Optional fields contradict the approved plan")
    if SPEC_MARKER in plan.get("design", "") and approved_application_spec(plan) != spec:
        raise ApplicationDesignError("Generated specification differs from the approved application contract")
    base = Path(__file__).parent / "templates" / "application"
    files = [
        SourceFile(path=target, content=(base / source).read_text(encoding="utf-8"))
        for target, source in {
            "app.py": "app.py.txt",
            "tests/test_app.py": "tests.py.txt",
            "static/index.html": "index.html",
            "static/app.js": "app.js",
            "static/style.css": "style.css",
        }.items()
    ]
    output_spec = spec.model_dump()
    if spec.traces is None:
        output_spec.pop("traces")
    else:
        files.append(SourceFile(path="REQUIREMENT_TRACEABILITY.json", content=json.dumps(traceability_report(spec), indent=2, ensure_ascii=False)))
    if spec.presentation is None:
        # Keep legacy approved source byte-for-byte reproducible, including its JSON serialization.
        output_spec.pop("presentation")
    else:
        page = next(file for file in files if file.path == "static/index.html")
        page.content = page.content.replace("</head>", '<link rel="stylesheet" href="static/presentation.css"></head>')
        files.append(SourceFile(path="static/presentation.css", content=presentation_css(spec.presentation)))
    if spec.experience is None:
        output_spec.pop("experience")
    else:
        page = next(file for file in files if file.path == "static/index.html")
        page.content = page.content.replace("</head>", '<link rel="stylesheet" href="static/experience.css"><script src="static/experience.js" defer></script></head>')
        for name in ("experience.css", "experience.js"):
            files.append(SourceFile(path="static/" + name, content=(base / name).read_text(encoding="utf-8")))
    extra_assets = [file.path for file in files if file.path in {
        "static/presentation.css", "static/experience.css", "static/experience.js"}]
    if extra_assets:
        # Extend the reviewed, exact asset allowlist for optional contracts. Preserve
        # legacy runtime bytes when neither contract is selected.
        backend = next(file for file in files if file.path == "app.py")
        additions = {"/" + name: (name, "application/javascript" if name.endswith(".js") else "text/css")
                     for name in extra_assets}
        backend.content = backend.content.replace("            if path not in allowed:",
            "            allowed.update(" + repr(additions) + ")\n            if path not in allowed:", 1)
        checks = next(file for file in files if file.path == "tests/test_app.py")
        checks.content += "\n\n@pytest.mark.parametrize('path', " + repr(["/" + path for path in extra_assets]) + ")\ndef test_optional_reviewed_assets_are_served(path):\n    status, headers, body = request(path)\n    assert status == 200 and body\n    assert ('javascript' if path.endswith('.js') else 'text/css') in headers['Content-Type']\n"
    files.append(
        SourceFile(
            path="APPLICATION_SPEC.json", content=json.dumps(output_spec, indent=2, ensure_ascii=False)
        )
    )
    return CodeOutput(files=files, requirement_ids=spec.requirement_ids)


def application_guides(context):
    files = {f["path"]: f["content"] for f in context["files"]}
    spec = ApplicationSpec.model_validate_json(files["APPLICATION_SPEC.json"])
    expected = compile_application(spec, context["plan"])
    if set(files) != {f.path for f in expected.files} or any(
        files[f.path] != f.content for f in expected.files
    ):
        raise ValueError("General application guides require exact reviewed source")
    if not context["quality"]["executed"] or context["quality"]["status"] != "passed":
        raise ValueError("Guides require passing executed acceptance checks")
    pages = "\n".join(
        f"- **{e.label}**: {e.description} View: {e.layout}. Fields: {', '.join(f.label for f in e.fields)}."
        for e in spec.entities
    )
    trace = "\n".join(
        f"- {r['id']}: {r['description']} Acceptance: {r['acceptance']}"
        for r in context["plan"]["requirements"]
    )
    experience_guide = ""
    if spec.experience:
        x = spec.experience
        experience_guide = (f"Start at **{x.home_label}** and use **{x.primary_label}** for the main workflow. "
                            + " ".join(f"Use **{entry.create_label}** to add {entry.singular.lower()}." for entry in x.entities) + "\n\n")
    trace_guide = ""
    if spec.traces:
        trace_guide = "## Implementation mapping\n\n" + "\n".join(
            f"- {item.requirement_id}: " + "; ".join(target.capability + (" on " + target.entity if target.entity else "")
            + (" (" + ", ".join(target.fields) + ")" if target.fields else "") for target in item.targets) for item in spec.traces
        ) + "\n\nREQUIREMENT_TRACEABILITY.json separates backend, browser and controller verification targets. Mappings are structural evidence, not proof that all natural-language semantics were implemented.\n\n"
    return Documentation(
        user_guide=f"# {spec.title}\n\nOpen Web preview, then Open full website. Use navigation to switch pages.\n\n{experience_guide}{pages}\n\n"
        "Use each page's create action, edit from each row/card, or delete after confirmation. Related items must exist first. "
        "Search, filter, sort, and export the current collection as CSV. Board cards use a status selector; agenda pages group by date. "
        "Required fields, numeric bounds, dates, choices, relationships and configured uniqueness are checked on the server. "
        "Refresh retains this temporary demo data; closing/reopening preview starts fresh. The session lasts one hour or 240 backend requests. "
        "Download project includes source, tests and guides, not demo records. This is a single-user local prototype.\n",
        developer_guide=f"# {spec.title}: developer guide\n\n"
        "AI-designed APPLICATION_SPEC.json defines collections, fields, relationships, layouts and validation rules. "
        "The reviewed runtime consists of app.py (stdlib WSGI callable application), static/index.html, app.js and style.css. "
        "Optional presentation/experience contracts add hash-verified local CSS/JavaScript assets; their choices are part of the approved specification. "
        "Data persists in state.json relative to the writable working directory. Do not run generated Python on the host. "
        "Use AI Agent Team isolated Docker preview; test inside that sandbox with `python -m pytest tests/test_app.py -q`.\n\n"
        "GET /api/state; POST /api/records/ENTITY (action=create|update|delete, id for update/delete, fields as URL-encoded values); "
        "GET /api/export/ENTITY. Invalid input returns JSON error (400), missing records 404, conflicts 409. "
        "Referenced records cannot be deleted, IDs are never reused, and updates are atomic. Frontend uses local assets, no dependencies.\n\n"
        f"## Approved requirements\n\n{trace}\n\n{trace_guide}"
        "Quality tests exercise the actual backend and configured rules. They do not prove arbitrary custom business semantics. "
        "No accounts, permissions, real payments, uploads, integrations, interval overlap detection or production hosting. "
        f"Provider: {context['provider']}. Exactly Planning, Development and Quality.\n",
    )
