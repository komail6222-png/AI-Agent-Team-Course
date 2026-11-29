"""Check an approved add-to-list workflow in a fresh, isolated preview."""

import argparse
from urllib.parse import urlsplit
from uuid import UUID

from playwright.sync_api import TimeoutError as BrowserTimeout, expect, sync_playwright

from app.custom_api import approved_api

BASE = 'http://127.0.0.1:8000'
PREVIEW = '127.0.0.1:8002'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=UUID)
    parser.add_argument('--route', required=True)
    parser.add_argument('--form', required=True)
    parser.add_argument('--list', dest='listing', required=True)
    parser.add_argument('--status', required=True)
    parser.add_argument('--name-field', required=True)
    parser.add_argument('--choice-field')
    parser.add_argument('--choice')
    args = parser.parse_args()
    if bool(args.choice_field) != bool(args.choice):
        parser.error('--choice-field and --choice must be supplied together')

    endpoint = f'{BASE}/api/projects/{args.project}'
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context()
        response = context.request.get(endpoint)
        assert response.ok
        project = response.json()
        assert project['state'] == 'completed' and project['browser_source_review']['reviewed'], 'Review the completed browser source first'
        api = approved_api(project['plan'])
        route = next(item for item in api.endpoints if item.method == 'POST' and item.path == args.route)
        assert args.name_field in {field.name for field in route.request}
        opened = context.request.post(endpoint+'/preview', data={'run_id':project['run_id']})
        assert opened.ok, opened.text()
        session = opened.json()
        try:
            address = urlsplit(session['url'])
            assert session['interactive'] and address.scheme == 'http' and address.netloc == PREVIEW
            prefix = address.path.rstrip('/')
            context.route('**/*', lambda request: request.continue_()
                          if request.request.url.startswith(f'http://{PREVIEW}{prefix}/')
                          else request.abort())
            page = context.new_page()
            page.goto(session['url'])
            form = page.locator(args.form)
            listing = page.locator(args.listing)
            field = form.locator(f'[name="{args.name_field}"]')
            submit = form.locator('button[type="submit"],input[type="submit"]')
            requests = []
            page.on('request', lambda request: requests.append(request.url) if request.method == 'POST' else None)
            def report(status, check):
                response = context.request.post(endpoint + '/list-browser-evidence', data={
                    'run_id': project['run_id'], 'digest': project['browser_source_review']['digest'],
                    'mode': 'booking' if args.choice_field else 'tasks', 'status': status, 'check': check,
                }, timeout=5000)
                assert response.ok, response.text()

            phase = 'save'
            try:
                name = 'مراجعة المشروع'
                field.fill(name)
                if args.choice_field:
                    form.locator(f'[name="{args.choice_field}"]').select_option(args.choice)
                with page.expect_response(lambda response: response.request.method == 'POST'
                                          and urlsplit(response.url).path == prefix + args.route) as posted:
                    submit.click()
                assert posted.value.ok, 'The initial save failed'
                phase = 'appearance'
                expect(listing).to_contain_text(name)
                saved = listing.inner_text()
                phase = 'rejection'
                if args.choice_field:
                    field.fill('طلب مكرر')
                    form.locator(f'[name="{args.choice_field}"]').select_option(args.choice)
                    with page.expect_response(lambda response: response.request.method == 'POST'
                                              and urlsplit(response.url).path == prefix + args.route) as rejected:
                        submit.click()
                    assert rejected.value.status == 409
                    expect(page.locator(args.status)).to_have_attribute('role', 'alert')
                else:
                    count = len(requests)
                    feedback = page.locator(args.status)
                    for name in ('', '   '):
                        field.fill(name)
                        submit.click()
                        expect(feedback).to_have_attribute('role', 'alert')
                        assert feedback.inner_text() == 'أدخل اسم المهمة.'
                        assert len(requests) == count
                phase = 'preservation'
                expect(listing).to_have_text(saved, use_inner_text=True)
            except (AssertionError, BrowserTimeout):
                report('failed', phase)
                raise
            report('passed', 'all')
            print('Passed: saved record appeared without reload and rejected input preserved the list.')
        finally:
            closed = context.request.post(f"{BASE}/api/previews/{session['session_id']}/close")
            browser.close()
            assert closed.ok, 'The temporary preview could not be closed'


if __name__ == '__main__':
    main()
