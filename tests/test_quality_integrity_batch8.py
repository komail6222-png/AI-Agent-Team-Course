"""Behavioral checks binding Quality evidence to its source checkpoint."""

import pytest
from sqlalchemy import delete, select

from app.db import Artifact, QualityRecord
from tests.test_workflow import approved


@pytest.mark.parametrize("damage", ["changed", "missing", "extra", "empty_manifest"])
def test_invalid_checkpoint_is_rejected_before_sandbox(service, damage):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.generate(run_id)
    directory = service.store.directory(run_id, 0)
    if damage == "changed":
        (directory / "app.py").write_text("# changed", encoding="utf-8")
    elif damage == "missing":
        (directory / "app.py").unlink()
    elif damage == "extra":
        (directory / "tests/test_extra.py").write_text("# unrecorded", encoding="utf-8")
    else:
        with service.sessions.begin() as db:
            db.execute(delete(Artifact).where(Artifact.run_id == run_id))

    with pytest.raises(ValueError):
        service.test(run_id)
    assert service.sandbox.calls == 0
    with service.sessions() as db:
        assert db.scalar(select(QualityRecord).where(QualityRecord.run_id == run_id)) is None


@pytest.mark.parametrize("damage", ["changed", "extra"])
def test_checkpoint_changed_during_check_cannot_persist_pass(service, monkeypatch, damage):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.generate(run_id)
    check = service.sandbox.check

    def mutate(directory):
        result = check(directory)
        path = directory / ("app.py" if damage == "changed" else "tests/test_extra.py")
        path.write_text("# changed during check", encoding="utf-8")
        return result

    monkeypatch.setattr(service.sandbox, "check", mutate)
    with pytest.raises(ValueError):
        service.test(run_id)
    assert service.sandbox.calls == 1
    snapshot = service.snapshot(project_id)
    assert snapshot["quality"] == []
    assert not any(f["attempt"] >= 100 for f in snapshot["files"])
