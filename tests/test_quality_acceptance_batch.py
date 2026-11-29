
"""Quality acceptance and evidence regression checks."""

import hashlib


from app.quality_reports import build_defect_report


def report(status="failed", executed=True, findings=None, **kwargs):
    quality = {
        "status": status,
        "executed": executed,
        "backend": "docker",
        "exit_code": 1 if status == "failed" else 0 if status == "passed" else None,
        "log": "Quality execution log",
        "findings": findings or [],
    }
    quality.update(kwargs)
    return build_defect_report(
        quality,
        run_id="test-run",
        attempt=0,
        artifacts=[
            {"path": "main.py", "sha256": "a" * 64},
        ],
    )


def test_01_report_has_required_fields():
    result = report()
    assert result["run_id"] == "test-run"
    assert result["attempt"] == 0
    assert "findings" in result
    assert "artifacts" in result


def test_02_passed_status_preserved():
    result = report(status="passed")
    assert result["status"] == "passed"
    assert result["executed"] is True


def test_03_failed_status_preserved():
    result = report(status="failed")
    assert result["status"] == "failed"
    assert result["executed"] is True


def test_04_blocked_status_preserved():
    result = report(status="blocked", executed=False)
    assert result["status"] == "blocked"
    assert result["executed"] is False


def test_05_report_contains_tested_artifacts():
    result = report()
    assert len(result["artifacts"]) == 1
    assert result["artifacts"][0]["path"] == "main.py"


def test_06_artifact_hash_preserved():
    result = report()
    assert result["artifacts"][0]["sha256"] == "a" * 64


def test_07_log_hash_is_deterministic():
    result = report()
    expected = hashlib.sha256(
        b"Quality execution log"
    ).hexdigest()
    assert result["log_sha256"] == expected


def test_08_unknown_requirement_is_not_claimed():
    result = report(findings=[{
        "severity": "high",
        "message": "Failure",
        "requirement_ids": ["REQ-99"],
        "requirement_evidence": {"REQ-99": "Observed failure"},
    }])
    assert result["findings"][0]["requirement_ids"] == []


def test_09_duplicate_requirement_links_are_removed():
    quality = {
        "status": "failed",
        "executed": True,
        "backend": "docker",
        "exit_code": 1,
        "log": "failure",
        "findings": [{
            "severity": "high",
            "message": "Failure",
            "requirement_ids": ["REQ-01", "REQ-01"],
            "requirement_evidence": {"REQ-01": "Observed failure"},
        }],
    }
    result = build_defect_report(
        quality,
        run_id="test-run",
        attempt=0,
        artifacts=[],
        known_requirement_ids=["REQ-01"],
    )
    assert result["findings"][0]["requirement_ids"] == ["REQ-01"]


def test_10_attempt_number_preserved():
    quality = {
        "status": "failed",
        "executed": True,
        "backend": "docker",
        "exit_code": 1,
        "log": "failure",
        "findings": [],
    }
    result = build_defect_report(
        quality,
        run_id="test-run",
        attempt=2,
        artifacts=[],
    )
    assert result["attempt"] == 2
