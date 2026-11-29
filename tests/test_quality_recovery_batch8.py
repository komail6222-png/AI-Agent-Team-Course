"""Fault injection through Quality transactions and the normal workflow/restart routes."""

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError

from app.db import Event, QualityRecord
from app.schemas import ApprovePlan, RevisePlan
from app.service import Conflict
from conftest import SimulatedSandbox
from tests.test_workflow import approved


def test_quality_event_failure_rolls_back_result_and_blocked_state(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.generate(run_id)
    service.sandbox = SimulatedSandbox(["blocked"])
    before = service.snapshot(project_id)

    def fail_event(mapper, connection, target):
        if target.run_id == run_id and target.message.startswith("Quality result:"):
            raise SQLAlchemyError("Injected Quality Event failure")

    event.listen(Event, "after_insert", fail_event)
    try:
        with pytest.raises(SQLAlchemyError, match="Injected Quality Event"):
            service.test(run_id)
    finally:
        event.remove(Event, "after_insert", fail_event)

    after = service.snapshot(project_id)
    # Entering testing commits before execution; the failed evidence transaction must not block it.
    assert after["state"] == "testing"
    assert after["quality"] == []
    assert after["events"][:-1] == before["events"]
    assert after["events"][-1]["message"] == "Checking generated files in an isolated sandbox."
    assert after["repairs"] == 0
    assert service.test(run_id) == {"outcome": "blocked"}
    assert len(service.snapshot(project_id)["quality"]) == 1


@pytest.mark.parametrize("attempt", [1, 2])
def test_repair_evidence_write_failure_retries_without_consuming_repair(service, attempt):
    service.sandbox = SimulatedSandbox(["failed"])
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.generate(run_id)
    for _ in range(attempt):
        assert service.test(run_id) == {"outcome": "repair"}
        service.generate(run_id)
    before = service.snapshot(project_id)

    def fail_result(mapper, connection, target):
        if target.run_id == run_id and target.attempt == attempt:
            raise SQLAlchemyError("Injected repair evidence failure")

    event.listen(QualityRecord, "after_insert", fail_result)
    try:
        with pytest.raises(SQLAlchemyError, match="Injected repair evidence"):
            service.test(run_id)
    finally:
        event.remove(QualityRecord, "after_insert", fail_result)
    after = service.snapshot(project_id)
    assert after["repairs"] == attempt
    assert after["state"] == "testing"
    assert after["quality"] == before["quality"]
    assert after["events"][:-1] == before["events"]
    assert after["events"][-1]["message"] == "Checking generated files in an isolated sandbox."
    assert after["files"] == before["files"]

    assert service.test(run_id) == {"outcome": "repair" if attempt == 1 else "needs_review"}
    recovered = service.snapshot(project_id)
    assert recovered["repairs"] == attempt
    assert [q["attempt"] for q in recovered["quality"]] == list(range(attempt + 1))
    assert recovered["quality"][:-1] == before["quality"]
    if attempt == 2:
        with pytest.raises(Conflict):
            service.queue(project_id)
        assert recovered["state"] == "needs_review"
        assert not any(f["attempt"] >= 100 for f in recovered["files"])


@pytest.mark.parametrize("route", ["workflow", "restart"])
def test_operational_evidence_failure_requires_review_and_new_approved_plan(service, route):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)

    def fail_result(mapper, connection, target):
        if target.run_id == run_id:
            raise SQLAlchemyError("Injected database failure with private details")

    event.listen(QualityRecord, "after_insert", fail_result)
    try:
        if route == "workflow":
            service.execute(run_id)
        else:
            service.generate(run_id)
            with pytest.raises(SQLAlchemyError):
                service.test(run_id)
    finally:
        event.remove(QualityRecord, "after_insert", fail_result)

    calls = service.sandbox.calls
    service.recover()  # Startup recovery marks interrupted testing; it never replays execution.
    before = service.snapshot(project_id)
    assert before["state"] == "needs_review"
    assert before["quality"] == []
    assert before["repairs"] == 0
    assert "private details" not in before["error"]
    with pytest.raises(Conflict):
        service.queue(project_id)
    service.execute(run_id)
    assert service.sandbox.calls == calls

    sources = before["files"]
    service.revise(project_id, RevisePlan(version=before["plan_version"], feedback="Review the failed evidence checkpoint"))
    new_run = service.snapshot(project_id)["run_id"]
    assert new_run != run_id
    service.make_plan(new_run)
    with pytest.raises(Conflict):
        service.queue(project_id)
    plan = service.snapshot(project_id)
    service.approve(project_id, ApprovePlan(version=plan["plan_version"], digest=plan["plan_digest"],
                                           requirements_approved=True, design_approved=True))
    service.queue(project_id)
    service.execute(new_run)
    assert service.snapshot(project_id)["state"] == "completed"
    with service.sessions() as db:
        assert db.scalar(select(QualityRecord).where(QualityRecord.run_id == run_id)) is None
    # The rejected run's source remains readable and matches its original manifest.
    service.store.archive(run_id, 0, sources)
