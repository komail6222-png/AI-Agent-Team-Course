import io
import zipfile

import pytest
from sqlalchemy import select

from app.db import Approval, Project, Run
from app.providers import MockProvider
from app.schemas import ApprovePlan, CreateProject, QualityResult, RevisePlan, assert_transition, Finding
from app.service import Conflict
from conftest import SimulatedSandbox


def planned(service):
    project_id, created = service.create(
        CreateProject(idea="Build a task tracker for students", kind="cli", request_key="test-request-123")
    )
    assert created
    run_id = service.snapshot(project_id)["run_id"]
    service.make_plan(run_id)
    return project_id


def approved(service):
    project_id = planned(service)
    p = service.snapshot(project_id)
    service.approve(
        project_id,
        ApprovePlan(
            version=p["plan_version"],
            digest=p["plan_digest"],
            requirements_approved=True,
            design_approved=True,
        ),
    )
    return project_id


def test_transitions_reject_skipping_approval_or_testing():
    for before, after in [("planning", "generating"), ("generating", "completed"), ("blocked", "completed")]:
        with pytest.raises(ValueError):
            assert_transition(before, after)


def test_documentation_recovery_preserves_source_and_is_bounded(service):
    from app.db import Artifact, QualityRecord
    project_id = approved(service)
    service.queue(project_id)
    service.execute(service.snapshot(project_id)["run_id"])
    run_id = service.snapshot(project_id)["run_id"]
    with service.sessions.begin() as db:
        from sqlalchemy import delete
        db.execute(delete(Artifact).where(Artifact.run_id == run_id, Artifact.attempt >= 100))
        db.get(Run, run_id).state = db.get(Project, project_id).state = "needs_review"
        quality = db.scalar(select(QualityRecord).where(QualityRecord.run_id == run_id))
        quality.result = {**quality.result, "executed": False}
    with pytest.raises(Conflict, match="Executed passing"):
        service.queue_documentation(project_id)
    with service.sessions.begin() as db:
        quality = db.scalar(select(QualityRecord).where(QualityRecord.run_id == run_id))
        quality.result = {**quality.result, "executed": True}
    before = service.snapshot(project_id)["files"]
    for _ in range(2):
        assert service.queue_documentation(project_id) == run_id
        assert service.snapshot(project_id)["files"] == before
        with service.sessions.begin() as db:
            db.get(Run, run_id).state = db.get(Project, project_id).state = "needs_review"
    with pytest.raises(Conflict, match="Two documentation"):
        service.queue_documentation(project_id)


def test_documentation_recovery_completes_without_regeneration(service, monkeypatch):
    from app.providers import ProviderError
    project_id = approved(service)
    original = service.quality.document
    def fail(*args, **kwargs):
        raise ProviderError("Documentation completion limit reached")
    monkeypatch.setattr(service.quality, "document", fail)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    before = service.snapshot(project_id)
    assert before["state"] == "needs_review"
    monkeypatch.setattr(service.quality, "document", original)
    service.queue_documentation(project_id)
    service._job(run_id, False, documentation=True)
    after = service.snapshot(project_id)
    assert after["state"] == "completed"
    assert after["repairs"] == before["repairs"]
    assert [f for f in after["files"] if f["attempt"] < 100] == before["files"]


def test_download_uses_latest_immutable_guide_checkpoint(service):
    from app.db import Artifact
    from app.schemas import SourceFile
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    original = service.store.read(run_id, 100, 'USER_GUIDE.md')
    records = service.store.write(run_id, 101, [SourceFile(path='USER_GUIDE.md',content='Reviewed guide')])
    with service.sessions.begin() as db:
        db.add_all([Artifact(run_id=run_id,attempt=101,**r) for r in records])
    with zipfile.ZipFile(io.BytesIO(service.download(project_id))) as archive:
        assert archive.read('USER_GUIDE.md').decode() == 'Reviewed guide'
    assert service.store.read(run_id, 100, 'USER_GUIDE.md') == original


def test_guides_recheck_source_integrity_before_any_model_call(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    with service.sessions.begin() as db:
        db.get(Run, run_id).state = db.get(Project, project_id).state = 'testing'
    path = service.store.directory(run_id, 0) / 'app.py'
    path.write_text('modified after tests', encoding='utf-8')
    before = service.snapshot(project_id)['calls']
    with pytest.raises(ValueError, match='integrity'):
        service.document(run_id)
    assert service.snapshot(project_id)['calls'] == before


def test_create_is_persisted_and_idempotent(service):
    request = CreateProject(idea="Build a task tracker", kind="cli", request_key="idempotent-123")
    project_id, created = service.create(request)
    assert created
    assert service.create(request) == (project_id, False)
    with service.sessions() as db:
        assert len(list(db.scalars(select(Run)))) == 1
        assert db.get(Project, project_id).idea == request.idea
    with pytest.raises(Conflict):
        service.create(request.model_copy(update={"idea": "A different software project"}))


def test_build_requires_explicit_both_stage_approval(service):
    project_id = planned(service)
    p = service.snapshot(project_id)
    with pytest.raises(Conflict):
        service.queue(project_id)
    with pytest.raises(Conflict):
        service.approve(
            project_id,
            ApprovePlan(
                version=1, digest=p["plan_digest"], requirements_approved=True, design_approved=False
            ),
        )
    assert not service.snapshot(project_id)["files"]


def test_revision_invalidates_approval_and_rejects_stale_request(service):
    project_id = approved(service)
    old = service.snapshot(project_id)
    run_id = service.revise(project_id, RevisePlan(version=1, feedback="Clarify persistent task storage"))
    service.make_plan(run_id)
    new = service.snapshot(project_id)
    assert new["plan_version"] == 2 and not new["approved"]
    assert new["plan_digest"] != old["plan_digest"]
    assert new["runs"][0]["state"] == "superseded"
    with service.sessions() as db:
        assert len(list(db.scalars(select(Approval)))) == 2  # audit retained
    with pytest.raises(Conflict):
        service.queue(project_id)
    with pytest.raises(Conflict):
        service.approve(
            project_id,
            ApprovePlan(
                version=1, digest=old["plan_digest"], requirements_approved=True, design_approved=True
            ),
        )


@pytest.mark.parametrize(
    "results,expected,repairs",
    [
        (["passed"], "completed", 0),
        (["failed", "passed"], "completed", 1),
        (["failed", "failed", "passed"], "completed", 2),
        (["failed"], "needs_review", 2),
        (["blocked"], "blocked", 0),
    ],
)
def test_bounded_repairs_and_honest_results(service, results, expected, repairs):
    service.sandbox = SimulatedSandbox(results)
    project_id = approved(service)
    run_id, queued = service.queue(project_id)
    assert queued
    service.execute(run_id)
    p = service.snapshot(project_id)
    assert p["state"] == expected, p["error"]
    assert p["repairs"] == repairs
    assert service.sandbox.calls == (1 if expected == "blocked" else repairs + 1)
    has_guides = any(f["path"] == "USER_GUIDE.md" for f in p["files"])
    assert has_guides == (expected == "completed")
    if expected == "needs_review":
        with pytest.raises(Conflict):
            service.queue(project_id)


def test_complete_mock_controller_journey_and_archive(service):
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    assert service.queue(project_id) == (run_id, False)
    service.execute(run_id)
    p = service.snapshot(project_id)
    assert p["state"] == "completed"
    assert all(c["provider"] == "mock" for c in p["calls"])
    with zipfile.ZipFile(io.BytesIO(service.download(project_id))) as archive:
        assert {
            "app.py",
            "tests/test_app.py",
            "USER_GUIDE.md",
            "QUALITY.json",
            "WORKFLOW_STATUS.json",
        } <= set(archive.namelist())
        assert b"test-double" in archive.read("QUALITY.json")
    service.execute(run_id)  # duplicate worker dispatch cannot regenerate
    assert service.sandbox.calls == 1


def test_blocked_checks_resume_same_checkpoint(service):
    service.sandbox = SimulatedSandbox(["blocked", "passed"])
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    original = service.snapshot(project_id)["files"]
    assert service.queue(project_id) == (run_id, True)
    service.execute(run_id)
    p = service.snapshot(project_id)
    assert p["state"] == "completed" and p["repairs"] == 0
    assert p["files"][: len(original)] == original


class InvalidProvider(MockProvider):
    def complete(self, stage, schema, context, system):
        return {"unexpected": "unvalidated output"}, 0


def test_invalid_provider_output_is_recorded_and_not_used(service):
    service.provider = InvalidProvider()
    project_id, _ = service.create(
        CreateProject(idea="Build a task tracker", kind="cli", request_key="invalid-output")
    )
    service.make_plan(service.snapshot(project_id)["run_id"])
    p = service.snapshot(project_id)
    assert p["state"] == "needs_review" and p["plan"] is None
    assert p["calls"][0]["outcome"] == "failed"
    assert not p["files"]


def test_interrupted_execution_stops_without_replay(service):
    project_id = approved(service)
    service.queue(project_id)
    service.recover()
    p = service.snapshot(project_id)
    assert p["state"] == "needs_review" and "Interrupted" in p["error"]
    with pytest.raises(Conflict):
        service.queue(project_id)


def test_cannot_claim_quality_success_without_execution():
    with pytest.raises(ValueError):
        QualityResult(status="passed", executed=False, exit_code=0)


def test_live_budget_disabled_makes_no_network_call(service):
    service.provider.name = "openai"
    service.settings.openai_api_key = "test-only-placeholder"
    project_id, _ = service.create(
        CreateProject(idea="Build a task tracker", kind="cli", request_key="budget-disabled")
    )
    service.make_plan(service.snapshot(project_id)["run_id"])
    p = service.snapshot(project_id)
    assert p["state"] == "needs_review" and "budget" in p["error"]
    assert p["calls"] == []


def test_provider_mode_cannot_change_inside_approved_run(service):
    project_id = approved(service)
    service.provider = MockProvider()
    service.provider.name = "openai"
    with pytest.raises(Conflict, match="Provider mode changed"):
        service.queue(project_id)


def test_concurrent_create_and_build_requests_cannot_duplicate_run(service):
    from concurrent.futures import ThreadPoolExecutor

    request = CreateProject(idea="Build a task tracker", kind="cli", request_key="concurrent-123")
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: service.create(request), range(8)))
    assert len({r[0] for r in results}) == 1 and sum(r[1] for r in results) == 1
    project_id = results[0][0]
    p = service.snapshot(project_id)
    service.make_plan(p["run_id"])
    p = service.snapshot(project_id)
    service.approve(
        project_id,
        ApprovePlan(version=1, digest=p["plan_digest"], requirements_approved=True, design_approved=True),
    )
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: service.queue(project_id), range(8)))
    assert len({r[0] for r in results}) == 1 and sum(r[1] for r in results) == 1


def test_invalid_generated_path_stops_before_sandbox_execution(service):
    class UnsafeProvider(MockProvider):
        def complete(self, stage, schema, context, system):
            value, tokens = super().complete(stage, schema, context, system)
            if stage == "development":
                value["files"][0]["path"] = "../escape.py"
            return value, tokens

    service.provider = UnsafeProvider()
    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    p = service.snapshot(project_id)
    assert p["state"] == "needs_review" and not p["files"]
    assert service.sandbox.calls == 0

@pytest.mark.parametrize(
    "exit_code,findings",
    [
        (1, []),
        (0, [Finding(severity="high", message="Critical acceptance test failed")]),
        (0, [Finding(severity="critical", message="Unsafe generated source")]),
    ],
)
def test_quality_rejects_false_success(exit_code, findings):
    with pytest.raises(ValueError):
        QualityResult(
            status="passed",
            executed=True,
            exit_code=exit_code,
            findings=findings,
        )




def test_quality_record_contains_defect_report(service):
    from app.db import QualityRecord

    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)

    with service.sessions() as db:
        records = list(
            db.scalars(
                select(QualityRecord)
                .where(QualityRecord.run_id == run_id)
                .order_by(QualityRecord.attempt)
            )
        )

    assert records
    for record in records:
        report = record.result["defect_report"]
        assert report["run_id"] == run_id
        assert report["attempt"] == record.attempt
        assert report["status"] == record.result["status"]
        assert report["executed"] == record.result["executed"]




def test_quality_report_matches_tested_artifacts(service):
    from app.db import Artifact, QualityRecord

    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)

    with service.sessions() as db:
        records = list(
            db.scalars(
                select(QualityRecord).where(QualityRecord.run_id == run_id)
            )
        )

        assert records

        for record in records:
            artifacts = list(
                db.scalars(
                    select(Artifact).where(
                        Artifact.run_id == run_id,
                        Artifact.attempt == record.attempt,
                    )
                )
            )

            expected = sorted(
                [
                    {"path": item.path, "sha256": item.sha256}
                    for item in artifacts
                ],
                key=lambda item: item["path"],
            )

            report = record.result["defect_report"]
            assert report["artifacts"] == expected


def test_repair_receives_quality_defect_report(service, monkeypatch):
    """Development receives persisted Quality evidence during repair."""
    from app.db import QualityRecord

    captured = []
    original = service.development.execute

    def capture(call, context):
        if context["repair_attempt"] > 0:
            captured.append(context["quality"])
        return original(call, context)

    monkeypatch.setattr(service.development, "execute", capture)

    service.sandbox = SimulatedSandbox(["failed", "passed"])

    project_id = approved(service)
    run_id, _ = service.queue(project_id)

    service.execute(run_id)

    final = service.snapshot(project_id)

    assert final["state"] == "completed"
    assert final["repairs"] == 1

    assert len(captured) == 1

    feedback = captured[0]

    assert feedback["status"] == "failed"
    assert "defect_report" in feedback
    assert feedback["defect_report"]["status"] == "failed"
    assert feedback["defect_report"]["attempt"] == 0

    with service.sessions() as db:
        records = list(
            db.scalars(
                select(QualityRecord)
                .where(QualityRecord.run_id == run_id)
                .order_by(QualityRecord.attempt)
            )
        )

    assert len(records) == 2
    assert records[0].result["status"] == "failed"
    assert records[1].result["status"] == "passed"
