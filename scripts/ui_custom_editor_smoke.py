"""Exercise actual editor endpoints through an isolated controller fixture and the real workspace UI; no AI."""
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root/'tests'))
    from conftest import SimulatedSandbox
    from test_custom_api import create
    from test_custom_contract_editing import edit
    from app.config import Settings
    from app.db import Base, database
    from app.main import create_app
    from app.service import ProjectService

    output = root/'.local'/'custom-editor-ui'/uuid4().hex
    output.mkdir(parents=True)
    settings = Settings(_env_file=None,local_preview=True,database_url='sqlite:///'+str(output/'fixture.db'),
        provider='mock',openai_api_key='',live_call_limit=0,local_call_limit=100,
        artifact_root=output/'artifacts',live_control_path=output/'control.json')
    engine,sessions = database(settings.database_url)
    Base.metadata.create_all(engine)
    service = ProjectService(sessions,settings,SimulatedSandbox())
    project = create(service)
    before = service.snapshot(project)
    errors,mutations = [],[]
    try:
        with TestClient(create_app(settings,service)) as client, sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={'width':1440,'height':1000})
            def intercept(route):
                request = route.request
                path = urlsplit(request.url).path
                if request.method not in {'GET','HEAD'}:
                    mutations.append(path)
                    assert path == f'/api/projects/{project}/revise-custom-contract'
                response = client.request(request.method,path+'?'+urlsplit(request.url).query,
                    content=request.post_data_buffer,headers={'Content-Type':'application/json'})
                route.fulfill(status=response.status_code,body=response.content,
                              content_type=response.headers.get('content-type','application/json'))
            # Serve the workspace page and assets from the same isolated app; no server on :8000 is needed.
            context.route('http://127.0.0.1:8000/**',intercept)
            page = context.new_page()
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:8000/?project={project}')
            page.locator('#edit-custom-contract').click()
            dialog = page.locator('#custom-contract-dialog')
            expect(dialog).to_be_visible()
            expected = page.locator('#custom-case-expected-1')
            expected.fill('{broken')
            page.locator('#save-custom-contract').click()
            expect(page.locator('#custom-contract-error')).to_contain_text('valid JSON')
            assert not mutations
            expected.fill('{"last":10.5}')
            page.locator('#custom-case-values-1').fill('{"amount":"3.5","factor":"3"}')
            for index in [2,4]:
                page.locator('#custom-case-expected-'+str(index)).fill('{"last":10.5}')
            page.locator('#custom-design-narrative').fill('Python calculates quantities using the reviewed API; a labelled form restores JSON state.')
            page.locator('#custom-assumptions').fill('["Latest successful state persists in the reviewed JSON working directory."]')
            page.screenshot(path=str(output/'editor-desktop.png'),full_page=True)
            page.locator('#save-custom-contract').click()
            expect(dialog).not_to_be_visible()
            after = service.snapshot(project)
            assert after['plan_version'] == 2 and not after['approved'] and after['calls'] == before['calls']
            assert after['plan']['assumptions'] == ['Latest successful state persists in the reviewed JSON working directory.']
            assert service.snapshot(project,before['run_id'])['plan'] == before['plan']
            # Stale concurrent edits must show a useful error and keep the draft visible.
            page.locator('#edit-custom-contract').click()
            newer = edit(after).model_copy(update={'design_narrative':'Another reviewed Python architecture with the same approved API field definitions.'})
            service.revise_custom_contract(project,newer)
            page.locator('#save-custom-contract').click()
            expect(page.locator('#custom-contract-error')).to_contain_text('current plan version')
            expect(dialog).to_be_visible()
            page.keyboard.press('Escape')
            page.reload()
            page.set_viewport_size({'width':390,'height':844})
            page.locator('#language-toggle').click()
            page.locator('#edit-custom-contract').click()
            expect(page.locator('#custom-contract-heading')).to_have_text('راجع API وأمثلة القبول')
            assert 'REQ-01' in page.locator('#custom-api-json').input_value()
            assert page.locator('#custom-case-expected-1').input_value() == '{\n  "last": 10.5\n}'
            assert page.locator('#custom-contract-dialog').evaluate('el => el.scrollWidth <= el.clientWidth + 2')
            page.screenshot(path=str(output/'editor-ar-mobile.png'),full_page=True)
            assert not errors
            assert len(mutations) == 2 and len(service.snapshot(project)['calls']) == len(before['calls'])
            result = {'classification':'Isolated controller/UI fixture, not live generation',
                'valid_edit_new_version':'passed','invalid_json_no_request':'passed','stale_edit_preserves_draft':'passed',
                'old_plan_preserved':'passed','fresh_approval_required':True,'arabic_mobile':'passed',
                'browser_errors':errors,'real_ai_calls':0}
            (output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
            print(json.dumps(result))
            browser.close()
    finally:
        service.close()
        engine.dispose()


if __name__ == '__main__':
    main()
