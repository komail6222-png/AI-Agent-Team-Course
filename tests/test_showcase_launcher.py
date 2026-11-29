"""Showcase isolation and failure handling; no generated execution and no model/network requests."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from scripts import showcase_fixtures as showcase


@pytest.fixture
def showcase_root(tmp_path, monkeypatch):
    monkeypatch.setattr(showcase, 'ROOT', tmp_path)
    monkeypatch.setattr(showcase, 'FOLDER', tmp_path / '.local' / 'showcase')
    monkeypatch.chdir(tmp_path)
    return showcase.FOLDER


def test_showcase_does_not_inherit_live_provider_secrets_limits_or_main_database(showcase_root, monkeypatch):
    for key, value in {'PROVIDER':'openai','OPENAI_API_KEY':'placeholder-only','LOCAL_CALL_LIMIT':'999',
                       'LIVE_CALL_LIMIT':'999','DOCKER_BACKEND':'wsl'}.items():
        monkeypatch.setenv(key, value)
    folder = showcase_root / uuid4().hex
    settings = showcase.showcase_settings(folder)
    assert settings.provider == 'mock' and settings.openai_api_key == ''
    assert settings.live_call_limit == settings.local_call_limit == 0
    assert settings.database_url == 'sqlite:///' + str(folder / 'workspace.db')
    assert settings.live_control_path == folder / 'control.json'
    assert settings.artifact_root == folder / 'artifacts' and settings.docker_backend == 'wsl'


@pytest.mark.parametrize('path', ['../../main', 'existing-workspace', ''])
def test_showcase_rejects_non_owned_paths(showcase_root, path):
    with pytest.raises(SystemExit, match='Invalid showcase workspace'):
        showcase.owned_workspace(showcase_root / path)


def test_repeat_builds_retain_previous_workspaces(showcase_root, monkeypatch):
    previous = showcase_root / uuid4().hex
    previous.mkdir(parents=True)
    (previous / 'keep.txt').write_text('previous trial evidence', encoding='utf-8')
    monkeypatch.setattr(showcase.sys, 'path', list(showcase.sys.path))
    monkeypatch.setattr(showcase, 'build_workspace', lambda settings: settings)
    import app.runtime
    monkeypatch.setattr(app.runtime, 'RuntimeKeeper', lambda settings: SimpleNamespace(start=lambda:None, close=lambda:None))
    first, second = showcase.build(), showcase.build()
    assert first.artifact_root != second.artifact_root
    assert (previous / 'keep.txt').read_text(encoding='utf-8') == 'previous trial evidence'


def test_preview_port_conflict_is_found_before_building_or_stopping_anything(monkeypatch):
    ports = []
    class Probe:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def connect_ex(self, address):
            ports.append(address[1])
            return 0 if address[1] == 8002 else 1
    monkeypatch.setattr(showcase.socket, 'socket', Probe)
    with pytest.raises(SystemExit, match='8002 is in use'):
        showcase.require_ports_free()
    assert ports == [8000,8002]


def test_startup_timeout_terminates_only_its_owned_child(showcase_root, monkeypatch):
    settings = showcase.showcase_settings(showcase_root / uuid4().hex)
    calls = []
    child = SimpleNamespace(poll=lambda:None, terminate=lambda:calls.append('terminated'),
                            wait=lambda timeout:calls.append(('wait',timeout)))
    monkeypatch.setattr(showcase, 'require_ports_free', lambda:None)
    monkeypatch.setattr(showcase.subprocess, 'Popen', lambda *args, **kwargs:child)
    def fail(*args):
        raise SystemExit('Not ready')
    monkeypatch.setattr(showcase, 'wait_ready', fail)
    monkeypatch.setattr(showcase.webbrowser, 'open', lambda url:pytest.fail('Must not open before readiness'))
    with pytest.raises(SystemExit, match='Not ready'):
        showcase.serve(settings, True)
    assert calls == ['terminated',('wait',10)]


def test_unlabelled_workspace_cannot_start_as_showcase(showcase_root, monkeypatch):
    folder = showcase_root / uuid4().hex
    folder.mkdir(parents=True)
    (folder / 'showcase.json').write_text('{}', encoding='utf-8')
    monkeypatch.setenv('AI_AGENT_SHOWCASE_WORKSPACE', str(folder))
    with pytest.raises(SystemExit, match='completed engineering fixture'):
        showcase.create_showcase_app()
