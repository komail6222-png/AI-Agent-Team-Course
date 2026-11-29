
"""Quality evidence integrity regression tests."""

from copy import deepcopy
from hashlib import sha256

from app.quality_reports import build_defect_report


def make_quality(findings=None):
    return {
        "status": "failed",
        "executed": True,
        "backend": "docker",
        "exit_code": 1,
        "log": "Quality failure log",
        "findings": findings if findings is not None else [],
    }


def build(quality=None, artifacts=None, attempt=0, known_ids=()):
    return build_defect_report(
        quality if quality is not None else make_quality(),
        run_id="run-123",
        attempt=attempt,
        artifacts=artifacts if artifacts is not None else [],
        known_requirement_ids=known_ids,
    )


def finding(ids, evidence):
    return {
        "severity": "high",
        "message": "Acceptance test failed",
        "requirement_ids": ids,
        "requirement_evidence": evidence,
    }


def test_01_input_quality_not_mutated():
    quality = make_quality([finding(["REQ-01"], {"REQ-01": "Failure"})])
    original = deepcopy(quality)
    build(quality, known_ids=["REQ-01"])
    assert quality == original


def test_02_duplicate_artifacts_are_not_repeated():
    artifacts = [
        {"path": "app.py", "sha256": "a" * 64},
        {"path": "app.py", "sha256": "a" * 64},
    ]
    result = build(artifacts=artifacts)
    assert len(result["artifacts"]) == 1


def test_03_artifacts_have_deterministic_order():
    artifacts = [
        {"path": "b.py", "sha256": "b" * 64},
        {"path": "a.py", "sha256": "a" * 64},
    ]
    result = build(artifacts=artifacts)
    assert [item["path"] for item in result["artifacts"]] == [
        "a.py", "b.py"
    ]


def test_04_invalid_requirement_ids_rejected():
    quality = make_quality([finding(
        ["REQ-01", "INVALID", "REQ-1"],
        {"REQ-01": "Observed", "INVALID": "Wrong", "REQ-1": "Wrong"},
    )])
    result = build(quality, known_ids=["REQ-01"])
    assert result["findings"][0]["requirement_ids"] == ["REQ-01"]


def test_05_blank_requirement_evidence_rejected():
    quality = make_quality([finding(
        ["REQ-01"], {"REQ-01": "   "}
    )])
    result = build(quality, known_ids=["REQ-01"])
    assert result["findings"][0]["requirement_ids"] == []


def test_06_duplicate_requirement_links_removed():
    quality = make_quality([finding(
        ["REQ-01", "REQ-01"], {"REQ-01": "Observed"}
    )])
    result = build(quality, known_ids=["REQ-01"])
    assert result["findings"][0]["requirement_ids"] == ["REQ-01"]


def test_07_artifact_sha256_preserved():
    digest = sha256(b"source").hexdigest()
    result = build(artifacts=[{"path": "app.py", "sha256": digest}])
    assert result["artifacts"][0]["sha256"] == digest


def test_08_log_digest_is_stable():
    first = build()
    second = build()
    assert first["log_sha256"] == second["log_sha256"]
    assert first["log_sha256"] == sha256(
        b"Quality failure log"
    ).hexdigest()


def test_09_unverified_traceability_not_claimed():
    result = build()
    assert result["traceability"] == "unmapped"


def test_10_repair_attempt_reports_are_independent():
    first = build(attempt=0)
    second = build(attempt=1)
    assert first["attempt"] == 0
    assert second["attempt"] == 1
    assert first is not second
