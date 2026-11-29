"""Real workspace UI, isolated controller fixture; no inference or generated-source execution."""
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from app.main import create_app
from test_custom_api import APIProvider, create


def test_quality_review_blockers_are_visible_localized_and_inert_in_real_workspace(service):
    original='New project — <img src=x onerror="window.reviewExecuted=1"> Fix the restore callback.'

    class BlockedReview(APIProvider):
        def complete(self,stage,schema,context,system):
            if stage=='custom_quality_review':
                return {'ready':False,'requirement_ids':['REQ-01','REQ-02','REQ-03'],
                        'blockers':[original,'Keep the accepted tests unchanged.'],
                        'pending_browser_checks':['Verify keyboard submission in the browser.']},0
            return super().complete(stage,schema,context,system)

    project=create(service,BlockedReview())
    run,_=service.queue(project)
    service.execute(run)
    before=service.snapshot(project)
    errors=[]
    with TestClient(create_app(service.settings,service)) as client, sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True)
        context=browser.new_context(viewport={'width':1280,'height':900})

        def intercept(route):
            request=route.request
            address=urlsplit(request.url)
            assert address.netloc=='127.0.0.1:8000', 'No generated preview or external request is permitted'
            assert request.method in {'GET','HEAD'}, 'Review display must not change project state'
            response=client.request(request.method,address.path+'?'+address.query)
            route.fulfill(status=response.status_code,body=response.content,
                          content_type=response.headers.get('content-type','application/json'))

        context.route('**/*',intercept)
        page=context.new_page()
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(f'http://127.0.0.1:8000/?project={project}')
        expect(page.locator('#next-step-title')).to_have_text('Final guides need review')
        page.locator('#next-step-action').click()
        latest = page.locator('#quality-content .source-consistency-review')
        expect(latest).to_be_visible()
        expect(latest).to_contain_text('Browser checks pending at this review')
        expect(latest).to_contain_text('Verify keyboard submission in the browser.')
        expect(page.locator('#download')).to_have_text('Download partial ZIP ↓')
        expect(page.locator('#mobile-download')).to_be_hidden()
        page.locator('[data-tab="activity"]').click()
        card=page.locator('#activity-list .source-consistency-review')
        expect(card).to_be_visible()
        expect(card.locator('h4')).to_have_text('Quality source and guide review')
        expect(card.locator('.finding-message').first).to_have_text(original)
        expect(card.locator('.quality-metadata')).to_contain_text('REQ-01, REQ-02, REQ-03')
        assert card.locator('img').count()==0 and page.evaluate('window.reviewExecuted===undefined')

        page.locator('#language-toggle').click()
        expect(card.locator('h4')).to_have_text('مراجعة الجودة للمصدر والأدلة')
        expect(card).to_contain_text('فحوص المتصفح المعلّقة وقت المراجعة')
        expect(card).to_contain_text('Verify keyboard submission in the browser.')
        expect(card.locator('.finding-message').first).to_have_text(original)
        expect(card).to_contain_text('اعتماد مصدر المتصفح ما زال مراجعة بشرية مستقلة.')
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
        page.locator('#language-toggle').click()
        expect(card.locator('h4')).to_have_text('Quality source and guide review')
        expect(card.locator('.finding-message').first).to_have_text(original)

        # Defensive display bounds also apply to a malformed API-shaped review payload.
        page.evaluate('''() => {
            const review={ready:false,requirement_ids:Array(25).fill('REQ-01'),blockers:Array(12).fill('x'.repeat(1400))};
            document.getElementById('activity-list').append(renderSourceReview(review,99));
        }''')
        bounded=page.locator('#source-consistency-review-99').locator('..')
        expect(bounded.locator('.finding-message')).to_have_count(8)
        assert all(len(text)==1000 for text in bounded.locator('.finding-message').all_text_contents())
        expect(bounded).to_contain_text('Only the bounded review excerpt is shown.')
        assert not errors
        browser.close()
    after=service.snapshot(project)
    for key in ('state','approved','plan_digest','files','calls','browser_source_review'):
        assert after[key]==before[key]

