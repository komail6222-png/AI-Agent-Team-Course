
"""Behavioral regression tests for Quality result safety."""

import pytest

from app.quality_reports import build_defect_report


def report(status, executed, exit_code, log=""):
    return build_defect_report(
        {
            "status": status,
            "executed": executed,
            "backend": "docker",
            "exit_code": exit_code,
            "log": log,
            "findings": [],
        },
        run_id="batch6-result-safety",
        attempt=0,
        artifacts=[],
    )


def test_executed_pass_is_preserved():
    result = report("passed", True, 0, "All tests passed")
    assert result["status"] == "passed"
    assert result["executed"] is True


def test_unexecuted_pass_cannot_be_trusted():
    with pytest.raises(
        ValueError,
        match="Unexecuted checks cannot pass",
    ):
        report("passed", False, None)


def test_blocked_is_not_success():
    result = report("blocked", False, None, "Docker unavailable")
    assert result["status"] == "blocked"
    assert result["executed"] is False


def test_failed_result_preserves_failure():
    result = report("failed", True, 1, "AssertionError")
    assert result["status"] == "failed"
    assert result["exit_code"] == 1
