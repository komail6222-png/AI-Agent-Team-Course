from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from time import sleep

import pytest

from app.artifacts import ArtifactStore, safe_path, validate_code
from app.db import uid
from app.schemas import CodeOutput, SourceFile


@pytest.mark.parametrize(
    "path",
    [
        "../escape.py",
        "/tmp/run.py",
        "C:/run.py",
        "tests\\run.py",
        ".env",
        "a/../../x.py",
        "a//x.py",
        "a/./x.py",
        "secrets/key.txt",
        "NUL.py",
        "app.exe",
        ".git/config",
        "foo\x00.py",
        "test./file.py",
    ],
)
def test_untrusted_paths_are_rejected(path):
    with pytest.raises(ValueError):
        safe_path(path)


def test_missing_tests_or_requirement_trace_is_rejected():
    code = CodeOutput(
        files=[SourceFile(path="app.py", content="pass"), SourceFile(path="notes.txt", content="hello")],
        requirement_ids=["REQ-01"],
    )
    with pytest.raises(ValueError):
        validate_code(code, {"REQ-01"})


def test_duplicate_case_insensitive_paths_are_rejected():
    code = CodeOutput(
        files=[
            SourceFile(path="app.py", content="pass"),
            SourceFile(path="APP.py", content="pass"),
            SourceFile(path="tests/test_app.py", content="pass"),
        ],
        requirement_ids=["REQ-01"],
    )
    with pytest.raises(ValueError):
        validate_code(code, {"REQ-01"})


def test_integrity_violation_blocks_download(service):
    from test_workflow import approved

    project_id = approved(service)
    run_id, _ = service.queue(project_id)
    service.execute(run_id)
    (service.store.directory(run_id, 0) / "app.py").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="integrity"):
        service.download(project_id)
    from fastapi.testclient import TestClient
    from app.main import create_app
    with TestClient(create_app(service.settings, service)) as client:
        response = client.get(f'/api/projects/{project_id}/download')
        assert response.status_code == 409
        assert 'Restore the checkpoint' in response.json()['detail']


def test_archive_preserves_exact_line_endings(service):
    from io import BytesIO
    from zipfile import ZipFile

    run_id = uid()
    records = service.store.write(run_id, 0, [SourceFile(path="app.py", content="first\r\nsecond\n")])
    with ZipFile(BytesIO(service.store.archive(run_id, 0, records))) as archive:
        assert archive.read("app.py") == b"first\r\nsecond\n"


@pytest.mark.parametrize(('paths', 'message'), [
    (('APP.PY/readme.md',), 'file and a directory'),
    (('docs/intro.md', 'Docs/usage.md'), 'consistent case'),
])
def test_nonportable_checkpoint_paths_are_rejected_before_writing(tmp_path, paths, message):
    store = ArtifactStore(tmp_path / 'artifacts')
    run = uid()
    code = CodeOutput(files=[SourceFile(path=path, content='pass')
                             for path in ('app.py', 'tests/test_app.py', *paths)], requirement_ids=['REQ-01'])
    with pytest.raises(ValueError, match=message):
        validate_code(code, {'REQ-01'})
    with pytest.raises(ValueError, match=message):
        store.write(run, 0, code.files)
    assert not store.directory(run, 0).exists()


def test_failed_checkpoint_write_can_be_retried_with_no_partial_files(tmp_path, monkeypatch):
    store = ArtifactStore(tmp_path / 'artifacts')
    run = uid()
    files = [SourceFile(path='app.py', content='first file'), SourceFile(path='tests/test_app.py', content='second file')]
    write_bytes = Path.write_bytes

    def fail_second_write(path, data):
        if path.name == 'test_app.py':
            raise OSError('Simulated write failure')
        return write_bytes(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'write_bytes', fail_second_write)
        with pytest.raises(OSError, match='Simulated write failure'):
            store.write(run, 0, files)
    target = store.directory(run, 0)
    assert not target.exists()
    assert not list(target.parent.iterdir())
    records = store.write(run, 0, files)
    assert len(records) == 2
    assert target.stat().st_mode == target.parent.stat().st_mode
    assert store.read(run, 0, 'tests/test_app.py', expected_sha256=records[1]['sha256']) == 'second file'


def test_only_one_concurrent_write_publishes_the_checkpoint(tmp_path, monkeypatch):
    store = ArtifactStore(tmp_path / 'artifacts')
    run = uid()
    checkpoint = store.directory(run, 0)
    checkpoint.parent.mkdir()
    barrier = Barrier(2, timeout=10)
    write_bytes = Path.write_bytes

    def concurrent_write(path, data):
        barrier.wait()
        return write_bytes(path, data)

    monkeypatch.setattr(Path, 'write_bytes', concurrent_write)

    def publish(content):
        try:
            store.write(run, 0, [SourceFile(path='app.py', content=content)])
        except ValueError as error:
            assert 'Immutable artifact checkpoint already exists' in str(error)
            return None
        return content

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(publish, ('first', 'second')))
    assert sum(result is None for result in results) == 1
    assert store.read(run, 0, 'app.py') == next(result for result in results if result)
    assert [path for path in checkpoint.parent.iterdir() if path.name.isdecimal()] == [checkpoint]


def test_checkpoint_publish_retries_brief_windows_scanner_locks(tmp_path, monkeypatch):
    store = ArtifactStore(tmp_path / 'artifacts')
    run = uid()
    target = store.directory(run, 0)
    delays = []
    rename = Path.rename

    def transient_lock(path, destination):
        assert destination == target and not target.exists()
        if len(delays) < 2:
            error = PermissionError('Simulated sharing lock')
            error.winerror = 5
            raise error
        return rename(path, destination)

    def wait(delay):
        delays.append(delay)
        sleep(delay)

    monkeypatch.setattr(Path, 'rename', transient_lock)
    monkeypatch.setattr('app.artifacts.sleep', wait)
    store.write(run, 0, [SourceFile(path='app.py', content='complete')])
    assert delays[:2] == [0.05, 0.1]
    assert store.read(run, 0, 'app.py') == 'complete'
