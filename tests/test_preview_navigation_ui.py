"""Exercise delayed preview creation in the real workspace UI without inference."""
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright
import pytest

from app.main import create_app
from app.schemas import ApprovePlan, CreateProject


@pytest.mark.parametrize('navigation', ['switch', 'switch-and-return', 'delay-close'])
def test_preview_navigation_is_independent_of_delayed_session_requests(service, navigation):
    first, _ = service.create(CreateProject(idea='Build a student task tracker', kind='web', request_key='preview-first'))
    second, _ = service.create(CreateProject(idea='Build a lab equipment tracker', kind='web', request_key='preview-second'))
    for project in (first, second):
        service.make_plan(service.snapshot(project)['run_id'])
    plan = service.snapshot(first)
    service.approve(first, ApprovePlan(version=plan['plan_version'], digest=plan['plan_digest'],
                                      requirements_approved=True, design_approved=True))
    run, _ = service.queue(first)
    service.execute(run)

    delayed_routes = []
    closed_sessions = []
    opened_frames = []
    with TestClient(create_app(service.settings, service)) as client, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={'width': 1400, 'height': 900})

        def intercept(route):
            request = route.request
            address = urlsplit(request.url)
            assert address.netloc == '127.0.0.1:8000'
            if address.path == f'/api/projects/{first}/preview' and navigation != 'delay-close':
                delayed_routes.append(route)
                return
            if address.path.startswith('/api/previews/'):
                session = address.path.split('/')[3]
                if address.path.endswith('/close'):
                    closed_sessions.append(session)
                    if navigation == 'delay-close':
                        delayed_routes.append(route)
                        return
                else:
                    opened_frames.append(session)
                    route.fulfill(content_type='text/html', body='<h1>Test preview</h1>')
                    return
            response = client.request(request.method, address.path + '?' + address.query,
                                      content=request.post_data, headers={'Content-Type': 'application/json'})
            route.fulfill(status=response.status_code, body=response.content,
                          content_type=response.headers.get('content-type', 'application/json'))

        page.route('**/*', intercept)
        page.goto(f'http://127.0.0.1:8000/?project={first}')
        expect(page.locator('#state-badge')).to_have_text('Completed')
        if navigation == 'delay-close':
            page.locator('#show-web').click()
            expect(page.locator('#preview-frame')).to_be_visible()
            with page.expect_request('**/api/previews/*/close'):
                page.locator(f'[data-project-id="{second}"]').click()
            # The second project's plan should arrive even when cleanup of the first session is stalled.
            expect(page.locator('#project-idea')).to_have_text('Build a lab equipment tracker')
            page.locator(f'[data-project-id="{first}"]').click()
            expect(page.locator('#project-idea')).to_have_text('Build a student task tracker')
            delayed = delayed_routes.pop()
            with page.expect_response(delayed.request.url):
                delayed.fulfill(status=503, json={'detail': 'Preview cleanup is temporarily unavailable'})
            expect(page.locator('#project-idea')).to_have_text('Build a student task tracker')
            expect(page.locator('#preview-frame')).to_be_hidden()
            browser.close()
            return

        with page.expect_request(f'**/api/projects/{first}/preview'):
            page.locator('#show-web').click()
        page.locator(f'[data-project-id="{second}"]').click()
        expect(page.locator('#project-idea')).to_have_text('Build a lab equipment tracker')
        if navigation == 'switch-and-return':
            page.locator(f'[data-project-id="{first}"]').click()
            expect(page.locator('#project-idea')).to_have_text('Build a student task tracker')

        delayed = delayed_routes.pop()
        result = client.post(f'/api/projects/{first}/preview', json=delayed.request.post_data_json)
        assert result.status_code == 200
        delayed.fulfill(status=200, json=result.json())
        page.wait_for_function('!busy')

        expect(page.locator('#preview-frame')).not_to_have_attribute('src', result.json()['url'])
        assert closed_sessions == [result.json()['session_id']]
        assert not opened_frames
        browser.close()
