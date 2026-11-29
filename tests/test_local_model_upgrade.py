import json

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.providers import OllamaProvider, ProviderError
from app.schemas import Plan
from app.web_application import ApplicationSpec
from test_web_application import spec


def traced(target):
    return {**spec().model_dump(), "traces": [{"requirement_id": "REQ-01", "targets": [target]}]}


def test_missing_trace_entity_is_filled_only_when_one_collection_fits():
    repaired = ApplicationSpec.model_validate(traced({"capability": "filter", "fields": ["status"]}))
    assert repaired.traces[0].targets[0].entity == "records"
    for ambiguous in [{"capability": "sort"}, {"capability": "sort", "fields": ["not_a_field"]}]:
        with pytest.raises(ValidationError):
            ApplicationSpec.model_validate(traced(ambiguous))
    # Collection-wide capabilities without an entity apply to every collection; validation without fields to all fields.
    wide = ApplicationSpec.model_validate(traced({"capability": "csv"}))
    assert [(t.capability, t.entity) for t in wide.traces[0].targets] == [("csv", "resources"), ("csv", "records")]
    checked = ApplicationSpec.model_validate(traced({"capability": "validation", "entity": "resources"}))
    assert checked.traces[0].targets[0].fields == [f.name for f in spec().entities[0].fields]
    # Explicit wrong values are never rewritten.
    with pytest.raises(ValidationError):
        ApplicationSpec.model_validate(traced({"capability": "crud", "entity": "missing"}))


def local(monkeypatch, prompt_tokens, capabilities=("completion", "thinking")):
    original, sent = httpx.Client, []

    def respond(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": list(capabilities)})
        sent.append(json.loads(request.content))
        plan = {"title": "Notes", "kind": "cli", "summary": "A small notes tool.", "requirements": [
            {"id": "REQ-01", "description": "Add a note.", "acceptance": "A note is saved."}],
            "design": "Standard-library CLI with JSON storage.", "assumptions": []}
        return httpx.Response(200, json={"done": True, "message": {"content": json.dumps(plan)},
                                         "prompt_eval_count": prompt_tokens, "eval_count": 30})
    monkeypatch.setattr("app.providers.httpx.Client", lambda **kw: original(**kw, transport=httpx.MockTransport(respond)))
    return sent


def test_arabic_input_is_not_refused_by_a_byte_count_and_thinking_is_disabled(monkeypatch):
    sent = local(monkeypatch, prompt_tokens=20000)
    settings = Settings(_env_file=None, ollama_model="qwen3.5:9b")
    context = {"idea": "عيادة أسنان يحجز فيها موظف الاستقبال مواعيد للمرضى مع الأطباء " * 300}  # ~45 KB of Arabic
    assert sum(len(v.encode()) for v in context.values()) > settings.ollama_context_tokens
    result, tokens = OllamaProvider(settings).complete("planning", Plan, context, "Planning")
    assert Plan.model_validate_json(result).title == "Notes" and tokens == 20030
    assert sent[0]["think"] is False and sent[0]["options"]["num_ctx"] == settings.ollama_context_tokens


def test_a_prompt_that_filled_the_context_is_rejected_as_possibly_truncated(monkeypatch):
    local(monkeypatch, prompt_tokens=31000, capabilities=("completion",))
    with pytest.raises(ProviderError, match="truncated"):
        OllamaProvider(Settings(_env_file=None)).complete("planning", Plan, {"idea": "Notes tool"}, "Planning")


def test_arabic_briefs_can_request_uniqueness_rules():
    from app.web_application import application_constraints
    arabic = {"summary": "لا يسمح بحجز نفس الطبيب في نفس التاريخ والوقت مرتين", "design": ""}
    assert application_constraints(arabic)[1] is False
    assert application_constraints({"summary": "عيادة أسنان", "design": ""})[1] is True


def test_missing_title_field_and_grouped_layout_are_repaired_visibly():
    data = spec().model_dump()
    records = data["entities"][1]
    records.update(title_field="visit_label", layout="cards", group_field="status", seed_rows=[])
    repaired = ApplicationSpec.model_validate(data).entities[1]
    assert repaired.fields[0].name == "visit_label" and repaired.fields[0].type == "text" and repaired.fields[0].required
    assert repaired.layout == "board"
    seeded = spec().model_dump()
    seeded["entities"][1].update(title_field="visit_label", seed_rows=[["x"] * len(seeded["entities"][1]["fields"])])
    with pytest.raises(ValidationError):
        ApplicationSpec.model_validate(seeded)


def test_runaway_source_gets_a_specific_finding_and_is_not_fed_back():
    from app.custom_web import DEGENERATE, validate_piece
    loop = "import json, " + "re as regex_module, math as math_module, " * 120 + "\ndef handle(method, path, values, state):\n    return 200, {}\n"
    with pytest.raises(ProviderError, match="repeated the same text"):
        validate_piece("domain.py", loop[:7900])
    with pytest.raises(ProviderError, match="syntax error at line 2"):
        validate_piece("domain.py", "def handle(method, path, values, state):\n    return (\n")
    validate_piece("domain.py", "import json, math\n\ndef handle(method, path, values, state):\n    return 200, {'ok': True}\n")
    assert "from scratch" in DEGENERATE


def test_only_correction_calls_use_non_zero_temperature(monkeypatch):
    sent = local(monkeypatch, prompt_tokens=100, capabilities=("completion",))
    provider = OllamaProvider(Settings(_env_file=None))
    provider.complete("planning", Plan, {"idea": "Notes tool"}, "Planning")
    provider.complete("custom_source_correction", Plan, {"idea": "Notes tool"}, "Development")
    assert [body["options"]["temperature"] for body in sent] == [0, 0.3]


def test_single_source_files_use_fenced_code_transport(monkeypatch):
    from app.custom_web import file_schema
    original, sent = httpx.Client, []

    def respond(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={})
        sent.append(json.loads(request.content))
        code = 'Here it is:\n```python\nimport math\n\ndef handle(method, path, values, state):\n    return 200, {"ok": "a\\\\b"}\n```'
        return httpx.Response(200, json={"done": True, "message": {"content": code}, "prompt_eval_count": 50, "eval_count": 30})
    monkeypatch.setattr("app.providers.httpx.Client", lambda **kw: original(**kw, transport=httpx.MockTransport(respond)))
    schema = file_schema("domain.py")
    result, _ = OllamaProvider(Settings(_env_file=None)).complete("custom_source", schema, {}, "Development. Return this complete file as JSON.")
    source = schema.model_validate_json(result)
    assert source.path == "domain.py" and source.content.startswith("import math\n") and '"a\\\\b"' in source.content
    assert "format" not in sent[0] and "fenced code block" in sent[0]["messages"][0]["content"]
    assert "Return this complete file as JSON." not in sent[0]["messages"][0]["content"]


def test_unfenced_or_multiple_blocks_are_rejected():
    from app.providers import parse_local_file
    for content in ["import math", "```python\na=1\n```\n```python\nb=2\n```", "```python\n\n```"]:
        with pytest.raises(ValueError):
            parse_local_file(content, "domain.py")


def test_single_file_transport_carries_requested_metadata():
    from app.providers import parse_local_file
    content = '```json\n{"requirement_ids": ["REQ-01"]}\n```\n```python\ndef test_ok():\n    assert True\n```'
    value = json.loads(parse_local_file(content, "tests/test_app.py", ["requirement_ids"]))
    assert value == {"requirement_ids": ["REQ-01"], "path": "tests/test_app.py", "content": "def test_ok():\n    assert True\n"}
    for bad in ['```python\ndef test_ok(): pass\n```', '```json\n{"other": 1}\n```\n```python\na=1\n```']:
        with pytest.raises(ValueError):
            parse_local_file(bad, "tests/test_app.py", ["requirement_ids"])


def test_json_wrapped_file_block_is_unwrapped_only_for_the_requested_file():
    from app.providers import parse_local_file
    wrapped = '```json\n' + json.dumps({"path": "domain.py", "content": "import math\nx = 1"}) + '\n```'
    assert json.loads(parse_local_file(wrapped, "domain.py"))["content"] == "import math\nx = 1\n"
    tests = '```json\n' + json.dumps({"path": "tests/test_app.py", "content": "def test_a():\n    assert 1", "requirement_ids": ["REQ-01"]}) + '\n```'
    assert json.loads(parse_local_file(tests, "tests/test_app.py", ["requirement_ids"]))["requirement_ids"] == ["REQ-01"]
    other = '```json\n' + json.dumps({"path": "static/app.js", "content": "x"}) + '\n```'
    for bad, fields in [(other, ()), ('```json\n' + json.dumps({"path": "tests/test_app.py", "content": "a"}) + '\n```', ["requirement_ids"])]:
        with pytest.raises(ValueError):
            parse_local_file(bad, "domain.py" if not fields else "tests/test_app.py", fields)


def test_only_test_files_may_import_urllib_parse():
    from app.custom_web import validate_piece
    harness = ("import io\nfrom urllib.parse import urlencode\nfrom app import application\n\n"
               "def test_a():\n    body = urlencode({}).encode()\n    assert application({'wsgi.input': io.BytesIO(body)}, lambda s, h: None)\n")
    validate_piece("tests/test_app.py", harness)
    for bad in [harness.replace("urllib.parse", "urllib.request"), harness.replace("from urllib.parse import urlencode", "import urllib")]:
        with pytest.raises(ProviderError, match="Unsupported import"):
            validate_piece("tests/test_app.py", bad)
    with pytest.raises(ProviderError, match="Unsupported import"):
        validate_piece("domain.py", "from urllib.parse import urlencode\n\ndef handle(method, path, values, state):\n    return 200, {}\n")


def test_rejected_test_imports_explain_the_allowed_alternative():
    from app.custom_web import validate_piece
    source = "import os\nfrom app import application\n\ndef test_a(tmp_path):\n    assert application({}, lambda s, h: None)\n"
    with pytest.raises(ProviderError, match="never os, sys, tempfile") as error:
        validate_piece("tests/test_app.py", source)
    assert "monkeypatch.chdir(tmp_path)" in str(error.value)
    with pytest.raises(ProviderError) as domain_error:
        validate_piece("domain.py", "import os\n\ndef handle(method, path, values, state):\n    return 200, {}\n")
    assert "tmp_path" not in str(domain_error.value)
def test_single_file_accepts_complete_json_and_rejects_ambiguous_handoffs():
    import json
    import pytest
    from app.providers import parse_local_file

    file = {"path": "tests/test_app.py", "content": "def test_sum():\n    assert 2 + 3 == 5\n",
            "requirement_ids": ["REQ-01"]}
    assert json.loads(parse_local_file(json.dumps(file), file["path"], ["requirement_ids"])) == file
    for bad in (
        {**file, "path": "domain.py"},
        {**file, "files": []},
        {key: value for key, value in file.items() if key != "requirement_ids"},
        {**file, "content": ""},
    ):
        with pytest.raises(ValueError):
            parse_local_file(json.dumps(bad), file["path"], ["requirement_ids"])


def test_a_cut_off_local_answer_gets_one_ledgered_decorrelated_retry(service, monkeypatch):
    import httpx as real_httpx
    from app.schemas import CreateProject
    original, sent = real_httpx.Client, []

    def respond(request):
        if request.url.path == "/api/show":
            return real_httpx.Response(200, json={})
        body = json.loads(request.content)
        sent.append(body)
        if len(sent) == 1:
            return real_httpx.Response(200, json={"done": True, "done_reason": "length", "message": {"content": "{\"title\": \"x"},
                                                   "prompt_eval_count": 50, "eval_count": 2000})
        plan = {"title": "Notes", "kind": "cli", "summary": "A small notes tool.", "requirements": [
            {"id": "REQ-01", "description": "Add a note.", "acceptance": "A note is saved."}],
            "design": "Standard-library CLI with JSON storage.", "assumptions": []}
        return real_httpx.Response(200, json={"done": True, "message": {"content": json.dumps(plan)}, "prompt_eval_count": 50, "eval_count": 30})
    monkeypatch.setattr("app.providers.httpx.Client", lambda **kw: original(**kw, transport=real_httpx.MockTransport(respond)))
    service.provider = OllamaProvider(Settings(_env_file=None))
    service.settings.local_call_limit = 5
    project, _ = service.create(CreateProject(idea="A command-line notes tool", kind="cli", request_key="cutoff-retry-test"))
    result = service._call(project)("Planning", "planning", Plan, {"idea": "A command-line notes tool"}, "Planning")
    assert result.title == "Notes" and len(sent) == 2
    assert sent[0]["options"]["temperature"] == 0 and sent[1]["options"]["temperature"] == 0.3
    assert "cut off at the length limit" in sent[1]["messages"][-1]["content"]
    assert [c["outcome"] for c in service.snapshot(project)["calls"]] == ["failed", "validated"]  # Both are ledgered.
