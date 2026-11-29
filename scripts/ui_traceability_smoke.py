"""Read-only coverage-table and RTL/mobile checks for a traced project. No inference/mutations."""
import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from app.web_application import approved_application_spec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    args = parser.parse_args()
    output = Path('.local/traceability-browser') / args.project
    output.mkdir(parents=True, exist_ok=True)
    base = 'http://127.0.0.1:8000'
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width':1440,'height':1000})
        page = context.new_page()
        errors, mutations = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('request', lambda request: mutations.append(request.url) if request.method != 'GET' else None)
        before = context.request.get(base + '/api/provider-status').json()['live_attempts_used']
        snapshot = context.request.get(base + '/api/projects/' + args.project).json()
        spec = approved_application_spec(snapshot['plan'])
        assert spec.traces
        page.goto(base + '/?project=' + args.project)
        expect(page.locator('.coverage-count')).to_have_text(f'{len(spec.traces)} / {len(snapshot["plan"]["requirements"])}', timeout=30000)
        rows = page.locator('.coverage-table tbody tr')
        expect(rows).to_have_count(sum(len(trace.targets) for trace in spec.traces))
        assert set(rows.evaluate_all('(rows)=>rows.map(row=>row.dataset.requirement)')) == set(spec.requirement_ids)
        source = page.locator('.coverage-source').all_text_contents()
        page.locator('.coverage-scroll').focus()
        expect(page.locator('.coverage-scroll')).to_be_focused()
        page.locator('#requirement-coverage').screenshot(path=str(output / 'desktop.png'))
        page.set_viewport_size({'width':390,'height':844})
        page.locator('#language-toggle').click()
        expect(page.locator('#requirement-coverage h3')).to_have_text('تغطية المتطلبات')
        assert page.locator('.coverage-source').all_text_contents() == source
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
        expect(page.locator('.coverage-scroll')).not_to_be_visible()
        expect(page.locator('.coverage-card')).to_have_count(len(spec.traces))
        summary = page.locator('.coverage-card summary').first
        summary.focus()
        page.keyboard.press('Enter')
        expect(page.locator('.coverage-card').first).to_have_attribute('open', '')
        page.locator('#requirement-coverage').screenshot(path=str(output / 'mobile-ar.png'))
        after = context.request.get(base + '/api/provider-status').json()['live_attempts_used']
        assert before == after and not errors and not mutations, (errors, mutations)
        report = {'project_id':args.project, 'mapped_requirements':len(spec.traces),
                  'targets':sum(len(trace.targets) for trace in spec.traces),
                  'desktop_mobile_rtl_keyboard':'passed', 'source_text_preserved':True,
                  'ai_attempts_consumed':after-before, 'mutations':mutations, 'browser_errors':errors}
        (output / 'result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report))
        browser.close()


if __name__ == '__main__':
    main()
