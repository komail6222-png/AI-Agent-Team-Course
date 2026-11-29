"""Hand-authored controller/Docker fixtures, explicitly not live model success evidence."""
import json
import os

import pytest
from pydantic import ValidationError

from app.custom_api import APIPlan, CustomAPI, approved_api, embed, validate_bindings, validate_domain_contract, validate_test_isolation
from app.custom_v2 import backend, backend_tests, frontend, validate_v2
from app.artifacts import ArtifactStore
from app.config import Settings
from app.db import uid
from app.sandbox import DockerSandbox
from app.schemas import ApprovePlan, CreateProject, RevisePlan
from app.service import Conflict
from test_custom_web import PLAN, SOURCES, TESTS, FixtureProvider
from conftest import SimulatedSandbox


def api():
    def number(name,nullable=False):
        return dict(name=name,type='number',nullable=nullable)
    return CustomAPI.model_validate({'endpoints':[
        {'method':'POST','path':'/api/scale','request':[dict(name='amount',type='number',minimum=0.0001),dict(name='factor',type='number',minimum=0.0001)],'response':[number('last')]},
        {'method':'GET','path':'/api/state','response':[number('last',True)]}],
        'backend_requirement_ids':['REQ-01','REQ-02'],'browser_requirement_ids':['REQ-03'],
        'cases':[
            dict(method='GET',path='/api/state',status=200,expected={'last':None},requirement_ids=['REQ-02']),
            dict(method='POST',path='/api/scale',values={'amount':'3.5','factor':'2'},status=200,expected={'last':7},requirement_ids=['REQ-01']),
            dict(method='GET',path='/api/state',status=200,expected={'last':7},requirement_ids=['REQ-02']),
            dict(method='POST',path='/api/scale',values={'amount':'-1','factor':'2'},status=400,requirement_ids=['REQ-01']),
            dict(method='GET',path='/api/state',status=200,expected={'last':7},requirement_ids=['REQ-02'])]})


def proposed():
    return APIPlan.model_validate({**PLAN,'requirements':PLAN['requirements']+[{'id':'REQ-03','description':'Accessible responsive form with visible result.','acceptance':'User can submit with keyboard; check layout separately in browser.'}], 'api_contract':api().model_dump()})


class APIProvider(FixtureProvider):
    def __init__(self):
        self.stages=[]
        self.guard=None

    def complete(self,stage,schema,context,system):
        self.stages.append((stage,context.get('target_file')))
        if self.guard:
            self.guard(stage,context)
        if stage=='planning':
            return proposed().model_dump(),0
        if stage=='custom_backend_tests':
            assert context['requirements'] and context['api_contract']
            assert 'plan' not in context  # Avoid repeating the embedded API design in Quality's input.
            return {'path':'tests/test_app.py','content':TESTS,'requirement_ids':['REQ-01','REQ-02']},0
        if stage=='custom_quality_review':
            return {'ready':True,'requirement_ids':['REQ-01','REQ-02','REQ-03'],'blockers':[]},0
        value,tokens=super().complete(stage,schema,context,system)
        if stage=='custom_source' and context.get('target_file')=='domain.py' and context.get('repair_attempt',0)>0:
            # Simulated failures test orchestration counters, not this already-correct domain's behavior.
            # Return distinct fixture bytes so those tests reach their intended sandbox outcomes.
            value['content']+='\n# Controller repair fixture iteration '+str(context['repair_attempt'])+'\n'
        return value,tokens


def create(service,provider=None):
    service.provider=provider or APIProvider()
    service.settings.local_call_limit=100
    request=CreateProject(idea='A pure calculation website with persisted results',kind='web',web_profile='custom',custom_api_contract=True,request_key=uid())
    project,_=service.create(request)
    assert service.create(request)==(project,False)
    service.make_plan(service.snapshot(project)['run_id'])
    snap=service.snapshot(project)
    assert snap['state']=='awaiting_approval',snap['error']
    service.approve(project,ApprovePlan(version=1,digest=snap['plan_digest'],requirements_approved=True,design_approved=True))
    return project


def test_api_contract_is_typed_versioned_and_traces_backend_separately():
    plan=embed(proposed())
    assert approved_api(plan.model_dump())==api()
    with pytest.raises(ValidationError):
        CustomAPI.model_validate({**api().model_dump(),'browser_requirement_ids':['REQ-01']})
    data=api().model_dump()
    data['endpoints'][0]['request'][0]['minimum']=10
    data['endpoints'][0]['request'][0]['maximum']=1
    with pytest.raises(ValidationError):
        CustomAPI.model_validate(data)
    data=api().model_dump()
    data['cases'][1]['values']['None']='2'
    with pytest.raises(ValidationError):
        CustomAPI.model_validate(data)


@pytest.mark.parametrize('bad',[
    "def handle(method,path,values,state): return 200,{'last':values['None']}",
    "def handle(method,path,values,state): return 200,{'last':values.get('unknown')}"
])
def test_unknown_backend_request_keys_fail_without_execution(bad):
    with pytest.raises(ValueError,match='undeclared'):
        validate_domain_contract(bad,api())


@pytest.mark.parametrize('bad',[
    SOURCES['static/app.js'].replace('#amount','#missing'),
    SOURCES['static/app.js'].replace('api/scale','api/wrong'),
    SOURCES['static/app.js'].replace("fetch('api/state')","fetch(route)"),
    SOURCES['static/app.js']+"\nconst parameters=new URLSearchParams();parameters.append('None','2');"
])
def test_frontend_bindings_cannot_silently_drift(bad):
    with pytest.raises(ValueError):
        validate_bindings({**SOURCES,'static/app.js':bad},api())


@pytest.mark.parametrize('bad',[
    TESTS+'\nimport domain\n',TESTS+'\nimport app\n',TESTS+'\napplication=lambda a,b: []\n',TESTS+'\njson.loads=lambda x:{}\n'
])
def test_independent_tests_cannot_replace_imported_behavior(bad):
    with pytest.raises(ValueError):
        validate_test_isolation(bad)


def test_backend_pass_precedes_all_frontend_calls_and_full_acceptance(service):
    provider=APIProvider()
    project=create(service,provider)
    def guard(stage,context):
        if stage=='custom_source' and context['target_file'].startswith('static/'):
            assert service.sandbox.calls==1
            assert service.snapshot(project)['backend_quality'][0]['status']=='passed'
            assert not service.snapshot(project)['quality']  # Partial backend evidence cannot authorize final acceptance.
    provider.guard=guard
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed',final['error']
    assert service.sandbox.calls==2 and final['custom_api_contract']
    assert final['backend_quality'][0]['browser_executed'] is False
    assert final['quality'][0]['scope']=='backend_and_static_source' and final['quality'][0]['browser_executed'] is False
    assert not final['browser_source_review']['reviewed']
    assert {a['name'] for a in final['agents']}=={'Planning','Development','Quality'}
    sources=[{'path':f['path'],'content':service.store.read(run,0,f['path'])} for f in final['files'] if f['attempt']==0]
    from app.schemas import SourceFile
    validate_v2([SourceFile(**f) for f in sources],final['plan'])


def test_backend_failure_uses_shared_two_repair_limit_and_never_calls_frontend(service):
    provider=APIProvider()
    project=create(service,provider)
    service.sandbox=SimulatedSandbox(['failed'])
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='needs_review' and final['repairs']==2 and service.sandbox.calls==3
    assert len(final['backend_quality'])==3 and not final['quality'] and not final['files']
    assert not any(path and path.startswith('static/') for stage,path in provider.stages)
    assert {e['checkpoint_attempt'] for e in final['backend_quality']}=={300,301,302}
    assert sum(stage=='custom_backend_tests' for stage,path in provider.stages)==1
    hashes=[next(f['sha256'] for f in q['files'] if f['path']=='tests/test_app.py') for q in final['backend_quality']]
    assert len(set(hashes))==1  # Defect repairs never weaken the independent test oracle.


def test_backend_and_full_quality_share_the_same_repair_counter(service):
    project=create(service)
    service.sandbox=SimulatedSandbox(['failed','passed','failed','passed','passed'])
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed' and final['repairs']==2,final['error']
    assert len(final['backend_quality'])==3 and len(final['quality'])==2


def test_protocol_is_immutable_across_revisions_and_duplicate_requests(service):
    project=create(service)
    service.revise(project,RevisePlan(version=1,feedback='Keep the same API; make the title clearer'))
    assert service.snapshot(project)['custom_api_contract']
    service.make_plan(service.snapshot(project)['run_id'])
    snap=service.snapshot(project)
    assert snap['plan_version']==2 and not snap['approved'] and approved_api(snap['plan'])==api()
    with pytest.raises(ValidationError):
        CreateProject(idea='Any valid input idea',kind='web',web_profile='application',custom_api_contract=True,request_key=uid())
    from app.db import Project
    with service.sessions() as db:
        key=db.get(Project,project).request_key
    with pytest.raises(Conflict):
        service.create(CreateProject(idea='A pure calculation website with persisted results',kind='web',web_profile='custom',request_key=key))


def test_sandbox_unavailable_does_not_spend_generation_calls(service):
    provider=APIProvider()
    project=create(service,provider)
    service.sandbox.readiness=lambda:(False,'Unavailable')
    run,_=service.queue(project)
    service.execute(run)
    assert service.snapshot(project)['state']=='needs_review'
    assert provider.stages==[('planning',None)]


def test_trusted_acceptance_harness_and_approved_contract_cannot_be_replaced():
    provider=APIProvider()
    def call(agent,stage,schema,context,prompt):
        return schema.model_validate(provider.complete(stage,schema,context,prompt)[0])
    context={'plan':embed(proposed()).model_dump()}
    output=frontend(call,context,backend_tests(call,context,backend(call,context)))
    for path in ('app.py','tests/test_api_contract.py','API_CONTRACT.json'):
        tampered=[f.model_copy(update={'content':f.content+'\n# changed'}) if f.path==path else f for f in output.files]
        from app.providers import ProviderError
        with pytest.raises(ProviderError):
            validate_v2(tampered,context['plan'])


@pytest.mark.docker
@pytest.mark.parametrize('platform_isolation',[False,True])
def test_actual_backend_contract_and_independent_tests_execute_in_docker(tmp_path,platform_isolation):
    if os.environ.get('RUN_DOCKER_TESTS')!='1':
        pytest.skip('Requires restricted Docker')
    class IsolationProvider(APIProvider):
        def complete(self,stage,schema,context,system):
            result,tokens=super().complete(stage,schema,context,system)
            if platform_isolation and stage=='custom_backend_tests':
                fixture='@pytest.fixture(autouse=True)\ndef isolated(tmp_path,monkeypatch):\n    monkeypatch.chdir(tmp_path)\n'
                assert fixture in result['content']
                result['content']=result['content'].replace(fixture,'')
            return result,tokens
    provider=IsolationProvider()
    def call(agent,stage,schema,context,prompt):
        return schema.model_validate(provider.complete(stage,schema,context,prompt)[0])
    context={'plan':embed(proposed()).model_dump(),'repair_attempt':0}
    output=backend_tests(call,context,backend(call,context))
    assert not any(f.path.startswith('static/') for f in output.files)
    store=ArtifactStore(tmp_path/'artifacts')
    run=uid()
    store.write(run,300,output.files)
    sandbox=DockerSandbox(Settings())
    first=sandbox.check(store.directory(run,300))
    assert first.executed and first.status=='passed',first.log
    output=frontend(call,context,output)
    store.write(run,0,output.files)
    final=sandbox.check(store.directory(run,0))
    assert final.executed and final.status=='passed',final.log
    assert '7 passed' in final.log
    metadata=json.loads(next(f.content for f in output.files if f.path=='CUSTOM_BUILD.json'))
    assert metadata['version']=='custom-web-api-v2'


@pytest.mark.docker
@pytest.mark.parametrize('idea',['quiz','groups'])
def test_other_domains_against_independent_contract_values_in_actual_docker(tmp_path,idea):
    if os.environ.get('RUN_DOCKER_TESTS')!='1':
        pytest.skip('Requires restricted Docker')
    if idea=='quiz':
        fields=[dict(name='answer',type='string')]
        response=[dict(name='correct',type='boolean'),dict(name='score',type='integer',minimum=0,maximum=1)]
        route='/api/answer'
        values={'answer':'4'}
        expected={'correct':True,'score':1}
        invalid={'answer':''}
        domain='''def handle(method,path,values,state):
    if method=='GET' and path=='/api/state': return 200,state.get('last',{'correct':False,'score':0})
    if method=='POST' and path=='/api/answer':
        correct=values['answer'].strip()=='4'
        result={'correct':correct,'score':1 if correct else 0}
        state['last']=result
        return 200,result
    return 404,{'error':'Unknown route'}
'''
    else:
        fields=[dict(name='people',type='integer',minimum=1,maximum=1000),dict(name='groups',type='integer',minimum=1,maximum=100)]
        response=[dict(name='counts',type='array'),dict(name='total',type='integer',minimum=0)]
        route='/api/allocate'
        values={'people':'23','groups':'4'}
        expected={'counts':[6,6,6,5],'total':23}
        invalid={'people':'23','groups':'0'}
        domain='''def handle(method,path,values,state):
    if method=='GET' and path=='/api/state': return 200,state.get('last',{'counts':[],'total':0})
    if method=='POST' and path=='/api/allocate':
        people,groups=int(values['people']),int(values['groups'])
        size,extra=divmod(people,groups)
        result={'counts':[size+(i<extra) for i in range(groups)],'total':people}
        state['last']=result
        return 200,result
    return 404,{'error':'Unknown route'}
'''
    contract=CustomAPI.model_validate({'endpoints':[dict(method='POST',path=route,request=fields,response=response),dict(method='GET',path='/api/state',response=response)],
        'backend_requirement_ids':['REQ-01','REQ-02'],'browser_requirement_ids':['REQ-03'],
        'cases':[dict(method='POST',path=route,values=values,status=200,expected=expected,requirement_ids=['REQ-01']),
                 dict(method='GET',path='/api/state',status=200,expected=expected,requirement_ids=['REQ-02']),
                 dict(method='POST',path=route,values=invalid,status=400,requirement_ids=['REQ-01']),
                 dict(method='GET',path='/api/state',status=200,expected=expected,requirement_ids=['REQ-02'])]})
    data=proposed().model_dump()
    data.update(title=idea+' domain fixture',design='Python implements this domain using the approved API; UI verification is separately planned.',api_contract=contract.model_dump())
    from urllib.parse import urlencode
    tests=TESTS.split('def test_REQ_01_scale():')[0]+f'''def test_REQ_01_and_REQ_02():
    assert request('POST',{route!r},{urlencode(values)!r})==(200,{expected!r})
    assert request('POST',{route!r},{urlencode(invalid)!r})[0]==400
    assert request('GET','/api/state')==(200,{expected!r})
'''
    def call(agent,stage,schema,context,prompt):
        if stage=='custom_source':
            return schema.model_validate({'path':'domain.py','content':domain})
        return schema.model_validate({'path':'tests/test_app.py','content':tests,'requirement_ids':['REQ-01','REQ-02']})
    context={'plan':embed(APIPlan.model_validate(data)).model_dump()}
    output=backend_tests(call,context,backend(call,context))
    store=ArtifactStore(tmp_path/'artifacts')
    run=uid()
    store.write(run,300,output.files)
    result=DockerSandbox(Settings()).check(store.directory(run,300))
    assert result.executed and result.status=='passed',result.log
    assert '2 passed' in result.log


def test_quality_tests_get_one_correction_and_tolerate_repeated_or_browser_ids(service):
    class Correcting(APIProvider):
        def complete(self,stage,schema,context,system):
            if stage=='custom_backend_tests':
                # Misuses the WSGI callable like a test client, as a small local model did.
                return {'path':'tests/test_app.py','content':'from app import application\n\ndef test_x():\n    assert application\n','requirement_ids':['REQ-01','REQ-02']},0
            if stage=='custom_backend_tests_correction':
                assert 'real WSGI' in context['source_policy_finding'] and 'start_response' in system
                return {'path':'tests/test_app.py','content':TESTS,'requirement_ids':['REQ-01','REQ-01','REQ-02','REQ-03']},0
            return super().complete(stage,schema,context,system)
    project=create(service,Correcting())
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed',final['error']
