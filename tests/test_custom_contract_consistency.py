"""Instructions given to a model must pass the screens that judge its answer.

Hand-authored controller checks, not live model evidence. Before this file, the exact Quality test helper in
the API-v2 prompt was rejected by the isolation screen, and approved GET routes with request fields could not
be called from any JavaScript the binding screen accepted.
"""
import ast
import io
import json
from urllib.parse import parse_qs

import pytest

from app.custom_api import CustomAPI, validate_bindings, validate_test_isolation
from app.custom_v2 import TEST_HARNESS
from app.custom_web import CONTRACT, validate_piece
from app.providers import ProviderError

HTML = ('<!doctype html><html><head><link rel="stylesheet" href="static/style.css"></head><body>'
        '<input id="servings"><input id="amount"><p id="out"></p><script src="static/app.js"></script></body></html>')


def harness_source():
    return TEST_HARNESS.split('application is NOT a test client:\n', 1)[1].split('\nGET sends data', 1)[0]


def quote_api():
    return CustomAPI.model_validate({
        'endpoints': [
            {'method': 'GET', 'path': '/api/quote', 'request': [{'name': 'servings', 'type': 'integer', 'minimum': 1}],
             'response': [{'name': 'total', 'type': 'number'}]},
            {'method': 'POST', 'path': '/api/save', 'request': [{'name': 'amount', 'type': 'number'}],
             'response': [{'name': 'saved', 'type': 'number'}]}],
        'backend_requirement_ids': ['REQ-01'],
        'cases': [
            {'method': 'GET', 'path': '/api/quote', 'values': {'servings': '2'}, 'status': 200, 'expected': {'total': 2},
             'requirement_ids': ['REQ-01']},
            {'method': 'POST', 'path': '/api/save', 'values': {'amount': '3'}, 'status': 200, 'expected': {'saved': 3},
             'requirement_ids': ['REQ-01']},
            {'method': 'GET', 'path': '/api/quote', 'values': {'servings': '0'}, 'status': 400, 'requirement_ids': ['REQ-01']}]})


POST = "const body=new URLSearchParams();body.append('amount','3');fetch('api/save',{method:'POST',body});"


def test_supplied_quality_helper_passes_every_test_screen():
    test = harness_source() + "\n\ndef test_REQ_01(tmp_path, monkeypatch):\n    monkeypatch.chdir(tmp_path)\n" \
                              "    assert request('/api/quote', 'GET', {'servings': 2})[0] == 200\n"
    validate_test_isolation(test)
    validate_piece('tests/test_app.py', test)


@pytest.mark.parametrize('bad', [
    'from urllib.parse import urlencode as u\n', 'from urllib.parse import unquote_to_bytes, urlsplit\n',
    'from urllib.request import urlopen\n', 'import urllib.request\n', 'import json as j\n', 'import os\n'])
def test_test_imports_stay_narrow(bad):
    with pytest.raises(ValueError):
        validate_test_isolation(bad)


def test_supplied_helper_sends_get_values_in_the_query_string_and_post_in_the_body():
    """Exercise the helper against a recording WSGI stub; no generated or domain code runs here."""
    seen = []

    def application(environ, start_response):
        seen.append({'method': environ['REQUEST_METHOD'], 'query': parse_qs(environ['QUERY_STRING']),
                     'body': parse_qs(environ['wsgi.input'].read(int(environ['CONTENT_LENGTH'])).decode())})
        start_response('200 OK', [])
        return [b'{}']

    namespace = {}
    tree = ast.parse(harness_source())
    tree.body = [node for node in tree.body if not isinstance(node, (ast.Import, ast.ImportFrom))]
    exec(compile(tree, 'harness', 'exec'), {'io': io, 'json': json, 'urlencode': __import__('urllib.parse').parse.urlencode,
                                            'application': application}, namespace)
    namespace['request']('/api/quote', 'GET', {'servings': 6})
    namespace['request']('/api/save', 'POST', {'amount': 3})
    assert seen[0] == {'method': 'GET', 'query': {'servings': ['6']}, 'body': {}}
    assert seen[1] == {'method': 'POST', 'query': {}, 'body': {'amount': ['3']}}


@pytest.mark.parametrize('get', [
    "const params=new URLSearchParams();params.append('servings','6');fetch('api/quote?'+params).then(r=>r.json());",
    "const params=new URLSearchParams();params.set('servings','6');fetch(`api/quote?${params}`);",
    "const params=new URLSearchParams({servings:'6'});fetch('api/quote?' + params.toString());",
])
def test_get_routes_with_fields_have_an_accepted_javascript_form(get):
    validate_bindings({'static/index.html': HTML, 'static/app.js': get + POST}, quote_api())


@pytest.mark.parametrize('bad', [
    "fetch('api/quote?'+window.name);",                                       # suffix is not a URLSearchParams variable
    "const p=new URLSearchParams();fetch('api/quote?x=1');",                  # hand-written query literal
    "const p=new URLSearchParams();fetch('api/save?'+p);",                    # query on a POST route
    "const p=new URLSearchParams();fetch('api/other?'+p);",                   # unapproved route
    "const p=new URLSearchParams({wrong:'1'});fetch('api/quote?'+p);",       # unapproved object-literal key
    "const p=new URLSearchParams();p.set('wrong','1');fetch(`api/quote?${p}`);",
    "const p=new URLSearchParams();fetch(`api/${'quote'}?${p}`);",
])
def test_query_forms_stay_bound_to_approved_routes_and_fields(bad):
    with pytest.raises(ValueError):
        validate_bindings({'static/index.html': HTML, 'static/app.js': bad + POST}, quote_api())


def test_written_contract_describes_both_accepted_fetch_forms():
    assert "fetch('api/ROUTE', {method: 'POST', body: params})" in CONTRACT
    assert "fetch('api/ROUTE?' + params)" in CONTRACT
    with pytest.raises(ProviderError):
        validate_piece('static/app.js', "fetch('/api/quote?'+params);")


# --- Planning contract retries receive fixed, actionable feedback -------------------------------------------

from pydantic import ValidationError  # noqa: E402

from app.custom_api import APIPlan  # noqa: E402
from app.traceability import validation_feedback  # noqa: E402

SENTINEL = 'PRIVATE_MODEL_TEXT'


def api_plan(**changes):
    data = {'title': 'Ratio helper', 'kind': 'web', 'summary': 'Scale a recipe ingredient amount.',
            'requirements': [{'id': 'REQ-01', 'description': 'Quote scaled totals.', 'acceptance': 'Two servings give 2.'},
                             {'id': 'REQ-02', 'description': 'Readable form.', 'acceptance': 'Keyboard accessible.'}],
            'design': 'Python domain API with a small browser form.', 'assumptions': [],
            'api_contract': {**quote_api().model_dump(), 'browser_requirement_ids': ['REQ-02']}}
    for path, value in changes.items():
        target = data
        *parents, last = path.split('.')
        for part in parents:
            target = target[int(part)] if isinstance(target, list) else target[part]
        target[int(last) if isinstance(target, list) else last] = value
    return data


@pytest.mark.parametrize('change,expected', [
    ({'api_contract.browser_requirement_ids': []}, 'Split every requirement ID exactly once'),
    ({'api_contract.cases': quote_api().model_dump()['cases'][:2]}, 'Include at least one invalid request case'),
    ({'api_contract.endpoints.0.path': '/Quote/' + SENTINEL}, 'API paths must look like /api/name'),
    ({'api_contract.cases.2.status': 418}, 'Case status must be one of'),
    ({'api_contract.cases.0.values': {'servings': 2}}, 'Case values are URL-encoded form strings'),
])
def test_contract_mistakes_produce_fixed_retry_feedback_without_generated_values(change, expected):
    with pytest.raises(ValidationError) as caught:
        APIPlan.model_validate(api_plan(**change))
    findings = validation_feedback(caught.value)
    assert any(item.startswith(expected) for item in findings), findings
    assert SENTINEL not in json.dumps(findings)


def test_valid_api_plan_still_validates():
    APIPlan.model_validate(api_plan())


def test_unrelated_invalid_fields_outside_the_contract_give_no_feedback():
    with pytest.raises(ValidationError) as caught:
        APIPlan.model_validate(api_plan(title=None, kind=SENTINEL))
    assert validation_feedback(caught.value) == []


def test_service_retry_carries_contract_feedback_to_the_second_attempt(service):
    from app.schemas import CreateProject
    captured = []

    class LocalDouble:
        name, model = 'ollama', 'controller-test-double'

        def complete(self, stage, schema, context, system):
            captured.append(context)
            broken = api_plan(**{'api_contract.browser_requirement_ids': [], 'summary': 'Scale amounts ' + SENTINEL})
            return json.dumps(broken if len(captured) == 1 else api_plan()), 9

    service.provider = LocalDouble()
    service.settings.local_call_limit = 2
    identity, _ = service.create(CreateProject(idea='A recipe ratio calculator', kind='web', web_profile='custom',
                                               custom_api_contract=True, request_key='api-feedback-fixture'))
    result = service._call(identity)('Planning', 'planning', APIPlan, {'idea': 'x'}, 'Return JSON.')
    assert result.api_contract.browser_requirement_ids == ['REQ-02']
    assert 'validation_feedback' not in captured[0]
    assert captured[1]['validation_feedback'][0].startswith('Split every requirement ID exactly once')
    assert SENTINEL not in json.dumps(captured[1])


# --- Cheap static mismatches between domain.py and the approved API -----------------------------------------

from app.custom_api import validate_domain_contract  # noqa: E402

DOMAIN_OK = '''def handle(method, path, values, state):
    if method == 'GET' and path == '/api/quote':
        return 200, {'total': int(values['servings']) * 1.0}
    if method == 'POST' and path.removeprefix('/api/') == 'save':
        state['saved'] = float(values['amount'])
        return 200, dict(saved=state['saved'])
    return 404, {'error': 'Unknown route'}
'''


def test_domain_route_and_response_presence_accepts_common_styles():
    validate_domain_contract(DOMAIN_OK, quote_api())


@pytest.mark.parametrize('bad,message', [
    (DOMAIN_OK.replace("'/api/quote'", "'/api/calculate'"), 'every approved route'),
    (DOMAIN_OK.replace("{'total':", "{'result':"), 'approved response field'),
    (DOMAIN_OK.replace("'saved'", "'value'").replace('dict(saved=', 'dict(value='), 'approved response field'),
])
def test_domain_missing_routes_or_response_keys_are_caught_before_docker(bad, message):
    with pytest.raises(ValueError, match=message):
        validate_domain_contract(bad, quote_api())


# --- Free-form case dict key order must not break final validation ------------------------------------------

from app.custom_api import contract_tests  # noqa: E402
from app.custom_v2 import base_files  # noqa: E402



def reordered_api():
    data = quote_api().model_dump()
    data['endpoints'][1]['request'] = [{'name': 'note', 'type': 'string'}, {'name': 'amount', 'type': 'number'}]
    data['endpoints'][1]['response'] = [{'name': 'saved', 'type': 'number'}, {'name': 'detail', 'type': 'object'}]
    data['cases'][1]['values'] = {'note': 'x', 'amount': '3'}                     # model wrote these out of order
    data['cases'][1]['expected'] = {'saved': 3, 'detail': {'unit': 'g', 'base': 1}}  # nested order too
    return CustomAPI.model_validate(data)


def test_unsorted_case_keys_render_the_same_harness_after_the_sorted_round_trip():
    api = reordered_api()
    stored = CustomAPI.model_validate_json(json.dumps(api.model_dump(), sort_keys=True))
    assert stored == api and contract_tests(stored) == contract_tests(api)
    plan = {'requirements': [{'id': 'REQ-01'}], 'design': 'x' + '\n\nCustom API contract (custom-api-v2):\n'
            + json.dumps(api.model_dump(), separators=(',', ':'))}
    files = {f.path: f.content for f in base_files(plan)}
    assert files['tests/test_api_contract.py'] == contract_tests(CustomAPI.model_validate_json(files['API_CONTRACT.json']),diagnostics=True)


def test_already_sorted_contracts_keep_their_exact_previous_harness_bytes():
    api = quote_api()  # alphabetical keys, as every contract that could previously complete had
    old = 'CASES = json.loads(' + repr(json.dumps([c.model_dump() for c in api.cases], ensure_ascii=False)) + ')'
    assert old in contract_tests(api)
