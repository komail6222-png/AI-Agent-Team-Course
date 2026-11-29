"""Controller fixtures are hand-written, not AI-generation evidence. Python execution stays in Docker."""
import io
import os
import zipfile

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agents import DevelopmentAgent, QualityAgent, PlanningAgent
from app.artifacts import ArtifactStore
from app.config import Settings
from app.custom_web import AUTHORED, ENVELOPE, PATHS, fingerprint, prepare_tests, validate_sources, plan_findings
from app.db import uid
from app.main import create_app
from app.preview_gateway import PreviewGateway
from app.providers import MockProvider, ProviderError
from app.sandbox import DockerSandbox
from app.schemas import ApprovePlan, CreateProject, Documentation, ReviewBrowserSource, RevisePlan, SourceFile, Plan, ResolveClarifications
from app.service import Conflict

PLAN = {'title':'Scale Studio', 'kind':'web', 'summary':'Scale a positive quantity and retain the most recent result.',
        'requirements':[{'id':'REQ-01','description':'Scale a positive quantity by a positive factor.',
                         'acceptance':'A quantity of 3.5 at factor 2 gives 7; negative input is rejected.'},
                        {'id':'REQ-02','description':'Retain the last successful result.',
                         'acceptance':'State returns 7 after scaling and remains 7 after an invalid request.'}],
        'design':'An accessible form calls POST api/scale. Python validates finite positive values and saves last; GET api/state returns it.',
        'assumptions':['Single-user local prototype; no external services.'], 'clarifications':[]}
DOMAIN = '''import math
def handle(method, path, values, state):
    if method == 'GET' and path == '/api/state':
        return 200, {'last': state.get('last')}
    if method == 'POST' and path == '/api/scale':
        try:
            amount, factor = float(values['amount']), float(values['factor'])
            result = amount * factor
            if not all(math.isfinite(n) and n > 0 for n in (amount, factor, result)):
                raise ValueError('positive finite values required')
        except (ValueError, KeyError):
            return 400, {'error': 'Enter positive finite numbers'}
        state['last'] = result
        return 200, {'last': result}
    return 404, {'error': 'Not found'}
'''
HTML = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Scale Studio</title><link rel="stylesheet" href="static/style.css"><script src="static/app.js" defer></script></head><body><main><h1>Scale Studio</h1><form id="scale"><label>Quantity<input id="amount" type="number" min="0.01" step="any" required></label><label>Factor<input id="factor" type="number" min="0.01" step="any" required></label><button>Scale</button></form><output id="result" aria-live="polite"></output></main></body></html>'''
CSS = 'body{font:18px system-ui;background:#f2efff;color:#272040;margin:2rem}main{max-width:40rem;margin:auto}label{display:block;margin:1rem 0}input,button{font:inherit;padding:.7rem;max-width:100%}output{display:block;margin-top:1rem}'
JS = '''const result=document.querySelector('#result');
async function state(){try{const r=await fetch('api/state');const data=await r.json();result.textContent=data.last===null?'Enter a quantity':String(data.last);}catch{result.textContent='Could not load state';}}
document.querySelector('#scale').addEventListener('submit',async event=>{event.preventDefault();try{const values=new URLSearchParams({amount:document.querySelector('#amount').value,factor:document.querySelector('#factor').value});const r=await fetch('api/scale',{method:'POST',body:values});const data=await r.json();result.textContent=r.ok?String(data.last):data.error;}catch{result.textContent='Request failed';}});state();'''
TESTS = '''import io
import json
import pytest
from app import application
@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
def request(method,path,body=''):
    raw=body.encode()
    env={'REQUEST_METHOD':method,'PATH_INFO':path,'QUERY_STRING':'','CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw)}
    seen=[]
    result=b''.join(application(env,lambda status,headers:seen.append(status)))
    return int(seen[0].split()[0]),json.loads(result)
def test_REQ_01_scale():
    assert request('POST','/api/scale','amount=3.5&factor=2')==(200,{'last':7.0})
@pytest.mark.parametrize('body',['amount=-1&factor=2','amount=nan&factor=2','amount=3&factor=inf','amount=0&factor=2'])
def test_REQ_01_invalid_preserves(body):
    request('POST','/api/scale','amount=3.5&factor=2')
    assert request('POST','/api/scale',body)[0]==400
    assert request('GET','/api/state')==(200,{'last':7.0})
def test_REQ_02_persistence():
    assert request('GET','/api/state')==(200,{'last':None})
    request('POST','/api/scale','amount=3.5&factor=2')
    assert request('GET','/api/state')==(200,{'last':7.0})
'''
SOURCES = dict(zip(AUTHORED, (DOMAIN, HTML, CSS, JS)))


class FixtureProvider(MockProvider):
    name, model = 'ollama', 'CONTROLLER-FIXTURE-NOT-AI'

    def complete(self, stage, schema, context, system):
        if stage == 'planning':
            value = PLAN
        elif stage == 'custom_source':
            path = context['target_file']
            value = {'path':path, 'content':SOURCES[path]}
        elif stage == 'custom_tests':
            value = {'path':'tests/test_app.py','content':TESTS,'requirement_ids':['REQ-01','REQ-02']}
        elif stage == 'documentation':
            value = Documentation(user_guide='Enter quantity and factor; Scale shows the saved result. REQ-01 and REQ-02. Use the isolated workspace preview.',
                                  developer_guide='Python domain handle and static UI; use isolated Docker only.').model_dump()
        elif stage == 'custom_quality_review':
            value = {'ready':True,'requirement_ids':['REQ-01','REQ-02'],'blockers':[]}
        else:
            raise AssertionError(stage)
        return schema.model_validate(value).model_dump(), 0


def output():
    provider = FixtureProvider()
    def call(agent, stage, schema, context, prompt):
        return schema.model_validate(provider.complete(stage,schema,context,prompt)[0])
    context = {'build_strategy':'custom','plan':PLAN,'repair_attempt':0}
    return prepare_tests(call, context, DevelopmentAgent().execute(call,context))


def completed(service):
    service.settings.local_call_limit = 100
    service.provider = FixtureProvider()
    project, _ = service.create(CreateProject(idea='A scale tool with domain calculations, not a shop',kind='web',web_profile='custom',request_key=uid()))
    snap = service.snapshot(project)
    service.make_plan(snap['run_id'])
    snap = service.snapshot(project)
    service.approve(project,ApprovePlan(version=1,digest=snap['plan_digest'],requirements_approved=True,design_approved=True))
    run, _ = service.queue(project)
    service.execute(run)
    snap = service.snapshot(project)
    assert snap['state'] == 'completed',snap['error']
    return project, snap


def test_custom_is_explicit_and_cannot_use_mock_or_cli(service):
    with pytest.raises(Conflict,match='mock'):
        service.create(CreateProject(idea='A custom calculator website',kind='web',web_profile='custom',request_key=uid()))
    with pytest.raises(ValidationError):
        CreateProject(idea='A custom calculator website',kind='cli',web_profile='custom',request_key=uid())


def test_planning_marks_fixed_api_and_storage_contradictions_before_approval(service):
    bad = {**PLAN,'design':'Persistent state in browser localStorage. POST /scale performs the calculation.'}
    def call(agent,stage,schema,context,prompt):
        return Plan.model_validate(bad)
    plan=PlanningAgent().execute(call,{'build_strategy':'custom','idea':'Scale quantities','kind':'web'})
    assert len(plan.clarifications)==2 and not plan_findings(PLAN)
    class BadPlan(FixtureProvider):
        def complete(self,stage,schema,context,system):
            if stage=='planning':
                return bad,0
            raise AssertionError('Coding must not start')
    service.settings.local_call_limit=100
    service.provider=BadPlan()
    project,_=service.create(CreateProject(idea='Scale quantities with persisted results',kind='web',web_profile='custom',request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    snap=service.snapshot(project)
    with pytest.raises(Conflict,match='clarification'):
        service.approve(project,ApprovePlan(version=1,digest=snap['plan_digest'],requirements_approved=True,design_approved=True))
    with pytest.raises(Conflict,match='conflicting'):
        service.resolve_clarifications(project,ResolveClarifications(version=1,answers=[{'question':snap['plan']['clarifications'][0],
            'answer':'I reviewed the current plan without changing any behavior.'}],confirms_existing_plan=True))


@pytest.mark.parametrize('negative',['No localStorage persistence','Persist state in Python JSON, not localStorage',
                                      'Never use localStorage for persistence','Persist without browser storage'])
def test_storage_finding_distinguishes_explicit_exclusions(negative):
    assert not plan_findings({**PLAN,'assumptions':[negative]})
    assert plan_findings({**PLAN,'assumptions':[negative,'Canonical state persists in localStorage']})


def test_custom_clarification_review_keeps_semantics_and_requires_new_approval(service):
    class Question(FixtureProvider):
        def complete(self,stage,schema,context,system):
            if stage=='planning':
                return {**PLAN,'clarifications':['Confirm this is a local prototype?']},0
            return super().complete(stage,schema,context,system)
    service.settings.local_call_limit=100
    service.provider=Question()
    project,_=service.create(CreateProject(idea='Scale quantities with persisted results',kind='web',web_profile='custom',request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    before=service.snapshot(project)
    request=ResolveClarifications(version=1,answers=[{'question':before['plan']['clarifications'][0],
        'answer':'Yes, the current plan already specifies a single-user local prototype.'}],confirms_existing_plan=True)
    service.resolve_clarifications(project,request)
    after=service.snapshot(project)
    assert after['plan_version']==2 and not after['approved'] and not after['plan']['clarifications']
    assert after['plan']['requirements']==before['plan']['requirements'] and after['plan']['design']==before['plan']['design']
    with pytest.raises(Conflict):
        service.resolve_clarifications(project,request)


@pytest.mark.parametrize('path,bad',[
    ('domain.py','import os\ndef handle(a,b,c,d): return 200,{}'),
    ('domain.py','def handle(a,b,c,d): return eval(c["code"])'),
    ('domain.py','def handle(a,b,c,d): return a.__class__'),
    ('domain.py','def wrong(a,b,c,d): return 200,{}'),
    ('domain.py','import json\ndef handle(a,b,c,d): return 200,json.dumps({"value":1})'),
    ('static/index.html',HTML.replace('<main>','<main onclick="alert(1)">')),
    ('static/index.html',HTML.replace('static/app.js','https://example.com/app.js')),
    ('static/app.js',JS+'\nwindow.parent.document.body.innerHTML="bad";'),
    ('static/app.js',JS+'\nfetch("https://example.com")'),
    ('static/app.js',JS+'\nfetch("/api/state")'),
    ('static/style.css',CSS+'body{background:url(https://example.com/x)}'),
    ('tests/test_app.py',TESTS+'\ndef application(a,b): return []'),
    ('tests/test_app.py','def test_nothing():\n    assert True\n'),
    ('app.py',ENVELOPE+'# replacement'),
])
def test_source_policy_rejects_unsafe_or_fake_handoffs(path,bad):
    files = [f.model_copy(update={'content':bad}) if f.path==path else f for f in output().files]
    with pytest.raises(ProviderError):
        validate_sources(files)


def test_exact_files_and_independent_requirement_mapping():
    build = output()
    assert {f.path for f in build.files} == PATHS
    validate_sources(build.files)
    with pytest.raises(ProviderError):
        validate_sources(build.files+[SourceFile(path='extra.py',content='x=1')])
    def missing(agent,stage,schema,context,prompt):
        return schema.model_validate({'path':'tests/test_app.py','content':TESTS,'requirement_ids':['REQ-01']})
    with pytest.raises(ProviderError,match='every approved requirement'):
        prepare_tests(missing, {'plan':PLAN}, build)
    assert fingerprint([{'path':'a','sha256':'1'},{'path':'b','sha256':'2'}]) == fingerprint([{'path':'b','sha256':'2'},{'path':'a','sha256':'1'}])


def test_completed_source_requires_explicit_current_review_and_stale_review_is_rejected(service,monkeypatch):
    project, snap = completed(service)
    assert snap['build_strategy']=='custom' and not snap['browser_source_review']['reviewed']
    assert {a['name'] for a in snap['agents']} == {'Planning','Development','Quality'}
    assert snap['quality'][0]['backend']=='test-double'  # Never confuse controller evidence with Docker execution.
    request = ReviewBrowserSource(run_id=snap['run_id'],version=1,digest=snap['browser_source_review']['digest'],reviewed_source=True)
    with pytest.raises(Conflict):
        service.review_browser_source(project,request.model_copy(update={'digest':'0'*64}))
    with pytest.raises(ValidationError):
        ReviewBrowserSource(**{**request.model_dump(),'reviewed_source':False})
    original=PreviewGateway.__init__
    def ready(self,manager):
        original(self,manager)
        self.ready=True  # Metadata gate fixture only; no server and no generated execution.
    monkeypatch.setattr(PreviewGateway,'__init__',ready)
    with TestClient(create_app(service.settings,service)) as client:
        denied=client.post(f'/api/projects/{project}/preview',json={'run_id':snap['run_id']})
        assert denied.status_code==409 and 'Explicit review' in denied.json()['detail']
        assert client.post(f'/api/projects/{project}/review-browser-source',json=request.model_dump()).status_code==200
        preview=client.post(f'/api/projects/{project}/preview',json={'run_id':snap['run_id']})
        assert preview.status_code==200 and preview.json()['url'].startswith('http://127.0.0.1:8002/')
        export = client.get(f'/api/projects/{project}/download')
        assert export.status_code==200
        with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
            assert PATHS <= set(archive.namelist())
    assert service.snapshot(project)['browser_source_review']['reviewed']
    service.revise(project,RevisePlan(version=1,feedback='Change the scale workflow for a new approved version'))
    assert not service.snapshot(project)['browser_source_review']['reviewed']
    with pytest.raises(Conflict):
        service.review_browser_source(project,request)


def test_review_rejects_mutated_artifact_bytes(service):
    project,snap=completed(service)
    source=service.store.directory(snap['run_id'],0)/'static/app.js'
    source.write_text(JS+'\n// tampered',encoding='utf-8')
    with pytest.raises(ValueError,match='integrity'):
        service.review_browser_source(project,ReviewBrowserSource(run_id=snap['run_id'],version=1,digest=snap['browser_source_review']['digest'],reviewed_source=True))


def test_custom_build_is_not_started_when_remaining_allowance_is_insufficient(service):
    service.settings.local_call_limit=7
    service.provider=FixtureProvider()
    project,_=service.create(CreateProject(idea='Scale quantities with persisted results',kind='web',web_profile='custom',request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    snap=service.snapshot(project)
    service.approve(project,ApprovePlan(version=1,digest=snap['plan_digest'],requirements_approved=True,design_approved=True))
    before=service.provider_status()['live_attempts_used']
    with pytest.raises(Conflict,match='at least 7'):
        service.queue(project)
    assert service.snapshot(project)['state']=='awaiting_approval' and service.provider_status()['live_attempts_used']==before


def test_quality_cannot_write_guides_before_executed_pass():
    with pytest.raises(ValueError,match='passing'):
        QualityAgent().document(None,{'quality':{'status':'failed','executed':True}})


def test_one_targeted_source_correction_keeps_exact_prior_contracts():
    provider=FixtureProvider()
    stages=[]
    def call(agent,stage,schema,context,prompt):
        stages.append((agent,stage))
        if stage=='custom_source' and context['target_file']=='static/app.js':
            return schema.model_validate({'path':'static/app.js','content':JS+'\nresult.innerHTML="unsafe";'})
        if stage=='custom_source_correction':
            assert context['target_file']=='static/app.js' and 'textContent' in context['source_policy_finding']
            assert {f['path'] for f in context['generated_files']}=={'domain.py','static/index.html','static/style.css'}
            return schema.model_validate({'path':'static/app.js','content':JS})
        return schema.model_validate(provider.complete(stage,schema,context,prompt)[0])
    build=DevelopmentAgent().execute(call,{'build_strategy':'custom','plan':PLAN})
    validate_sources(build.files,require_tests=False)
    assert stages.count(('Development','custom_source_correction'))==1


def test_unresolved_source_is_quarantined_without_becoming_test_or_preview_input(service):
    class Unsafe(FixtureProvider):
        def complete(self,stage,schema,context,system):
            if stage in {'custom_source','custom_source_correction'} and context['target_file']=='static/app.js':
                return {'path':'static/app.js','content':JS+'\nresult.innerHTML="unsafe";'},0
            return super().complete(stage,schema,context,system)
    service.settings.local_call_limit=100
    service.provider=Unsafe()
    project,_=service.create(CreateProject(idea='Scale quantities with persisted results',kind='web',web_profile='custom',request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    snap=service.snapshot(project)
    service.approve(project,ApprovePlan(version=1,digest=snap['plan_digest'],requirements_approved=True,design_approved=True))
    run,_=service.queue(project)
    service.execute(run)
    snap=service.snapshot(project)
    assert snap['state']=='needs_review' and not snap['quality'] and not snap['files']
    assert service.sandbox.calls==0
    rejected=[e['rejected_source'] for e in snap['events'] if 'rejected_source' in e]
    assert len(rejected)==1 and rejected[0]['checkpoint_attempt']==200 and rejected[0]['files']
    assert not rejected[0]['executable'] and not rejected[0]['exported']
    assert 'innerHTML' in (service.store.directory(run,200)/'static/app.js').read_text()


@pytest.mark.docker
def test_custom_domain_runs_only_in_actual_restricted_docker(tmp_path):
    if os.environ.get('RUN_DOCKER_TESTS')!='1':
        pytest.skip('Requires restricted Docker sandbox')
    store=ArtifactStore(tmp_path/'artifacts')
    run=uid()
    store.write(run,0,output().files)
    result=DockerSandbox(Settings()).check(store.directory(run,0))
    assert result.executed and result.status=='passed',result.log
    assert '6 passed' in result.log
