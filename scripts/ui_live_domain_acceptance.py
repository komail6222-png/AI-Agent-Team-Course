"""Real FairGroups/DateSpan custom-delivery acceptance, never generation or automatic approval.

Runs only on completed source-reviewed local Ollama projects. Writes only temporary 8002 preview state.
"""
import argparse
from collections import Counter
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
from scripts.ui_live_custom_acceptance import BASE, PREVIEW, request

DOMAINS={
    'groups':{
        'route':'/api/allocate','fields':('people','groups'),'response':{'counts','total'},
        'initial':{'counts':[],'total':0},'desktop':{'people':'23','groups':'4'},
        'desktop_expected':{'counts':[6,6,6,5],'total':23},
        'mobile':{'people':'10','groups':'3'},'mobile_expected':{'counts':[4,3,3],'total':10},
        'novel':{'people':'17','groups':'5'},'novel_expected':{'counts':[4,4,3,3,3],'total':17},
        'invalid':[{'people':'23','groups':'0'},{'people':'-1','groups':'4'},
                   {'people':'23','groups':'1.5'},{'people':'1001','groups':'4'}],
        'labels':{'people':r'people|participants|الأشخاص|المشاركين','groups':r'groups|المجموعات'},
        'submit':r'allocate|balance|generate|create groups|calculate|وزّع|توزيع',
    },
    'dates':{
        'route':'/api/difference','fields':('start_date','end_date'),'response':{'days','start_date','end_date'},
        'initial':{'days':None,'start_date':None,'end_date':None},
        'desktop':{'start_date':'2024-02-28','end_date':'2024-03-01'},
        'desktop_expected':{'days':2,'start_date':'2024-02-28','end_date':'2024-03-01'},
        'mobile':{'start_date':'2026-01-01','end_date':'2026-01-11'},
        'mobile_expected':{'days':10,'start_date':'2026-01-01','end_date':'2026-01-11'},
        'novel':{'start_date':'2024-02-29','end_date':'2024-03-02'},
        'novel_expected':{'days':2,'start_date':'2024-02-29','end_date':'2024-03-02'},
        'invalid':[{'start_date':'2024-02-30','end_date':'2024-03-01'},
                   {'start_date':'2026-01-11','end_date':'2026-01-01'},
                   {'start_date':'','end_date':'2026-01-11'},
                   {'start_date':'01/01/2026','end_date':'2026-01-11'},
                   {'start_date':'20240228','end_date':'2024-03-01'},
                   {'start_date':'2024-+2-28','end_date':'2024-03-01'},
                   {'start_date':'2024-02-+1','end_date':'2024-03-01'},
                   {'start_date':'2024-02- 1','end_date':'2024-03-01'}],
        'labels':{'start_date':r'start.*date|from.*date|تاريخ البداية','end_date':r'end.*date|to.*date|تاريخ النهاية'},
        'submit':r'calculate|difference|compare|count days|احسب|حساب',
    },
}


def preflight(snapshot,status,domain):
    if domain not in DOMAINS:
        raise ValueError('Choose an explicitly supported acceptance domain')
    if status.get('provider')!='ollama' or status.get('execution_mode')!='local_model' or snapshot.get('provider')!='ollama':
        raise ValueError('Only actual local Ollama custom delivery is accepted, never mock or cloud')
    if snapshot.get('state')!='completed' or not snapshot.get('approved') or not snapshot.get('browser_source_review',{}).get('reviewed'):
        raise ValueError('Complete and explicitly approve/review this source first; runner performs no approvals')
    if snapshot.get('build_strategy')!='custom' or not snapshot.get('custom_api_contract'):
        raise ValueError('Custom API-v2 project required')
    if {a['name'] for a in snapshot.get('agents',[])}!={'Planning','Development','Quality'}:
        raise ValueError('Exactly three identities required')
    if not any(q.get('attempt')==snapshot.get('repairs') and q.get('executed') and q.get('status')=='passed' for q in snapshot.get('quality',[])):
        raise ValueError('Executed passing Quality evidence required')
    api=approved_api(snapshot['plan'])
    spec=DOMAINS[domain]
    route=next((e for e in api.endpoints if e.method=='POST' and e.path==spec['route']),None)
    state=next((e for e in api.endpoints if e.method=='GET' and e.path=='/api/state'),None)
    if (not route or not state or {f.name for f in route.request}!=set(spec['fields'])
            or not spec['response']<={f.name for f in route.response}
            or not spec['response']<={f.name for f in state.response}):
        raise ValueError('Approved contract differs from the explicitly expected domain; review rather than guessing fields')
    inputs={f.name:f for f in route.request}
    outputs={f.name:f for f in route.response}
    restored={f.name:f for f in state.response}
    expected_types={'counts':'array','total':'integer'} if domain=='groups' else {'days':'integer','start_date':'string','end_date':'string'}
    if any(outputs[name].type!=kind or restored[name].type!=kind for name,kind in expected_types.items()):
        raise ValueError('Approved response types differ from the expected domain contract')
    if domain=='groups':
        if any(inputs[name].type!='integer' or inputs[name].minimum!=1 or inputs[name].maximum!=maximum
               for name,maximum in (('people',1000),('groups',100))):
            raise ValueError('Review the exact approved integer input bounds before group acceptance')
    elif any(inputs[name].type!='string' for name in spec['fields']) or any(not restored[name].nullable for name in expected_types):
        raise ValueError('Date acceptance requires ISO string inputs and nullable initial-state fields')
    statuses={c.status for c in api.cases if c.method=='POST' and c.path==spec['route'] and c.status<300}
    if len(statuses)!=1:
        raise ValueError('Exact approved successful route status is required')
    return statuses.pop()


def control(page,spec,name,overrides):
    selector='[id='+json.dumps(overrides[name])+']' if name in overrides else '[name='+json.dumps(name)+'],[id='+json.dumps(name)+']'
    locator=page.locator(selector)
    if name not in overrides and locator.count()!=1:
        locator=page.get_by_label(re.compile(spec['labels'][name],re.I))
    expect(locator).to_have_count(1)
    expect(locator).to_be_visible()
    assert locator.evaluate('(el)=>!!(el.labels?.length||el.getAttribute("aria-label")||el.getAttribute("aria-labelledby"))'), 'Input has no accessible label: '+name
    return locator


def expected_body(actual,expected):
    assert isinstance(actual,dict)
    assert expected.keys()<=actual.keys(),(actual,expected)
    assert {key:actual.get(key) for key in expected}==expected,(actual,expected)


def visible_result(page,domain,expected):
    if domain=='dates':
        expect(page.locator('body')).to_contain_text(re.compile(r'\b'+str(expected['days'])+r'\b'),timeout=60000)
    else:
        # Readability matters: repeated counts must actually appear as separated text, not hidden inputs.
        page.wait_for_function(r'''({expected})=>{
            const numbers=(document.body.innerText.match(/\b\d+\b/g)||[]);
            return expected.every(n=>numbers.filter(x=>x===String(n)).length>=expected.filter(x=>x===n).length);
        }''',arg={'expected':expected['counts']},timeout=60000)
        counts=Counter(int(value) for value in re.findall(r'\b\d+\b',page.locator('body').inner_text()))
        assert all(counts[value]>=number for value,number in Counter(expected['counts']).items())


def submit_ui(page,domain,spec,values,expected,overrides,keyboard,submit_id):
    for name,value in values.items():
        control(page,spec,name,overrides).fill(value)
    if keyboard:
        control(page,spec,spec['fields'][-1],overrides).press('Enter')
    else:
        button=page.locator('[id='+json.dumps(submit_id)+']') if submit_id else page.get_by_role('button',name=re.compile(spec['submit'],re.I))
        expect(button).to_have_count(1)
        button.click()
    visible_result(page,domain,expected)
    saved=request(page,'api/state')
    assert saved['status']==200
    expected_body(saved['body'],expected)
    return saved['body']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--domain',required=True,choices=tuple(DOMAINS))
    parser.add_argument('--project',required=True)
    parser.add_argument('--field-id',action='append',default=[],metavar='FIELD=DOM_ID')
    parser.add_argument('--submit-id',help='Explicit reviewed submit-button DOM ID when its label differs')
    args=parser.parse_args()
    UUID(args.project)
    spec=DOMAINS[args.domain]
    overrides={}
    for binding in args.field_id:
        name,separator,identifier=binding.partition('=')
        if not separator or name not in spec['fields'] or not identifier or name in overrides:
            parser.error('Bindings require distinct approved field names and nonempty DOM IDs')
        overrides[name]=identifier
    output=Path('.local/live-domain-acceptance')/args.domain/args.project/uuid4().hex
    output.mkdir(parents=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
        session=None
        errors,external,forbidden=[],[],[]
        result={'classification':'Live custom domain engineering browser acceptance; not personal user or supervisor UAT',
                'domain':args.domain,'project_id':args.project,'result':'failed','ai_requests_sent':0}
        try:
            status=context.request.get(BASE+'/api/provider-status').json()
            snapshot=context.request.get(BASE+'/api/projects/'+args.project).json()
            success=preflight(snapshot,status,args.domain)
            result.update(run_id=snapshot['run_id'],plan_version=snapshot['plan_version'],plan_digest=snapshot['plan_digest'],
                          provider=snapshot['provider'],model=status['model'],field_id_overrides=overrides,submit_id=args.submit_id)
            downloaded=context.request.get(BASE+'/api/projects/'+args.project+'/download?run_id='+snapshot['run_id'])
            assert downloaded.status==200
            raw=downloaded.body()
            (output/'project.zip').write_bytes(raw)
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                assert sum(info.file_size for info in archive.infolist())<=5_000_000
                assert {'API_CONTRACT.json','APPROVED_PLAN.json','QUALITY.json','AGENT_EVIDENCE.json','USER_GUIDE.md','DEVELOPER_GUIDE.md'}<=set(archive.namelist())
                assert 'state.json' not in archive.namelist()
                for source in snapshot['files']:
                    if source['attempt']==snapshot['repairs']:
                        assert sha256(archive.read(source['path'])).hexdigest()==source['sha256'],source['path']
                evidence=json.loads(archive.read('AGENT_EVIDENCE.json'))
                assert evidence['run_id']==snapshot['run_id'] and evidence['plan_digest']==snapshot['plan_digest']
                assert {a['name'] for a in evidence['agents']}=={'Planning','Development','Quality'}
            opened=context.request.post(BASE+'/api/projects/'+args.project+'/preview',data={'run_id':snapshot['run_id']})
            assert opened.status==200,opened.text()
            session=opened.json()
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
            assert initial['status']==200
            expected_body(initial['body'],spec['initial'])
            saved=submit_ui(page,args.domain,spec,spec['desktop'],spec['desktop_expected'],overrides,False,args.submit_id)
            for values in spec['invalid']:
                rejected=request(page,spec['route'].lstrip('/'),values)
                assert rejected['status']==400,rejected
                assert request(page,'api/state')['body']==saved
            novel=request(page,spec['route'].lstrip('/'),spec['novel'])
            assert novel['status']==success,novel
            expected_body(novel['body'],spec['novel_expected'])
            page.reload(timeout=60000)
            visible_result(page,args.domain,spec['novel_expected'])
            page.screenshot(path=str(output/'desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            mobile=submit_ui(page,args.domain,spec,spec['mobile'],spec['mobile_expected'],overrides,True,args.submit_id)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2')
            page.reload(timeout=60000)
            visible_result(page,args.domain,spec['mobile_expected'])
            expected_body(request(page,'api/state')['body'],mobile)
            page.screenshot(path=str(output/'mobile.png'),full_page=True)
            assert page.evaluate("fetch('http://127.0.0.1:8000/api/projects').then(()=>false).catch(()=>true)")
            assert not errors and not external and not forbidden,(errors,external,forbidden)
            result.update(result='passed',zip_source_hashes='passed',exactly_three_agents=True,actual_docker_preview=True,
                          click_and_keyboard_mobile_reload='passed',invalid_preserves=True,
                          isolated_controller_boundary='passed',browser_errors=errors,external_requests=external)
        except Exception as error:
            result.update(failure_type=type(error).__name__,browser_errors=errors,external_requests=external)
            raise
        finally:
            if session:
                try:
                    result['preview_session_closed']=context.request.post(BASE+'/api/previews/'+session['session_id']+'/close').status==200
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
