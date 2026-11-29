"""RatioLab acceptance case from docs/team-handoff.md, as hand-authored fixtures.

These files are written by engineers to prove the platform CAN accept and verify a correct answer for this
idea, including an approved GET route with request fields and the verbatim Quality test helper. They are not
AI output and are not evidence of live model reliability; the live RatioLab trial remains unaccepted.

Independent expectation: 125 x 6 / 4 = 187.5. Fractional or out-of-range servings, empty names and non-finite
amounts are rejected, and invalid calls preserve the stored result.
"""
import json
import os

import pytest

from app.artifacts import ArtifactStore
from app.config import Settings
from app.custom_api import APIPlan, embed
from app.custom_v2 import TEST_HARNESS, backend, backend_tests, frontend, validate_v2
from app.db import uid
from app.sandbox import DockerSandbox
from app.schemas import ApprovePlan, CreateProject, Documentation
from test_custom_web import FixtureProvider

REQUIREMENTS = [
    {'id': 'REQ-01', 'description': 'Scale an ingredient amount between serving counts.',
     'acceptance': '125 g for 4 servings becomes 187.5 g for 6 servings.'},
    {'id': 'REQ-02', 'description': 'Reject invalid input without losing the saved result.',
     'acceptance': 'Empty names, fractional or out-of-range servings and non-finite amounts return 400.'},
    {'id': 'REQ-03', 'description': 'Keep the last saved scaling after reload.',
     'acceptance': 'GET /api/state returns the last saved name and result.'},
    {'id': 'REQ-04', 'description': 'Preview a scaling without saving it.',
     'acceptance': 'GET /api/preview returns the result and does not change saved state.'},
    {'id': 'REQ-05', 'description': 'Accessible form with visible result and errors.',
     'acceptance': 'Keyboard users can submit; checked separately in a browser.'},
]


def numbers(prefix=''):
    return [dict(name='amount', type='number', minimum=0.0001, maximum=100000),
            dict(name='from_servings', type='integer', minimum=1, maximum=100),
            dict(name='to_servings', type='integer', minimum=1, maximum=100)]


SCALE = {'name': 'Flour', 'amount': '125', 'from_servings': '4', 'to_servings': '6'}
API = {
    'endpoints': [
        {'method': 'POST', 'path': '/api/scale', 'request': [dict(name='name', type='string'), *numbers()],
         'response': [dict(name='name', type='string'), dict(name='result', type='number')]},
        {'method': 'GET', 'path': '/api/preview', 'request': numbers(), 'response': [dict(name='result', type='number')]},
        {'method': 'GET', 'path': '/api/state', 'response': [dict(name='name', type='string', nullable=True),
                                                             dict(name='result', type='number', nullable=True)]}],
    'backend_requirement_ids': ['REQ-01', 'REQ-02', 'REQ-03', 'REQ-04'],
    'browser_requirement_ids': ['REQ-05'],
    'cases': [
        dict(method='GET', path='/api/state', status=200, expected={'name': None, 'result': None}, requirement_ids=['REQ-03']),
        dict(method='GET', path='/api/preview', values={k: SCALE[k] for k in ('amount', 'from_servings', 'to_servings')},
             status=200, expected={'result': 187.5}, requirement_ids=['REQ-04', 'REQ-01']),
        dict(method='GET', path='/api/state', status=200, expected={'name': None, 'result': None}, requirement_ids=['REQ-04']),
        dict(method='POST', path='/api/scale', values=SCALE, status=200, expected={'name': 'Flour', 'result': 187.5},
             requirement_ids=['REQ-01']),
        dict(method='POST', path='/api/scale', values={**SCALE, 'name': ' '}, status=400, requirement_ids=['REQ-02']),
        dict(method='POST', path='/api/scale', values={**SCALE, 'to_servings': '2.5'}, status=400, requirement_ids=['REQ-02']),
        dict(method='POST', path='/api/scale', values={**SCALE, 'amount': 'inf'}, status=400, requirement_ids=['REQ-02']),
        dict(method='GET', path='/api/state', status=200, expected={'name': 'Flour', 'result': 187.5}, requirement_ids=['REQ-03'])],
}
PLAN = {'title': 'RatioLab', 'kind': 'web', 'summary': 'Scale recipe ingredient amounts between serving counts.',
        'requirements': REQUIREMENTS, 'design': 'Python domain API for scaling, preview and saved state; small accessible form.',
        'assumptions': ['Single local user; no accounts.'], 'api_contract': API}

DOMAIN = '''import math


def scaled(values):
    amount = float(values['amount'])
    before, after = int(values['from_servings']), int(values['to_servings'])
    return round(amount * after / before, 4)


def handle(method, path, values, state):
    if method == 'GET' and path == '/api/state':
        return 200, {'name': state.get('name'), 'result': state.get('result')}
    if method == 'GET' and path == '/api/preview':
        return 200, {'result': scaled(values)}
    if method == 'POST' and path == '/api/scale':
        name = values['name'].strip()
        if not name:
            return 400, {'error': 'Name is required'}
        result = scaled(values)
        if not math.isfinite(result):
            return 400, {'error': 'Amount must be finite'}
        state['name'], state['result'] = name, result
        return 200, {'name': name, 'result': result}
    return 404, {'error': 'Unknown route'}
'''

HELPER = TEST_HARNESS.split('application is NOT a test client:\n', 1)[1].split('\nGET sends data', 1)[0]
TESTS = 'import pytest\n' + HELPER + '''


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


SCALE = {'name': 'Sugar', 'amount': 125, 'from_servings': 4, 'to_servings': 6}


def test_REQ_01_scales_by_serving_ratio():
    assert request('/api/scale', 'POST', SCALE) == (200, {'name': 'Sugar', 'result': 187.5})
    assert request('/api/scale', 'POST', {**SCALE, 'amount': 3, 'from_servings': 2, 'to_servings': 1})[1]['result'] == 1.5


@pytest.mark.parametrize('change', [{'name': ''}, {'to_servings': 0}, {'to_servings': 101}, {'from_servings': '1.5'},
                                    {'amount': 'nan'}, {'amount': -1}])
def test_REQ_02_invalid_input_preserves_saved_result(change):
    request('/api/scale', 'POST', SCALE)
    assert request('/api/scale', 'POST', {**SCALE, **change})[0] == 400
    assert request('/api/state') == (200, {'name': 'Sugar', 'result': 187.5})


def test_REQ_03_saved_result_persists_between_calls():
    assert request('/api/state') == (200, {'name': None, 'result': None})
    request('/api/scale', 'POST', SCALE)
    assert request('/api/state') == (200, {'name': 'Sugar', 'result': 187.5})


def test_REQ_04_preview_uses_the_query_string_and_never_saves():
    assert request('/api/preview', 'GET', {'amount': 10, 'from_servings': 4, 'to_servings': 2}) == (200, {'result': 5.0})
    assert request('/api/preview', 'GET', {'amount': 10, 'from_servings': 0, 'to_servings': 2})[0] == 400
    assert request('/api/state') == (200, {'name': None, 'result': None})
'''

HTML = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
        'initial-scale=1"><title>RatioLab</title><link rel="stylesheet" href="static/style.css">'
        '<script src="static/app.js" defer></script></head><body><main><h1>RatioLab</h1><form id="ratio">'
        '<label>Ingredient<input id="name" required></label><label>Amount<input id="amount" type="number" step="any" required></label>'
        '<label>From servings<input id="from" type="number" min="1" max="100" required></label>'
        '<label>To servings<input id="to" type="number" min="1" max="100" required></label>'
        '<button id="preview" type="button">Preview</button><button>Save</button></form>'
        '<output id="result" aria-live="polite"></output><p id="saved"></p></main></body></html>')
CSS = ('body{font:18px system-ui;background:#f5f2ec;color:#2b2622;margin:1rem}main{max-width:38rem;margin:auto}'
       'label{display:block;margin:.8rem 0}input,button{font:inherit;padding:.6rem;max-width:100%}'
       'button:focus,input:focus{outline:3px solid #7a4e2d}output{display:block;margin-top:1rem;font-weight:600}')
JS = '''const field = (id) => document.getElementById(id);
const show = (id, text) => field(id).replaceChildren(document.createTextNode(text));
const numbers = () => {
  const params = new URLSearchParams();
  params.append('amount', field('amount').value);
  params.append('from_servings', field('from').value);
  params.append('to_servings', field('to').value);
  return params;
};
async function preview() {
  const params = numbers();
  const response = await fetch('api/preview?' + params);
  const data = await response.json();
  show('result', response.ok ? 'Preview: ' + data.result : 'Check the amount and servings.');
}
async function save(event) {
  event.preventDefault();
  const body = numbers();
  body.append('name', field('name').value);
  const response = await fetch('api/scale', {method: 'POST', body});
  const data = await response.json();
  show('result', response.ok ? data.name + ': ' + data.result : 'Not saved; your last result is kept.');
  if (response.ok) show('saved', 'Saved ' + data.name + ': ' + data.result);
}
async function restore() {
  const response = await fetch('api/state');
  const data = await response.json();
  if (data.result !== null) show('saved', 'Saved ' + data.name + ': ' + data.result);
}
field('preview').addEventListener('click', preview);
field('ratio').addEventListener('submit', save);
restore();
'''
SOURCES = {'domain.py': DOMAIN, 'static/index.html': HTML, 'static/style.css': CSS, 'static/app.js': JS}
BACKEND_IDS = ['REQ-01', 'REQ-02', 'REQ-03', 'REQ-04']


class RatioLabFixture(FixtureProvider):
    def __init__(self):
        self.stages = []

    def complete(self, stage, schema, context, system):
        self.stages.append(stage)
        value = {
            'planning': PLAN,
            'custom_backend_tests': {'path': 'tests/test_app.py', 'content': TESTS, 'requirement_ids': BACKEND_IDS},
            'documentation': Documentation(user_guide='Enter an ingredient, amount and servings. Preview shows the result '
                                           'without saving; Save keeps it. REQ-01 to REQ-05.',
                                           developer_guide='Domain logic is in domain.py; routes are listed in API_CONTRACT.json.').model_dump(),
            'custom_quality_review': {'ready': True, 'requirement_ids': [r['id'] for r in REQUIREMENTS], 'blockers': []},
        }.get(stage)
        if stage == 'custom_source':
            value = {'path': context['target_file'], 'content': SOURCES[context['target_file']]}
        if value is None:
            raise AssertionError(stage)
        return schema.model_validate(value).model_dump(), 0


def generated():
    provider = RatioLabFixture()

    def call(agent, stage, schema, context, prompt):
        return schema.model_validate(provider.complete(stage, schema, context, prompt)[0])
    context = {'plan': embed(APIPlan.model_validate(PLAN)).model_dump(), 'repair_attempt': 0}
    backend_output = backend_tests(call, context, backend(call, context))
    return context, backend_output, call


def test_ratiolab_contract_and_sources_pass_every_static_screen():
    context, output, call = generated()
    output = frontend(call, context, output)
    validate_v2(output.files, context['plan'])


def test_ratiolab_completes_through_the_service_with_three_agents_only(service):
    service.provider = RatioLabFixture()
    service.settings.local_call_limit = 100
    request = CreateProject(idea='RatioLab: scale recipe amounts between servings', kind='web', web_profile='custom',
                            custom_api_contract=True, request_key=uid())
    project, _ = service.create(request)
    service.make_plan(service.snapshot(project)['run_id'])
    snap = service.snapshot(project)
    assert snap['state'] == 'awaiting_approval', snap['error']
    service.approve(project, ApprovePlan(version=1, digest=snap['plan_digest'], requirements_approved=True, design_approved=True))
    run, _ = service.queue(project)
    service.execute(run)
    final = service.snapshot(project)
    assert final['state'] == 'completed', final['error']
    assert final['repairs'] == 0 and {a['name'] for a in final['agents']} == {'Planning', 'Development', 'Quality'}
    assert final['backend_quality'][0]['browser_executed'] is False and not final['browser_source_review']['reviewed']


@pytest.mark.docker
def test_ratiolab_backend_and_full_source_pass_in_actual_restricted_docker(tmp_path):
    if os.environ.get('RUN_DOCKER_TESTS') != '1':
        pytest.skip('Requires restricted Docker')
    context, output, call = generated()
    store, run, sandbox = ArtifactStore(tmp_path / 'artifacts'), uid(), DockerSandbox(Settings())
    store.write(run, 300, output.files)
    backend_result = sandbox.check(store.directory(run, 300))
    assert backend_result.executed and backend_result.status == 'passed', backend_result.log
    output = frontend(call, context, output)
    store.write(run, 0, output.files)
    final = sandbox.check(store.directory(run, 0))
    assert final.executed and final.status == 'passed', final.log
    assert '10 passed' in final.log  # 9 independent Quality tests + 1 immutable approved-case sequence
    assert json.loads(next(f.content for f in output.files if f.path == 'CUSTOM_BUILD.json'))['version'] == 'custom-web-api-v2'
