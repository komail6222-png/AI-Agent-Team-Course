"""Browser/Docker regression for the isolated hand-authored showcase; sends no AI requests.

Start scripts.showcase_fixtures first. This deliberately refuses the main workspace.
These are engineering checks of fixture delivery, never evidence of live generation or human UAT.
"""
import hashlib
import io
import json
from pathlib import Path
import re
from uuid import uuid4
import zipfile

from playwright.sync_api import expect, sync_playwright

BASE = 'http://127.0.0.1:8000'
PREVIEW = 'http://127.0.0.1:8002'


def api(page, path, values=None):
    return page.evaluate('''async ({path, values}) => {
        const response = await fetch(path, values === null ? {} : {method:'POST', body:new URLSearchParams(values)});
        return {status:response.status, body:await response.json()};
    }''', {'path': path, 'values': values})


def ratio(page):
    for name, value in [('name', 'Flour'), ('amount', '125'), ('from', '4'), ('to', '6')]:
        page.locator('#' + name).fill(value)
    page.locator('#preview').click()
    expect(page.locator('#result')).to_have_text('Preview: 187.5', timeout=60000)
    expect(page.locator('#saved')).to_be_empty()
    page.locator('#to').press('Enter')
    expect(page.locator('#saved')).to_have_text('Saved Flour: 187.5', timeout=60000)
    bad = api(page, 'api/scale', {'name':'Flour', 'amount':'inf', 'from_servings':'4', 'to_servings':'6'})
    assert bad['status'] == 400
    assert api(page, 'api/state')['body'] == {'name':'Flour', 'result':187.5}
    page.locator('#amount').fill('10')
    page.locator('#preview').click()
    expect(page.locator('#result')).to_have_text('Preview: 15', timeout=60000)
    page.reload()
    expect(page.locator('#saved')).to_have_text('Saved Flour: 187.5', timeout=60000)


def quiz(page):
    expect(page.locator('#score')).to_have_text('Score: 0 / 3', timeout=60000)
    for choice, score, prompt in [('Riyadh', 1, 'Question 2'), ('Lyon', 1, 'Question 3'), ('Tokyo', 2, 'Quiz complete.')]:
        page.locator('#choice').fill(choice)
        page.locator('#choice').press('Enter')
        expect(page.locator('#prompt')).to_contain_text(prompt, timeout=60000)
        expect(page.locator('#score')).to_have_text(f'Score: {score} / 3')
    assert api(page, 'api/answer', {'choice':'Tokyo'})['status'] == 409
    page.reload()
    expect(page.locator('#score')).to_have_text('Score: 2 / 3', timeout=60000)
    page.locator('#restart').click()
    expect(page.locator('#score')).to_have_text('Score: 0 / 3', timeout=60000)
    expect(page.locator('#choice')).to_be_focused()
    assert api(page, 'api/answer', {'choice':''})['status'] == 400


def groups(page):
    page.locator('#people').fill('23')
    page.locator('#groups').fill('4')
    page.locator('#groups').press('Enter')
    expect(page.locator('#counts li')).to_have_text(['Group 1: 6','Group 2: 6','Group 3: 6','Group 4: 5'], timeout=60000)
    for values in [{'people':'23','groups':'0'}, {'people':'-1','groups':'2'}]:
        assert api(page, 'api/allocate', values)['status'] == 400
    assert api(page, 'api/state')['body'] == {'counts':[6,6,6,5], 'total':23}
    page.reload()
    expect(page.locator('#message')).to_have_text('23 people in 4 groups', timeout=60000)


def main():
    output = Path('.local/showcase-browser') / uuid4().hex
    output.mkdir(parents=True)
    cases = {'RatioLab':ratio, 'Capital Quiz':quiz, 'Fair Groups':groups}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width':1440,'height':1000}, accept_downloads=True)
        errors, external, forbidden = [], [], []
        context.on('page', lambda page: page.on('pageerror', lambda error: errors.append(str(error))))

        def route(request_route):
            request = request_route.request
            if not request.url.startswith((BASE+'/', PREVIEW+'/')):
                external.append(request.url)
                request_route.abort()
            elif request.url.startswith(BASE+'/api/') and request.method not in {'GET','HEAD'} and not (
                    request.url.endswith('/preview') or request.url.endswith('/close')):
                forbidden.append(request.url)
                request_route.abort()
            else:
                request_route.continue_()
        context.route('**/*', route)
        meta = context.request.get(BASE+'/api/meta').json()
        assert meta['provider'] == 'mock' and meta['database'] == 'SQLite local preview', 'Use the isolated showcase only'
        before = context.request.get(BASE+'/api/provider-status').json()
        projects = context.request.get(BASE+'/api/projects').json()
        checked = []
        for title, check in cases.items():
            matches = [item for item in projects if item.get('display_name') == title+' (fixture, not AI)']
            assert len(matches) == 1, (title, 'Expected exactly one showcase fixture')
            project = matches[0]['id']
            snapshot = context.request.get(BASE+'/api/projects/'+project).json()
            assert snapshot['idea'].startswith('ENGINEERING FIXTURE, not AI output. ')
            assert snapshot['state'] == 'completed' and snapshot['browser_source_review']['reviewed']
            assert {item['name'] for item in snapshot['agents']} == {'Planning','Development','Quality'}
            assert any(item['status']=='passed' and item['executed'] for item in snapshot['quality'])
            download = context.request.get(BASE+'/api/projects/'+project+'/download')
            assert download.status == 200
            with zipfile.ZipFile(io.BytesIO(download.body())) as archive:
                assert {'API_CONTRACT.json','APPROVED_PLAN.json','QUALITY.json','AGENT_EVIDENCE.json',
                        'USER_GUIDE.md','DEVELOPER_GUIDE.md'} <= set(archive.namelist())
                assert 'state.json' not in archive.namelist()
                for source in snapshot['files']:
                    if source['attempt'] in {snapshot['repairs'],snapshot['repairs']+100}:
                        assert hashlib.sha256(archive.read(source['path'])).hexdigest() == source['sha256']
            workspace = context.new_page()
            workspace.goto(BASE+'/?project='+project)
            workspace.locator('#show-web').click()
            expect(workspace.locator('#preview-frame')).to_have_attribute('src', re.compile(re.escape(PREVIEW)), timeout=30000)
            expect(workspace.frame_locator('#preview-frame').locator('h1')).to_be_visible(timeout=60000)
            frame = next(frame for frame in workspace.frames if frame.url.startswith(PREVIEW+'/'))
            assert frame.evaluate('(()=>{try{return parent.document.title}catch(e){return e.name}})()') == 'SecurityError'
            url = workspace.locator('#preview-frame').get_attribute('src')
            page = context.new_page()
            response = page.goto(url, timeout=60000)
            assert "connect-src 'self'" in response.headers['content-security-policy']
            check(page)
            page.screenshot(path=str(output/(title+'-desktop.png')), full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2')
            page.screenshot(path=str(output/(title+'-mobile.png')), full_page=True)
            assert page.evaluate("fetch('http://127.0.0.1:8000/api/projects').then(()=>false).catch(()=>true)")
            page.close()
            workspace.locator('#close-preview').click()
            workspace.close()
            checked.append({'case':title,'keyboard_reload_invalid_input_mobile':'passed','zip_hashes':'passed',
                            'separate_preview_origin':'passed'})
            print(title + ': browser checks passed', flush=True)
        after = context.request.get(BASE+'/api/provider-status').json()
        assert before == after and not errors and not external and not forbidden, (errors,external,forbidden)
        result = {'classification':'Hand-authored fixture browser regression; not live AI or human UAT',
                  'cases':checked,'browser_errors':errors,'external_requests':external,'ai_calls':0}
        (output/'result.json').write_text(json.dumps(result,indent=2), encoding='utf-8')
        print(json.dumps(result))
        print('Evidence:', output)
        browser.close()


if __name__ == '__main__':
    main()
