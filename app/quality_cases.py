"""Generation-only typed Quality oracles compiled to frozen WSGI tests; never execute source here."""
import ast
import json
import math
import re
from decimal import Decimal
from datetime import date, timedelta

from app.constrained_planning import cases_schema
from app.custom_api import CustomAPI, approved_api, canonical, validate_test_isolation
from app.custom_web import validate_piece
from app.providers import ProviderError
from app.quality_test_contract import validate_backend_test_contract
from app.schemas import SourceFile, StrictModel


PROMPT = '''You are Quality producing independent backend acceptance cases, not Python source.
Use only the approved requirements and endpoint declarations. Independently calculate expected results.
Return 4-8 compact ordered cases; state starts empty and persists between cases.
Include at least one NEW successful input for EACH route with request fields, all backend requirement IDs and all successful routes,
invalid input, then a read verifying preservation when a read endpoint exists. Expected fields are subsets.
For EVERY invalid (4xx) case, expected MUST be {}: assert rejection status, then preserved state on a read.
Each invalid case must change at least one value so it really breaks a stated rule (empty, out of range, wrong type).
Never invent exact error text or error-body fields. The unchanged approved-case suite separately checks any
explicitly approved error body. expected={} imposes no body equality constraint.
Use exact methods, paths, form names and response fields from the schema; no browser acceptance claims.
Honor success_statuses for each exact route; do not guess 200 when the approved route returns 201.
Follow approved_design for response representation and fixed message literals. Preserve the exact language of fixed
messages and the stated item shape of arrays. Derive the actual expected data independently for new inputs.
Do not output code, explanations, copied implementation, or alternative endpoint definitions.
approved_success_inputs are already covered by the approved suite. You may repeat some as reference cases,
but each parameterized route also needs a genuinely NEW successful input, with an independently computed result.
Changing only numeric formatting does not create a new input. Do not return only the examples from the brief.
new_input_suggestions contain inputs only, never answers. Use a suggestion when it satisfies the requirements,
or choose other genuinely new valid values; independently calculate its expected result. Do not copy old examples
instead of adding the required new case. Suggestions are not proof of business-rule validity.
Keep the answer compact: choose small inputs so every list in an expected result has at most 6 items.
When a requirement rounds results, prefer inputs whose exact results have at most one decimal place, so no
rounding tie (such as 44.625) can arise, and write each result exactly as the requirement rounds it.
'''


def _input(case):
    return case.method,case.path,json.dumps(case.values,sort_keys=True)


def _successful_input(case,api):
    values=dict(case.values)
    endpoint=next(e for e in api.endpoints if (e.method,e.path)==(case.method,case.path))
    for field in endpoint.request:
        if field.name in values and field.type in {'number','integer'}:
            number=Decimal(values[field.name])
            values[field.name]='0' if number.is_zero() else str(number.normalize())
    return case.method,case.path,json.dumps(values,sort_keys=True)


def new_input_suggestions(api):
    """Bounded test-data proposals from declared inputs; never calculate an expected business result."""
    proposals=[]
    old={_successful_input(c,api) for c in api.cases if c.status<300}
    for endpoint in api.endpoints:
        seeds=[c for c in api.cases if c.status<300 and (c.method,c.path)==(endpoint.method,endpoint.path)]
        if not endpoint.request or not seeds:
            continue
        seed=seeds[0]
        alternatives=[]
        for field in endpoint.request:
            if field.name in seed.values and field.type in {'integer','number'}:
                original=Decimal(seed.values[field.name])
                for value in (original+1,original-1):
                    if (field.minimum is None or value>=Decimal(str(field.minimum))) and (field.maximum is None or value<=Decimal(str(field.maximum))):
                        alternatives.append({**seed.values,field.name:str(value)})
        dates={}
        for key,value in seed.values.items():
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):
                try:
                    dates[key]=(date.fromisoformat(value)+timedelta(days=7)).isoformat()
                except (ValueError,OverflowError):
                    pass
        if dates:
            alternatives.append({**seed.values,**dates})
        # Fixed-choice forms may have no numeric fields. Recombine observed choices,
        # leaving Quality to check whether the combination satisfies the requirements.
        for field in endpoint.request:
            if field.type == 'string' and field.name in seed.values:
                choices = dict.fromkeys(case.values[field.name] for case in seeds if field.name in case.values)
                alternatives.extend({**seed.values, field.name:value} for value in choices)
        for values in alternatives:
            if _successful_input(seed.model_copy(update={'values':values}),api) not in old:
                proposals.append({'method':endpoint.method,'path':endpoint.path,'values':values})
                break
    return proposals


def _independent(api, independent):
    if any(case.status>=400 and case.expected for case in independent.cases):
        raise ProviderError('Independent invalid cases must use expected={} and verify rejection status plus subsequent preserved state; approved error bodies remain in the unchanged approved suite')
    statuses={(e.method,e.path):{c.status for c in api.cases if c.status<300 and
              (c.method,c.path)==(e.method,e.path)} for e in api.endpoints}
    if any(case.status<300 and case.status not in statuses[(case.method,case.path)] for case in independent.cases):
        raise ProviderError('Use the approved successful HTTP status for each route; do not guess 200 or 201')
    # Repeated empty GET state calls are essential for persistence, not duplicate calculations.
    parameterized={(e.method,e.path) for e in api.endpoints if e.request}
    old={_successful_input(case,api) for case in api.cases if case.status<300 and (case.method,case.path) in parameterized}
    new=[case for case in independent.cases if case.status<300 and (case.method,case.path) in parameterized]
    fresh_routes={(case.method,case.path) for case in new if _successful_input(case,api) not in old}
    if not parameterized<=fresh_routes:
        raise ProviderError('Independent Quality must choose new successful input values for every parameterized route; reference examples alone or numeric reformatting are insufficient')
    if independent.cases==api.cases:
        raise ProviderError('Independent Quality must add distinct cases rather than repeat the approved sequence')
    # A validation rejection cannot reuse an input that succeeds elsewhere (409 conflicts may repeat inputs).
    accepted={_input(case) for case in [*api.cases,*independent.cases] if case.status<300}
    for index, case in enumerate(independent.cases, 1):
        if case.status in {400,422} and _input(case) in accepted:
            raise ProviderError(
                f'Case {index} ({case.method} {case.path}): an input used in a successful case cannot '
                'return 400/422. Use an input that breaks a validation rule; use 409 for a valid duplicate.'
            )


def _validate_conflict_sequence(cases, path, key):
    occupied = set()
    for index, case in enumerate(cases, 1):
        if case.method != 'POST' or case.path != path or case.status in {400, 422}:
            continue
        value = case.values.get(key, '').strip()
        if case.status == 409 and (not value or value not in occupied):
            raise ProviderError(
                f'Case {index}: HTTP 409 requires an earlier successful POST to {path} with '
                f'the same {key} in this sequence. A different input field cannot cause this conflict.'
            )
        if case.status < 300:
            if value in occupied:
                raise ProviderError(
                    f'Case {index}: an earlier successful POST to {path} already used this {key}; '
                    'expect HTTP 409 if the remaining input is valid.'
                )
            if value:
                occupied.add(value)


def _json_constant(name, value):
    # Small model strings remain data; split literal JSON to avoid very long generated-source lines.
    encoded=json.dumps(value,ensure_ascii=False,allow_nan=False)
    return name+' = json.loads(\n'+''.join('    '+repr(encoded[i:i+100])+'\n' for i in range(0,len(encoded),100))+')'


INDEPENDENT_TEST = '''import io
import json
from urllib.parse import urlencode
from app import application

CASES = json.loads('[]')
ENDPOINTS = json.loads('[]')

MISMATCH = 'Independent Quality expected results failed: '

def test_independent_API_sequence(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    mismatches=[]
    for index,case in enumerate(CASES):
        raw=urlencode(case['values']).encode()
        env={'REQUEST_METHOD':case['method'],'PATH_INFO':case['path'],'QUERY_STRING':raw.decode() if case['method']=='GET' else '',
             'CONTENT_LENGTH':str(len(raw)) if case['method']=='POST' else '0','wsgi.input':io.BytesIO(raw)}
        status=[]
        body=b''.join(application(env,lambda value,headers:status.append(int(value.split()[0]))))
        if status!=[case['status']]:
            mismatches.append({'case':index,'kind':'status','method':case['method'],'path':case['path'],'values':case['values'],
                               'expected_status':case['status'],'actual_status':status[0] if status else None,
                               'actual_body':body[:1200].decode('utf-8',errors='replace')[:300]})
            continue
        payload=json.loads(body)
        assert isinstance(payload,dict), 'Return a JSON object, not a serialized JSON string'
        for key,value in case['expected'].items():
            if key not in payload or payload[key]!=value:
                mismatches.append({'case':index,'kind':'expected','field':key,'actual':payload.get(key)})
        if case['status']<300:
            endpoint=next(e for e in ENDPOINTS if (e['method'],e['path'])==(case['method'],case['path']))
            for field in endpoint['response']:
                if field['required']: assert field['name'] in payload, 'Missing approved response field'
                if field['name'] not in payload: continue
                value=payload[field['name']]
                if value is None and field['nullable']: continue
                kind=field['type']
                assert (isinstance(value,str) if kind=='string' else type(value) is int if kind=='integer' else type(value) in (int,float) if kind=='number' else type(value) is bool if kind=='boolean' else isinstance(value,dict) if kind=='object' else isinstance(value,list)), 'Wrong approved response type'
                if field['minimum'] is not None: assert value>=field['minimum']
                if field['maximum'] is not None: assert value<=field['maximum']
    # All cases run, so one report names every disputed value with the implementation's actual output.
    assert not mismatches, MISMATCH+json.dumps(mismatches,ensure_ascii=False,sort_keys=True)
'''


def compile_independent_tests(api):
    """Deterministic source support; expected business results are supplied by Quality, never the compiler."""
    cases=[{**case.model_dump(),'values':canonical(case.values),'expected':canonical(case.expected)} for case in api.cases]
    constants={'CASES':cases,'ENDPOINTS':[endpoint.model_dump() for endpoint in api.endpoints]}
    source='\n'.join(_json_constant(line.split(' = ',1)[0],constants[line.split(' = ',1)[0]])
                     if line.startswith(('CASES = ','ENDPOINTS = ')) else line for line in INDEPENDENT_TEST.splitlines())+'\n'
    # v3 runs every case and reports all mismatches, so disputed oracle values can be settled field by field.
    return '# quality-cases-v3: Quality-authored oracle data; platform-owned WSGI support.\n'+source


class ListWriteExpectedResult(StrictModel):
    post_response: dict


class ListExpectedResult(ListWriteExpectedResult):
    list_after_save: list


def _bound_list_tests(call, api, context, descriptor, suggestion):
    write = next(case for case in api.cases if case.path == descriptor.route and case.method == 'POST'
                 and case.status < 300)
    read = next(case for case in api.cases if case.method == 'GET' and case.status < 300)
    invalid = next((case for case in api.cases if case.method == 'POST' and case.path == descriptor.route
                    and case.status in {400, 422} and not case.values.get(descriptor.field, '').strip()), None)
    if invalid is None:
        return None
    list_field = next(endpoint.response[0].name for endpoint in api.endpoints if endpoint.method == 'GET')
    trace_by_method = {method: sorted({req for case in api.cases if case.method == method
                                       for req in case.requirement_ids}) for method in ('POST', 'GET')}
    input_text = descriptor.list_items == 'input_text'
    result = call('Quality', 'custom_backend_cases', ListWriteExpectedResult if input_text else ListExpectedResult,
                  {**context, 'fixed_successful_input': suggestion['values'], 'list_field': list_field},
                  'Independently calculate the expected JSON response fields in post_response '
                  + ('after one successful POST using fixed_successful_input. '
                     if input_text else 'and the exact list_after_save array after one successful POST using fixed_successful_input. ') +
                  'Start with an empty list. Use only the approved requirements and declared routes. '
                  'Earlier approved examples contribute no saved items. Return only the requested schema fields.')
    saved = {list_field: [suggestion['values'][descriptor.field]] if input_text else result.list_after_save}

    def case(template, values, expected):
        return template.model_copy(update={'values': values, 'expected': expected,
                                           'requirement_ids': trace_by_method[template.method]})

    cases = [
        case(read, {}, {list_field: []}),
        case(write, suggestion['values'], result.post_response),
        case(read, {}, saved),
        case(invalid, invalid.values, {}),
        case(read, {}, saved),
    ]
    independent = CustomAPI.model_validate({**api.model_dump(), 'cases': [item.model_dump() for item in cases]})
    _independent(api, independent)
    source = compile_independent_tests(independent)
    validate_piece('tests/test_app.py', source)
    validate_test_isolation(source)
    validate_backend_test_contract(source)
    return SourceFile(path='tests/test_app.py', content=source)


def generate_independent_tests(call, plan):
    """One Quality draft and at most one correction, only for a newly requested generation mode."""
    from app.bound_quality import MARKER, generate
    if MARKER in plan['design'].split('\n\nCustom API contract (custom-api-v2):')[0]:
        return generate(call,plan)
    api=approved_api(plan)
    from app.browser_plan import create_list_check
    schema=cases_schema(api,empty_invalid_expected=True)
    # No source-under-test or approved expected values: the oracle is derived independently from requirements.
    context={'requirements':plan['requirements'],
             'approved_design':plan['design'].split('\n\nCustom API contract (custom-api-v2):\n',1)[0],
             'endpoints':[e.model_dump() for e in api.endpoints],
             'new_input_suggestions':new_input_suggestions(api),
             'backend_requirement_ids':api.backend_requirement_ids,
             'approved_success_inputs':[{'method':c.method,'path':c.path,'values':c.values}
                 for c in api.cases if c.status<300 and c.values],
             'success_statuses':[{'method':e.method,'path':e.path,
                 'statuses':sorted({c.status for c in api.cases if c.status<300 and
                     (c.method,c.path)==(e.method,e.path)})} for e in api.endpoints]}
    conflict_key = re.search(r'^Quality conflict key: POST (/api/[a-z][a-z0-9_-]*) ([a-z][a-z0-9_]*)$',
                             context['approved_design'], re.MULTILINE)
    prompt = PROMPT
    planned_list = create_list_check(context['approved_design'], api)
    if planned_list:
        descriptor, _ = planned_list
        used = {case.values.get(descriptor.field, '').strip() for case in api.cases
                if case.method == 'POST' and case.path == descriptor.route and case.status < 300}
        sample = descriptor.sample.strip()
        fresh = next(candidate for candidate in [sample, *(f'{sample} {i}' for i in range(2, 12))]
                     if candidate not in used)
        suggestion = {'method': 'POST', 'path': descriptor.route, 'values': {descriptor.field: fresh}}
        context['new_input_suggestions'] = [suggestion, *context['new_input_suggestions']]
        bound = _bound_list_tests(call, api, context, descriptor, suggestion)
        if bound is not None:
            return bound
        prompt += (
            '\nFor the planned create_list scenario, start with an empty list. Use this fresh input for '
            f'a successful POST if valid: {json.dumps(suggestion, ensure_ascii=False)}. Then GET and '
            'derive list contents using only successful writes in your own sequence. The approved '
            'examples are separate and contribute no items. After blank input, GET again and check preservation.'
        )
    if conflict_key:
        path, key = conflict_key.groups()
        if not any(e.method == 'POST' and e.path == path and any(
            f.name == key and f.type == 'string' and f.required for f in e.request
        ) for e in api.endpoints):
            raise ProviderError('The approved Quality conflict key must name a required string on the POST route')
        _validate_conflict_sequence(api.cases, path, key)
        fresh_input = next((item['values'] for item in context['new_input_suggestions']
                            if item['method'] == 'POST' and item['path'] == path), None)
        prompt += (
            f'\nFor POST {path}, track only {key} for uniqueness, starting empty. '
            'For valid inputs, expect success when the key is unused and 409 when it is occupied. '
            'Every success occupies the key. Validation failures and conflicts leave state unchanged. '
            'Cases from the approved suite do not occupy keys in your new independent sequence.'
        )
        if fresh_input:
            prompt += (
                f'\nStart with this new input candidate for POST {path}: '
                f'{json.dumps(fresh_input, ensure_ascii=False)}. If valid under the approved requirements, '
                'use it as the first successful case and compute its response independently. Otherwise '
                'pick a different valid input absent from approved_success_inputs. A new input in a '
                '409 or 400 case does not count toward the required fresh success.'
            )
            prompt += (
                f'\nPlace a valid duplicate immediately after that successful case. Reuse exactly its {key}. '
                'Put the validation rejection after this pair. A 400/422 case never establishes occupancy.'
            )
        invalid_input = next((case.values for case in api.cases
                              if case.method == 'POST' and case.path == path
                              and case.status in {400, 422}), None)
        if invalid_input is not None:
            prompt += (
                f'\nUse {json.dumps(invalid_input, ensure_ascii=False)} as a reference input for the '
                f'validation rejection on POST {path}. Independently derive its status. '
                'Never use a valid but occupied key as a validation rejection. A reference validation '
                'case is allowed alongside the required new successful case.'
            )
    attempt_context = context
    correction_prompt = ''
    for attempt in range(2):
        result=call('Quality','custom_backend_cases' if attempt==0 else 'custom_backend_cases_correction',
                    schema,attempt_context,prompt + correction_prompt)
        cases=[case.model_dump(by_alias=True,exclude_unset=True) for case in result.cases]
        try:
            independent=CustomAPI.model_validate({**api.model_dump(),'cases':cases})
            if conflict_key:
                _validate_conflict_sequence(independent.cases, path, key)
            _independent(api,independent)
            source=compile_independent_tests(independent)
            validate_piece('tests/test_app.py',source)
            validate_test_isolation(source)
            validate_backend_test_contract(source)
            return SourceFile(path='tests/test_app.py',content=source)
        except ProviderError as error:
            if attempt:
                error.rejected_quality_cases=cases
                raise
            attempt_context = {**context, 'quality_finding': str(error)}
            if conflict_key or planned_list:
                attempt_context['rejected_sequence'] = cases
                correction_prompt = (
                    '\nCorrect the numbered case in rejected_sequence, then replay every case in order '
                    'from empty state. Keep the valid fresh success and return the full corrected sequence.'
                )
    raise ProviderError('Independent Quality cases could not be compiled')


RECHECK_PROMPT = '''You are Quality recomputing expected backend results blind, as an independent second calculation.
You are NOT shown any earlier statuses, expected values or implementation output. For each supplied case, in order,
return the same method, path, values and requirement_ids exactly. Decide the status yourself: the route's success
status from success_statuses when every value satisfies the approved rules, otherwise the rejection status the
requirements name (400 when unspecified). Compute expected from the approved requirements and endpoint
declarations; rejected cases use expected {}. State starts empty and persists between cases, and rejected cases
leave it unchanged. approved_examples are human-reviewed examples of the same API: use them to calibrate the formula,
the rounding and which inputs are valid, then work each supplied case out carefully. Return JSON only.'''


def independent_cases(source):
    """Read the oracle data from a compiled v3 test without importing or executing it."""
    if not (source.startswith('# quality-cases-v3:') or
            source.startswith('# quality-bound-inputs-v1:') and source.splitlines()[1].startswith('# quality-cases-v3:')):
        return None
    for node in ast.parse(source).body:
        if (isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                and node.targets[0].id=='CASES' and isinstance(node.value,ast.Call) and node.value.args):
            return json.loads(ast.literal_eval(node.value.args[0]))
    return None


def disputed_values(log):
    """Every independent mismatch reported by a v3 test, and whether all approved (human-reviewed) cases passed."""
    if 'tests/test_app.py::test_independent_API_sequence' not in log:
        return None
    match=re.search(r'Independent Quality expected results failed: (\[.*\])', log)
    try:
        mismatches=json.loads(match.group(1)) if match else None
    except ValueError:
        return None
    if not isinstance(mismatches,list) or not mismatches or not all(
            isinstance(item,dict) and isinstance(item.get('case'),int) and item.get('kind') in {'status','expected'}
            for item in mismatches):
        return None
    return {'mismatches':mismatches,'approved_passed':not re.search(r'FAILED tests/test_api_contract\.py', log)}


def approved_repair_cases(plan,log):
    if 'FAILED tests/test_api_contract.py::test_approved_API_sequence' not in log:
        return []
    match=re.search(r'^E\s+AssertionError: Approved API mismatch: (\{[^\n]+\})$',log,re.MULTILINE)
    try:
        item=json.loads(match[1]) if match else None
    except ValueError:
        return []
    if not isinstance(item,dict) or type(item.get('case')) is not int or item.get('kind') not in {'status','expected'}:
        return []
    if item['kind']=='status':
        item['actual_status']=item.get('actual')
    return _repair_cases([case.model_dump() for case in approved_api(plan).cases],[item],'approved')


def backend_repair_cases(source, log):
    """Join bounded runtime observations with frozen independent test data for Development."""
    report=disputed_values(log)
    if not report:
        return []
    return _repair_cases(independent_cases(source),report['mismatches'],'independent')


def _repair_cases(cases,mismatches,suite):
    if not cases:
        return []
    failures=[]
    for item in mismatches:
        index=item['case']
        if not 0<=index<len(cases):
            continue
        case=cases[index]
        if item['kind']=='status':
            field,expected,actual='status',case['status'],item.get('actual_status')
        else:
            field=item.get('field')
            if not isinstance(field,str) or field not in case['expected'] or 'actual' not in item:
                continue
            expected,actual=case['expected'][field],item['actual']
        evidence={'suite':suite,'case':index,'method':case['method'],'path':case['path'],'inputs':case['values'],
                  'kind':item['kind'],'field':field,'expected':expected,'actual':actual}
        if len(json.dumps(evidence,ensure_ascii=False))>800:
            continue
        if index:
            prior_cases = [
                {'case': position, 'method': prior['method'], 'path': prior['path'],
                 'inputs': prior['values'], 'expected_status': prior['status']}
                for position, prior in enumerate(cases[:index])
            ]
            evidence['prior_cases'] = prior_cases
            # Keep the most recent consecutive steps if the full prefix exceeds the handoff budget.
            while prior_cases and len(json.dumps(evidence, ensure_ascii=False).encode('utf-8')) > 1600:
                prior_cases.pop(0)
                evidence['prior_cases_omitted'] = index - len(prior_cases)
        failures.append(evidence)
        if len(failures)==4:
            break
    return failures


def _decimals(number):
    text=format(Decimal(str(number)).normalize(),'f')
    return len(text.split('.')[1]) if '.' in text else 0


def _numeric(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def rounding_tie(original, actual, requirements):
    """Two answers one unit apart in the last decimal, where requirements round without naming a tie rule."""
    if not (_numeric(original) and _numeric(actual)) or not any(
            'round' in (r.get('description','')+' '+r.get('acceptance','')).lower() for r in requirements):
        return False
    places=_decimals(original)
    return 1<=places<=6 and _decimals(actual)<=places and abs(Decimal(str(original))-Decimal(str(actual)))==Decimal(1).scaleb(-places)


def review_disputed_oracle(call, plan, source, log):
    """Diagnose disagreements and propose values for a separate human-reviewed future version.

    A blind second Quality calculation sees only the inputs (not statuses, expected values or implementation
    output). For each disputed status or value the majority of three answers wins: blind recheck and implementation
    agree against the original oracle -> possible oracle error; blind recheck agrees with the original ->
    possible implementation defect; all differ -> unresolved. Numeric proximity only suggests a rounding
    ambiguity; it is not proof of an exact tie. Proposed test bytes must never replace a run's accepted tests.
    Returns None when not applicable, else a decision: 'oracle_error', 'implementation_defect', 'mixed' or 'unresolved'.
    """
    report=disputed_values(log)
    cases=independent_cases(source) if report else None
    if not cases or any(not 0<=item['case']<len(cases) for item in report['mismatches']):
        return None
    disputed=[item for item in report['mismatches'] if item['kind']=='status' or item.get('field') in cases[item['case']]['expected']]
    if not disputed:
        return None
    api=approved_api(plan)
    schema=cases_schema(api,empty_invalid_expected=True)
    blind=[{key:case[key] for key in ('method','path','values','requirement_ids')} for case in cases]
    success_statuses=[{'method':e.method,'path':e.path,'statuses':sorted({c.status for c in api.cases if c.status<300 and
                       (c.method,c.path)==(e.method,e.path)})} for e in api.endpoints]
    result=call('Quality','custom_backend_cases_recheck',schema,
                {'requirements':plan['requirements'],'endpoints':[e.model_dump() for e in api.endpoints],
                 'success_statuses':success_statuses,
                 # Human-approved examples anchor the tie-breaker; the implementation's output is never shown.
                 'approved_examples':[{key:case[key] for key in ('method','path','values','status','expected')}
                                      for case in (c.model_dump() for c in api.cases)],
                 'cases_to_recompute':blind},RECHECK_PROMPT)
    rechecked=[case.model_dump(by_alias=True,exclude_unset=True) for case in result.cases]
    same_inputs=len(rechecked)==len(cases) and all(
        {key:new.get(key) for key in ('method','path')}=={key:old[key] for key in ('method','path')}
        and {k:str(v) for k,v in (new.get('values') or {}).items() if v is not None}=={k:str(v) for k,v in old['values'].items()}
        for new,old in zip(rechecked,cases))
    missing=object()  # A blind result that is absent or for different inputs can never settle a value.
    votes=[]
    for item in disputed:
        index=item['case']
        if item['kind']=='status':
            field,original,actual='status',cases[index]['status'],item.get('actual_status')
            recheck=rechecked[index].get('status',missing) if same_inputs else missing
        else:
            field,original,actual=item['field'],cases[index]['expected'][item['field']],item['actual']
            # A value is comparable only when both Quality calculations agree the request succeeds the same way.
            recheck=(rechecked[index].get('expected',{}).get(field,missing)
                     if same_inputs and rechecked[index].get('status')==cases[index]['status'] else missing)
        verdict=('oracle_error' if recheck is not missing and recheck==actual and recheck!=original else
                 # Half-up versus half-even is a requirements ambiguity, not a defect on either side.
                 'ambiguous_rounding' if field!='status' and rounding_tie(original,actual,plan['requirements']) else
                 'implementation_defect' if recheck is not missing and recheck==original else 'unresolved')
        votes.append({'case':index,'field':field,'quality_expected':original,'implementation_actual':actual,
                      'blind_recheck':None if recheck is missing else recheck,'verdict':verdict})
    kinds={'oracle_error' if vote['verdict']=='ambiguous_rounding' else vote['verdict'] for vote in votes}
    decision=('oracle_error' if kinds=={'oracle_error'} else 'implementation_defect' if kinds=={'implementation_defect'}
              else 'unresolved' if 'oracle_error' not in kinds and 'implementation_defect' not in kinds else 'mixed')
    review={'values':votes,'approved_passed':report['approved_passed'],'decision':decision,'proposal_only':True}
    corrections=[vote for vote in votes if vote['verdict'] in {'oracle_error','ambiguous_rounding'}]
    if corrections:
        corrected=[dict(case,expected=dict(case['expected'])) for case in cases]
        for vote in corrections:
            index=vote['case']
            if vote['field']=='status':
                # The blind calculation's whole case replaces a misclassified one: status and expected belong together.
                corrected[index]=dict(corrected[index],status=rechecked[index]['status'],
                                      expected=canonical(rechecked[index].get('expected') or {}))
            elif corrected[index]['status']==cases[index]['status']:
                # At an exact rounding tie both answers satisfy "rounded to N decimals"; the contract still requires a
                # value, so the implementation's equally valid reading is kept for that value only, with evidence.
                corrected[index]['expected'][vote['field']]=(vote['blind_recheck'] if vote['verdict']=='oracle_error'
                                                             else vote['implementation_actual'])
        independent=CustomAPI.model_validate({**api.model_dump(),'cases':corrected})
        _independent(api,independent)
        content=compile_independent_tests(independent)
        validate_piece('tests/test_app.py',content)
        validate_test_isolation(content)
        validate_backend_test_contract(content)
        review['tests']=SourceFile(path='tests/test_app.py',content=content)
    return review
