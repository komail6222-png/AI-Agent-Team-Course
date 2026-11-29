
"""Behavioral checks for Quality defect evidence and repair feedback."""

from copy import deepcopy
from hashlib import sha256

import pytest

from app.quality_reports import build_defect_report


def make_report(
    *,
    status="failed",
    executed=True,
    attempt=0,
    log="AssertionError",
    findings=None,
    artifacts=None,
    known_ids=(),
):
    quality = {
        "status": status,
        "executed": executed,
        "backend": "docker",
        "exit_code": 0 if status == "passed" else 1,
        "log": log,
        "findings": findings if findings is not None else [],
    }
    return build_defect_report(
        quality,
        run_id="batch6-behavior",
        attempt=attempt,
        artifacts=artifacts if artifacts is not None else [],
        known_requirement_ids=known_ids,
    )


def test_01_executed_success():
    result = make_report(status="passed", executed=True)
    assert result["status"] == "passed"
    assert result["executed"] is True


def test_02_reject_unexecuted_success():
    with pytest.raises(ValueError):
        make_report(status="passed", executed=False)


def test_03_reject_unknown_status():
    with pytest.raises(ValueError):
        make_report(status="unknown")


def test_04_reject_non_boolean_executed():
    with pytest.raises(ValueError):
        make_report(executed=1)


def test_05_blocked_is_not_passed():
    result = make_report(status="blocked", executed=False)
    assert result["status"] == "blocked"
    assert result["executed"] is False


def test_06_failed_status_is_preserved():
    result = make_report(status="failed")
    assert result["status"] == "failed"


def test_07_reject_negative_attempt():
    with pytest.raises(ValueError):
        make_report(attempt=-1)


def test_08_reject_boolean_attempt():
    with pytest.raises(ValueError):
        make_report(attempt=True)


def test_09_attempts_remain_independent():
    first = make_report(attempt=0)
    second = make_report(attempt=2)
    assert first["attempt"] == 0
    assert second["attempt"] == 2


def test_10_log_digest_matches_content():
    log = "AssertionError: expected 10, got 9"
    result = make_report(log=log)
    assert result["log_sha256"] == sha256(
        log.encode("utf-8")
    ).hexdigest()


def test_11_different_logs_have_different_digests():
    first = make_report(log="error A")
    second = make_report(log="error B")
    assert first["log_sha256"] != second["log_sha256"]


def test_12_artifacts_are_not_mutated():
    artifacts = [
        {"path": "main.py", "sha256": "a" * 64},
    ]
    original = deepcopy(artifacts)
    make_report(artifacts=artifacts)
    assert artifacts == original


def test_13_duplicate_artifacts_are_removed():
    item = {"path": "main.py", "sha256": "a" * 64}
    result = make_report(artifacts=[item, item])
    assert len(result["artifacts"]) == 1


def test_14_unknown_requirement_is_not_claimed():
    finding = {
        "severity": "high",
        "message": "Test failed",
        "requirement_ids": ["REQ-99"],
        "requirement_evidence": {
            "REQ-99": "Observed failing test",
        },
    }
    result = make_report(
        findings=[finding],
        known_ids=["REQ-01"],
    )
    assert result["findings"][0]["requirement_ids"] == []


def test_15_requirement_needs_evidence():
    finding = {
        "severity": "high",
        "message": "Test failed",
        "requirement_ids": ["REQ-01"],
        "requirement_evidence": {
            "REQ-01": "   ",
        },
    }
    result = make_report(
        findings=[finding],
        known_ids=["REQ-01"],
    )
    assert result["findings"][0]["requirement_ids"] == []
