import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError

from app.db import Project, QualityRecord, Run
from tests.test_workflow import planned


def test_quality_record_database_failure_rolls_back(service):
    """A failed QualityRecord INSERT must not leave a partial record."""

    project = planned(service)
    run_id = service.snapshot(project)['run_id']
    original = service.sessions

    with original() as db:
        before = db.scalars(select(QualityRecord)).all()
        initial_count = len(before)

    engine = original.kw["bind"]

    def fail_quality_insert(conn, cursor, statement, parameters, context, executemany):
        if (
            statement.lstrip().upper().startswith("INSERT INTO")
            and QualityRecord.__tablename__.upper() in statement.upper()
        ):
            raise SQLAlchemyError("Simulated QualityRecord database failure")

    event.listen(engine, "before_cursor_execute", fail_quality_insert)

    try:
        with pytest.raises(SQLAlchemyError, match="Simulated QualityRecord database failure"):
            with original.begin() as db:
                db.add(
                    QualityRecord(
                        run_id=run_id,
                        attempt=0,
                        result={"status": "failed", "executed": True},
                    )
                )
    finally:
        event.remove(engine, "before_cursor_execute", fail_quality_insert)

    with original() as db:
        after = db.scalars(select(QualityRecord)).all()
        assert len(after) == initial_count


def test_quality_record_failed_transaction_does_not_persist(service):
    """A rolled-back QualityRecord transaction must leave no evidence."""
    with service.sessions.begin() as db:
        project = Project(request_key="interrupted-test", idea="Rollback test", kind="cli")
        db.add(project)
        db.flush()
        run = Run(project_id=project.id, plan_version=1, provider="mock")
        db.add(run)
        db.flush()
        run_id = run.id


    with pytest.raises(RuntimeError, match="Simulated transaction interruption"):
        with service.sessions.begin() as db:
            db.add(
                QualityRecord(
                    run_id=run_id,
                    attempt=0,
                    result={"status": "passed", "executed": True},
                )
            )
            db.flush()
            raise RuntimeError("Simulated transaction interruption")

    with service.sessions() as db:
        record = db.scalar(
            select(QualityRecord).where(
                QualityRecord.run_id == run_id
            )
        )
        assert record is None
