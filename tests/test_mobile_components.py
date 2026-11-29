import io
import json
import zipfile

from playwright.sync_api import expect, sync_playwright

from app.custom_web import validate_piece
from app.pwa_preparation import kit
from app.ui_components import FORM, STYLE
from tests.test_custom_api import create


def test_mobile_components_meet_existing_source_policy():
    validate_piece('static/app.js',FORM)
    validate_piece('static/style.css',STYLE)


def test_actual_browser_submission_state_and_mobile_layout():
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        page.set_content('<html lang="en"><head><meta name="viewport" content="width=device-width"></head><body><main class="app-shell"><form id="f" class="app-stack"><label class="app-field">Quantity<input id="v" name="quantity" required></label><button id="b" class="app-action">Run</button><p id="s" role="status"></p><output id="r"></output></form></main></body></html>')
        page.add_style_tag(content=STYLE)
        page.add_script_tag(content=FORM)
        page.evaluate('''() => {
          window.calls=0; window.fail=false;
          window.detach=bindAsyncForm(document.getElementById('f'),document.getElementById('b'),document.getElementById('s'),
            async data => { window.calls++; if(window.fail) throw new Error('Try a valid quantity');
              return await new Promise(resolve => window.finish=resolve); },
            data => { document.getElementById('r').textContent=String(data.total); });
        }''')
        page.locator('#b').click()
        assert page.evaluate('window.calls')==0
        page.locator('#v').fill('7')
        page.evaluate("document.getElementById('f').requestSubmit();document.getElementById('f').requestSubmit()")
        assert page.evaluate('window.calls')==1
        expect(page.locator('#b')).to_be_disabled()
        expect(page.locator('#f')).to_have_attribute('aria-busy','true')
        page.evaluate('window.finish({total:7})')
        expect(page.locator('#r')).to_have_text('7')
        expect(page.locator('#b')).to_be_enabled()
        page.evaluate("window.fail=true;document.getElementById('f').requestSubmit()")
        expect(page.locator('#s')).to_have_text('Try a valid quantity')
        expect(page.locator('#s')).to_have_attribute('role','alert')
        expect(page.locator('#f')).to_have_attribute('aria-busy','false')
        expect(page.locator('#v')).to_have_value('7')
        expect(page.locator('#r')).to_have_text('7')
        page.evaluate("window.detach();document.getElementById('f').addEventListener('submit',e=>e.preventDefault());document.getElementById('f').requestSubmit()")
        assert page.evaluate('window.calls')==2
        for width in (375,768,1280):
            page.set_viewport_size({'width':width,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert page.locator('#b').bounding_box()['height']>=44
        browser.close()


def test_pwa_kit_is_supplemental_and_never_injects_user_title_as_html():
    plan={'title':'<script>alert(1)</script>'}
    result=kit(plan)
    assert json.loads(result['pwa-preparation/manifest.webmanifest'])['name']==plan['title']
    assert plan['title'] not in result['pwa-preparation/icon.svg']
    assert 'does not make this prototype installable' in result['pwa-preparation/README.md']


def test_completed_export_contains_pwa_preparation_and_retains_source_hashes(service):
    project=create(service)
    run,_=service.queue(project)
    service.execute(run)
    with zipfile.ZipFile(io.BytesIO(service.download(project))) as archive:
        manifest=json.loads(archive.read('pwa-preparation/manifest.webmanifest'))
        assert manifest['display']=='standalone'
        assert b'rel="manifest"' not in archive.read('static/index.html')
        assert 'service-worker.js' not in archive.namelist()
