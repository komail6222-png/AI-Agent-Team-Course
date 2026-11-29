"""Read-only UI check using explicitly intercepted controller fixtures, never live AI evidence."""
import argparse
import copy
import json
from pathlib import Path
import sys
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def make_fixture():
    # Trusted development fixtures only; never imported by the application runtime.
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root/'tests'))
    from test_custom_api import APIProvider
    from conftest import SimulatedSandbox
    from app.config import Settings
    from app.db import database,Base
    from app.service import ProjectService
    from app.schemas import CreateProject,ApprovePlan
    folder=root/'.local'/'custom-api-ui'/uuid4().hex
    folder.mkdir(parents=True)
    settings=Settings(_env_file=None,local_preview=True,database_url='sqlite:///'+str(folder/'test.db'),
        artifact_root=folder/'artifacts',live_control_path=folder/'control.json',local_call_limit=100)
    engine,sessions=database(settings.database_url)
    Base.metadata.create_all(engine)
    service=ProjectService(sessions,settings,SimulatedSandbox(['failed']))
    service.provider=APIProvider()
    try:
        project,_=service.create(CreateProject(idea='CONTROLLER UI FIXTURE ONLY - no AI inference',kind='web',web_profile='custom',custom_api_contract=True,request_key=str(uuid4())))
        service.make_plan(service.snapshot(project)['run_id'])
        plan=service.snapshot(project)
        service.approve(project,ApprovePlan(version=1,digest=plan['plan_digest'],requirements_approved=True,design_approved=True))
        run,_=service.queue(project)
        service.execute(run)
        return {'plan':plan,'backend_failure':service.snapshot(project),'fixture_only':True}
    finally:
        service.close()
        engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture',type=Path)
    args=parser.parse_args()
    data=json.loads(args.fixture.read_text(encoding='utf-8')) if args.fixture else make_fixture()
    assert data['fixture_only'] is True
    data['partial_planning']=copy.deepcopy(data['plan'])
    draft=copy.deepcopy(data['plan']['plan'])
    draft['requirements'][0]['description']='Source sentinel <img src=x onerror=alert(1)>'
    data['partial_planning'].update(state='needs_review',plan=None,plan_digest=None,approved=False,
        error='API design did not validate; no complete plan accepted.',planning_checkpoints=[
            {'stage':'planning','validated':True,'complete_plan':False,'output':draft}])
    base='http://127.0.0.1:8000'
    output=Path('.local/custom-api-ui')
    output.mkdir(exist_ok=True,parents=True)
    phase='plan'
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000})
        page=context.new_page()
        errors=[]
        mutations=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        def intercept(route):
            if route.request.method not in {'GET','HEAD'}:
                mutations.append(route.request.url)
                route.abort()
            elif route.request.url.split('?')[0]==base+'/api/projects/'+data['plan']['id']:
                route.fulfill(json=data[phase])
            else:
                route.continue_()
        context.route('**/api/**',intercept)
        page.goto(base+'/?project='+data['plan']['id'])
        expect(page.locator('#custom-api-contract')).to_be_visible()
        expect(page.locator('#custom-api-contract')).to_contain_text('/api/scale')
        expect(page.locator('#custom-api-contract')).to_contain_text('Planned browser targets: REQ-03')
        expect(page.locator('#start-preview')).to_be_disabled()
        page.locator('#custom-api-contract details').click()
        expect(page.locator('#custom-api-contract pre')).to_contain_text('"last": 7')
        page.screenshot(path=str(output/'contract-desktop.png'),full_page=True)
        phase='partial_planning'
        page.reload()
        expect(page.locator('#planning-partial')).to_contain_text('Planning draft · incomplete')
        page.locator('#planning-partial summary').click()
        expect(page.locator('#planning-partial')).to_contain_text('Source sentinel <img')
        assert page.locator('#planning-partial img').count()==0
        assert page.locator('#plan-content input[type=checkbox]').count()==0
        expect(page.locator('#start-preview')).to_be_disabled()
        page.set_viewport_size({'width':390,'height':844})
        page.locator('#language-toggle').click()
        expect(page.locator('#planning-partial')).to_contain_text('غير مكتملة')
        expect(page.locator('#planning-partial')).to_contain_text('Source sentinel <img')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
        page.screenshot(path=str(output/'planning-partial-ar.png'),full_page=True)
        page.locator('#language-toggle').click()
        page.set_viewport_size({'width':1440,'height':1000})
        phase='backend_failure'
        page.reload()
        page.locator('#tab-quality').click()
        expect(page.locator('.backend-check-card')).to_have_count(3)
        expect(page.locator('#quality-content')).to_contain_text('Final acceptance checks pending')
        expect(page.locator('#start-preview')).to_be_disabled()
        page.set_viewport_size({'width':390,'height':844})
        page.locator('#language-toggle').click()
        expect(page.locator('html')).to_have_attribute('dir','rtl')
        expect(page.locator('#quality-content')).to_contain_text('الخادم فقط')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
        page.screenshot(path=str(output/'backend-mobile-ar.png'),full_page=True)
        assert not mutations and not errors,(mutations,errors)
        result={'fixture_only':True,'typed_contract_review':'passed','partial_backend_evidence_not_final_acceptance':'passed',
                'partial_planning_readonly_inert_source':'passed','arabic_mobile':'passed','browser_errors':errors,'ai_requests':0,'api_mutations':0}
        (output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(result))
        browser.close()


if __name__=='__main__':
    main()
