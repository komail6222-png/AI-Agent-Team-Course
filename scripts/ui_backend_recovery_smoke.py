"""Offline Chromium workspace check; all HTTP is intercepted into controller test doubles."""

import argparse
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from app.config import Settings
from app.db import Base, database
from app.main import create_app
from app.service import ProjectService


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser-executable', type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'tests'))
    from conftest import SimulatedSandbox
    from test_custom_api import APIProvider, create

    folder = root / '.local/backend-recovery-ui' / uuid4().hex
    folder.mkdir(parents=True)
    settings = Settings(_env_file=None, local_preview=True, database_url='sqlite:///' + str(folder / 'test.db'),
                        artifact_root=folder / 'artifacts', live_control_path=folder / 'control.json')
    engine, sessions = database(settings.database_url)
    Base.metadata.create_all(engine)
    service = ProjectService(sessions, settings, SimulatedSandbox(['blocked', 'passed', 'passed']))
    try:
        with TestClient(create_app(settings, service)) as client, sync_playwright() as playwright:
            project = create(service, APIProvider())
            run, _ = service.queue(project)
            service.execute(run)
            blocked = service.snapshot(project)
            assert blocked['state'] == 'blocked'
            browser = playwright.chromium.launch(headless=True, **(
                {'executable_path': str(args.browser_executable)} if args.browser_executable else {}))
            context = browser.new_context(viewport={'width': 1280, 'height': 900})
            errors, mutations, unexpected = [], [], []
            page = context.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))

            def intercept(route):
                request = route.request
                url = urlsplit(request.url)
                if url.netloc != '127.0.0.1:8000' or url.path == '/api/studio':
                    unexpected.append(request.url)
                    route.abort()
                    return
                if request.method != 'GET':
                    mutations.append(url.path)
                    assert request.method == 'POST' and url.path == f'/api/projects/{project}/build'
                    assert request.post_data_json == {'checkpoint': {
                        'run_id': run, 'version': blocked['plan_version'], 'digest': blocked['plan_digest'],
                    }}
                if url.path == '/api/provider-status':
                    status = service.provider_status()
                    route.fulfill(json={**status, 'can_call': False, 'message': 'UI fixture: model unavailable'})
                    return
                response = client.request(request.method, url.path + ('?' + url.query if url.query else ''),
                                          content=request.post_data,
                                          headers={'content-type': request.headers.get('content-type', 'application/json')})
                route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

            context.route('**/*', intercept)
            page.goto(f'http://127.0.0.1:8000/?project={project}')
            expect(page.locator('#next-step-action')).to_have_text('Resume backend checks')
            page.locator('#next-step-action').click()
            expect(page.locator('#retry-checks')).to_have_text('Retry backend checks')
            expect(page.locator('#plan-content')).to_contain_text('Frontend generation continues only after backend checks pass')
            page.locator('#language-toggle').click()
            expect(page.locator('#retry-checks')).to_have_text('إعادة محاولة اختبارات الخادم')
            page.locator('#language-toggle').click()
            page.locator('#retry-checks').click()
            expect(page.locator('#state-badge')).to_have_text('Completed', timeout=15000)
            assert service.snapshot(project)['repairs'] == 0
            expect(page.locator('#start-preview')).to_be_disabled()

            # The viewer must replace its loading text with the integrity error, with copy disabled.
            (service.store.directory(run, 0) / 'domain.py').write_text('# altered viewer fixture', encoding='utf-8')
            page.locator('#tab-files').click()
            page.locator('.file-button').filter(has_text='domain.py').click()
            expect(page.locator('#file-content')).to_contain_text('Artifact integrity verification failed')
            expect(page.locator('#copy-file')).to_be_disabled()
            assert mutations == [f'/api/projects/{project}/build']

            service.sandbox = SimulatedSandbox(['blocked'])
            unsafe_project = create(service, APIProvider())
            unsafe_run, _ = service.queue(unsafe_project)
            service.execute(unsafe_run)
            (service.store.directory(unsafe_run, 300) / 'domain.py').write_text('# corrupted backend', encoding='utf-8')
            page.goto(f'http://127.0.0.1:8000/?project={unsafe_project}')
            page.locator('#tab-plan').click()
            expect(page.locator('#retry-checks')).to_have_count(0)
            expect(page.locator('#plan-content')).to_contain_text('Backend recovery is unavailable')
            assert not errors and not unexpected, (errors, unexpected)
            result = {'fixture_only': True, 'backend_retry_button': 'passed', 'arabic_chrome': 'passed',
                      'resumed_pipeline': 'passed', 'integrity_error_view': 'passed', 'unsafe_recovery_hidden': 'passed',
                      'generated_browser_code_executed': False, 'network_requests_forwarded': 0,
                      'real_ai_requests': 0, 'browser_errors': errors}
            (folder / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps(result))
            browser.close()
    finally:
        service.close()
        engine.dispose()


if __name__ == '__main__':
    main()
