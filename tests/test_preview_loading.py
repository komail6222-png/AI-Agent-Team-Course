"""Verified static documents do not contend for Docker; backend requests remain serial and bounded."""
from hashlib import sha256
import io
import json

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.preview import PreviewError, PreviewManager
from app.preview_gateway import gateway_app


def test_interactive_root_uses_verified_html_even_while_backend_is_busy(tmp_path, monkeypatch):
    folder = tmp_path / 'static'
    folder.mkdir()
    content = b'<!doctype html><h1>Verified document</h1>'
    (folder / 'index.html').write_bytes(content)
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(tmp_path, True, {'static/index.html':sha256(content).hexdigest()})
    monkeypatch.setattr(manager, 'render', lambda *args:pytest.fail('Static root must never execute Python'))
    manager.worker.acquire()
    try:
        with TestClient(gateway_app(manager)) as client:
            response = client.get(f'/sessions/{key}/view/')
            assert response.status_code == 200 and response.content == content
            assert "script-src 'self'" in response.headers['content-security-policy']
            (folder / 'index.html').write_bytes(b'<h1>Tampered</h1>')
            assert client.get(f'/sessions/{key}/view/').status_code == 409
            manager.close(key)
            assert client.get(f'/sessions/{key}/view/').status_code == 409
    finally:
        manager.worker.release()


def test_preview_queue_is_bounded_and_does_not_start_a_second_container(monkeypatch, tmp_path):
    manager = PreviewManager(Settings(_env_file=None))
    timeouts = []
    class Busy:
        def acquire(self, *, timeout):
            timeouts.append(timeout)
            return False
    manager.worker = Busy()
    monkeypatch.setattr(manager.sandbox, 'readiness', lambda:pytest.fail('No concurrent Docker request'))
    with pytest.raises(PreviewError, match='Another isolated preview request'):
        manager.render(manager.create(tmp_path), 'GET', '/')
    assert timeouts == [30]


def test_noninteractive_sessions_cannot_gain_script_enabled_static_documents(tmp_path):
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(tmp_path)
    with TestClient(gateway_app(manager)) as client:
        assert client.get(f'/sessions/{key}/view/').status_code == 409


def test_missing_tested_asset_returns_a_recovery_message(tmp_path):
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(tmp_path, True, {'static/index.html': sha256(b'<h1>Verified</h1>').hexdigest()})
    with TestClient(gateway_app(manager)) as client:
        response = client.get(f'/sessions/{key}/view/')
        assert response.status_code == 409
        assert 'Restore the checkpoint' in response.json()['detail']
        assert response.headers['cache-control'] == 'no-store'


def test_closed_session_does_not_run_docker_cleanup(tmp_path, monkeypatch):
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(tmp_path)
    manager.close(key)
    monkeypatch.setattr('app.sandbox.subprocess.run', lambda *args, **kwargs: pytest.fail('No container was started'))
    with pytest.raises(PreviewError, match='Preview expired or exhausted'):
        manager.render(key, 'GET', '/')


@pytest.mark.parametrize('interactive', [False, True])
def test_changed_backend_is_refused_before_starting_docker(tmp_path, monkeypatch, interactive):
    source = tmp_path / 'source'
    source.mkdir()
    original = b'# Tested source\n'
    backend = source / 'app.py'
    backend.write_bytes(original)
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(source, interactive, {'app.py': sha256(original).hexdigest()})
    backend.write_bytes(b'# Changed after preview creation\n')
    monkeypatch.setattr(manager.sandbox, 'readiness', lambda: pytest.fail('Modified source must not reach Docker'))
    with pytest.raises(PreviewError, match='Restore the checkpoint'):
        manager.render(key, 'GET', '/api/state', interactive=interactive)
    assert list(tmp_path.iterdir()) == [source]


def test_docker_receives_only_verified_checkpoint_files(tmp_path, monkeypatch):
    source = tmp_path / 'source'
    source.mkdir()
    original = b'# Tested source\n'
    (source / 'app.py').write_bytes(original)
    (source / 'unregistered.py').write_text('# Not in the tested manifest', encoding='utf-8')
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(source, manifest={'app.py': sha256(original).hexdigest()})
    monkeypatch.setattr(manager.sandbox, 'readiness', lambda: (True, 'Test fixture'))
    mounted = []

    def inspect_mount(directory, name):
        mounted.append(directory)
        assert directory != source
        assert directory.stat().st_mode == source.stat().st_mode
        assert sorted(path.name for path in directory.iterdir()) == ['app.py']
        assert (directory / 'app.py').read_bytes() == original
        raise PreviewError('Stopped before launching Docker')

    monkeypatch.setattr(manager.sandbox, 'command', inspect_mount)
    with pytest.raises(PreviewError, match='Stopped before launching Docker'):
        manager.render(key, 'GET', '/')
    assert len(mounted) == 1 and not mounted[0].exists()
    assert (source / 'unregistered.py').is_file()


def test_invalid_preview_response_does_not_replace_session_data(tmp_path, monkeypatch):
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(tmp_path, interactive=True)
    prior = {'state.json': '{"count":1}'}
    manager.sessions[key]['data'] = prior
    response = {'status': 200, 'body': '', 'headers': [[None, 'invalid']], 'data': {'state.json': '{"count":2}'}}

    class CompletedProcessWithInvalidHeaders:
        stdin = io.BytesIO()
        stdout = io.BytesIO(json.dumps(response).encode())

        def wait(self, timeout):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(manager.sandbox, 'readiness', lambda: (True, 'Test fixture'))
    monkeypatch.setattr('app.sandbox.subprocess.Popen', lambda *args, **kwargs: CompletedProcessWithInvalidHeaders())
    monkeypatch.setattr('app.sandbox.subprocess.run', lambda *args, **kwargs: None)
    with pytest.raises(PreviewError, match='Invalid preview response headers'):
        manager.render(key, 'POST', '/api/records', interactive=True)
    assert manager.sessions[key]['data'] == prior


def test_bodyless_post_actions_work_without_accepting_untyped_payloads(tmp_path, monkeypatch):
    manager = PreviewManager(Settings(_env_file=None))
    calls = []
    def render(*args):
        calls.append(args)
        return 200, 'application/json', b'{"score":0}', None
    monkeypatch.setattr(manager, 'render', render)
    with TestClient(gateway_app(manager)) as client:
        path = '/sessions/fixture/view/api/restart'
        origin = {'Origin':'http://127.0.0.1:8002'}
        assert client.post(path, headers=origin).status_code == 200
        assert calls[-1][1:3] == ('POST','api/restart') and calls[-1][4] == ''
        assert client.post(path, headers=origin, content=b'untyped data').status_code == 415
        assert client.post(path, headers=origin, json={}).status_code == 415
        assert client.post(path, content=b'').status_code == 403  # Origin checks remain mandatory.
        assert len(calls) == 1
