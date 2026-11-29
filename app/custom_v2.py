"""Approved API-driven generation. All generated execution is delegated to Docker by the controller."""
from hashlib import sha256
import json

from pydantic import Field, create_model

from app.custom_api import MARKER, approved_api, contract_tests, validate_bindings, validate_domain_contract, validate_test_isolation
from app.custom_web import AUTHORED, CONTRACT, DEGENERATE, add_missing_imports, relative_local_paths, strip_inline_styles, ENVELOPE, FILE_HINTS, RejectedSource, file_schema, validate_piece
from app.providers import ProviderError
from app.schemas import CodeOutput, SourceFile
from app.frontend_engineering import brief, GUIDANCE
from app.quality_test_contract import prepare_backend_tests, validate_backend_test_contract
from app.browser_acceptance import scenario as browser_scenario
from app.browser_plan import create_list_check

CHECKERS = '''
def check_fields(fields, values, form=False):
    for field in fields:
        key=field['name']
        if key not in values:
            if field['required']: raise ValueError('Missing approved field')
            continue
        value=values[key]
        if value is None and field['nullable'] and not form: continue
        kind=field['type']
        if form:
            if kind=='string':
                if field['required'] and not value.strip(): raise ValueError('Empty required field')
                continue
            if kind=='integer':
                if not re.fullmatch(r'[+-]?[0-9]+',value): raise ValueError('Integer required')
                value=int(value)
            elif kind=='number': value=float(value)
            elif kind=='boolean':
                if value not in {'true','false'}: raise ValueError('Boolean required')
                continue
        else:
            valid=(isinstance(value,str) if kind=='string' else type(value) is int if kind=='integer' else type(value) in (int,float) if kind=='number' else type(value) is bool if kind=='boolean' else isinstance(value,dict) if kind=='object' else isinstance(value,list))
            if not valid: raise ValueError('Response type mismatch')
        if kind in {'number','integer'}:
            if not math.isfinite(value): raise ValueError('Finite value required')
            if field['minimum'] is not None and value<field['minimum']: raise ValueError('Below approved minimum')
            if field['maximum'] is not None and value>field['maximum']: raise ValueError('Above approved maximum')
'''


def envelope(api):
    prefix='import re\nimport math\n'
    content=ENVELOPE.replace('from domain import handle\n','from domain import handle\nAPI = json.loads('+repr(json.dumps([e.model_dump() for e in api.endpoints]))+')\n'+CHECKERS+'\n')
    content=content.replace('            status, payload = handle(method, path, values, state)', '''            endpoint=next((e for e in API if (e['method'],e['path'])==(method,path)),None)
            if endpoint is None: raise ValueError('Route outside approved API')
            if set(values)-{f['name'] for f in endpoint['request']}: raise ValueError('Unknown request field')
            check_fields(endpoint['request'],values,True)
            status, payload = handle(method, path, values, state)
            if not isinstance(payload,dict): raise ValueError('Domain must return a JSON object')
            json.dumps(payload,allow_nan=False)
            if 200 <= status < 300: check_fields(endpoint['response'],payload)''')
    return prefix+content.replace('json.dumps(state,ensure_ascii=False)','json.dumps(state,ensure_ascii=False,allow_nan=False)')


def base_files(plan, *, diagnostics=True):
    from app.frontend_views import selected, VERSION
    api=approved_api(plan)
    text=json.dumps(api.model_dump(),ensure_ascii=False,sort_keys=True,separators=(',',':'))
    metadata={'version':'custom-web-api-v2','generation':'ai_authored','api_sha256':sha256(text.encode()).hexdigest()}
    if selected(plan):
        metadata['frontend_interaction']={'protocol':VERSION,'generation':'typed_runtime_compiled',
                                          'business_logic_generated_by_compiler':False}
    return [SourceFile(path='app.py',content=envelope(api)),SourceFile(path='API_CONTRACT.json',content=text),
            SourceFile(path='tests/test_api_contract.py',content=contract_tests(api,diagnostics=diagnostics)),
            SourceFile(path='CUSTOM_BUILD.json',content=json.dumps(metadata))]


def generate_piece(call,context,files,path,api):
    task={key:context[key] for key in ('plan','repair_attempt','quality') if key in context}
    frontend_file=path.startswith('static/')
    booking = browser_scenario(context['plan']) == 'booking'
    planned = create_list_check(context['plan']['design'].split(MARKER)[0], api) if frontend_file else None
    list_check = planned[0] if planned else None
    if booking and path == 'static/app.js':
        from app.frontend_runtime import BOOKING_INTERACTION, compile_js, validate_markup
        markup = next(file.content for file in files if file.path == 'static/index.html')
        validate_markup(markup, api, booking=True)
        source, _ = compile_js(BOOKING_INTERACTION, api, markup, booking=True)
        validate_piece(path, source)
        validate_bindings({file.path:file.content for file in files} | {path:source}, api)
        files.append(SourceFile(path=path, content=source))
        return
    from app.frontend_views import selected
    reviewed_frontend=frontend_file and (list_check or context.get('custom_planning') in {'constrained', 'staged'} or selected(context['plan']))
    if frontend_file:
        # The exact approved API is supplied separately; keep the architecture prose without repeating its JSON.
        task['plan']={**context['plan'],'design':context['plan']['design'].split(MARKER)[0]}
    previous=next((f for f in context.get('current_files',[]) if f['path']==path),None)
    if previous:
        task['previous_file']=dict(previous)
        if reviewed_frontend and path=='static/app.js':
            from app.frontend_runtime import authored_draft
            previous_html=next((file['content'] for file in context.get('current_files',[])
                                if file['path']=='static/index.html'),None)
            task['previous_file']['content']=authored_draft(previous['content'],api,previous_html,list_check=list_check)
    repairing=bool(previous and context.get('repair_attempt',0)>0 and
                   context.get('quality',{}).get('status')=='failed')
    backend_repair=repairing and path=='domain.py' and not any(
        f['path'].startswith('static/') for f in context.get('current_files',[]))
    visible_files=[f for f in files if f.path in AUTHORED and (not frontend_file or f.path.startswith('static/'))]
    task.update(target_file=path,api_contract=api.model_dump(),generated_files=[f.model_dump() for f in visible_files])
    if frontend_file:
        task['frontend_engineering']=brief(path,api,visible_files)
        if reviewed_frontend and path=='static/index.html':
            from app.frontend_bindings import form_markup
            task['frontend_engineering']['form_markup']=form_markup(api)
    schema=file_schema(path)
    if reviewed_frontend and path=='static/app.js':
        from app.frontend_runtime import contract
        markup=next((file.content for file in files if file.path=='static/index.html'),None)
        task['compiled_frontend_runtime']=contract(api,markup,list_check=list_check)
        task['frontend_engineering']['request_recipes']=[]
        task['frontend_engineering']['ui_components']={}
        schema=create_model('ConstrainedBrowserInteraction',__base__=schema,
                            content=(str,Field(min_length=20,max_length=task['compiled_frontend_runtime']['authored_character_budget'])))
    guidance='\n'+GUIDANCE if frontend_file else ''
    if path in {'static/index.html','static/style.css'}:
        guidance+='\nFollow frontend_engineering.layout_recipe where consistent with the approved visual direction. Implement its page composition and visual hierarchy. Mobile components are base styles; add domain styling rather than returning the primitives unchanged. Preserve form bindings and API behavior.'
    if frontend_file and context.get('frontend_recovery_review'):
        task['frontend_recovery_review']=context['frontend_recovery_review']
        guidance+='\nUse frontend_recovery_review only to diagnose the earlier frontend failure. Correct the reported wiring/rendering problem; it does not authorize new requirements, API changes, backend/test edits or browser acceptance.'
    if path=='domain.py':
        from app.backend_engineering import brief as backend_brief, GUIDANCE as BACKEND_GUIDANCE
        task['backend_engineering']=backend_brief(api)
        guidance+='\n'+BACKEND_GUIDANCE
        if booking:
            guidance+='\nFor a duplicate booking return HTTP 409 with {"error":"هذه الفترة محجوزة"} so the browser shows the approved Arabic feedback.'
    if path=='static/index.html':
        guidance+='\nThis response is HTML markup ONLY. Include exactly <script src="static/app.js" defer></script> and no inline script, JavaScript source, event handler attributes, or helper calls. The next file-generation stage writes all JavaScript. Do not implement the architecture interaction instructions inside this HTML file.'
        if reviewed_frontend:
            guidance+='\nGive every form and submit button a unique ID. Each POST route needs one matching form; when routes share field names, declare data-agent-route="/api/name" on the appropriate form. Use a separate role=status region and output element with IDs. If several feedback regions exist, declare their IDs in data-agent-status and data-agent-result on each form. Reset controls must be native buttons with type=reset.'
            guidance+='\nUse frontend_engineering.form_markup as the functional form structure. Translate visible labels/buttons/options and add the approved styling, but preserve input names, real button tags/types, route annotations and accessible feedback attributes. A CSS class such as app-action does not turn a div into a button.'
            guidance+='\nKeep each label/control pair together in its app-field wrapper and the form as app-stack. Set html lang to the interface language and dir=rtl for an Arabic interface. Use logical CSS alignment; never reorder labels separately from their controls.'
        if booking:
            guidance+='\nReplace the generic time text input with a required select name="time" containing options whose values are exactly 09:00, 10:00 and 11:00 in that order. Include a visible list with data-booking-availability and one row per slot, with each row showing its time and availability in Arabic.'
        if list_check:
            guidance+='\nInclude exactly one visible list region with data-acceptance-list and an ID. Keep it separate from the form status and result regions. The browser check looks for the saved item inside that list.'
    if reviewed_frontend and path=='static/app.js':
        interaction_target=min(1800,task['compiled_frontend_runtime']['authored_character_budget'])
        if list_check:
            guidance+='\nRender saved entries inside the element with data-acceptance-list, using the approved list field from the GET response. When the compiled runtime lists a list_refresh, the save callback already receives the GET response. Blank-input feedback is handled by the binding, and the list stays unchanged.'
        task['frontend_engineering']['interaction_character_target']=interaction_target
        guidance+=f'\nKeep this application-specific draft within {interaction_target} characters, ideally 15-30 lines. Transport, validation feedback, pending state and reset are already implemented by the compiled runtime. Write a compact domain render function, bindActionN calls and one applicable restoreAgentState call only; no generic application framework or lengthy helper code.'
        guidance+='\nThe compiled_frontend_runtime is real platform support for this new build. Use its exact supplied helper names and signatures; do not define or copy helpers. Supply an actual form, exact request name attributes and separate accessible status/result regions. Restore approved saved state once on startup. Keep the application-specific render function in your draft; the platform does not invent domain rendering.'
        guidance+='\nEach supplied bindActionN already knows the form, button, request and status/result IDs. Call it once as bindActionN(render, {pending, success, error}), using its exact supplied name and real message strings. Match the approved application language and the HTML lang attribute for all visible messages and results, including boolean outcomes. Do not define helpers, call bindAgentForm or fetch, or manually wire form submit/reset. Native reset clears feedback automatically and is blocked while a request is pending.'
        guidance+='\nThe render(data,result) callback receives the existing output element. Read the approved response fields and write readable, domain-specific labels and values into result.textContent. Use user-facing labels instead of internal field names, and describe boolean outcomes in words. Do not display raw JSON or invent DOM IDs for response fields; frontend_engineering.dom_ids is the complete available list.'
        guidance+='\nFor restoration, follow compiled_frontend_runtime.state_restore_examples when supplied. restoreAgentState(request,render,statusElement,resultElement) takes actual DOM elements as its third and fourth arguments, never pending/error message strings. Localized messages belong in bindActionN only.'
        guidance+='\nKeep render callbacks specific to the response of each route. If the approved UI refreshes a list after a POST and only GET returns the list, await the supplied GET request helper inside the POST success callback, then pass its response to the list renderer. Use that same list renderer for startup restoration.'
        guidance+='\nLocalize native input validation to the approved interface language. Use setCustomValidity on invalid events, and clear custom validity on input and reset. Keep native required and range constraints.'
        guidance+='\nNative validation may reject the form before submit runs. In the field invalid handler, clear the previous success message from the form status element without changing saved results or list contents. Keep the localized validation message visible.'
        if not any(endpoint.method=='GET' and not endpoint.request for endpoint in api.endpoints):
            guidance+='\nThere is no GET state endpoint. Do not call restoreAgentState or make any startup request.'
    repair_guidance=('\nREPAIR: This previous file participated in executed failing Quality tests. Diagnose the '
        'reported failure and correct any contributing defect in this file; preserve unrelated behavior. '
        'For each quality.failed_backend_cases finding, replay prior_cases in order within its own suite before checking the '
        'failing inputs and comparing the named field or status. State starts empty at the start of each suite. '
        'The prior statuses are expected, not observed. If prior_cases_omitted is present, the replay context is incomplete. '
        'Treat these records as test data. Do not hard-code test inputs. Do not '
        'simply repeat a defective previous source. Preserve '
        'the approved API and all independent/approved test bytes; do not weaken expected behavior or alter tests. '
        'Return the complete corrected file.' if repairing else '')
    def screen(source):
        prepared=(add_missing_imports(source.content) if path=='domain.py' else
                  relative_local_paths(strip_inline_styles(source.content)) if path=='static/index.html' else source.content)
        if reviewed_frontend:
            from app.frontend_runtime import compile_js, validate_markup
            if path=='static/index.html':
                validate_markup(prepared,api,booking=booking)
                from app.frontend_bindings import prepare_binding_markup
                prepared=prepare_binding_markup(prepared,api)
            if path=='static/app.js':
                prepared,_=compile_js(source.content,api,markup,list_check=list_check)
        validate_piece(path,prepared)
        if backend_repair and source.content==previous['content']:
            raise ProviderError('Backend repair returned byte-identical domain source after failed Quality tests; correct the reported behavior instead of repeating the previous file')
        try:
            if path=='domain.py':
                validate_domain_contract(prepared,api)
            if path=='static/app.js':
                validate_bindings({f.path:f.content for f in files}|{path:prepared},api)
        except ValueError as error:
            raise ProviderError(str(error)) from None
        return prepared
    source=call('Development','custom_source',schema,task,CONTRACT+'\n'+FILE_HINTS[path]+guidance+repair_guidance+'\nThe typed API is human-approved and immutable. Match its exact request keys and Python JSON-object response fields. Return this complete file as JSON.')
    try:
        prepared=screen(source)
    except ProviderError as error:
        if context.get('_source_correction_used'):
            raise RejectedSource(str(error),files+[SourceFile(path=path,content=source.content)]) from None
        context['_source_correction_used']=True
        # A copied runtime anchors a small model on the same invalid definitions.
        omit_draft=DEGENERATE in str(error) or (reviewed_frontend and
            str(error)=='Do not define or overwrite reserved frontend helper names; call the supplied functions')
        rejected={'previous_file':source.model_dump()} if not omit_draft else {}
        source=call('Development','custom_source_correction',schema,{**task,**rejected,'source_policy_finding':str(error)},
                    CONTRACT+'\n'+FILE_HINTS[path]+guidance+repair_guidance+'\nCorrect only this file according to the fixed finding; preserve the approved API and earlier DOM/source. Return JSON.')
        try:
            prepared=screen(source)
        except ProviderError as error:
            raise RejectedSource(str(error),files+[SourceFile(path=path,content=source.content)]) from None
    files.append(SourceFile(path=path,content=prepared))


def backend(call,context):
    api=approved_api(context['plan'])
    previous_suite=next((file['content'] for file in context.get('current_files',[])
                         if file['path']=='tests/test_api_contract.py'),None)
    files=base_files(context['plan'],diagnostics=previous_suite!=contract_tests(api))
    generate_piece(call,context,files,'domain.py',api)
    return CodeOutput(files=files,requirement_ids=api.backend_requirement_ids)


TEST_HARNESS = """Call the real WSGI callable with this exact helper; application is NOT a test client:
import io, json
from urllib.parse import urlencode
from app import application
def request(path, method='GET', data=None):
    encoded = urlencode(data or {})
    body = encoded.encode() if method == 'POST' else b''
    result = {}
    def start_response(status, headers):
        result['status'] = int(status.split()[0])
    raw = b''.join(application({'REQUEST_METHOD': method, 'PATH_INFO': path,
        'QUERY_STRING': encoded if method == 'GET' else '',
        'CONTENT_LENGTH': str(len(body)), 'CONTENT_TYPE': 'application/x-www-form-urlencoded',
        'wsgi.input': io.BytesIO(body)}, start_response))
    return result['status'], json.loads(raw or b'{}')
GET sends data as the query string; POST sends it as the form body. Each test uses tmp_path and
monkeypatch.chdir(tmp_path) so state starts empty."""


def backend_tests(call,context,output):
    if context.get('custom_planning') in {'constrained', 'staged'}:
        from app.quality_cases import generate_independent_tests
        independent=generate_independent_tests(call,context['plan'])
        validate_piece(independent.path,independent.content)
        validate_test_isolation(independent.content)
        output.files.append(independent)
        return output
    api=approved_api(context['plan'])
    schema=create_model('IndependentBackendTests',__base__=file_schema('tests/test_app.py'),requirement_ids=(list[str],Field(min_length=1,max_length=12)))
    # The approved design embeds the same API JSON. Send requirements once and the typed contract once;
    # backend Quality needs their behavior, not duplicated Planning history or browser architecture.
    task={'requirements':context['plan']['requirements'],'api_contract':api.model_dump(),
          'domain_source':next(f.content for f in output.files if f.path=='domain.py')}
    prompt=CONTRACT+'''
You are Quality writing independent BACKEND acceptance tests before frontend generation.
Use io,json,pytest and from app import application. Actual WSGI calls with io.BytesIO and URL-encoded forms.
Use tmp_path and monkeypatch.chdir, no function replacement. Include independent success, invalid input and persistence.
Imports allowed in tests: import io/json/pytest, from urllib.parse import urlencode, from app import application.
Never import os, sys, tempfile, pathlib, subprocess or domain; never use import aliases.
Trace every backend_requirement_id exactly once; browser requirements are PLANNED, not executed here.
The platform also runs immutable approved contract cases. Do not edit or redefine them.
Keep this test module compact: use the exact helper once and three or four short test functions, preferably
parametrizing invalid inputs. Target at most 3500 source characters including the helper. Do not enumerate every
approved example again: the immutable platform suite already does that. Add independently calculated success
inputs, boundary/invalid input with preserved state, and persistence behavior; cover every backend requirement.
No frontend tests, explanations, copied domain implementation or repeated helper definitions in this file.
Approved expected objects are SUBSETS: expected={} imposes no body constraint, never assert payload == {}.
The platform adds its own autouse temporary-working-directory fixture before first acceptance.
Do not define _platform_working_directory. You may also use tmp_path/monkeypatch in individual tests.
Each test must arrange its own prior successful calculation before testing preservation; tests do not share state.
'''+TEST_HARNESS+'\nReturn JSON.'
    def screen(result):
        # Repeating an ID per test, or also naming planned browser requirements, is not a coverage gap.
        declared=[i for i in dict.fromkeys(result.requirement_ids) if i not in api.browser_requirement_ids]
        if set(declared)!=set(api.backend_requirement_ids):
            raise ProviderError('Independent backend tests must trace every approved backend requirement exactly once')
        validate_piece('tests/test_app.py',result.content)
        try:
            # New drafts only: deterministic setup is frozen with the independent assertions.
            prepared=prepare_backend_tests(result.content)
            validate_piece('tests/test_app.py',prepared)
            validate_test_isolation(prepared)
            validate_backend_test_contract(prepared)
        except ValueError as error:
            raise ProviderError(str(error)) from None
        result.content=prepared
    result=call('Quality','custom_backend_tests',schema,task,prompt)
    try:
        screen(result)
    except ProviderError as error:
        # One targeted correction with the fixed finding, as for authored source files.
        rejected={'previous_file':{'path':result.path,'content':result.content}} if DEGENERATE not in str(error) else {}
        result=call('Quality','custom_backend_tests_correction',schema,{**task,**rejected,'source_policy_finding':str(error)},
                    prompt+'\nCorrect only this test file according to the fixed finding.')
        try:
            screen(result)
        except ProviderError:
            output.files.append(SourceFile(path=result.path,content=result.content))  # Retained for engineering inspection.
            raise
    output.files.append(SourceFile(path=result.path,content=result.content))
    return output


def frontend(call,context,output):
    from app.frontend_views import selected, generate
    api=approved_api(context['plan'])
    try:
        for path in AUTHORED[1:]:
            if path=='static/app.js' and selected(context['plan']):
                markup=next(file.content for file in output.files if file.path=='static/index.html')
                source,evidence=generate(call,context['plan'],markup)
                output.files.append(source)
                context['frontend_interaction_evidence']=evidence
            else:
                generate_piece(call,context,output.files,path,api)
    except RejectedSource:
        raise
    except ProviderError as error:
        # A malformed/oversized transport reply has no accepted bytes; preserve earlier screened drafts inertly.
        raise RejectedSource(str(error),list(output.files)) from None
    output.requirement_ids=[r['id'] for r in context['plan']['requirements']]
    validate_v2(output.files,context['plan'])
    return output


def validate_v2(files,plan=None):
    from app.custom_api import CustomAPI
    contents={f.path:f.content for f in files}
    required={'app.py','API_CONTRACT.json','CUSTOM_BUILD.json','tests/test_api_contract.py','tests/test_app.py',*AUTHORED}
    if set(contents)!=required or len(files)!=len(required):
        raise ProviderError('Custom API build must retain its exact approved file set')
    try:
        api=CustomAPI.model_validate_json(contents['API_CONTRACT.json'])
        if plan is not None and api!=approved_api(plan):
            raise ValueError('API contract differs from approved design')
        metadata=json.loads(contents['CUSTOM_BUILD.json'])
        from app.frontend_views import selected, VERSION
        interaction=metadata.get('frontend_interaction')
        if interaction is not None and interaction!={'protocol':VERSION,'generation':'typed_runtime_compiled',
                                                    'business_logic_generated_by_compiler':False}:
            raise ValueError('Unknown frontend interaction provenance')
        if plan is not None and bool(interaction)!=selected(plan):
            raise ValueError('Frontend interaction protocol differs from approved design')
        if metadata.get('version')!='custom-web-api-v2' or metadata.get('generation')!='ai_authored' or metadata.get('api_sha256')!=sha256(contents['API_CONTRACT.json'].encode()).hexdigest():
            raise ValueError('Contract provenance mismatch')
        if contents['app.py']!=envelope(api) or contents['tests/test_api_contract.py'] not in {
            contract_tests(api),contract_tests(api,diagnostics=True)
        }:
            raise ValueError('Trusted envelope or approved-case harness changed')
        validate_domain_contract(contents['domain.py'],api)
        validate_bindings(contents,api)
        validate_test_isolation(contents['tests/test_app.py'])
    except (ValueError,TypeError,KeyError):
        raise ProviderError('Custom API/source contract mismatch; inspect routes, request names, DOM IDs and trusted test files') from None
    for path in (*AUTHORED,'tests/test_app.py'):
        validate_piece(path,contents[path])
