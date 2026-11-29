"""Check the reviewed quiz in a fresh isolated preview."""
from argparse import ArgumentParser
from urllib.parse import urlsplit
from uuid import UUID

from playwright.sync_api import expect, sync_playwright

BASE = 'http://127.0.0.1:8000'


def check(project_id):
    endpoint = f'{BASE}/api/projects/{project_id}'
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={'width': 390, 'height': 844})
        response = context.request.get(endpoint, timeout=5000)
        assert response.ok, response.status
        project = response.json()
        assert project['state'] == 'completed' and project['browser_source_review']['reviewed'], (
            'Complete the build and review its browser source first'
        )
        response = context.request.post(endpoint + '/preview', data={'run_id': project['run_id']})
        assert response.ok, response.text()
        session = response.json()
        def report(status, check):
            saved = context.request.post(endpoint + '/quiz-browser-evidence', data={
                'run_id': project['run_id'], 'digest': project['browser_source_review']['digest'],
                'status': status, 'check': check,
            }, timeout=5000)
            assert saved.ok, saved.text()

        try:
            address = urlsplit(session['url'])
            assert session['interactive'] and address.scheme == 'http' and address.netloc == '127.0.0.1:8002'
            prefix = session['url'].rstrip('/') + '/'
            context.route('**/*', lambda route: route.continue_()
                          if route.request.url.startswith(prefix) else route.abort())
            page = context.new_page()
            page.goto(session['url'])
            phase = 'question'
            try:
                for number, answer in enumerate(('SQL', 'CSS', '200'), 1):
                    expect(page.locator('.app-field:visible')).to_have_count(1, timeout=3000)
                    expect(page.locator('#quiz-progress')).to_have_text(f'السؤال {number} من 3')
                    page.locator(f'#form0_q{number}').select_option(answer)
                    page.locator('#quiz-next' if number < 3 else '#submit0').click()
                phase = 'score'
                expect(page.locator('#result0')).to_have_text('الدرجة: 2 من 3')
                phase = 'restart'
                page.locator('#clear0').click()
                expect(page.locator('#quiz-progress')).to_have_text('السؤال 1 من 3')
                expect(page.locator('#result0')).to_be_empty()
                for number in range(1, 4):
                    expect(page.locator(f'#form0_q{number}')).to_have_value('')
            except AssertionError:
                report('failed', phase)
                raise
            report('passed', 'all')
            print('PASS: one question at a time, score 2/3, and restart clears the quiz. Recorded in Quality.')
        finally:
            closed = context.request.post(f"{BASE}/api/previews/{session['session_id']}/close")
            browser.close()
            assert closed.ok, 'Could not close the temporary preview'


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('project', type=UUID)
    check(parser.parse_args().project)
