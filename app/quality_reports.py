"""Structured, conservative reports for executed Quality checks."""

from hashlib import sha256

from pydantic import ValidationError

from app.schemas import QualityResult


def _verified_requirement_ids(finding, known_requirement_ids):
    """Only retain explicitly evidenced, known requirement IDs."""
    import re

    known = set(known_requirement_ids)
    ids = finding.get("requirement_ids", [])
    evidence = finding.get("requirement_evidence", {})

    if not isinstance(ids, list) or not isinstance(evidence, dict):
        return []

    verified = []
    for requirement_id in ids:
        if (
            isinstance(requirement_id, str)
            and re.fullmatch(r"REQ-[0-9]{2,3}", requirement_id)
            and requirement_id in known
            and isinstance(evidence.get(requirement_id), str)
            and evidence[requirement_id].strip()
            and requirement_id not in verified
        ):
            verified.append(requirement_id)

    return verified


def build_defect_report(quality, *, run_id, attempt, artifacts, known_requirement_ids=()):
    """Build a report without inventing requirement-level evidence."""
    if not isinstance(quality, dict):
        raise ValueError("Quality evidence must be a dictionary")
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 0:
        raise ValueError("Attempt must be a non-negative integer")

    status = quality.get("status")
    executed = quality.get("executed")
    if not isinstance(status, str) or status not in {"passed", "failed", "blocked"} or type(executed) is not bool:
        raise ValueError("Invalid Quality status or execution flag")

    if status == "passed" and not executed:
        raise ValueError("Unexecuted checks cannot pass")

    log = quality.get("log", "")
    findings = quality.get("findings", [])
    if not isinstance(findings, list) or any(not isinstance(f, dict) for f in findings):
        raise ValueError("Invalid Quality findings")
    try:
        # Validate the existing result fields while retaining optional requirement evidence below.
        QualityResult.model_validate({
            "status": status, "executed": executed, "exit_code": quality.get("exit_code"),
            "log": log, "backend": quality.get("backend", "docker"),
            "findings": [{k: f[k] for k in ("severity", "message") if k in f} for f in findings],
        }, strict=True)
    except ValidationError:
        raise ValueError("Invalid or contradictory Quality evidence") from None

    files = sorted(
        [{"path": item["path"], "sha256": item["sha256"]} for item in artifacts],
        key=lambda item: item["path"],
    )
    files = list({
        (item['path'], item['sha256']): item
        for item in files
    }.values())

    return {
        "run_id": str(run_id),
        "attempt": attempt,
        "status": status,
        "executed": executed,
        "backend": quality.get("backend", "docker"),
        "exit_code": quality.get("exit_code"),
        "artifacts": files,
        "log_sha256": sha256(log.encode("utf-8")).hexdigest(),
        "findings": [
            {
                "severity": finding["severity"],
                "message": finding["message"],
                "requirement_ids": _verified_requirement_ids(finding, known_requirement_ids),
            }
            for finding in findings
        ],
        "traceability": "unmapped",
    }


def build_traced_defect_report(
    quality, *, run_id, attempt, artifacts, spec
):
    """Build a defect report using requirement IDs from a validated design."""
    from app.traceability import traceability_report

    trace = traceability_report(spec)

    known_ids = (
        {item["requirement_id"] for item in trace["requirements"]}
        if trace["status"] == "structurally_validated"
        else set()
    )

    return build_defect_report(
        quality,
        run_id=run_id,
        attempt=attempt,
        artifacts=artifacts,
        known_requirement_ids=known_ids,
    )
