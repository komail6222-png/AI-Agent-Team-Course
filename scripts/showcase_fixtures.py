"""Build the release-blocker fixtures through the real workflow and real Docker, then open them in the workspace.

ENGINEERING FIXTURES, NOT AI OUTPUT. The RatioLab, Quiz and Groups sources and tests are hand-authored in
tests/test_ratiolab_acceptance.py and tests/test_acceptance_matrix.py. This shows the platform accepting, testing,
documenting and previewing a correct answer end to end. It sends no model request and says nothing about live model
reliability. Everything lives in a separate SQLite workspace (.local/showcase) that never touches the main database.

    uv run python -m scripts.showcase_fixtures          # build, then serve on http://127.0.0.1:8000 (Ctrl+C stops)
"""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4
import webbrowser

import httpx

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / '.local' / 'showcase'
LABEL = 'ENGINEERING FIXTURE, not AI output. '


def owned_workspace(path):
    folder = Path(path)
    base = FOLDER.resolve()
    if (ROOT.resolve() not in base.parents or folder.is_symlink() or folder.resolve().parent != base
            or not re.fullmatch(r'[a-f0-9]{32}', folder.name)):
        raise SystemExit('Invalid showcase workspace; main data was not touched.')
    return folder.resolve()


def showcase_settings(folder, fixture_calls=False):
    from app.config import Settings
    folder = owned_workspace(folder)
    configured = Settings()
    # Reuse only sandbox settings. Provider credentials, main database and live-control paths stay separate.
    sandbox = {key: getattr(configured, key) for key in ('docker_backend', 'sandbox_image',
               'sandbox_timeout_seconds', 'sandbox_memory_mb', 'sandbox_cpus', 'sandbox_pids')}
    return Settings(_env_file=None, provider='mock', openai_api_key='', live_call_limit=0,
                    local_preview=True, database_url='sqlite:///' + str(folder / 'workspace.db'),
                    artifact_root=folder / 'artifacts', live_control_path=folder / 'control.json',
                    local_call_limit=100 if fixture_calls else 0, **sandbox)


def create_showcase_app():
    """Dedicated factory: never load the main workspace as a showcase or activate an AI provider."""
    from app.main import create_app
    folder = owned_workspace(os.environ.get('AI_AGENT_SHOWCASE_WORKSPACE', ''))
    require_completed(folder)
    return create_app(showcase_settings(folder))


def require_completed(folder):
    marker = folder / 'showcase.json'
    if not marker.is_file() or json.loads(marker.read_text(encoding='utf-8')).get('classification') != LABEL.strip():
        raise SystemExit('A completed engineering fixture workspace is required.')


def require_ports_free():
    for port in (8000, 8002):
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                raise SystemExit(f'Port {port} is in use. Stop the other workspace first; nothing was replaced.')


def build():
    sys.path.insert(0, str(ROOT / 'tests'))  # trusted development fixtures; never imported by the application
    from app.runtime import RuntimeKeeper

    folder = owned_workspace(FOLDER / uuid4().hex)
    settings = showcase_settings(folder, fixture_calls=True)
    keeper = RuntimeKeeper(settings)
    keeper.start()
    try:
        return build_workspace(settings)
    finally:
        keeper.close()


def build_workspace(settings):
    # All imports are trusted project code/hand-authored fixtures, never generated Python.
    from test_acceptance_matrix import CASES, Fixture
    from test_ratiolab_acceptance import PLAN as RATIOLAB, RatioLabFixture
    from app.db import Base, database
    from app.sandbox import DockerSandbox
    from app.schemas import ApprovePlan, CreateProject, ReviewBrowserSource, UpdateProject
    from app.service import ProjectService
    folder = owned_workspace(settings.artifact_root.parent)
    sandbox = DockerSandbox(settings)
    ready, message = sandbox.readiness()
    if not ready:
        raise SystemExit('Docker is not ready: ' + message + ' Open Docker Desktop, wait for it, then run this again.')
    folder.mkdir(parents=True, exist_ok=False)
    engine, sessions = database(settings.database_url)
    Base.metadata.create_all(engine)
    service = ProjectService(sessions, settings, sandbox)
    cases = [('RatioLab', RATIOLAB, RatioLabFixture())] + [(case['plan']['title'], case['plan'], Fixture(case))
                                                           for case in CASES.values()]
    completed = []
    try:
        for name, plan, provider in cases:
            service.provider = provider
            project, _ = service.create(CreateProject(idea=LABEL + plan['summary'], kind='web', web_profile='custom',
                                                      custom_api_contract=True, request_key=uuid4().hex))
            service.update_project(project, UpdateProject(display_name=name + ' (fixture, not AI)'))
            service.make_plan(service.snapshot(project)['run_id'])
            snap = service.snapshot(project)
            service.approve(project, ApprovePlan(version=1, digest=snap['plan_digest'], requirements_approved=True,
                                                 design_approved=True))
            run, _ = service.queue(project)
            service.execute(run)
            snap = service.snapshot(project)
            if snap['state'] != 'completed':
                raise SystemExit(f'{name} did not complete: {snap["error"]}')
            service.review_browser_source(project, ReviewBrowserSource(
                run_id=snap['run_id'], version=snap['plan_version'], digest=snap['browser_source_review']['digest'],
                reviewed_source=True))
            checks = next((q.get('log', '') for q in snap['quality'] if q.get('status') == 'passed'), '')
            passed = next((line for line in checks.splitlines() if line.startswith('Quality verified')), 'passed')
            print(f'  {name:12} completed in real Docker: {passed}')
            completed.append({'id':project, 'title':name, 'run_id':snap['run_id'], 'plan_version':snap['plan_version'],
                              'browser_source_digest':snap['browser_source_review']['digest'],
                              'review':'Engineering review of hand-authored fixture, not personal user acceptance'})
    finally:
        service.close()
        engine.dispose()
    (folder / 'showcase.json').write_text(json.dumps({'classification':LABEL.strip(), 'projects':completed}, indent=2),
                                         encoding='utf-8')
    print('Retained separate fixture workspace:', folder)
    return settings


def serve(settings, open_browser):
    require_ports_free()
    folder = owned_workspace(settings.artifact_root.parent)
    env = {**os.environ, 'AI_AGENT_SHOWCASE_WORKSPACE':str(folder)}
    process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'scripts.showcase_fixtures:create_showcase_app',
                                '--factory', '--host', '127.0.0.1', '--port', '8000', '--workers', '1'],
                               cwd=ROOT, env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    deadline = monotonic() + 40
    try:
        wait_ready(process, deadline)
        print('\nShowcase ready: http://127.0.0.1:8000  (open a project, then Generated files, Quality, guides, Preview)')
        print('Press Ctrl+C to stop. Fixture data is retained; main data and AI allowances are unchanged.')
        if open_browser:
            webbrowser.open('http://127.0.0.1:8000')
        process.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def wait_ready(process, deadline):
    with httpx.Client(trust_env=False, timeout=2) as client:
        while monotonic() < deadline and process.poll() is None:
            try:
                response = client.get('http://127.0.0.1:8000/api/meta')
                if response.status_code == 200:
                    data = response.json()
                    if data.get('provider') == 'mock' and data.get('database') == 'SQLite local preview' and data.get('sandbox_ready'):
                        return
                    raise SystemExit('Unexpected showcase runtime; startup stopped safely.')
            except httpx.HTTPError:
                pass
            sleep(0.3)
    raise SystemExit('Showcase did not become ready; fixture data retained. Check startup logs and both ports.')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--no-serve', action='store_true', help='Build and verify only')
    parser.add_argument('--no-open', action='store_true', help='Do not open a browser window')
    parser.add_argument('--workspace', metavar='ID', help='Reopen a retained showcase ID without rebuilding')
    args = parser.parse_args()
    os.chdir(ROOT)
    if not args.no_serve:
        require_ports_free()  # Fail before expensive builds, never stop or replace another process.
    if args.workspace:
        folder = owned_workspace(FOLDER / args.workspace)
        require_completed(folder)
        settings = showcase_settings(folder)
    else:
        print('Building hand-authored fixtures through Planning, Development and Quality with real Docker checks:')
        settings = build()
    if not args.no_serve:
        serve(settings, not args.no_open)


if __name__ == '__main__':
    main()
