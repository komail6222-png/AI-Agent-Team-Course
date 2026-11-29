
"""Quality report integrity edge-case regression tests."""

from copy import deepcopy
from hashlib import sha256

from app.quality_reports import build_defect_report


def make_report(
    *,
    log="Quality log",
    artifacts=None,
    findings=None,
    attempt=0,
    known_ids=(),
):
    quality = {
        "status": "failed",
        "executed": True,
        "backend": "docker",
        "exit_code": 1,
        "log": log,
        "findings": findings if findings is not None else [],
    }
    return build_defect_report(
        quality,
        run_id="integrity-run",
        attempt=attempt,
        artifacts=artifacts if artifacts is not None else [],
        known_requirement_ids=known_ids,
    )


def test_31_unicode_log_hash():
    log = "Quality failed: ??????"
    result = make_report(log=log)
    assert result["log_sha256"] == sha256(
        log.encode("utf-8")
    ).hexdigest()


def test_32_empty_log_hash():
    result = make_report(log="")
    assert result["log_sha256"] == sha256(b"").hexdigest()


def test_33_log_whitespace_changes_hash():
    assert make_report(log="error")["log_sha256"] != (
        make_report(log="error ")["log_sha256"]
    )


def test_34_empty_artifact_collection():
    assert make_report(artifacts=[])["artifacts"] == []


def test_35_artifact_inputs_are_not_modified():
    artifacts = [
        {"path": "b.py", "sha256": "b" * 64},
        {"path": "a.py", "sha256": "a" * 64},
    ]
    original = deepcopy(artifacts)
    make_report(artifacts=artifacts)
    assert artifacts == original


def test_36_duplicate_artifact_is_removed():
    artifact = {"path": "main.py", "sha256": "a" * 64}
    result = make_report(artifacts=[artifact, artifact])
    assert len(result["artifacts"]) == 1


def test_37_same_path_different_hash_is_retained():
    result = make_report(artifacts=[
        {"path": "main.py", "sha256": "a" * 64},
        {"path": "main.py", "sha256": "b" * 64},
    ])
    assert len(result["artifacts"]) == 2


def test_38_artifact_order_does_not_depend_on_input():
    artifacts = [
        {"path": "z.py", "sha256": "z" * 64},
        {"path": "a.py", "sha256": "a" * 64},
    ]
    first = make_report(artifacts=artifacts)
    second = make_report(artifacts=list(reversed(artifacts)))
    assert first["artifacts"] == second["artifacts"]


def test_39_report_attempt_is_isolated():
    first = make_report(attempt=0)
    second = make_report(attempt=2)
    assert first["attempt"] == 0
    assert second["attempt"] == 2
    assert first is not second


def test_40_unknown_requirement_is_not_linked():
    finding = {
        "severity": "high",
        "message": "Failure",
        "requirement_ids": ["REQ-99"],
        "requirement_evidence": {"REQ-99": "Observed"},
    }
    result = make_report(
        findings=[finding],
        known_ids=["REQ-01"],
    )
    assert result["findings"][0]["requirement_ids"] == []
