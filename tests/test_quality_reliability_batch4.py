
"""Quality report reliability regression tests."""

from copy import deepcopy
from hashlib import sha256

from app.quality_reports import build_defect_report


def quality(log="Quality log", findings=None):
    return {
        "status": "failed",
        "executed": True,
        "backend": "docker",
        "exit_code": 1,
        "log": log,
        "findings": findings if findings is not None else [],
    }


def report(q=None, artifacts=None, attempt=0, known_ids=()):
    return build_defect_report(
        q if q is not None else quality(),
        run_id="batch4-run",
        attempt=attempt,
        artifacts=artifacts if artifacts is not None else [],
        known_requirement_ids=known_ids,
    )


def finding(ids, evidence):
    return {
        "severity": "high",
        "message": "Test failure",
        "requirement_ids": ids,
        "requirement_evidence": evidence,
    }


def test_01_same_inputs_produce_same_report():
    assert report() == report()


def test_02_artifact_inputs_remain_unchanged():
    artifacts = [{"path": "a.py", "sha256": "a" * 64}]
    before = deepcopy(artifacts)
    report(artifacts=artifacts)
    assert artifacts == before


def test_03_identical_artifacts_are_deduplicated():
    artifact = {"path": "a.py", "sha256": "a" * 64}
    result = report(artifacts=[artifact, artifact])
    assert len(result["artifacts"]) == 1


def test_04_different_hashes_are_not_merged():
    artifacts = [
        {"path": "a.py", "sha256": "a" * 64},
        {"path": "a.py", "sha256": "b" * 64},
    ]
    result = report(artifacts=artifacts)
    assert len(result["artifacts"]) == 2


def test_05_artifact_order_is_deterministic():
    artifacts = [
        {"path": "z.py", "sha256": "z" * 64},
        {"path": "a.py", "sha256": "a" * 64},
    ]
    first = report(artifacts=artifacts)
    second = report(artifacts=list(reversed(artifacts)))
    assert first["artifacts"] == second["artifacts"]


def test_06_unknown_requirements_are_not_linked():
    q = quality(findings=[
        finding(["REQ-99"], {"REQ-99": "Observed"})
    ])
    result = report(q, known_ids=["REQ-01"])
    assert result["findings"][0]["requirement_ids"] == []


def test_07_blank_requirement_evidence_is_rejected():
    q = quality(findings=[
        finding(["REQ-01"], {"REQ-01": "   "})
    ])
    result = report(q, known_ids=["REQ-01"])
    assert result["findings"][0]["requirement_ids"] == []


def test_08_log_hash_changes_with_log():
    first = report(quality(log="Failure A"))
    second = report(quality(log="Failure B"))
    assert first["log_sha256"] != second["log_sha256"]
    assert first["log_sha256"] == sha256(b"Failure A").hexdigest()


def test_09_repair_reports_have_distinct_attempts():
    first = report(attempt=0)
    second = report(attempt=2)
    assert first["attempt"] == 0
    assert second["attempt"] == 2


def test_10_unverified_traceability_is_unmapped():
    q = quality(findings=[
        finding(["REQ-01"], {"REQ-01": "Observed"})
    ])
    result = report(q, known_ids=["REQ-01"])
    assert result["traceability"] == "unmapped"
