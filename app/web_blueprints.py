"""AI-selected web specifications compiled through a reviewed standard-library scaffold."""

import json
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from app.schemas import CodeOutput, Documentation, SourceFile, StrictModel


class WebField(StrictModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")
    label: str = Field(min_length=1, max_length=80)
    type: Literal["text", "choice"] = "text"
    required: bool = True
    choices: list[str] = Field(default_factory=list, max_length=20)
    default: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def valid_choices(self):
        if self.name in {"id", "completed", "next_id", "items", "password", "api_key", "secret"}:
            raise ValueError("Reserved or sensitive field")
        if self.type == "choice" and (not self.choices or len(set(self.choices)) != len(self.choices)):
            raise ValueError("Choice fields require unique values")
        if self.type == "choice" and self.default and self.default not in self.choices:
            raise ValueError("Choice default must be an allowed value")
        return self


class WebBlueprint(StrictModel):
    version: Literal["web-blueprint-v1"] = "web-blueprint-v1"
    title: str = Field(min_length=3, max_length=160)
    collection_label: str = Field(min_length=1, max_length=60)
    primary_field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")
    fields: list[WebField] = Field(min_length=1, max_length=8)
    requirement_ids: list[str] = Field(min_length=1, max_length=20)
    unsupported_requirements: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def coherent_fields(self):
        names = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("Field names must be unique")
        primary = next((field for field in self.fields if field.name == self.primary_field), None)
        if not primary or primary.type != "text" or not primary.required:
            raise ValueError("The primary field must be required text")
        return self


BLUEPRINT_PROMPT = """You are Development, one of exactly three product agent identities.
Translate the human-approved requirements/design into a guided web blueprint, not raw Python.
The reviewed compiler supports one collection of records with text/choice fields, create, edit,
completion toggle, delete, search across fields, status filters, counters, persistent increasing IDs,
input validation and CSV export. It renders responsive HTML forms and inline CSS, with no JavaScript,
accounts, external services or runtime downloads. Report unsupported requirement IDs explicitly;
never discard requested behavior. Retain every approved REQ ID exactly.
For StudyBoard use title and course as required text fields, priority as a required choice field
with low/normal/high and default normal. primary_field is title. Choose useful labels and title.
This is explicitly template-assisted AI generation; do not claim free-form code was written.
Return JSON only, exactly matching the schema."""


def compile_blueprint(spec, plan):
    ids = {requirement["id"] for requirement in plan["requirements"]}
    if set(spec.requirement_ids) != ids or len(spec.requirement_ids) != len(ids):
        raise ValueError("Blueprint must trace every approved requirement exactly once")
    if spec.unsupported_requirements:
        raise ValueError("Requested behavior exceeds the guided single-collection web scope")
    if "studyboard" in (plan["title"] + plan["summary"]).lower():
        fields = {field.name: field for field in spec.fields}
        if not {"title", "course", "priority"} <= fields.keys():
            raise ValueError("StudyBoard requires title, course and priority")
        if (spec.primary_field != "title" or fields["title"].type != "text" or fields["course"].type != "text"
                or not all(fields[name].required for name in ("title", "course", "priority"))
                or fields["priority"].type != "choice"
                or set(fields["priority"].choices) != {"low", "normal", "high"}):
            raise ValueError("StudyBoard field constraints contradict the approved requirements")
    templates = Path(__file__).resolve().parent / "templates"
    files = [SourceFile(path="app.py", content=(templates / "guided_web_app.py.txt").read_text(encoding="utf-8")),
             SourceFile(path="tests/test_app.py", content=(templates / "guided_web_tests.py.txt").read_text(encoding="utf-8")),
             SourceFile(path="APP_BLUEPRINT.json", content=json.dumps(spec.model_dump(), indent=2, ensure_ascii=False))]
    return CodeOutput(files=files, requirement_ids=spec.requirement_ids)


def reviewed_guides(context):
    """Quality's grounded documentation tool for the exact reviewed scaffold."""
    files = {f['path']: f['content'] for f in context['files']}
    spec = WebBlueprint.model_validate_json(files['APP_BLUEPRINT.json'])
    expected = compile_blueprint(spec, context['plan'])
    if any(files.get(f.path) != f.content for f in expected.files):
        raise ValueError('Guided documentation requires the exact reviewed scaffold and blueprint')
    quality = context['quality']
    if not quality['executed'] or quality['status'] != 'passed':
        raise ValueError('Guides require executed passing acceptance checks')
    trace = '\n'.join(f"- **{r['id']}**: {r['description']} Acceptance: {r['acceptance']}" for r in context['plan']['requirements'])
    fields = ', '.join(f.name for f in spec.fields)
    return Documentation(
        user_guide=f"# {spec.title}: user guide\n\n"
        "Open the completed project in AI Agent Team, choose **Web preview**, then **Open web preview**. "
        "The platform runs the tested Python application in isolated Docker containers; no separate image download or host execution is needed.\n\n"
        f"Fill the {fields} fields and select **Add record**. Use **Edit**, **Complete / Mark active**, and **Delete** on each row. "
        "Use Search and Status with **Apply filters**, or **Reset**. The counters include all records. "
        "**Export CSV** downloads all records. Required fields cannot be empty; deleted IDs are never reused.\n\n"
        "Preview data is temporary: ten minutes or forty requests. Closing the preview clears this demo session. "
        "Download project exports source, tests, approved plan, guides and evidence, not preview records.\n\n"
        "This is a template-assisted, single-user local prototype with no accounts, JavaScript or external services. "
        f"Provider: {context['provider']}. Planning, Development and Quality are the three product identities.\n",
        developer_guide=f"# {spec.title}: developer guide\n\n"
        "Quality reviewed these instructions against the exact tested scaffold and AI-selected APP_BLUEPRINT.json. "
        "The model's prose draft is not authoritative for startup commands.\n\n"
        "Files: app.py exports application(environ, start_response); APP_BLUEPRINT.json defines fields; tests/test_app.py exercises the real callable. "
        "Runtime uses Python standard library. JSON state is data.json in the writable current directory, storing next_id and items. "
        "Tests require pytest and temporary storage. No Dockerfile or published application image is included.\n\n"
        "Run through the platform Web preview. Inside the approved sandbox, the test entry point is `python -m pytest tests/test_app.py -q`. "
        "Do not run generated Python on the host or expose network ports. The trusted preview bridge invokes the WSGI callable directly.\n\n"
        "Routes: GET /, GET /edit?id=ID, GET /export; POST /create, /edit, /toggle, /delete. "
        "Mutation forms use URL encoding, valid mutations redirect with 303, invalid fields return 400, unknown IDs return 404. "
        "Search uses q and status=all|active|completed. HTML is escaped and CSV uses the standard library writer.\n\n"
        f"## Approved requirement traceability\n\n{trace}\n\n"
        "QUALITY.json records actual executed acceptance results. Passing checks are limited evidence, not proof of arbitrary software correctness. "
        "Scope excludes authentication, production deployment, concurrent users and external integrations.\n")
