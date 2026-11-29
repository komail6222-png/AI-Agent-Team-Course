"""Isolated controller browser check of explicit mobile ZIP; no inference or generated code execution."""
import io
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import uuid4
import zipfile

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from app.config import Settings
from app.db import Base, database
from app.main import create_app
from app.service import ProjectService


def main():
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root/'tests'))
    from conftest import SimulatedSandbox
    from test_custom_api import APIProvider, create
    folder=root/'.local/mobile-export-ui'/uuid4().hex
    folder.mkdir(parents=True)
    settings=Settings(_env_file=None,local_preview=True,database_url='sqlite:///'+str(folder/'test.db'),
                      artifact_root=folder/'artifacts',live_control_path=folder/'control.json')
    engine,sessions=database(settings.database_url)
    Base.metadata.create_all(engine)
    service=ProjectService(sessions,settings,SimulatedSandbox())
    try:
        with TestClient(create_app(settings,service)) as client, sync_playwright() as p:
            project=create(service,APIProvider())
            run,_=service.queue(project)
            service.execute(run)
            before=service.snapshot(project)
            assert before['state']=='completed'
            original=service.download(project)
            incomplete=create(service,APIProvider())
            browser=p.chromium.launch(headless=True)
            context=browser.new_context(viewport={'width':1280,'height':900},accept_downloads=True)
            errors,mutations,unexpected=[],[],[]
            page=context.new_page()
            page.on('pageerror',lambda error:errors.append(str(error)))

            def intercept(route):
                request=route.request
                url=urlsplit(request.url)
                if url.netloc!='127.0.0.1:8000' or request.method!='GET':
                    (mutations if request.method!='GET' else unexpected).append(request.url)
                    route.abort()
                    return
                response=client.get(url.path+('?' + url.query if url.query else ''))
                route.fulfill(status=response.status_code,headers=dict(response.headers),body=response.content)

            context.route('**/*',intercept)
            page.goto(f'http://127.0.0.1:8000/?project={project}')
            expect(page.locator('#mobile-download')).to_be_visible(timeout=15000)
            expect(page.locator('#mobile-download')).to_have_attribute('href',f'/api/projects/{project}/mobile-download?run_id={run}')
            with page.expect_download() as downloaded:
                page.locator('#mobile-download').click()
            target=folder/'mobile.zip'
            downloaded.value.save_as(target)
            with zipfile.ZipFile(target) as derivative, zipfile.ZipFile(io.BytesIO(original)) as approved:
                assert derivative.read('app.py')==approved.read('app.py')
                assert derivative.read('tests/test_app.py')==approved.read('tests/test_app.py')
                assert b'rel="manifest"' in derivative.read('static/index.html')
                assert json.loads(derivative.read('MOBILE_DELIVERY.json'))['device_installation_verified'] is False
            with zipfile.ZipFile(io.BytesIO(service.download(project))) as after_zip, zipfile.ZipFile(io.BytesIO(original)) as before_zip:
                assert {name:after_zip.read(name) for name in after_zip.namelist()}=={name:before_zip.read(name) for name in before_zip.namelist()}
            expect(page.locator('#mobile-download')).not_to_have_attribute('aria-busy','true')

            page.set_viewport_size({'width':390,'height':844})
            page.locator('#language-toggle').click()
            expect(page.locator('html')).to_have_attribute('dir','rtl')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2')
            page.screenshot(path=str(folder/'mobile-ar.png'),full_page=True)
            page.locator('#language-toggle').click()

            # Only isolated fixture bytes are damaged. The UI must surface the integrity failure.
            (service.store.directory(run,0)/'domain.py').write_text('# fixture tamper',encoding='utf-8')
            page.locator('#mobile-download').click()
            expect(page.locator('#error')).to_be_visible()
            expect(page.locator('#error')).to_contain_text('Restore the checkpoint')
            expect(page.locator('#mobile-download')).not_to_have_attribute('aria-busy','true')
            page.goto(f'http://127.0.0.1:8000/?project={incomplete}')
            expect(page.locator('#mobile-download')).to_be_hidden()
            assert not errors and not mutations and not unexpected,(errors,mutations,unexpected)
            after=service.snapshot(project)
            assert before['plan_digest']==after['plan_digest'] and before['approved']==after['approved']
            result={'classification':'Controller fixture browser check; not device installation or real Docker',
                    'mobile_download_preserves_original':'passed','incomplete_link_hidden':'passed',
                    'tamper_error_visible_and_loading_cleared':'passed','arabic_mobile':'passed',
                    'browser_errors':errors,'api_mutations':mutations,'external_requests':unexpected,
                    'real_ai_requests':0,'generated_python_executed':False}
            (folder/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
            print(json.dumps(result))
            print('Evidence:',folder)
            browser.close()
    finally:
        service.close()
        engine.dispose()


if __name__=='__main__':
    main()
