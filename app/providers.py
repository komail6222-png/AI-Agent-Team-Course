import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
import re
import httpx
from typing import Protocol, get_args

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    OpenAI,
    PermissionDeniedError,
    RateLimitError,
)

from app.config import OPENAI_COMPATIBLE_ENDPOINTS
from app.schemas import CodeOutput, Documentation, Plan, Requirement, SourceFile, StrictModel
from pydantic import Field, ValidationError
from app.local_tokenizer import count_local_tokens

# OLLAMA_REASONING=true allows bounded Qwen3 thinking only in these stages: Planning, its review, the final Quality
# review and the Quality stages that independently calculate expected values. Without thinking, local models
# miscalculated those values (uneven group splits, decimal scaling). Reasoning text is never retained.
LOCAL_REASONING_STAGES = frozenset({
    'planning', 'planning_review', 'custom_quality_review',
    'custom_backend_cases', 'custom_backend_cases_correction', 'custom_backend_cases_recheck',
    'custom_backend_expected',
})


class LocalCodeMetadata(StrictModel):
    requirement_ids: list[str] = Field(min_length=1, max_length=20)


def single_file_target(schema):
    """The fixed path of a one-file source schema (a SourceFile subclass with a Literal path), else None."""
    if not (isinstance(schema, type) and issubclass(schema, SourceFile) and schema is not SourceFile):
        return None
    paths = get_args(schema.model_fields["path"].annotation)
    return paths[0] if len(paths) == 1 and isinstance(paths[0], str) else None


def source_validation_feedback(error,schema):
    """Trusted schema guidance only; never forward a rejected source or raw validation message."""
    if not single_file_target(schema):
        return []
    if any(item['loc']==('content',) and item['type']=='string_too_long'
           for item in error.errors(include_input=False,include_context=False)):
        limit=schema.model_json_schema()['properties']['content'].get('maxLength')
        if isinstance(limit,int) and 20<=limit<=8000:
            return [f'Source content exceeds the {limit}-character budget. Return a compact complete file; '
                    'do not repeat platform helpers, infrastructure or examples.']
    return []


def parse_local_file(content, path, metadata_fields=()):
    """One fenced code block holding the complete file, optionally preceded by one ```json metadata block.

    Source bytes stay free of JSON string escaping; metadata may hold only the named extra fields.
    """
    blocks = re.findall(r"```([A-Za-z0-9_+.-]*)[ \t]*\r?\n(.*?)\r?\n?```", content, re.DOTALL)
    if not blocks:
        # A complete schema-shaped JSON file is also an unambiguous one-file handoff.
        wrapped = json.loads(content)
        expected_keys = {"path", "content", *metadata_fields}
        if (not isinstance(wrapped, dict) or set(wrapped) != expected_keys
                or wrapped.get("path") != path or not isinstance(wrapped.get("content"), str)
                or not wrapped["content"].strip()):
            raise ValueError("Expected a complete JSON file with the exact requested path and metadata")
        return json.dumps({**wrapped, "content": wrapped["content"].rstrip() + "\n"})
    metadata = {}
    if metadata_fields and len(blocks) == 2:
        if blocks[0][0].lower() != "json":
            raise ValueError("Expected one json metadata block followed by one fenced file block")
        metadata = json.loads(blocks[0][1])
        if not isinstance(metadata, dict) or set(metadata) != set(metadata_fields):
            raise ValueError("Metadata must contain exactly the requested fields")
        blocks = blocks[1:]
    if len(blocks) != 1 or not blocks[0][1].strip():
        raise ValueError("Expected exactly one complete fenced file block")
    source = blocks[0][1]
    try:
        # Models sometimes still wrap the file as {"path": ..., "content": ...}; accept it only for this file.
        wrapped = json.loads(source)
    except ValueError:
        wrapped = None
    if isinstance(wrapped, dict) and "content" in wrapped:
        if wrapped.get("path", path) != path or not isinstance(wrapped["content"], str):
            raise ValueError("Wrapped file block names a different file")
        metadata = {**{k: wrapped[k] for k in metadata_fields if k in wrapped}, **metadata}
        source = wrapped["content"]
    if set(metadata) != set(metadata_fields):
        raise ValueError("Metadata must contain exactly the requested fields")
    return json.dumps({**metadata, "path": path, "content": source.rstrip() + "\n"})


def parse_local_files(content):
    """Parse complete explicit file blocks, preserving source bytes without JSON string escaping."""
    content = content.lstrip()
    metadata = re.match(r"\A```json[ \t]*\r?\n(.*?)\r?\n```[ \t]*(?:\r?\n|\Z)",
                        content, re.DOTALL | re.IGNORECASE)
    if metadata:
        value = json.loads(metadata.group(1))
        remainder = content[metadata.end():]
    else:
        try:
            value, end = json.JSONDecoder().raw_decode(content)
        except ValueError:
            raise ValueError("Missing structured requirement metadata") from None
        remainder = content[end:]
    if isinstance(value, dict) and "files" in value and not remainder.strip():
        return CodeOutput.model_validate(value)  # An explicitly complete structured handoff is also valid.
    record = LocalCodeMetadata.model_validate(value)
    pattern = re.compile(r"^(?:#{1,6}[ \t]+)?(?:FILE:[ \t]*)?[`*]{0,2}([A-Za-z0-9_./-]+)[`*]{0,2}[ \t]*\r?\n"
                         r"```[a-zA-Z0-9_-]*[ \t]*\r?\n(.*?)\r?\n```[ \t]*(?:\r?\n|\Z)",
                         re.MULTILINE | re.DOTALL | re.IGNORECASE)
    files, cursor = [], 0
    for match in pattern.finditer(remainder):
        if remainder[cursor:match.start()].strip():
            raise ValueError("Unrecognized file transport text")
        files.append(SourceFile(path=match.group(1), content=match.group(2) + "\n"))
        cursor = match.end()
    if remainder[cursor:].strip():
        raise ValueError("Incomplete file block")
    return CodeOutput(files=files, requirement_ids=record.requirement_ids)


class ProviderError(RuntimeError):
    def __init__(self, message, *, retryable=False, retry_delay_seconds=2, tokens=0):
        super().__init__(message)
        self.retryable = retryable
        self.retry_delay_seconds = retry_delay_seconds
        self.tokens = tokens


def transient_failure(error, message):
    delay = 2.0
    if isinstance(error, APIStatusError):
        header = error.response.headers.get("retry-after")
        if header:
            try:
                delay = float(header)
            except ValueError:
                try:
                    date = parsedate_to_datetime(header)
                    delay = (date - datetime.now(timezone.utc)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    delay = 2.0
    if not math.isfinite(delay) or delay > 30:
        return ProviderError(message + " The requested retry wait exceeds the local 30-second window. Retry later.")
    return ProviderError(message, retryable=True, retry_delay_seconds=max(0, delay))


def provider_failure(error):
    """Whitelist actionable categories; never expose raw response bodies/headers or exception strings."""
    if isinstance(error, AuthenticationError):
        return ProviderError(
            "OpenAI rejected the API key (401). Check the local OPENAI_API_KEY and key validity."
        )
    if isinstance(error, PermissionDeniedError):
        return ProviderError(
            "OpenAI denied access (403). Check this API key's project and model permissions."
        )
    if isinstance(error, NotFoundError):
        return ProviderError(
            "OpenAI could not find the configured model (404). Check OPENAI_MODEL and project access."
        )
    if isinstance(error, BadRequestError):
        return ProviderError("OpenAI rejected the request (400). Check model compatibility and request size.")
    if isinstance(error, RateLimitError):
        billing_codes = {
            "credit_balance_exhausted": "OpenAI prepaid credit balance is exhausted (429). Add API credits in billing settings.",
            "organization_spend_limit_exceeded": "OpenAI organization spending limit reached (429). Review the approved budget and organization limits.",
            "project_spend_limit_exceeded": "OpenAI project spending limit reached (429). Review the approved budget and project limits.",
            "organization_usage_limit_exceeded": "OpenAI organization usage limit reached (429). Review provider account usage limits.",
        }
        if error.code in billing_codes:
            return ProviderError(billing_codes[error.code])
        if error.code == "insufficient_quota" or error.type == "insufficient_quota":
            return ProviderError(
                "OpenAI quota or credit is exhausted (429). Check the provider account's quota/billing."
            )
        return transient_failure(error,
            "OpenAI rate limit reached (429). Wait before a new run or reduce request frequency.",
        )
    if isinstance(error, (APITimeoutError, TimeoutError)):
        return ProviderError(
            "OpenAI request timed out. Check connectivity or PROVIDER_TIMEOUT_SECONDS.", retryable=True
        )
    if isinstance(error, APIConnectionError):
        return ProviderError(
            "Could not connect to OpenAI. Check internet connectivity, proxy or firewall settings.",
            retryable=True,
        )
    if isinstance(error, APIStatusError) and error.status_code >= 500:
        return transient_failure(error, "OpenAI service is temporarily unavailable (5xx). Retry later.")
    if isinstance(error, ImportError):
        return ProviderError("Local AI SDK dependency could not load. Restore the locked compatible environment before retrying.")
    return ProviderError(
        "Provider request failed unexpectedly. Review configuration and start a new reviewed plan."
    )


class Provider(Protocol):
    name: str
    model: str

    def complete(self, stage: str, schema: type, context: dict, system: str) -> tuple[dict | str, int]: ...


STORE = """import json
from pathlib import Path


def list_tasks(path):
    file = Path(path)
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else []


def add_task(path, text):
    text = text.strip()
    if not text:
        raise ValueError("Task text must not be empty")
    tasks = list_tasks(path)
    tasks.append({"id": len(tasks) + 1, "text": text})
    Path(path).write_text(json.dumps(tasks), encoding="utf-8")
    return tasks[-1]
"""
CLI = """import argparse
from task_store import add_task, list_tasks


def main():
    parser = argparse.ArgumentParser(description="Local task tracker")
    parser.add_argument("--file", default="tasks.json")
    parser.add_argument("--add")
    args = parser.parse_args()
    if args.add is not None:
        add_task(args.file, args.add)
    for task in list_tasks(args.file):
        print(f"{task['id']}. {task['text']}")


if __name__ == "__main__":
    main()
"""
WEB = """import html
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server
from task_store import add_task, list_tasks


def render(path, text=None):
    if text is not None:
        add_task(path, text)
    rows = "".join("<li>" + html.escape(task["text"]) + "</li>" for task in list_tasks(path))
    return "<!doctype html><html><title>Task tracker</title><body><h1>Task tracker</h1><form><input name='task' required maxlength='200'><button>Add task</button></form><ul>" + rows + "</ul></body></html>"


def application(environ, start_response):
    query = parse_qs(environ.get("QUERY_STRING", ""))
    try:
        body = render("tasks.json", query.get("task", [None])[0])
        status = "200 OK"
    except ValueError:
        body, status = "Task text must not be empty", "400 Bad Request"
    start_response(status, [("Content-Type", "text/html; charset=utf-8")])
    return [body.encode("utf-8")]


if __name__ == "__main__":
    print("Task tracker: http://127.0.0.1:8080")
    make_server("0.0.0.0", 8080, application).serve_forever()
"""
TESTS = """import pytest
from task_store import add_task, list_tasks


def test_req_01_add_and_persist(tmp_path):
    path = tmp_path / "tasks.json"
    assert add_task(path, "Review SRS") == {"id": 1, "text": "Review SRS"}
    assert list_tasks(path)[0]["text"] == "Review SRS"


def test_req_02_list_in_order(tmp_path):
    path = tmp_path / "tasks.json"
    assert list_tasks(path) == []
    add_task(path, "First")
    add_task(path, "Second")
    assert [t["text"] for t in list_tasks(path)] == ["First", "Second"]


def test_empty_task_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        add_task(tmp_path / "tasks.json", " ")
"""


class MockProvider:
    name = "mock"
    model = "deterministic-task-tracker-v1"

    def complete(self, stage, schema, context, system):
        from app.demo_ideas import alternative

        variant = alternative(stage, context)
        if variant is not None:
            return variant, 0
        if stage == "planning":
            kind = context["kind"]
            feedback = context.get("feedback", "")
            plan = Plan(
                title="Task tracker " + ("CLI" if kind == "cli" else "web app"),
                kind=kind,
                summary=("Deterministic mock demonstration of a local task tracker. User idea: "
                         + context["idea"] + (". Review feedback: " + feedback if feedback else ""))[:4000],
                requirements=[
                    Requirement(
                        id="REQ-01",
                        description="Add a nonempty task and persist it locally.",
                        acceptance="Adding Review SRS creates task ID 1 and persists its text.",
                    ),
                    Requirement(
                        id="REQ-02",
                        description="List stored tasks in insertion order.",
                        acceptance="A new store is empty; two added tasks list in insertion order.",
                    ),
                ],
                design="Python standard library task_store.py provides JSON persistence. app.py supplies "
                + ("an argparse CLI" if kind == "cli" else "a WSGI web interface")
                + ". Pytest acceptance checks use temporary files and reject empty task text.",
                assumptions=[
                    "Mock mode produces a fixed task-tracker fixture, not arbitrary AI-designed software.",
                    "Review feedback is recorded, but mock mode does not semantically interpret it.",
                    "No authentication, concurrent storage or production deployment is included.",
                ],
            )
            return plan.model_dump(), 0
        if stage == "development":
            plan = Plan.model_validate(context["plan"])
            tests = TESTS
            if plan.kind == "web":
                tests += """\n\ndef test_web_escapes_task_text(tmp_path):
    from app import render
    assert "&lt;script&gt;" in render(tmp_path / "tasks.json", "<script>")
"""
            code = CodeOutput(
                files=[
                    SourceFile(path="task_store.py", content=STORE),
                    SourceFile(path="app.py", content=CLI if plan.kind == "cli" else WEB),
                    SourceFile(path="tests/test_app.py", content=tests),
                ],
                requirement_ids=[r.id for r in plan.requirements],
            )
            return code.model_dump(), 0
        guide = Documentation(
            user_guide="# User guide\n\nThis is a deterministic mock-generated local task tracker. "
            + (
                'Run `python app.py --add "Review SRS"` to add a task; run `python app.py` '
                "to list tasks. Use `--file path.json` to choose storage."
                if context["plan"]["kind"] == "cli"
                else "Run `python app.py` and open http://127.0.0.1:8080. Add tasks using the form."
            )
            + "\n\nStorage is tasks.json. Do not deploy this prototype as a production service. "
            "Run untrusted generated code in Docker, following the developer guide.\n",
            developer_guide="# Developer guide\n\nPython 3.13 and pytest are provided by "
            "ai-agent-team-sandbox:1. task_store.py implements persistence and app.py "
            "implements the interface. Tests live in tests/test_app.py.\n\n"
            "Build the repository sandbox image, then run checks in its restricted container "
            "with `python -m pytest -q`. See the enclosing application's sandbox guide.\n\n"
            "REQ-01: test_req_01_add_and_persist. REQ-02: test_req_02_list_in_order. "
            "Quality evidence records actual sandbox results. Mock mode is not live AI. "
            "JSON storage has no concurrency protection or authentication.\n",
        )
        return guide.model_dump(), 0


def live_messages(schema, context, system, max_bytes):
    messages = [
        {"role": "system", "content": system + "\nJSON schema:\n" + json.dumps(schema.model_json_schema())},
        {"role": "user", "content": json.dumps(context, ensure_ascii=False)},  # Models read real Arabic text, not escape codes.
    ]
    if sum(len(m["content"].encode("utf-8")) for m in messages) > max_bytes:
        raise ProviderError(
            "Live request exceeds LIVE_INPUT_MAX_BYTES. Narrow the project or review its source size; "
            "no provider request was sent and content was not silently truncated."
        )
    return messages


class OpenAIProvider:
    name = "openai"

    def __init__(self, settings):
        self.settings = settings
        self.model = settings.openai_model
        # One adapter, two reviewed endpoints. The ledger records the actual vendor, never a relabel.
        # Explicit so an ambient OPENAI_BASE_URL can never redirect requests past Settings validation.
        self.base_url = settings.openai_base_url or "https://api.openai.com/v1"
        self.name = OPENAI_COMPATIBLE_ENDPOINTS[settings.openai_base_url]

    def complete(self, stage, schema, context, system):
        if not self.settings.openai_api_key:
            raise ProviderError("Set OPENAI_API_KEY outside Git to use the live provider.")
        messages = live_messages(schema, context, system, self.settings.live_input_max_bytes)
        client = OpenAI(
            api_key=self.settings.openai_api_key,
            base_url=self.base_url,
            timeout=self.settings.provider_timeout_seconds,
            max_retries=0,
        )
        # No prompts, raw responses, API headers or exception strings enter logs.
        try:
            response = client.chat.completions.create(
                model=self.model,
                max_completion_tokens=12000,
                response_format={"type": "json_object"},
                messages=messages,
            )
        except Exception as error:
            raise provider_failure(error) from None
        return response.choices[0].message.content or "", (
            response.usage.total_tokens if response.usage else 0
        )


class OllamaProvider:
    name = "ollama"

    def __init__(self, settings):
        self.settings = settings
        self.model = settings.ollama_model

    def complete(self, stage, schema, context, system):
        wire_schema = LocalCodeMetadata if schema is CodeOutput else schema
        if schema is CodeOutput:
            ids = [requirement["id"] for requirement in context.get("plan", {}).get("requirements", [])]
            system = system.replace("Return JSON only, conforming exactly to the supplied schema.",
                                    "Follow the local file transport protocol below.")
            system += ("\nLOCAL FILE TRANSPORT: Return a fenced json metadata block FIRST, containing only "
                       "requirement_ids exactly " + json.dumps(ids) + ". Then return complete files as:\n"
                       "### FILE: app.py\n```python\n<complete Python source, without JSON escaping>\n```\n"
                       "### FILE: tests/test_app.py\n```python\n<real pytest acceptance tests>\n```\n"
                       "No preamble or text outside these blocks. Preserve Python indentation and literal backslashes. "
                       "Source code belongs in fenced file blocks, NEVER inside JSON strings. "
                       "Do not copy application source as the tests. Return complete runnable files, with no placeholders.")
        target = single_file_target(schema)
        extra = sorted(set(schema.model_fields) - {"path", "content"}) if target else []
        if target:
            # Small local models loop far less when code is written as code rather than inside a JSON string.
            first = (f"FIRST a ```json block containing only {', '.join(extra)}, THEN " if extra else "")
            system = (system.replace("Return this complete file as JSON.", "").replace("Return JSON.", "")
                      + f"\nLOCAL FILE TRANSPORT: {first}return the complete file {target} inside ONE fenced code block "
                      "(```language ... ```). No other text outside the blocks.")
        messages = live_messages(wire_schema, context, system, self.settings.live_input_max_bytes)
        completion_limit = 8000 if schema is CodeOutput else 2000 if schema is Plan else 4000
        if stage == 'planning' and schema is Plan and context.get('build_strategy') == 'application':
            completion_limit = 4000
        reasoning = self.settings.ollama_reasoning and self.model.startswith('qwen3') and stage in LOCAL_REASONING_STAGES
        if reasoning:
            completion_limit = 8192
        input_tokens = count_local_tokens(self.settings, self.model, messages)
        exact = input_tokens is not None
        if not exact:
            # No exact tokenizer here (macOS/Linux). UTF-8 averages about 1.8 bytes per token for Arabic
            # and more for English/JSON; 1.5 stays below both. The reported prompt size is checked below.
            input_tokens = sum(len(message["content"].encode()) for message in messages) * 2 // 3
        required_context = input_tokens + completion_limit + 512
        if required_context > self.settings.ollama_context_tokens:
            raise ProviderError("Local input exceeds the conservative context allowance. Narrow the prototype; "
                                "no model request was sent and no context was silently truncated.")
        allocated_context = (min(self.settings.ollama_context_tokens, max(2048, ((required_context + 2047) // 2048) * 2048))
                             if exact else self.settings.ollama_context_tokens)
        try:
            # No OpenAI credential/header is ever supplied; redirects and environment proxies are disabled.
            with httpx.Client(timeout=self.settings.ollama_timeout_seconds, trust_env=False,
                              follow_redirects=False) as client:
                details = client.post(self.settings.ollama_url.rstrip('/') + '/api/show', json={'model': self.model})
                if details.status_code == 404:
                    raise ProviderError('Local model is missing. Pull the configured Ollama model before retrying.')
                if details.status_code != 200:
                    raise ProviderError('Cannot verify local model metadata; no generation request was sent.')
                metadata = details.json()
                if not isinstance(metadata, dict) or metadata.get('remote_host') or metadata.get('remote_model'):
                    raise ProviderError('Cloud-backed Ollama models are not authorized; no generation request was sent.')
                payload = {
                    "model": self.model, "messages": messages, "stream": False,
                    "keep_alive": f"{self.settings.ollama_keep_alive_seconds}s",
                    # A correction repeats the same request; deterministic decoding would repeat the same mistake.
                    "options": {"temperature": 0.3 if stage.endswith(("_correction", "_recheck")) or context.get("retry_note") else 0, "num_ctx": allocated_context,
                                "num_predict": completion_limit, "num_batch": self.settings.ollama_batch_size},
                }
                if schema is not CodeOutput and not target:
                    payload["format"] = schema.model_json_schema()
                if "thinking" in (metadata.get("capabilities") or []) or self.model.startswith("qwen3"):
                    payload["think"] = reasoning
                if self.settings.ollama_cpu_threads:
                    payload['options']['num_thread'] = self.settings.ollama_cpu_threads
                response = client.post(self.settings.ollama_url.rstrip("/") + "/api/chat", json=payload)
            if response.status_code == 404:
                raise ProviderError("Local model is missing. Pull the configured Ollama model before retrying.")
            if response.status_code != 200:
                raise ProviderError("Local Ollama request failed. Check the model server and available GPU/RAM.")
            value = response.json()
            content = value.get("message", {}).get("content")
            if not isinstance(content, str) or not value.get("done"):
                raise ProviderError("Ollama returned an incomplete response; no output was accepted.")
            tokens = int(value.get("prompt_eval_count", 0)) + int(value.get("eval_count", 0))
            if int(value.get("prompt_eval_count", 0)) + completion_limit > allocated_context:
                raise ProviderError("Local input may have been truncated by the model context; no output was accepted. "
                                    "Narrow the prototype.", tokens=tokens)
            if value.get("done_reason") == "length":
                # Usually a repetition loop; one ledgered retry with a compactness note may finish normally.
                raise ProviderError("Local model completion limit reached; narrow the prototype before retrying.", tokens=tokens,
                                    retryable=True, retry_delay_seconds=0)
            if target:
                try:
                    content = parse_local_file(content, target, extra)
                except ValueError:
                    raise ProviderError("Local source did not match the single fenced-file protocol; no file accepted.",
                                        tokens=tokens, retryable=True) from None
            if schema is CodeOutput:
                try:
                    content = parse_local_files(content).model_dump_json()
                except (ValueError, ValidationError):
                    raise ProviderError("Local code did not match the complete file-block protocol; no files accepted.",
                                        tokens=tokens) from None
            return content, tokens
        except httpx.TimeoutException:
            raise ProviderError("Local model timed out. Review model size and OLLAMA_TIMEOUT_SECONDS.") from None
        except httpx.HTTPError:
            raise ProviderError("Cannot reach the local Ollama server. Start Ollama; no cloud fallback was used.") from None
