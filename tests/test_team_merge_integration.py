"""Integration of workspace deletion with verified artifacts and retained usage evidence."""
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.db import ProviderCall, Run
from app.main import create_app
from app.service import Conflict, NotFound
from tests.test_workflow import approved


def test_delete_rejects_active_run_then_removes_only_its_artifacts_and_keeps_usage(service):
    unrelated = service.store.root.parent / 'unrelated-audit.txt'
    unrelated.write_text('Preserve this audit', encoding='utf-8')
    with TestClient(create_app(service.settings, service)) as client:
        project = approved(service)
        run, _ = service.queue(project)
        assert client.post(f'/api/projects/{project}/delete', json={}).status_code == 409
        service.execute(run)
        before = service.snapshot(project)
        artifact = next(file for file in before['files'] if file['path'] == 'app.py')
        assert client.get('/api/files/' + artifact['id']).status_code == 200
        response = client.post(f'/api/projects/{project}/delete', json={})
        assert response.status_code == 200 and response.json() == {'deleted': True}
        assert client.get(f'/api/projects/{project}').status_code == 404
        assert client.get('/api/files/' + artifact['id']).status_code == 404
        assert not service.store.directory(run, 0).parent.exists()
        assert all(item['id'] != project for item in service.list_projects())
        with service.sessions() as db:
            assert db.scalar(select(func.count()).select_from(ProviderCall).where(ProviderCall.project_id == project)) == len(before['calls'])
        assert unrelated.read_text(encoding='utf-8') == 'Preserve this audit'


def test_failed_delete_cleanup_can_retry_without_losing_usage_or_touching_other_files(service, monkeypatch):
    project = approved(service)
    run, _ = service.queue(project)
    service.execute(run)
    calls = len(service.snapshot(project)['calls'])
    remove = service.store.remove_run

    def unavailable(_run):
        raise OSError('Injected owned-artifact cleanup failure')

    monkeypatch.setattr(service.store, 'remove_run', unavailable)
    with pytest.raises(Conflict, match='file cleanup failed'):
        service.delete_project(project)
    with pytest.raises(NotFound):
        service.snapshot(project)
    assert service.store.directory(run, 0).parent.exists()
    monkeypatch.setattr(service.store, 'remove_run', remove)
    assert service.delete_project(project) == {'deleted': True}
    assert not service.store.directory(run, 0).parent.exists()
    with service.sessions() as db:
        assert db.get(Run, run) is None
        assert db.scalar(select(func.count()).select_from(ProviderCall).where(ProviderCall.project_id == project)) == calls
