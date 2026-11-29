import pytest

from app.quality_reports import build_defect_report


def test_defect_report_preserves_evidence():
    report = build_defect_report(
        {
            "status": "failed",
            "executed": True,
            "exit_code": 1,
            "log": "AssertionError",
            "findings": [{"severity": "high", "message": "Tests failed"}],
        },
        run_id="run-123",
        attempt=1,
        artifacts=[{"path": "app.py", "sha256": "abc123"}],
    )

    assert report["status"] == "failed"
    assert report["executed"] is True
    assert report["attempt"] == 1
    assert report["artifacts"][0]["path"] == "app.py"
    assert report["findings"][0]["requirement_ids"] == []
    assert report["traceability"] == "unmapped"
    assert len(report["log_sha256"]) == 64


@pytest.mark.parametrize(
    "quality",
    [
        {"status": "passed", "executed": False},
        {"status": "unknown", "executed": True},
        {"status": "failed", "executed": "yes"},
    ],
)
def test_defect_report_rejects_invalid_evidence(quality):
    with pytest.raises(ValueError):
        build_defect_report(
            quality, run_id="run-123", attempt=0, artifacts=[]
        )


def test_requirement_traceability_requires_known_id_and_evidence():
    quality = {
        "status": "failed",
        "executed": True,
        "findings": [{
            "severity": "high",
            "message": "Validation failure",
            "requirement_ids": ["REQ-01", "REQ-99"],
            "requirement_evidence": {
                "REQ-01": "Acceptance test failed",
                "REQ-99": "Unrelated test failed",
            },
        }],
    }

    report = build_defect_report(
        quality,
        run_id="run-123",
        attempt=0,
        artifacts=[],
        known_requirement_ids={"REQ-01", "REQ-02"},
    )

    assert report["findings"][0]["requirement_ids"] == ["REQ-01"]


def test_requirement_traceability_rejects_unverified_ids():
    quality = {
        "status": "failed",
        "executed": True,
        "findings": [{
            "severity": "high",
            "message": "Failure",
            "requirement_ids": ["REQ-01"],
        }],
    }

    report = build_defect_report(
        quality,
        run_id="run-123",
        attempt=0,
        artifacts=[],
        known_requirement_ids={"REQ-01"},
    )

    assert report["findings"][0]["requirement_ids"] == []


def test_traced_report_uses_validated_requirement_ids(monkeypatch):
    from types import SimpleNamespace
    from app.quality_reports import build_traced_defect_report

    def fake_traceability_report(spec):
        return {
            "status": "structurally_validated",
            "requirements": [
                {"requirement_id": "REQ-01"},
                {"requirement_id": "REQ-02"},
            ],
        }

    monkeypatch.setattr(
        "app.traceability.traceability_report",
        fake_traceability_report,
    )

    quality = {
        "status": "failed",
        "executed": True,
        "findings": [{
            "severity": "high",
            "message": "Acceptance test failed",
            "requirement_ids": ["REQ-01", "REQ-99"],
            "requirement_evidence": {
                "REQ-01": "Executed test failed",
                "REQ-99": "Unknown requirement",
            },
        }],
    }

    report = build_traced_defect_report(
        quality,
        run_id="run-123",
        attempt=0,
        artifacts=[],
        spec=SimpleNamespace(),
    )

    assert report["findings"][0]["requirement_ids"] == ["REQ-01"]


def test_traced_report_does_not_infer_legacy_coverage(monkeypatch):
    from types import SimpleNamespace
    from app.quality_reports import build_traced_defect_report

    monkeypatch.setattr(
        "app.traceability.traceability_report",
        lambda spec: {
            "status": "not_recorded",
            "requirements": [],
        },
    )

    quality = {
        "status": "failed",
        "executed": True,
        "findings": [{
            "severity": "high",
            "message": "Test failed",
            "requirement_ids": ["REQ-01"],
            "requirement_evidence": {
                "REQ-01": "Executed test failed",
            },
        }],
    }

    report = build_traced_defect_report(
        quality,
        run_id="run-123",
        attempt=0,
        artifacts=[],
        spec=SimpleNamespace(),
    )

    assert report["findings"][0]["requirement_ids"] == []


def test_requirement_links_remove_duplicates():
    quality = {
        "status": "failed",
        "executed": True,
        "findings": [{
            "severity": "high",
            "message": "Test failed",
            "requirement_ids": ["REQ-01", "REQ-01"],
            "requirement_evidence": {
                "REQ-01": "Executed acceptance test failed",
            },
        }],
    }

    report = build_defect_report(
        quality,
        run_id="run-1",
        attempt=0,
        artifacts=[],
        known_requirement_ids={"REQ-01"},
    )

    assert report["findings"][0]["requirement_ids"] == ["REQ-01"]


def test_requirement_links_reject_blank_evidence():
    quality = {
        "status": "failed",
        "executed": True,
        "findings": [{
            "severity": "high",
            "message": "Test failed",
            "requirement_ids": ["REQ-01"],
            "requirement_evidence": {"REQ-01": "   "},
        }],
    }

    report = build_defect_report(
        quality,
        run_id="run-1",
        attempt=0,
        artifacts=[],
        known_requirement_ids={"REQ-01"},
    )

    assert report["findings"][0]["requirement_ids"] == []


def test_requirement_links_require_known_requirements():
    quality = {
        "status": "failed",
        "executed": True,
        "findings": [{
            "severity": "high",
            "message": "Test failed",
            "requirement_ids": ["REQ-01"],
            "requirement_evidence": {
                "REQ-01": "Executed acceptance test failed",
            },
        }],
    }

    report = build_defect_report(
        quality,
        run_id="run-1",
        attempt=0,
        artifacts=[],
    )

    assert report["findings"][0]["requirement_ids"] == []
