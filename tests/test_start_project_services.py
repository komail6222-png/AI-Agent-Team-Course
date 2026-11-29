from contextlib import nullcontext
import subprocess
from types import SimpleNamespace

import httpx
import pytest

from scripts import start_project
from scripts.start_project import start_service


@pytest.mark.parametrize('failure', ['timeout', 'missing', 'exit'])
def test_startup_errors_identify_service_without_leaking_child_output(monkeypatch, capsys, failure):
    def run(command, **options):
        assert options['timeout'] == 60 and options['capture_output']
        if failure == 'timeout':
            raise subprocess.TimeoutExpired(command, 60, output=b'private child output')
        if failure == 'missing':
            raise OSError('private executable path')
        return SimpleNamespace(returncode=1, stdout=b'private child output')
    monkeypatch.setattr(subprocess, 'run', run)
    with pytest.raises(SystemExit) as error:
        start_service('MySQL', ['not-executed'], '.')
    assert 'MySQL' in str(error.value) and 'preserved' in str(error.value)
    assert 'private' not in str(error.value) + capsys.readouterr().out


def test_success_reports_command_completion_without_claiming_service_health(monkeypatch, capsys):
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=0))
    start_service('Local Ollama', ['not-executed'], '.')
    assert 'startup command completed' in capsys.readouterr().out


@pytest.mark.parametrize(('provider', 'database', 'message'), [
    ('mock', 'MySQL', None),
    ('mock', 'SQLite local preview', 'running a different workspace'),
    ('ollama', 'MySQL', 'running a different workspace'),
    (None, None, 'unrecognized or unavailable service'),
])
def test_normal_start_only_reuses_listener_with_matching_provider_and_storage(monkeypatch, capsys, provider, database, message):
    def respond(request):
        assert request.url.path == '/api/meta'
        payload = {'provider': provider, 'database': database, 'repair_limit': 2, 'sandbox_ready': True} if provider else []
        return httpx.Response(200, json=payload)

    listener = SimpleNamespace(connect_ex=lambda address: 0)
    monkeypatch.setattr(start_project, 'socket', SimpleNamespace(socket=lambda: nullcontext(listener)))
    monkeypatch.setattr(start_project, 'Settings', lambda: SimpleNamespace(provider='mock', local_preview=False))
    monkeypatch.setattr(start_project.sys, 'argv', ['start_project'])
    monkeypatch.setattr(start_project, 'RuntimeKeeper', lambda *_: pytest.fail('Existing listener must be left alone'))
    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(start_project.httpx, 'Client', lambda **kwargs: client)

    if message is None:
        start_project.main()
        assert 'Workspace already running' in capsys.readouterr().out
    else:
        with pytest.raises(SystemExit, match=message):
            start_project.main()
