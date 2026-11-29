"""Automated WCAG 2.1 A/AA checks (axe-core) for the workspace and generated application previews. No AI requests.

axe-core is a development tool, not a product dependency. Install it once into the ignored tool folder:

    npm install --prefix .local/tools axe-core@4.10.2

Default mode is offline: an isolated controller fixture (custom API-v2 plan awaiting approval and its contract
dialog) is served through intercepted requests, in English/Arabic, light/dark and desktop/mobile. With
--showcase it audits a running `scripts.showcase_fixtures` workspace on :8000, including every completed project
page and its interactive preview on the separate :8002 origin. --project ID audits one completed, source-reviewed
project (for example a live local-AI delivery) in any running workspace; it only opens and closes a temporary
preview session and never generates, approves or edits anything. Automated rules cover part of WCAG only;
keyboard/screen-reader review remains a human acceptance step.
"""
import argparse
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
AXE = ROOT / '.local' / 'tools' / 'node_modules' / 'axe-core' / 'axe.min.js'
TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']
VIEWPORTS = {'desktop': {'width': 1440, 'height': 1000}, 'mobile': {'width': 390, 'height': 844}}
MODES = (('en', 'light'), ('ar', 'light'), ('en', 'dark'), ('ar', 'dark'))
BASE = 'http://127.0.0.1:8000'


def audit(page, source):
    page.evaluate(source)
    result = page.evaluate("tags => axe.run(document, {runOnly: {type: 'tag', values: tags}, resultTypes: ['violations']})", TAGS)
    return [{'rule': v['id'], 'impact': v['impact'], 'help': v['help'],
             'targets': [node['target'] for node in v['nodes'][:5]]} for v in result['violations']]


def preferences(context, lang, theme):
    context.add_init_script(f"try{{localStorage.setItem('agent-team-language','{lang}');"
                            f"localStorage.setItem('ai-agent-team-workspace-theme-v1','{theme}')}}catch(e){{}}")


def offline(browser, source):
    sys.path.insert(0, str(ROOT / 'tests'))
    from fastapi.testclient import TestClient
    from conftest import SimulatedSandbox
    from test_custom_api import APIProvider
    from app.config import Settings
    from app.db import Base, database, uid
    from app.main import create_app
    from app.schemas import CreateProject
    from app.service import ProjectService

    folder = ROOT / '.local' / 'accessibility-audit' / uuid4().hex
    folder.mkdir(parents=True)
    settings = Settings(_env_file=None, local_preview=True, database_url='sqlite:///' + str(folder / 'fixture.db'),
                        provider='mock', openai_api_key='', live_call_limit=0, local_call_limit=100,
                        artifact_root=folder / 'artifacts', live_control_path=folder / 'control.json')
    engine, sessions = database(settings.database_url)
    Base.metadata.create_all(engine)
    service = ProjectService(sessions, settings, SimulatedSandbox())
    service.provider = APIProvider()
    project, _ = service.create(CreateProject(idea='A pure calculation website with persisted results', kind='web',
                                              web_profile='custom', custom_api_contract=True, request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    results = []
    try:
        with TestClient(create_app(settings, service)) as client:
            def forward(route):
                parts = urlsplit(route.request.url)
                response = client.request(route.request.method, parts.path + ('?' + parts.query if parts.query else ''),
                                          content=route.request.post_data_buffer,
                                          headers={'Content-Type': route.request.headers.get('content-type', 'application/json')})
                route.fulfill(status=response.status_code, body=response.content,
                              content_type=response.headers.get('content-type', 'application/json'))
            for viewport, size in VIEWPORTS.items():
                for lang, theme in MODES:
                    context = browser.new_context(viewport=size, bypass_csp=True)
                    preferences(context, lang, theme)
                    context.route(BASE + '/**', forward)
                    page = context.new_page()
                    where = f'{viewport}/{lang}/{theme}'
                    page.goto(BASE + '/')
                    page.wait_for_timeout(500)
                    results.append({'page': 'home', 'where': where, 'violations': audit(page, source)})
                    page.goto(f'{BASE}/?project={project}')
                    page.locator('#edit-custom-contract').wait_for()
                    results.append({'page': 'plan awaiting approval', 'where': where, 'violations': audit(page, source)})
                    page.locator('#edit-custom-contract').click()
                    page.locator('#custom-contract-dialog').wait_for(state='visible')
                    results.append({'page': 'API contract dialog', 'where': where, 'violations': audit(page, source)})
                    context.close()
    finally:
        service.close()
        engine.dispose()
    return results


def showcase(browser, source, project_id=None):
    import httpx
    with httpx.Client(trust_env=False, timeout=30) as client:
        if project_id:
            snapshot = client.get(f'{BASE}/api/projects/{project_id}').json()
            if snapshot.get('state') != 'completed' or not snapshot.get('browser_source_review', {}).get('reviewed'):
                raise SystemExit('Audit requires a completed project whose exact browser source was explicitly reviewed.')
            projects = [{'id': project_id, 'display_name': snapshot.get('display_name') or snapshot['plan']['title']}]
        else:
            meta = client.get(BASE + '/api/meta').json()
            if meta.get('provider') != 'mock' or meta.get('database') != 'SQLite local preview':
                raise SystemExit('Start scripts.showcase_fixtures first; this mode refuses other workspaces.')
            projects = client.get(BASE + '/api/projects').json()
        results = []
        for viewport, size in VIEWPORTS.items():
            for lang, theme in MODES:
                context = browser.new_context(viewport=size, bypass_csp=True)
                preferences(context, lang, theme)
                page = context.new_page()
                for project in projects:
                    page.goto(f"{BASE}/?project={project['id']}")
                    page.wait_for_load_state('networkidle')
                    results.append({'page': project['display_name'], 'where': f'{viewport}/{lang}/{theme}',
                                    'violations': audit(page, source)})
                context.close()
            for project in projects:
                session = client.post(f"{BASE}/api/projects/{project['id']}/preview", json={}).json()
                if 'url' not in session:
                    raise SystemExit('Preview unavailable: ' + str(session.get('detail', ''))[:200])
                try:
                    context = browser.new_context(viewport=size, bypass_csp=True)
                    page = context.new_page()
                    page.goto(session['url'])
                    page.wait_for_load_state('networkidle')
                    results.append({'page': project['display_name'] + ' · generated app', 'where': viewport,
                                    'violations': audit(page, source)})
                    context.close()
                finally:
                    client.post(f"{BASE}/api/previews/{session['session_id']}/close")
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--showcase', action='store_true', help='Audit a running showcase workspace and its previews')
    parser.add_argument('--project', metavar='ID', help='Audit one completed, source-reviewed project on the running workspace')
    args = parser.parse_args()
    if not AXE.is_file():
        raise SystemExit('axe-core missing. Run: npm install --prefix .local/tools axe-core@4.10.2')
    from playwright.sync_api import sync_playwright
    source = AXE.read_text(encoding='utf-8')
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        results = (showcase(browser, source, args.project) if args.showcase or args.project
                   else offline(browser, source))
        browser.close()
    failures = [item for item in results if item['violations']]
    evidence = ROOT / '.local' / 'accessibility-audit' / (f'project-{args.project}.json' if args.project
                                                               else 'showcase.json' if args.showcase else 'offline.json')
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding='utf-8')
    for item in failures:
        for violation in item['violations']:
            print(f"{item['page']} [{item['where']}] {violation['impact']} {violation['rule']}: {violation['targets']}")
    print(json.dumps({'classification': 'Automated axe-core WCAG 2.1 A/AA rules; not a full accessibility certification',
                      'surfaces': len(results), 'surfaces_with_violations': len(failures), 'ai_calls': 0,
                      'evidence': str(evidence.relative_to(ROOT))}))
    raise SystemExit(1 if failures else 0)


if __name__ == '__main__':
    main()
