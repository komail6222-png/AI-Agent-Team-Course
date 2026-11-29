"""Reject contradictory and malformed new reports without rewriting old evidence."""

import pytest

from app.quality_reports import build_defect_report


@pytest.mark.parametrize("change", [
    {"exit_code": 1},
    {"exit_code": None},
    {"exit_code": False},
    {"findings": [{"severity": "high", "message": "Open defect"}]},
    {"findings": [{"severity": "critical", "message": "Open defect"}]},
])
def test_report_cannot_claim_contradictory_success(change):
    quality = {"status": "passed", "executed": True, "exit_code": 0, **change}
    with pytest.raises(ValueError):
        build_defect_report(quality, run_id="report-run", attempt=0, artifacts=[])


@pytest.mark.parametrize("change", [
    {"status": []}, {"log": None}, {"findings": None},
    {"findings": [None]}, {"findings": [{}]},
    {"findings": [{"severity": "low", "message": "Invalid severity"}]},
    {"findings": [{"severity": "high", "message": 123}]},
])
def test_malformed_evidence_has_controlled_validation_error(change):
    quality = {"status": "failed", "executed": True, **change}
    with pytest.raises(ValueError):
        build_defect_report(quality, run_id="report-run", attempt=0, artifacts=[])
