import os
from pathlib import Path
import subprocess
import sys

from sqlalchemy import create_engine, inspect
from sqlalchemy import text


def test_migration_creates_fresh_schema_and_downgrades_only_fixture(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + str(tmp_path / "migration.db")
    env["LOCAL_PREVIEW"] = "true"
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    engine = create_engine(env["DATABASE_URL"])
    expected = {
        "projects",
        "project_owners",
        "runs",
        "plans",
        "approvals",
        "events",
        "artifacts",
        "quality_results",
        "provider_calls",
        "users",
        "user_sessions",
    }
    assert expected <= set(inspect(engine).get_table_names())
    engine.dispose()
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "base"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    engine = create_engine(env["DATABASE_URL"])
    assert not expected.intersection(inspect(engine).get_table_names())
    engine.dispose()


def test_project_organization_upgrade_preserves_existing_rows(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + str(tmp_path / "existing-projects.db")
    env["LOCAL_PREVIEW"] = "true"
    root = Path(__file__).resolve().parents[1]
    for revision in ["0002", "head"]:
        result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", revision],
                                cwd=root, env=env, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stderr
        engine = create_engine(env["DATABASE_URL"])
        with engine.begin() as db:
            if revision == "0002":
                db.execute(text("INSERT INTO projects (id,request_key,idea,kind,state,plan_version,created_at) "
                                "VALUES ('preserved','preserved-key','Original idea','cli','needs_review',1,CURRENT_TIMESTAMP)"))
            else:
                row = db.execute(text("SELECT idea,display_name,archived,web_profile FROM projects WHERE id='preserved'")).one()
                assert tuple(row) == ("Original idea", None, 0, 'collection')
                assert db.execute(text("SELECT count(*) FROM project_owners")).scalar_one() == 0
        engine.dispose()
