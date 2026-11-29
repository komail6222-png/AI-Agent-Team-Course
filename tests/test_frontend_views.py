"""Project-authored fixtures; no inference, generated Python or human acceptance claims."""
from copy import deepcopy
from hashlib import sha256

from playwright.sync_api import expect, sync_playwright
import pytest

from app.custom_api import CustomAPI, MARKER as API_MARKER, embed
from app.frontend_runtime import authored_draft, support
from app.frontend_views import MARKER, compile_view, generate, generation_context, schema_for, selected
from app.providers import ProviderError
from test_custom_api import api, proposed
from test_frontend_runtime import HTML


def copy_spec():
    return {'view_0':{'heading':'Scaled result','empty_text':'No saved result',
                     'messages':{'pending':'Calculating','success':'Calculated','error':'Invalid response'},
                     'fields':{'last':{'label':'Scaled amount','unit':'g','empty_text':'Not calculated'}}}}


def markup():
    return HTML.replace('</form>','<button type="reset" id="clear">Clear</button></form>')


def test_opt_in_is_exact_narrative_line_only_and_unselected_generation_never_calls_ai():
    plan=embed(proposed()).model_dump()
    assert not selected(plan)
    plan['design']='The example '+MARKER+API_MARKER+plan['design'].split(API_MARKER)[1]
    assert not selected(plan)
    with pytest.raises(ProviderError,match='explicit selection'):
        generate(lambda *args:pytest.fail('No inference without approved opt-in'),plan,markup())
    plan['design']='Approved prototype\n'+MARKER+API_MARKER+plan['design'].split(API_MARKER)[1]
    assert selected(plan)


def test_exact_field_schema_provenance_size_and_legacy_prefix_remain_reproducible():
    contract=api()
    before=deepcopy(contract.model_dump())
    spec=copy_spec()
    source,evidence=compile_view(spec,contract,markup())
    prefix,_,digest=support(contract,markup())
    assert source.startswith(prefix) and len(source)<=8000
    assert evidence['runtime_support_sha256']==digest
    assert evidence['compiled_sha256']==sha256(source.encode()).hexdigest()
    assert evidence['interaction_generation']=='typed_runtime_compiled'
    assert not evidence['business_logic_generated_by_compiler'] and not evidence['browser_executed']
    assert evidence['human_source_review_required'] and evidence['view_spec']==schema_for(contract,markup()).model_validate(spec).model_dump(by_alias=True)
    evidence['view_spec']['view_0']['fields']['last']['label']='Changed evidence copy'
    assert spec==copy_spec() and contract.model_dump()==before
    assert authored_draft(source,contract,markup()).startswith('// Typed presentation protocol: views-v1.')


@pytest.mark.parametrize('change',['unknown_field','missing_field','unknown_view','blank_label','code_property'])
def test_invalid_typed_data_cannot_invent_bindings_or_hide_fields(change):
    spec=copy_spec()
    if change=='unknown_field':
        spec['view_0']['fields']['unknown']=spec['view_0']['fields'].pop('last')
    elif change=='missing_field':
        spec['view_0']['fields']={}
    elif change=='unknown_view':
        spec['view_7']=spec.pop('view_0')
    elif change=='blank_label':
        spec['view_0']['fields']['last']['label']='  '
    else:
        spec['view_0']['javascript']='window.open()'
    with pytest.raises(ProviderError,match='every approved scalar'):
        compile_view(spec,api(),markup())


def extended_contract():
    data=api().model_dump()
    for endpoint in data['endpoints']:
        for name,kind in (('decision','boolean'),('note','string')):
            endpoint['response'].append({'name':name,'type':kind,'nullable':endpoint['method']=='GET'})
    for case in data['cases']:
        if case['status']<300:
            empty=case['expected']['last'] is None
            case['expected'].update(decision=None if empty else True,note=None if empty else 'Domain note')
    return CustomAPI.model_validate(data)


def extended_spec():
    spec=copy_spec()
    spec['view_0']['fields'].update(
        decision={'label':'Eligibility','true_text':'Eligible','false_text':'Not eligible','empty_text':'No decision'},
        note={'label':'Note','unit':'','empty_text':'No note'})
    return spec


def test_distinct_date_fields_fit_budget_and_no_date_business_logic_is_generated():
    data=api().model_dump()
    for endpoint in data['endpoints']:
        endpoint['response']=[{'name':name,'type':kind,'nullable':endpoint['method']=='GET'}
                              for name,kind in (('start_date','string'),('end_date','string'),('days','integer'))]
    for case in data['cases']:
        if case['status']<300:
            case['expected']={k:None for k in ('start_date','end_date','days')} if case['expected']['last'] is None else {
                'start_date':'2024-02-28','end_date':'2024-03-01','days':2}
    contract=CustomAPI.model_validate(data)
    spec=copy_spec()
    spec['view_0']['fields']={name:{'label':label,'unit':unit,'empty_text':'Not calculated'}
                             for name,label,unit in (('start_date','Start date',''),('end_date','End date',''),('days','Elapsed days','days'))}
    source,evidence=compile_view(spec,contract,markup())
    assert len(source)<=8000 and not evidence['business_logic_generated_by_compiler']
    assert 'new Date(' not in source and 'strptime' not in source
    assert set(evidence['view_spec']['view_0']['fields'])=={'start_date','end_date','days'}


def test_non_scalar_or_parameterized_read_halts_before_generation():
    data=api().model_dump()
    for endpoint in data['endpoints']:
        endpoint['response'][0]['type']='array'
    for case in data['cases']:
        if case['status']<300 and case['expected']['last'] is not None:
            case['expected']['last']=[case['expected']['last']]
    with pytest.raises(ProviderError,match='scalar response fields only'):
        schema_for(CustomAPI.model_validate(data),markup())
    data=api().model_dump()
    data['endpoints'][1]['request']=[{'name':'lookup','type':'string'}]
    for case in data['cases']:
        if case['method']=='GET':
            case['values']={'lookup':'latest'}
    with pytest.raises(ProviderError,match='parameterless GET'):
        generation_context(CustomAPI.model_validate(data),markup())


def test_too_large_layout_is_rejected_without_expanding_source_allowance():
    data=api().model_dump()
    for endpoint in data['endpoints']:
        endpoint['response']=[{'name':'value'+str(i),'type':'string','nullable':endpoint['method']=='GET'} for i in range(10)]
    for case in data['cases']:
        if case['status']<300:
            case['expected']={'value'+str(i):None if case['expected']['last'] is None else 'value' for i in range(10)}
    contract=CustomAPI.model_validate(data)
    spec=copy_spec()
    spec['view_0']['fields']={'value'+str(i):{'label':'L'*48,'unit':'U'*16,'empty_text':'E'*40} for i in range(10)}
    with pytest.raises(ProviderError,match='8000-character'):
        compile_view(spec,contract,markup())


def test_development_call_supplies_copy_not_code_and_does_not_change_the_plan():
    proposal=proposed()
    proposal.design+='\n'+MARKER
    plan=embed(proposal).model_dump()
    before=deepcopy(plan)
    stages=[]
    def call(agent,stage,schema,context,prompt):
        stages.append((agent,stage))
        assert context['view_contract']['page_language']=='en'
        assert context['view_contract']['views']['view_0']['state_path']=='/api/state'
        assert 'api_contract' not in context and API_MARKER not in context['design']
        return schema.model_validate(copy_spec())
    source,evidence=generate(call,plan,markup())
    assert source.path=='static/app.js' and evidence['view_spec']['view_0']['heading']=='Scaled result'
    assert stages==[('Development','custom_frontend_views')] and plan==before


def test_real_browser_typed_fixture_click_restore_error_reset_rtl_and_inert_text():
    contract=extended_contract()
    spec=extended_spec()
    spec['view_0'].update(heading='النتيجة',empty_text='لا توجد نتيجة')
    spec['view_0']['messages']={'pending':'جاري الحساب','success':'تم الحساب','error':'استجابة غير صالحة'}
    spec['view_0']['fields']['decision'].update(label='القرار',true_text='مؤهل',false_text='غير مؤهل')
    spec['view_0']['fields']['note']['label']='<b>Domain label</b>'
    html=markup().replace('lang="en"','lang="ar" dir="rtl"').replace(
        'id="factor" required','id="factor" type="number" min="1" required')
    source,_=compile_view(spec,contract,html)
    saved={'last':None,'decision':None,'note':None}
    responses={'reject':False,'bad_type':False}
    requests=[]
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':390,'height':844})
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        def respond(route):
            tail=route.request.url.rsplit('/',1)[-1]
            if tail=='app.js':
                route.fulfill(content_type='text/javascript; charset=utf-8',body=source)
            elif tail=='style.css':
                route.fulfill(content_type='text/css',body='*{box-sizing:border-box}body{margin:1rem}input{max-width:100%}output{display:block;overflow-wrap:anywhere}')
            elif tail=='state':
                requests.append('GET')
                route.fulfill(json=saved)
            elif tail=='scale':
                requests.append('POST')
                if responses['reject']:
                    route.fulfill(status=400,json={'error':'رفض الإدخال'})
                elif responses['bad_type']:
                    route.fulfill(json={'last':'wrong','decision':True,'note':'Wrong typed response'})
                else:
                    saved.update(last=0,decision=False,note='<img src=x onerror=alert(1)>')
                    route.fulfill(json=saved)
            else:
                route.fulfill(content_type='text/html; charset=utf-8',body=html)
        page.route('http://127.0.0.1:8002/**',respond)
        page.goto('http://127.0.0.1:8002/')
        page.wait_for_function("wanted => document.getElementById('result').textContent === wanted",arg=spec['view_0']['empty_text'])
        page.wait_for_timeout(100)
        assert requests==['GET']
        page.locator('#amount').fill('3.5')
        page.locator('#factor').fill('2')
        page.locator('#run').click()
        page.wait_for_function("wanted => document.getElementById('status').textContent === wanted",arg=spec['view_0']['messages']['success'])
        expect(page.locator('#result')).to_contain_text('Scaled amount: 0 g')
        assert 'القرار: غير مؤهل' in page.locator('#result').inner_text()
        expect(page.locator('#result')).to_contain_text('<b>Domain label</b>: <img src=x onerror=alert(1)>')
        assert page.locator('#result img, #result b').count()==0
        result=page.locator('#result').inner_text()
        page.locator('#amount').fill('')
        page.locator('#run').click()
        expect(page.locator('#status')).to_have_attribute('role','alert')
        assert page.locator('#status').inner_text()==spec['view_0']['messages']['error']
        expect(page.locator('#amount')).to_be_focused()
        assert requests==['GET','POST'] and page.locator('#result').inner_text()==result
        page.locator('#amount').fill('3.5')
        page.locator('#factor').fill('0')
        page.locator('#run').click()
        expect(page.locator('#factor')).to_be_focused()
        assert page.locator('#status').inner_text()==spec['view_0']['messages']['error']
        assert requests==['GET','POST'] and page.locator('#result').inner_text()==result
        page.locator('#factor').fill('2')
        responses['reject']=True
        page.locator('#run').click()
        page.wait_for_function("wanted => document.getElementById('status').textContent === wanted",arg='رفض الإدخال')
        assert page.locator('#result').inner_text()==result
        expect(page.locator('#amount')).to_have_value('3.5')
        responses.update(reject=False,bad_type=True)
        page.locator('#run').click()
        page.wait_for_function("wanted => document.getElementById('status').textContent === wanted",arg=spec['view_0']['messages']['error'])
        assert page.locator('#result').inner_text()==result
        responses['bad_type']=False
        page.reload()
        expect(page.locator('#result')).to_contain_text('Scaled amount: 0 g')
        assert page.evaluate('document.documentElement.dir')=='rtl'
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2')
        page.locator('#clear').click()
        expect(page.locator('#status')).to_have_text('')
        expect(page.locator('#result')).to_have_text('')
        assert not errors and requests.count('GET')==2
        browser.close()
