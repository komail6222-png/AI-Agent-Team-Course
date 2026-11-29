"""Check custom-profile discovery and workspace themes without AI calls or project mutations."""
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    base='http://127.0.0.1:8000'
    output=Path('.local/custom-workspace-ui')
    output.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000})
        page=context.new_page()
        errors=[]
        mutations=[]
        context.on('request',lambda request:mutations.append(request.url) if request.method not in {'GET','HEAD'} else None)
        page.on('pageerror',lambda error:errors.append(str(error)))
        before=context.request.get(base+'/api/provider-status').json()['live_attempts_used']
        page.goto(base)
        expect(page.locator('#theme-toggle')).to_be_visible()
        expect(page.locator('#provider-badge')).not_to_have_text('Connecting…')
        page.locator('#custom-sample').click()
        expect(page.locator('#web-profile')).to_have_value('custom')
        assert 'RatioLab' in page.locator('#idea').input_value()
        page.evaluate('scrollTo(0,0)')
        page.screenshot(path=str(output/'light-desktop.png'),full_page=True)
        page.locator('#theme-toggle').click()
        expect(page.locator('html')).to_have_attribute('data-theme','dark')
        page.reload()
        expect(page.locator('html')).to_have_attribute('data-theme','dark')
        expect(page.locator('#web-profile')).to_have_value('custom')
        page.screenshot(path=str(output/'dark-desktop.png'),full_page=True)
        page.set_viewport_size({'width':390,'height':844})
        page.locator('#language-toggle').click()
        expect(page.locator('html')).to_have_attribute('dir','rtl')
        expect(page.locator('#theme-toggle')).to_have_text('☀ فاتح')
        assert 'RatioLab' in page.locator('#idea').input_value()  # Source text is never translated.
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2')
        page.screenshot(path=str(output/'dark-mobile-ar.png'),full_page=True)
        page.locator('#theme-toggle').focus()
        page.keyboard.press('Enter')
        expect(page.locator('html')).to_have_attribute('data-theme','light')
        page.screenshot(path=str(output/'light-mobile-ar.png'),full_page=True)
        after=context.request.get(base+'/api/provider-status').json()['live_attempts_used']
        # A separate authorized evaluation may run concurrently; this UI never sends model mutations.
        assert not errors and not mutations,(errors,mutations)
        result={'desktop_mobile':'passed','themes_persist':'passed','arabic_rtl':'passed','source_text_preserved':True,
                'browser_errors':errors,'ai_requests_sent_by_this_script':0,'observed_global_attempts':[before,after]}
        (output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(result))
        browser.close()


if __name__=='__main__':
    main()
