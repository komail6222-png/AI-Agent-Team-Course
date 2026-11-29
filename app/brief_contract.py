"""Conservative checks for explicit English brief facts; semantic review remains necessary."""

import re
from app.web_application import ApplicationDesignError


def requested_context(plan, idea, feedback, previous_spec=None):
    # Only recognised literal visual choices get deterministic precedence. Keep the original
    # user text in the actual model context; this is an internal constraint-validation view.
    patterns = {
        'theme': r"\b(violet|teal|amber|slate)\s+theme\b",
        'style': r"\b(editorial|service|product|playful)\s+(?:presentation|style)\b",
        'typography': r"\b(humanist|serif|geometric)\s+typography\b",
        'density': r"\b(comfortable|compact)\s+density\b",
    }
    retained = []
    for field, pattern in patterns.items():
        latest = re.findall(pattern, feedback, re.I)
        prior = (previous_spec.theme if field == 'theme' else
                 getattr(previous_spec.presentation, field, None)) if previous_spec else None
        if latest or prior:
            idea = re.sub(pattern, '', idea, flags=re.I)
        if prior and not latest:
            retained.append(f'{prior} {field}')
    return {**plan, "summary": plan["summary"] + "\nUSER BRIEF:\n " + idea
            + "\nRETAINED DESIGN CHOICES:\n " + ', '.join(retained) + "\nLATEST CHANGE:\n " + feedback}


def choice_facts(text):
    facts = {}
    for pattern in [
        r"\b([a-z][a-z0-9_]*)\s+choices?\s*\(([^)]+)\)",
        r"\b([a-z][a-z0-9_]*)\s*\(\s*choices?\s+([^)]+)\)",
    ]:
        for match in re.finditer(pattern, text, re.I):
            facts[match.group(1).lower()] = [value.strip() for value in match.group(2).split(",")]
    return facts


def validate_brief(spec, idea, feedback, previous_spec=None):
    original, latest = choice_facts(idea), choice_facts(feedback)
    prior = {(e.key, f.name): f.choices for e in previous_spec.entities for f in e.fields if f.type == 'choice'} if previous_spec else {}
    for entity in spec.entities:
        for field in entity.fields:
            expected = latest.get(field.name, prior.get((entity.key, field.name), original.get(field.name)))
            if expected and (field.type != "choice" or field.choices != expected):
                raise ApplicationDesignError("Choice fields contradict the explicit user brief")
    source = idea + "\n" + feedback
    if re.search(r"(?:no|not add any)\s+other\s+uniqueness\s+rules", source, re.I):
        allowed = {
            tuple(re.split(r"\s*\+\s*", m.lower()))
            for m in re.findall(
                r"\bduplicate\s+([a-z][a-z0-9_]*(?:\s*\+\s*[a-z][a-z0-9_]*)+)\s+combinations", source, re.I
            )
        }
        if allowed and any(
            tuple(group) not in allowed for entity in spec.entities for group in entity.unique_together
        ):
            raise ApplicationDesignError("Extra uniqueness rules contradict the explicit user brief")


def plan_contract_findings(spec, plan):
    findings = []
    for requirement in plan["requirements"]:
        narrative = (requirement["description"] + " " + requirement["acceptance"]).lower()
        if "unique name" not in narrative:
            continue
        for entity in spec.entities:
            if (
                (entity.label.lower() in narrative or entity.key.replace("_", " ") in narrative)
                and any(f.name == "name" for f in entity.fields)
                and ["name"] not in entity.unique_together
            ):
                findings.append(
                    requirement["id"]
                    + ": the unique-name acceptance rule disagrees with the "
                    + entity.key
                    + " design. Clarify the requirement or design before approval."
                )
    return findings
