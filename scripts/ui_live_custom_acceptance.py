"""Explicit RatioLab live-delivery acceptance; no AI calls, approvals or source changes.

Refuses anything except an already completed/reviewed local Ollama custom API-v2 project.
Only a new temporary isolated preview session is mutated. Generated Python remains in Docker.
"""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import UUID, uuid4
import zipfile

from playwright.sync_api import expect, sync_playwright

from app.custom_api import approved_api

BASE='http://127.0.0.1:8000'
PREVIEW='http://127.0.0.1:8002'
DEFAULT_PROJECT='6fe0ed71-664f-439d-a2ec-a4608d919937'
FIELDS=('ingredient','quantity','original_servings','target_servings')


def preflight(snapshot,status):
    if status.get('provider')!='ollama' or status.get('execution_mode')!='local_model' or snapshot.get('provider')!='ollama':
        raise ValueError('Acceptance requires the actual local Ollama workspace/project, not mock or cloud')
    if snapshot.get('state')!='completed' or not snapshot.get('approved'):
        raise ValueError('Complete the approved project first; this runner never starts generation or approves plans')
    if snapshot.get('build_strategy')!='custom' or not snapshot.get('custom_api_contract'):
        raise ValueError('RatioLab acceptance requires custom API-v2 source')
    if not snapshot.get('browser_source_review',{}).get('reviewed'):
        raise ValueError('Explicit review of the exact tested browser source is required before acceptance')
    if {agent['name'] for agent in snapshot.get('agents',[])}!={'Planning','Development','Quality'}:
        raise ValueError('Exactly three product identities are required')
    if not any(q.get('executed') and q.get('status')=='passed' and q.get('attempt')==snapshot['repairs'] for q in snapshot.get('quality',[])):
        raise ValueError('Executed passing Quality evidence is required')
    api=approved_api(snapshot['plan'])
    scale=next((e for e in api.endpoints if e.method=='POST' and e.path=='/api/scale'),None)
    state=next((e for e in api.endpoints if e.method=='GET' and e.path=='/api/state'),None)
    if not scale or not state or {f.name for f in scale.request}!=set(FIELDS) or 'scaled_quantity' not in {f.name for f in scale.response}:
        raise ValueError('This runner tests the approved RatioLab field contract only; do not apply it to another domain')
    successful={case.status for case in api.cases if case.method=='POST' and case.path=='/api/scale' and case.status<300}
    if len(successful)!=1:
        raise ValueError('Review the exact successful scale status before running acceptance')
    return successful.pop()


def field(page,name,overrides):
    if name in overrides:
        control=page.locator('[id='+json.dumps(overrides[name])+']')
    else:
        control=page.locator('[name='+json.dumps(name)+'],[id='+json.dumps(name)+']')
        if control.count()!=1:
            label={'ingredient':r'ingredient|اسم المكون','quantity':r'quantity|الكمية',
                   'original_servings':r'original.*serving|الحصص الأصلية','target_servings':r'target.*serving|الحصص المطلوبة'}[name]
            control=page.get_by_label(re.compile(label,re.I))
    expect(control).to_have_count(1)
    expect(control).to_be_visible()
    assert control.evaluate('(el)=>!!(el.labels?.length || el.getAttribute("aria-label") || el.getAttribute("aria-labelledby"))'), 'Input lacks an accessible label: '+name
    return control


def request(page,path,values=None):
    return page.evaluate('''async ({path,values})=>{
        const response=await fetch(path,values===null?{}:{method:'POST',body:new URLSearchParams(values)});
        return {status:response.status,body:await response.json()};
    }''',{'path':path,'values':values})


def calculate(page,overrides,quantity,original,target,expected):
    for name,value in zip(FIELDS,('Flour',quantity,original,target)):
        field(page,name,overrides).fill(value)
    # Keyboard submission must exercise actual UI behavior, rather than replacing it with an API call.
    field(page,'target_servings',overrides).press('Enter')
    expect(page.locator('body')).to_contain_text(str(expected),timeout=60000)
    state=request(page,'api/state')
    assert state['status']==200 and state['body']['scaled_quantity']==expected,state
    assert state['body']['ingredient']=='Flour'
    return state['body']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',default=DEFAULT_PROJECT)
    parser.add_argument('--field-id',action='append',default=[],metavar='FIELD=DOM_ID',
                        help='Explicit DOM binding only when generated IDs differ from approved API names')
    args=parser.parse_args()
    UUID(args.project)
    overrides={}
    for binding in args.field_id:
        name,separator,identifier=binding.partition('=')
        if not separator or name not in FIELDS or not identifier or name in overrides:
            parser.error('Each field binding must name one approved field and a nonempty unique DOM ID')
        overrides[name]=identifier
    output=Path('.local/live-custom-acceptance')/args.project/uuid4().hex
    output.mkdir(parents=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
        session=None
        errors,external,forbidden=[],[],[]
        result={'classification':'Live custom RatioLab engineering browser acceptance; not personal user/supervisor UAT',
                'project_id':args.project,'result':'failed','ai_requests_sent':0}
        try:
            status=context.request.get(BASE+'/api/provider-status').json()
            snapshot=context.request.get(BASE+'/api/projects/'+args.project).json()
            successful_status=preflight(snapshot,status)
            result.update(run_id=snapshot['run_id'],plan_version=snapshot['plan_version'],plan_digest=snapshot['plan_digest'],
                          provider=snapshot['provider'],model=status['model'],field_id_overrides=overrides)
            download=context.request.get(BASE+'/api/projects/'+args.project+'/download?run_id='+snapshot['run_id'])
            assert download.status==200
            (output/'project.zip').write_bytes(download.body())
            with zipfile.ZipFile(io.BytesIO(download.body())) as archive:
                assert sum(item.file_size for item in archive.infolist())<=5_000_000
                required={'API_CONTRACT.json','APPROVED_PLAN.json','QUALITY.json','AGENT_EVIDENCE.json','USER_GUIDE.md','DEVELOPER_GUIDE.md'}
                assert required<=set(archive.namelist()) and 'state.json' not in archive.namelist()
                for source in snapshot['files']:
                    if source['attempt']==snapshot['repairs']:
                        assert sha256(archive.read(source['path'])).hexdigest()==source['sha256'],source['path']
                evidence=json.loads(archive.read('AGENT_EVIDENCE.json'))
                assert evidence['run_id']==snapshot['run_id'] and evidence['plan_digest']==snapshot['plan_digest']
                assert {a['name'] for a in evidence['agents']}=={'Planning','Development','Quality'}
            response=context.request.post(BASE+'/api/projects/'+args.project+'/preview',data={'run_id':snapshot['run_id']})
            assert response.status==200,response.text()
            session=response.json()
            assert session.get('interactive') and urlsplit(session['url']).scheme=='http'
            assert urlsplit(session['url']).netloc=='127.0.0.1:8002'

            def restrict(route):
                url=route.request.url
                if not url.startswith((BASE+'/',PREVIEW+'/')):
                    external.append(url)
                    route.abort()
                elif url.startswith(BASE+'/api/') and route.request.method not in {'GET','HEAD'}:
                    forbidden.append(url)
                    route.abort()
                else:
                    route.continue_()
            context.route('**/*',restrict)
            page=context.new_page()
            page.on('pageerror',lambda error:errors.append(str(error)))
            root=page.goto(session['url'],timeout=60000)
            assert root and root.status==200 and "connect-src 'self'" in root.headers.get('content-security-policy','')
            expect(page.locator('h1')).to_be_visible()
            initial=request(page,'api/state')
            assert initial['status']==200 and initial['body']['scaled_quantity'] is None,initial
            saved=calculate(page,overrides,'125','4','6',187.5)
            valid={'ingredient':'Flour','quantity':'125','original_servings':'4','target_servings':'6'}
            invalid=[{**valid,'ingredient':''},{**valid,'quantity':'0'},{**valid,'quantity':'-1'},
                     {**valid,'quantity':'nan'},{**valid,'quantity':'inf'},
                     {**valid,'original_servings':'1.5'},{**valid,'original_servings':'0'},
                     {**valid,'target_servings':'101'}]
            for values in invalid:
                rejected=request(page,'api/scale',values)
                assert rejected['status']==400,rejected
                assert request(page,'api/state')['body']==saved
            independent=request(page,'api/scale',{**valid,'quantity':'9','original_servings':'2','target_servings':'3'})
            assert independent['status']==successful_status and independent['body']['scaled_quantity']==13.5,independent
            page.reload(timeout=60000)
            expect(page.locator('body')).to_contain_text('13.5',timeout=60000)
            page.screenshot(path=str(output/'desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            mobile=calculate(page,overrides,'50','4','3',37.5)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2')
            field(page,'quantity',overrides).fill('-1')
            field(page,'target_servings',overrides).press('Enter')
            # Native validity UI or a visible custom error must explain the rejected input.
            native=page.locator('input:invalid').count()>0
            if not native:
                expect(page.locator('[role="alert"]').filter(has_text=re.compile(r'\S')).first).to_be_visible(timeout=10000)
            assert request(page,'api/state')['body']==mobile
            page.reload(timeout=60000)
            expect(page.locator('body')).to_contain_text('37.5',timeout=60000)
            page.screenshot(path=str(output/'mobile.png'),full_page=True)
            assert page.evaluate("fetch('http://127.0.0.1:8000/api/projects').then(()=>false).catch(()=>true)")
            assert not errors and not external and not forbidden,(errors,external,forbidden)
            result.update(result='passed',zip_source_hashes='passed',exactly_three_agents=True,
                          actual_docker_preview=True,backend_invalid_preserves=True,keyboard_mobile_reload='passed',
                          isolated_controller_boundary='passed',browser_errors=errors,external_requests=external)
        except Exception as error:
            # Fixed evidence type only; avoid copying arbitrary provider/response text into a shared report.
            result.update(failure_type=type(error).__name__,browser_errors=errors,external_requests=external)
            raise
        finally:
            if session:
                try:
                    closed=context.request.post(BASE+'/api/previews/'+session['session_id']+'/close')
                    result['preview_session_closed']=closed.status==200
                except Exception:
                    result['preview_session_closed']=False
            try:
                result['global_attempts_after']=context.request.get(BASE+'/api/provider-status').json().get('live_attempts_used')
            except Exception:
                result['global_attempts_after']=None
            (output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
            print(json.dumps(result))
            print('Evidence:',output)
            browser.close()


if __name__=='__main__':
    main()
