import pytest

from app.quality_reports import build_defect_report


def report(status, executed, *, attempt=0, findings=None, artifacts=None):
    return build_defect_report(
        {
            "status": status,
            "executed": executed,
            "backend": "docker",
            "exit_code": 0 if status == "passed" else 1,
            "log": "quality execution evidence",
            "findings": findings or [],
        },
        run_id="recovery-run",
        attempt=attempt,
        artifacts=artifacts or [],
    )


@pytest.mark.parametrize("status", ["passed", "failed", "blocked"])
def test_recovery_preserves_status(status):
    executed = status != "blocked"
    result = report(status, executed)
    assert result["status"] == status
    assert result["executed"] is executed


def test_recovery_rejects_unexecuted_success():
    with pytest.raises(ValueError, match="Unexecuted checks cannot pass"):
        report("passed", False)


@pytest.mark.parametrize("attempt", [0, 1, 2])
def test_recovery_preserves_attempt_number(attempt):
    result = report("failed", True, attempt=attempt)
    assert result["attempt"] == attempt


def test_recovery_preserves_failed_finding():
    result = report(
        "failed",
        True,
        findings=[
            {
                "severity": "high",
                "message": "Acceptance test failed",
                "requirement_ids": [],
            }
        ],
    )
    assert result["findings"][0]["severity"] == "high"
    assert result["findings"][0]["message"] == "Acceptance test failed"


def test_recovery_preserves_tested_artifact():
    artifact = {
        "path": "app/main.py",
        "sha256": "a" * 64,
    }
    result = report("failed", True, artifacts=[artifact])
    assert result["artifacts"] == [artifact]


def test_recovery_blocked_is_not_success():
    result = report("blocked", False)
    assert result["status"] != "passed"
    assert result["executed"] is False
