import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError

from app.db import QualityRecord
from tests.test_workflow import approved


def test_service_quality_database_failure_rolls_back(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)

    # Generate the initial checkpoint without running the workflow.
    service.generate(run_id)

    engine = service.sessions.kw["bind"]
    table = QualityRecord.__tablename__.upper()

    def fail_insert(conn, cursor, statement, parameters, context, executemany):
        sql = statement.upper()
        if sql.lstrip().startswith("INSERT INTO") and table in sql:
            raise SQLAlchemyError("Simulated QualityRecord write failure")

    event.listen(engine, "before_cursor_execute", fail_insert)
    try:
        with pytest.raises(SQLAlchemyError, match="Simulated QualityRecord"):
            service.test(run_id)
    finally:
        event.remove(engine, "before_cursor_execute", fail_insert)

    with service.sessions() as db:
        records = list(
            db.scalars(
                select(QualityRecord).where(QualityRecord.run_id == run_id)
            )
        )

    assert records == []


def test_service_quality_can_retry_after_database_failure(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.generate(run_id)

    engine = service.sessions.kw["bind"]
    table = QualityRecord.__tablename__.upper()

    def fail_insert(conn, cursor, statement, parameters, context, executemany):
        sql = statement.upper()
        if sql.lstrip().startswith("INSERT INTO") and table in sql:
            raise SQLAlchemyError("Simulated QualityRecord write failure")

    event.listen(engine, "before_cursor_execute", fail_insert)
    try:
        with pytest.raises(SQLAlchemyError):
            service.test(run_id)
    finally:
        event.remove(engine, "before_cursor_execute", fail_insert)

    result = service.test(run_id)

    assert result["outcome"] in {"passed", "repair", "blocked", "needs_review"}

    with service.sessions() as db:
        records = list(
            db.scalars(
                select(QualityRecord).where(QualityRecord.run_id == run_id)
            )
        )

    assert len(records) == 1
    assert records[0].attempt == 0
    assert records[0].result["defect_report"]["run_id"] == run_id



def test_service_rejects_retesting_recorded_quality(service):
    from app.service import Conflict

    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.generate(run_id)

    first = service.test(run_id)
    assert first["outcome"] in {"passed", "repair", "blocked", "needs_review"}

    with service.sessions() as db:
        before = list(
            db.scalars(
                select(QualityRecord).where(QualityRecord.run_id == run_id)
            )
        )

    assert len(before) == 1

    with pytest.raises((Conflict, ValueError)):
        service.test(run_id)

    with service.sessions() as db:
        after = list(
            db.scalars(
                select(QualityRecord).where(QualityRecord.run_id == run_id)
            )
        )

    assert len(after) == 1
    assert after[0].result == before[0].result
