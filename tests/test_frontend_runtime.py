"""Trusted runtime support and fixture interactions; no generated Python is executed here."""
from copy import deepcopy

import pytest
from playwright.sync_api import expect, sync_playwright

from app.custom_api import CustomAPI, embed, validate_bindings
from app.custom_v2 import generate_piece
from app.custom_web import validate_piece
from app.frontend_runtime import BOOKING_INTERACTION, authored_draft, compile_js, contract, support, validate_markup
from app.providers import ProviderError
from app.schemas import SourceFile
from test_custom_api import api, proposed
from test_custom_web import SOURCES

HTML='''<html lang="en"><head><meta name="viewport" content="width=device-width"><link rel="stylesheet" href="static/style.css"><script src="static/app.js" defer></script></head><body>
<form id="form"><label>Amount<input name="amount" id="amount" required></label><label>Factor<input name="factor" id="factor" required></label><button id="run">Scale</button></form>
<p id="status" role="status"></p><output id="result" aria-live="polite">No saved calculation</output></body></html>'''
DRAFT='''const form=document.getElementById('form');
const status=document.getElementById('status');
const result=document.getElementById('result');
function render(data,result) { result.textContent=data.last.toFixed(2); }
bindAgentForm({form,button:document.getElementById('run'),status,result,request:requestRoute0,render});
restoreAgentState(requestRoute1,render,status,result);
'''
BOUND_DRAFT='''function render(data,result) { result.textContent=data.last.toFixed(2); }
bindAction0(render);
restoreAgentState(requestRoute1,render,document.getElementById('status'),document.getElementById('result'));
'''


def test_booking_updates_submitted_slot_with_message_only_response_and_preserves_conflicts():
    route = {'method': 'POST', 'path': '/api/book'}
    api_with_booking = CustomAPI.model_validate({
        'endpoints': [{**route, 'request': [{'name': name, 'type': 'string'} for name in ('name', 'time')],
                       'response': [{'name': 'message', 'type': 'string'}]}],
        'backend_requirement_ids': ['REQ-01'],
        'cases': [
            {**route, 'values': {'name': 'Sara', 'time': '09:00'}, 'status': 200,
             'expected': {'message': 'Booking successful'}, 'requirement_ids': ['REQ-01']},
            {**route, 'values': {'name': 'Omar', 'time': '09:00'}, 'status': 409,
             'expected': {}, 'requirement_ids': ['REQ-01']},
        ],
    })
    markup = '''<html lang="ar"><meta charset="utf-8">
<script src="static/app.js" defer></script>
<form id="booking" data-agent-route="/api/book" data-agent-status="status" data-agent-result="result">
<input name="name" required><select name="time" required>
<option value="09:00">09:00</option><option value="10:00">10:00</option><option value="11:00">11:00</option>
</select><button id="book" type="submit">احجز</button>
<p id="status" role="status" aria-live="polite"></p><output id="result" aria-live="polite"></output>
</form><div data-booking-availability></div></html>'''
    source, _ = compile_js(BOOKING_INTERACTION, api_with_booking, markup, booking=True)
    validate_piece('static/app.js', source)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        calls = []

        def respond(request):
            if request.request.url.endswith('/api/book'):
                calls.append(request.request.post_data)
                if len(calls) == 1:
                    # The displayed selection can change while the original request is pending.
                    page.locator('select').select_option('10:00')
                    request.fulfill(json={'message': 'Booking successful'})
                else:
                    request.fulfill(status=409, json={'error': 'Time slot already booked'})
            elif request.request.url.endswith('/static/app.js'):
                request.fulfill(content_type='application/javascript; charset=utf-8', body=source)
            else:
                request.fulfill(content_type='text/html; charset=utf-8', body=markup)

        page.route('http://127.0.0.1:8002/**', respond)
        page.goto('http://127.0.0.1:8002/')
        page.locator('[name=name]').fill('Sara')
        page.locator('#book').click()
        expect(page.locator('#book')).to_be_enabled()
        listing = page.locator('[data-booking-availability]')
        assert listing.get_by_text('09:00', exact=False).inner_text() == '09:00 - محجوزة'
        assert listing.get_by_text('10:00', exact=False).inner_text() == '10:00 - متاحة'
        saved = listing.inner_text()
        page.locator('select').select_option('09:00')
        page.locator('[name=name]').fill('Omar')
        page.locator('#book').click()
        expect(page.locator('#status')).to_have_attribute('role', 'alert')
        assert page.locator('#status').inner_text() == 'هذه الفترة محجوزة'
        assert listing.inner_text() == saved
        assert len(calls) == 2
        browser.close()


def test_bound_list_refresh_uses_read_response_after_save():
    model = api()
    data = model.model_dump()
    data['endpoints'][0]['request'] = [{'name': 'task_name', 'type': 'string'}]
    data['endpoints'][0]['response'] = [{'name': 'message', 'type': 'string'}]
    data['endpoints'][1]['response'] = [{'name': 'tasks', 'type': 'array'}]
    for case in data['cases']:
        if case['method'] == 'GET':
            case['expected'] = {'tasks': [] if case['expected']['last'] is None else ['Review']}
        elif case['status'] == 200:
            case['values'] = {'task_name': 'Review'}
            case['expected'] = {'message': 'Saved'}
        else:
            case['values'] = {'task_name': ''}
    api_with_list = type(model).model_validate(data)
    draft = BOUND_DRAFT.replace('data.last.toFixed(2)', "data.tasks.join(', ')")
    markup = HTML.replace('lang="en"', 'lang="ar"').replace('name="amount"', 'name="task_name"').replace(
        '<label>Factor<input name="factor" id="factor" required></label>', '')
    source, _ = compile_js(draft, api_with_list, markup)
    validate_piece('static/app.js', source)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        calls = []
        tasks = []

        def respond(route):
            url = route.request.url
            if url.endswith('/api/state'):
                calls.append('GET')
                route.fulfill(json={'tasks': tasks})
            elif url.endswith('/api/scale'):
                calls.append('POST')
                if tasks:
                    route.fulfill(status=400, json={'error': 'Invalid name'})
                else:
                    tasks.append('Review')
                    route.fulfill(json={'message': 'Saved'})
            elif url.endswith('/static/app.js'):
                route.fulfill(content_type='application/javascript; charset=utf-8', body=source)
            else:
                route.fulfill(content_type='text/html', body=markup)

        page.route('http://127.0.0.1:8002/**', respond)
        page.goto('http://127.0.0.1:8002/')
        expect(page.locator('#result')).to_have_text('')
        page.locator('#amount').fill('Review')
        page.locator('#run').click()
        expect(page.locator('#result')).to_have_text('Review')
        for blank in ('', '   '):
            page.locator('#amount').fill(blank)
            page.locator('#run').click()
            expect(page.locator('#status')).to_have_attribute('role', 'alert')
            assert page.locator('#status').inner_text() == 'أدخل اسم المهمة.'
            expect(page.locator('#result')).to_have_text('Review')
        assert calls == ['GET', 'POST', 'GET']
        page.locator('#amount').fill('Another task')
        page.locator('#run').click()
        expect(page.locator('#status')).to_have_text('Invalid name')
        expect(page.locator('#result')).to_have_text('Review')
        assert calls == ['GET', 'POST', 'GET', 'POST']
        browser.close()


def test_compiled_support_has_real_literal_routes_provenance_and_fixed_budget():
    source,record=compile_js(DRAFT,api())
    assert source.endswith(DRAFT) and len(source)<=8000
    assert record['version']=='frontend-runtime-v1' and record['draft_characters']==len(DRAFT)
    assert authored_draft(source,api())==DRAFT
    assert contract(api())['authored_character_budget']==8000-record['support_characters']
    validate_piece('static/app.js',source)
    validate_bindings({'static/index.html':HTML,'static/app.js':source},api())
    validate_markup(HTML,api())


@pytest.mark.parametrize('bad',[
    DRAFT+'function requestRoute0() {}',
    DRAFT+'const bindAgentForm=()=>{};',
    DRAFT+'restoreAgentState=()=>{};',
    DRAFT+'window.requestRoute0=()=>{};',
    DRAFT.replace('request:requestRoute0','request:requestRoute8'),
    DRAFT.replace('restoreAgentState(requestRoute1,render,status,result);',''),
    DRAFT.replace('restoreAgentState(requestRoute1','restoreAgentState(requestRoute0'),
    DRAFT+'x'*8000,
])
def test_missing_unknown_or_shadowed_helpers_and_oversize_are_rejected(bad):
    with pytest.raises(ProviderError):
        compile_js(bad,api())


@pytest.mark.parametrize('arguments',["'Working','Error'","status,'Error'"])
def test_state_restoration_rejects_message_strings_instead_of_dom_regions(arguments):
    bad=DRAFT.replace('render,status,result','render,'+arguments)
    with pytest.raises(ProviderError,match='real status and result DOM elements'):
        compile_js(bad,api())


def test_state_restore_recipe_uses_the_actual_bound_dom_regions_without_changing_legacy_prefix():
    info=contract(api(),HTML)
    assert info['state_restore_examples']==[
        'restoreAgentState(requestRoute1,render,document.getElementById("status"),document.getElementById("result"));']
    compiled,_=compile_js(BOUND_DRAFT,api(),HTML)
    assert authored_draft(compiled,api(),HTML)==BOUND_DRAFT


def test_two_actions_share_transport_without_losing_route_checks_or_legacy_repair():
    spec = api().model_dump()
    spec['endpoints'].append({**spec['endpoints'][0], 'path': '/api/recalculate'})
    spec['cases'].append({**spec['cases'][1], 'path': '/api/recalculate'})
    multi = CustomAPI.model_validate(spec)
    second_form = (HTML[HTML.index('<form'):HTML.index('</body>')]
                   .replace('id="form"', 'id="second" data-agent-route="/api/recalculate" '
                            'data-agent-status="status2" data-agent-result="result2"')
                   .replace('id="amount"', 'id="amount2"').replace('id="factor"', 'id="factor2"')
                   .replace('id="run"', 'id="run2"').replace('id="status"', 'id="status2"')
                   .replace('id="result"', 'id="result2"'))
    markup = HTML.replace('id="form"', 'id="form" data-agent-route="/api/scale" '
                          'data-agent-status="status" data-agent-result="result"')
    markup = markup.replace('</body>', second_form + '</body>')
    draft = BOUND_DRAFT + '\nbindAction2(render);'
    legacy, _, _ = support(multi, markup, legacy_response=True)
    compiled, evidence = compile_js(draft, multi, markup)
    assert compiled.count('new AbortController()') == 1
    assert evidence['support_characters'] < len(legacy) - 500
    assert contract(multi, markup)['authored_character_budget'] == 8000 - evidence['support_characters']
    assert authored_draft(legacy + draft, multi, markup) == authored_draft(compiled, multi, markup) == draft
    validate_piece('static/app.js', compiled)
    validate_bindings({'static/index.html': markup, 'static/app.js': compiled}, multi)
    with pytest.raises(ProviderError, match='route-specific request helpers'):
        compile_js(draft + '\nrequestAgentResponse(render);', multi, markup)


def test_comment_ending_in_function_does_not_falsely_report_the_next_helper_call_as_a_definition():
    draft=DRAFT.replace('restoreAgentState(', '// Restore using the provided GET function\nrestoreAgentState(')
    compiled,_=compile_js(draft,api())
    assert compiled.endswith(draft)  # Screening must not strip or alter accepted source bytes.
    with pytest.raises(ProviderError,match='define or overwrite'):
        compile_js(DRAFT+'\nfunction /* actual declaration */\nrequestRoute0() {}',api())


def test_commented_calls_do_not_satisfy_required_state_restoration():
    draft=DRAFT.replace('restoreAgentState(requestRoute1,render,status,result);',
                        '// restoreAgentState(requestRoute1,render,status,result);')
    with pytest.raises(ProviderError,match='Restore initial state'):
        compile_js(draft,api())


@pytest.mark.parametrize('bad',[
    HTML.replace('<form id="form">','<section>').replace('</form>','</section>'),
    HTML.replace('name="amount"','name="wrong_amount"'),
    HTML.replace('<p id="status" role="status"></p>',''),
    HTML.replace('<button id="run">','<button id="run" type="button">'),
    HTML.replace('<button id="run">Scale</button>', '<div id="run">Scale</div>'),
])
def test_known_unusable_markup_is_rejected_before_css_or_js(bad):
    with pytest.raises(ProviderError):
        validate_markup(bad,api())


@pytest.mark.parametrize('mode', ['constrained', 'staged'])
def test_focused_generation_compiles_only_after_screening_without_mutating_old_source(mode):
    context={'plan':embed(proposed()).model_dump(),'custom_planning':mode,'repair_attempt':0}
    before=deepcopy(context)
    files=[SourceFile(path='domain.py',content=SOURCES['domain.py']),SourceFile(path='static/index.html',content=HTML)]
    drafts=[]
    def call(agent,stage,schema,task,prompt):
        drafts.append(task)
        assert task['compiled_frontend_runtime']['version']=='frontend-runtime-v3'
        assert task['frontend_engineering']['request_recipes']==[]
        assert task['compiled_frontend_runtime']['bindings']['actions'][0]['form']=='form'
        return schema.model_validate({'path':'static/app.js','content':BOUND_DRAFT})
    generate_piece(call,context,files,'static/app.js',api())
    assert context==before and files[-1].content.endswith(BOUND_DRAFT)
    assert 'async function requestRoute0' in files[-1].content
    compiled=files[-1].content
    context.update(repair_attempt=1,current_files=[{'path':'static/app.js','content':compiled},
                                                  {'path':'static/index.html','content':HTML}])
    generate_piece(call,context,files[:-1],'static/app.js',api())
    assert drafts[-1]['previous_file']['content']==BOUND_DRAFT
    assert context['current_files'][0]['content']==compiled


def test_actual_browser_helpers_restore_empty_state_and_preserve_results_on_errors():
    source,_=compile_js(DRAFT,api())
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        responses={'last':None,'fail':False}
        calls=[]
        def respond(route):
            path=route.request.url.rsplit('/',1)[-1]
            if path=='state':
                calls.append('GET')
                route.fulfill(json={'last':responses['last']})
            elif path=='scale':
                calls.append('POST')
                route.fulfill(status=400 if responses['fail'] else 200,json={'error':'Invalid quantity'} if responses['fail'] else {'last':7})
            else:
                route.fulfill(content_type='text/html',body=HTML.replace('<script src="static/app.js" defer></script>','').replace('<link rel="stylesheet" href="static/style.css">',''))
        page.route('http://127.0.0.1:8002/**',respond)
        page.goto('http://127.0.0.1:8002/')
        page.add_script_tag(content=source)
        page.wait_for_function("document.getElementById('result').textContent === 'No saved calculation'")
        page.wait_for_timeout(100)
        assert calls==['GET']
        expect(page.locator('#status')).to_have_text('')
        page.locator('#amount').fill('3.5')
        page.locator('#factor').fill('2')
        page.evaluate("document.getElementById('form').requestSubmit();document.getElementById('form').requestSubmit()")
        expect(page.locator('#result')).to_have_text('7.00')
        expect(page.locator('#status')).to_have_text('Done.')
        assert calls.count('POST')==1
        responses['fail']=True
        page.locator('#run').click()
        expect(page.locator('#status')).to_have_text('Invalid quantity')
        expect(page.locator('#result')).to_have_text('7.00')
        expect(page.locator('#amount')).to_have_value('3.5')
        expect(page.locator('#run')).to_be_enabled()
        responses['last']=0
        page.evaluate('restoreAgentState(requestRoute1,render,status,result)')
        expect(page.locator('#result')).to_have_text('0.00')
        browser.close()
