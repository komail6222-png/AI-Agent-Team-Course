"""Validated requirement-to-capability handoffs; structural evidence, not semantic proof."""

import json
from typing import Literal

from pydantic import Field, model_validator

from app.schemas import FixedFeedback, StrictModel

PLATFORM_CAPABILITIES = {"home", "preview", "download", "tests", "guides", "scope", "unsupported"}
FRONTEND_CAPABILITIES = {"home", "search", "filter", "sort", "layout"}


def repair_generated_traces(value):
    """Remove exact duplicate collections and canonicalize unambiguous draft references."""
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return value
    if not isinstance(data, dict) or not isinstance(data.get("entities"), list):
        return value
    entities = []
    for entity in data["entities"]:
        if entity not in entities:
            entities.append(entity)
    if len(entities) != len(data["entities"]):
        data = value = {**data, "entities": entities}
    if len(entities) != 1:
        return value
    entity = data["entities"][0]
    if not isinstance(entity, dict) or not isinstance(entity.get("key"), str) or not isinstance(entity.get("fields"), list):
        return value
    fields = [field.get("name") for field in entity["fields"] if isinstance(field, dict)]
    labels = {}
    for field in entity["fields"]:
        if isinstance(field, dict) and isinstance(field.get("label"), str) and isinstance(field.get("name"), str):
            labels.setdefault(field["label"], []).append(field["name"])
    if not isinstance(data.get("traces"), list):
        return value
    traces = []
    for trace in data["traces"]:
        if isinstance(trace, dict) and isinstance(trace.get("targets"), list):
            targets = []
            for target in trace["targets"]:
                if (isinstance(target, dict)
                        and target.get("capability") in ("home", "preview", "download", "tests", "guides")
                        and target.get("entity", "") in ("", entity["key"])
                        and isinstance(target.get("fields", []), list)
                        and (target.get("entity") or target.get("fields"))
                        and all(isinstance(field, str) and field in fields for field in target.get("fields", []))):
                    target = {**target, "entity": "", "fields": []}
                elif (isinstance(target, dict) and target.get("entity", "") in ("", entity["key"])
                      and target.get("capability") not in PLATFORM_CAPABILITIES
                      and isinstance(target.get("fields"), list)
                      and all(isinstance(field, str) for field in target["fields"])):
                    resolved = [
                        labels[field][0] if field not in fields and len(labels.get(field, [])) == 1 else field
                        for field in target["fields"]
                    ]
                    if len(set(resolved)) == len(resolved):
                        target = {**target, "fields": resolved}
                targets.append(target)
            trace = {**trace, "targets": targets}
        traces.append(trace)
    return {**data, "traces": traces} if traces != data["traces"] else value


class TraceValidationError(FixedFeedback):
    """Only fixed, project-authored messages; never include generated field values."""


# Fixed advice for structural mistakes inside a Planning api_contract. Keyed by the last named location and the
# Pydantic error type; the generated value is never read. Applies only under the api_contract location.
API_FIELD_FEEDBACK = {
    ('requirement_ids','literal_error'): 'Use only the existing requirement IDs from the supplied plan; never invent new IDs',
    ('backend_requirement_ids','literal_error'): 'Backend targets must use existing requirement IDs from the supplied plan',
    ('browser_requirement_ids','literal_error'): 'Browser targets must use existing requirement IDs from the supplied plan',
    ("path", "string_pattern_mismatch"): "API paths must look like /api/name: lowercase letters, digits, - or _ after /api/",
    ("name", "string_pattern_mismatch"): "API field names must be lowercase snake_case starting with a letter",
    ("type", "literal_error"): "API field type must be string, number, integer, boolean, object or array",
    ("method", "literal_error"): "API method must be GET or POST",
    ("status", "literal_error"): "Case status must be one of 200, 201, 400, 404, 409 or 422",
    ("cases", "too_short"): "Provide at least two ordered acceptance cases, including one invalid request",
    ("cases", "too_long"): "Provide at most eight ordered acceptance cases",
    ("endpoints", "too_long"): "Use at most four API routes",
    ("endpoints", "too_short"): "Define at least one API route",
    ("response", "too_short"): "Each API route needs at least one response field",
    ("values", "string_type"): "Case values are URL-encoded form strings; quote every value, for example \"6\"",
    ("api_contract", "missing"): "Return api_contract with endpoints, backend_requirement_ids, browser_requirement_ids and cases",
}


API_FIELD_NAMES = {name for name, _ in API_FIELD_FEEDBACK}


def validation_feedback(error):
    """Fixed, actionable retry advice from a ValidationError, without copying any generated value."""
    findings = []
    for item in error.errors(include_input=False):
        cause = item.get("ctx", {}).get("error")
        if isinstance(cause, FixedFeedback):
            findings.append(str(cause))
            continue
        location = item.get("loc", ())
        if location and location[0] == "api_contract":
            # Dict keys chosen by the model also appear in the location; match only known schema field names.
            named = [part for part in location if part in API_FIELD_NAMES]
            advice = named and API_FIELD_FEEDBACK.get((named[-1], item.get("type")))
            if advice:
                findings.append(advice)
    return list(dict.fromkeys(findings))[:3]


trace_validation_feedback = validation_feedback  # Earlier name, kept for existing callers.


def application_validation_feedback(error):
    """Describe schema failures without forwarding model values or arbitrary keys."""
    messages = {
        "json_invalid": "Return one complete JSON object without Markdown fences",
        "missing": "A required design field is missing; fill every required field in the schema",
        "extra_forbidden": "Remove properties that are not declared in the design schema",
        "literal_error": "Use only the exact allowed option values from the schema",
        "too_short": "A design list has too few items; follow the minimum in the schema",
        "too_long": "A design list has too many items; follow the maximum in the schema",
        "string_too_short": "A design text field is too short; follow the minimum length in the schema",
        "string_too_long": "A design text field is too long; follow the maximum length in the schema",
        "string_pattern_mismatch": "Use the exact field-key and requirement-ID formats in the schema",
    }
    return list(dict.fromkeys(messages.get(item["type"], "Check the types and structure of the application design against the schema")
                              for item in error.errors(include_input=False)))[:3]


class CapabilityTarget(StrictModel):
    capability: Literal["home", "crud", "search", "filter", "sort", "csv", "persistence",
                        "validation", "relationships", "uniqueness", "layout",
                        "preview", "download", "tests", "guides", "scope", "unsupported"]
    entity: str = Field(default="", max_length=30, pattern=r"^(?:[a-z][a-z0-9_]{0,29})?$")
    fields: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def coherent(self):
        if len(set(self.fields)) != len(self.fields):
            raise TraceValidationError("Trace fields must be unique")
        if self.capability in PLATFORM_CAPABILITIES:
            if self.entity or self.fields:
                raise TraceValidationError("Platform traces do not select entity fields")
        elif not self.entity:
            raise TraceValidationError("Collection traces need an entity")
        return self


class RequirementTrace(StrictModel):
    requirement_id: str = Field(pattern=r"^REQ-[0-9]{2,3}$")
    targets: list[CapabilityTarget] = Field(min_length=1, max_length=4)


COLLECTION_WIDE = {"crud", "search", "csv", "persistence", "layout"}


def repair_traces(data):
    """Complete unambiguous collection targets that a model left without an entity.

    A target whose named fields all belong to one collection (or a design with one collection)
    gets that collection. A collection-wide capability (crud/search/csv/persistence/layout) with
    no entity and no fields means every collection, so it is expanded per collection. A validation
    target without fields means all fields of its collection. Wrong entities, unknown fields,
    platform targets and duplicates are never rewritten: they still fail closed with fixed feedback.
    """
    if not isinstance(data, dict) or not isinstance(data.get("traces"), list) or not isinstance(data.get("entities"), list):
        return data
    names = {e["key"]: [f.get("name") for f in e["fields"] if isinstance(f, dict)]
             for e in data["entities"] if isinstance(e, dict) and isinstance(e.get("key"), str) and isinstance(e.get("fields"), list)}
    traces = []
    for trace in data["traces"]:
        if isinstance(trace, dict) and isinstance(trace.get("targets"), list):
            targets = []
            for target in trace["targets"]:
                if (isinstance(target, dict) and target.get("capability") not in PLATFORM_CAPABILITIES
                        and not target.get("entity") and isinstance(target.get("fields", []), list)):
                    fields = set(target.get("fields") or [])
                    owners = [key for key, owned in names.items() if fields and fields <= set(owned)]
                    owner = owners[0] if len(owners) == 1 else next(iter(names)) if len(names) == 1 else None
                    if owner:
                        target = {**target, "entity": owner}
                    elif not fields and target.get("capability") in COLLECTION_WIDE and names:
                        targets.extend({**target, "entity": key} for key in names)
                        continue
                if (isinstance(target, dict) and target.get("capability") == "validation"
                        and target.get("entity") in names and not target.get("fields")):
                    target = {**target, "fields": names[target["entity"]]}
                targets.append(target)
            unique = []
            for target in targets:  # Expansion can repeat a target the model already listed.
                if target not in unique:
                    unique.append(target)
            trace = {**trace, "targets": unique}
        traces.append(trace)
    return {**data, "traces": traces}


def validate_traces(entities, requirement_ids, traces, unsupported):
    if traces is None:
        return  # Stored legacy designs are never silently rewritten.
    mapped = [trace.requirement_id for trace in traces]
    if len(set(mapped)) != len(mapped) or set(mapped) != set(requirement_ids):
        raise TraceValidationError("Trace every requirement ID exactly once")
    collections = {entity.key: entity for entity in entities}
    for trace in traces:
        if any(target.capability == "unsupported" for target in trace.targets) != (trace.requirement_id in unsupported):
            raise TraceValidationError("Unsupported trace must match reported unsupported requirements")
        for target in trace.targets:
            if target.capability in PLATFORM_CAPABILITIES:
                continue
            entity = collections.get(target.entity)
            if entity is None:
                raise TraceValidationError("Trace targets an unknown collection")
            fields = {field.name: field for field in entity.fields}
            if not set(target.fields) <= fields.keys():
                raise TraceValidationError("Trace fields must belong to their target collection")
            if target.capability in {"filter", "sort", "validation", "relationships", "uniqueness"} and not target.fields:
                raise TraceValidationError("This trace capability requires explicit fields")
            if target.capability == "filter" and any(fields[name].type not in {"choice", "reference"} for name in target.fields):
                raise TraceValidationError("Filters support only choice/reference fields")
            if target.capability == "relationships" and any(fields[name].type != "reference" for name in target.fields):
                raise TraceValidationError("Relationship traces require reference fields")
            if target.capability == "uniqueness" and not any(set(target.fields) == set(group) for group in entity.unique_together):
                raise TraceValidationError("Uniqueness trace needs the exact configured field combination")


def traceability_report(spec):
    if spec.traces is None:
        return {"version": "traceability-v1", "status": "not_recorded", "requirements": [],
                "note": "This legacy design has no detailed mapping; no coverage is inferred."}
    validate_traces(spec.entities, spec.requirement_ids, spec.traces, spec.unsupported_requirements)
    return {"version": "traceability-v1", "status": "structurally_validated",
            "note": "Mappings identify supported implementation and verification targets, not executed results. Human review and executed Quality checks remain required; this is not semantic coverage proof.",
            "requirements": [{"requirement_id": trace.requirement_id, "targets": [
                {**target.model_dump(), "implementation": "controller" if target.capability in PLATFORM_CAPABILITIES - {"home"} else "generated_application",
                 "source": [] if target.capability in PLATFORM_CAPABILITIES - {"home"} else
                           (["static/app.js"] + (["static/experience.js"] if spec.experience else [])) if target.capability in FRONTEND_CAPABILITIES else ["app.py"],
                 "verification_target": "controller checks" if target.capability in PLATFORM_CAPABILITIES - {"home"} else
                                        "browser journey" if target.capability in FRONTEND_CAPABILITIES else "tests/test_app.py"}
                for target in trace.targets]} for trace in spec.traces or []]}


TRACE_PROMPT = """
Include traces: one entry for EVERY requirement_id, exactly once. Each has 1-4 targets.
Target fields are capability, entity (collection key), fields (machine field names).
For crud/search/csv/persistence/layout, fields may be empty meaning the collection.
For filter/sort/validation/relationships/uniqueness list actual fields explicitly.
Filters ONLY accept choice/reference fields; numeric/text fields may be searched/sorted, not filtered.
Relationships select the reference field on the dependent collection. Uniqueness must match
an actual unique_together combination. Never refer to a field in a different collection.
Home/preview/download/tests/guides/scope/unsupported targets must omit both entity and fields.
For example, a dashboard target is {"capability":"home"} even when it shows collection totals.
These are platform/runtime capabilities, not extra agents. For genuinely unsupported behavior,
use capability="unsupported" and include that requirement in unsupported_requirements.
Map the requirement's ACTUAL meaning; never use a generic scope target to disguise missing behavior.
"""
