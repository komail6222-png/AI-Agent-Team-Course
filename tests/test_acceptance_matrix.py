"""Quiz and balanced-group acceptance cases from docs/team-handoff.md, as hand-authored fixtures.

Like test_ratiolab_acceptance.py, these prove that the platform can accept and verify a correct answer for each
idea end to end. They are engineer-written, not AI output, and say nothing about live model reliability.

Independent expectations from the handoff:
- Quiz: three questions, two answered correctly -> 2/3; restart clears the score; finished quiz rejects answers.
- Groups: 23 people in 4 groups -> 6, 6, 6, 5 (sum 23); zero groups and negative participants are rejected.
"""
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

HELPER = 'import pytest\n' + TEST_HARNESS.split('application is NOT a test client:\n', 1)[1].split('\nGET sends data', 1)[0] + '''


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
'''
HEAD = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
        'initial-scale=1"><title>{title}</title><link rel="stylesheet" href="static/style.css">'
        '<script src="static/app.js" defer></script></head><body><main><h1>{title}</h1>{body}</main></body></html>')
CSS = ('body{font:18px system-ui;background:#eef3f1;color:#1f2b27;margin:1rem}main{max-width:38rem;margin:auto}'
       'label{display:block;margin:.8rem 0}input,button{font:inherit;padding:.6rem;max-width:100%}'
       'button:focus,input:focus{outline:3px solid #2f6f5e}output,p{display:block;margin-top:1rem}')


def requirements(*items):
    return [{'id': f'REQ-0{n}', 'description': d, 'acceptance': a} for n, (d, a) in enumerate(items, 1)]


QUIZ = {
    'plan': {
        'title': 'Capital Quiz', 'kind': 'web', 'summary': 'Answer three capital-city questions and see a score.',
        'requirements': requirements(
            ('Score answers to three fixed questions.', 'Two correct answers out of three give a score of 2 of 3.'),
            ('Restart clears the score and returns to question one.', 'After restart the score is 0 and index 0.'),
            ('Reject empty answers and answers after the quiz ends.', 'Empty choice returns 400; finished quiz returns 409.'),
            ('Keyboard and phone friendly question flow.', 'Checked separately in a browser.')),
        'design': 'Python domain API holds questions, progress and score; a small form shows one question at a time.',
        'assumptions': ['Fixed question set; single local player.'],
        'api_contract': {
            'endpoints': [
                {'method': 'GET', 'path': '/api/question', 'response': [
                    dict(name='index', type='integer', minimum=0, maximum=3), dict(name='total', type='integer'),
                    dict(name='prompt', type='string'), dict(name='score', type='integer', minimum=0, maximum=3),
                    dict(name='finished', type='boolean')]},
                {'method': 'POST', 'path': '/api/answer', 'request': [dict(name='choice', type='string')], 'response': [
                    dict(name='correct', type='boolean'), dict(name='score', type='integer', minimum=0, maximum=3),
                    dict(name='finished', type='boolean')]},
                {'method': 'POST', 'path': '/api/restart', 'response': [dict(name='score', type='integer'),
                                                                       dict(name='index', type='integer')]}],
            'backend_requirement_ids': ['REQ-01', 'REQ-02', 'REQ-03'], 'browser_requirement_ids': ['REQ-04'],
            'cases': [
                dict(method='GET', path='/api/question', status=200, expected={'index': 0, 'total': 3, 'score': 0, 'finished': False,
                     'prompt': 'Capital of Saudi Arabia?'}, requirement_ids=['REQ-01']),
                dict(method='POST', path='/api/answer', values={'choice': 'Riyadh'}, status=200,
                     expected={'correct': True, 'score': 1, 'finished': False}, requirement_ids=['REQ-01']),
                dict(method='POST', path='/api/answer', values={'choice': ''}, status=400, requirement_ids=['REQ-03']),
                dict(method='POST', path='/api/answer', values={'choice': 'Lyon'}, status=200,
                     expected={'correct': False, 'score': 1, 'finished': False}, requirement_ids=['REQ-01']),
                dict(method='POST', path='/api/answer', values={'choice': 'Tokyo'}, status=200,
                     expected={'correct': True, 'score': 2, 'finished': True}, requirement_ids=['REQ-01']),
                dict(method='POST', path='/api/answer', values={'choice': 'Tokyo'}, status=409, requirement_ids=['REQ-03']),
                dict(method='POST', path='/api/restart', status=200, expected={'score': 0, 'index': 0}, requirement_ids=['REQ-02']),
                dict(method='GET', path='/api/question', status=200, expected={'index': 0, 'total': 3, 'score': 0, 'finished': False,
                     'prompt': 'Capital of Saudi Arabia?'}, requirement_ids=['REQ-02'])]}},
    'domain': '''QUESTIONS = [('Capital of Saudi Arabia?', 'riyadh'), ('Capital of France?', 'paris'), ('Capital of Japan?', 'tokyo')]


def progress(state):
    state.setdefault('index', 0)
    state.setdefault('score', 0)
    return state['index'], state['score']


def handle(method, path, values, state):
    index, score = progress(state)
    finished = index >= len(QUESTIONS)
    if method == 'GET' and path == '/api/question':
        prompt = '' if finished else QUESTIONS[index][0]
        return 200, {'index': index, 'total': len(QUESTIONS), 'prompt': prompt, 'score': score, 'finished': finished}
    if method == 'POST' and path == '/api/answer':
        choice = values['choice'].strip().lower()
        if not choice:
            return 400, {'error': 'Choose an answer'}
        if finished:
            return 409, {'error': 'Quiz finished; restart to play again'}
        correct = choice == QUESTIONS[index][1]
        state['score'] = score + int(correct)
        state['index'] = index + 1
        return 200, {'correct': correct, 'score': state['score'], 'finished': state['index'] >= len(QUESTIONS)}
    if method == 'POST' and path == '/api/restart':
        state['index'], state['score'] = 0, 0
        return 200, {'score': 0, 'index': 0}
    return 404, {'error': 'Unknown route'}
''',
    'tests': HELPER + '''

def answer(choice):
    return request('/api/answer', 'POST', {'choice': choice})


def test_REQ_01_two_of_three_correct_scores_two():
    assert request('/api/question')[1]['prompt'] == 'Capital of Saudi Arabia?'
    assert answer('riyadh')[1] == {'correct': True, 'score': 1, 'finished': False}
    assert answer('Marseille')[1]['correct'] is False
    assert answer(' TOKYO ')[1] == {'correct': True, 'score': 2, 'finished': True}
    assert request('/api/question')[1] == {'index': 3, 'total': 3, 'prompt': '', 'score': 2, 'finished': True}


def test_REQ_02_restart_clears_score_and_progress():
    answer('Riyadh')
    assert request('/api/restart', 'POST') == (200, {'score': 0, 'index': 0})
    assert request('/api/question')[1]['score'] == 0


def test_REQ_03_rejects_empty_and_late_answers_without_changing_score():
    assert answer('   ')[0] == 400
    for choice in ('Riyadh', 'Paris', 'Tokyo'):
        answer(choice)
    assert answer('Tokyo')[0] == 409
    assert request('/api/question')[1]['score'] == 3
''',
    'html': HEAD.format(title='Capital Quiz', body='<p id="prompt" aria-live="polite"></p><form id="quiz"><label>Your answer'
                        '<input id="choice" autocomplete="off" required></label><button>Answer</button></form>'
                        '<output id="score" aria-live="polite"></output><button id="restart" type="button">Restart</button>'),
    'js': '''const field = (id) => document.getElementById(id);
const show = (id, text) => field(id).replaceChildren(document.createTextNode(text));
async function load() {
  const data = await (await fetch('api/question')).json();
  show('prompt', data.finished ? 'Quiz complete.' : 'Question ' + (data.index + 1) + ' of ' + data.total + ': ' + data.prompt);
  show('score', 'Score: ' + data.score + ' / ' + data.total);
}
async function submit(event) {
  event.preventDefault();
  const body = new URLSearchParams();
  body.append('choice', field('choice').value);
  const response = await fetch('api/answer', {method: 'POST', body});
  const data = await response.json();
  if (!response.ok) { show('score', data.error || 'Answer not accepted'); return; }
  field('choice').value = '';
  await load();
}
async function restart() {
  await fetch('api/restart', {method: 'POST'});
  await load();
  field('choice').focus();
}
field('quiz').addEventListener('submit', submit);
field('restart').addEventListener('click', restart);
load();
''',
    'checks': 4,  # 3 independent Quality tests + 1 immutable approved-case sequence
}

GROUPS = {
    'plan': {
        'title': 'Fair Groups', 'kind': 'web', 'summary': 'Split participants into balanced groups.',
        'requirements': requirements(
            ('Allocate participants into balanced groups.', '23 people in 4 groups gives 6, 6, 6 and 5, summing to 23.'),
            ('Reject zero groups and negative participants.', 'Invalid input returns 400 and keeps the last allocation.'),
            ('Show the last allocation after reload.', 'GET /api/state returns the saved counts and total.'),
            ('Clear, accessible allocation form.', 'Checked separately in a browser.')),
        'design': 'Python domain API computes and stores the allocation; a form shows group sizes as a list.',
        'assumptions': ['Group sizes only; no participant names.'],
        'api_contract': {
            'endpoints': [
                {'method': 'POST', 'path': '/api/allocate', 'request': [dict(name='people', type='integer', minimum=0, maximum=1000),
                                                                       dict(name='groups', type='integer', minimum=1, maximum=100)],
                 'response': [dict(name='counts', type='array'), dict(name='total', type='integer', minimum=0)]},
                {'method': 'GET', 'path': '/api/state', 'response': [dict(name='counts', type='array'),
                                                                     dict(name='total', type='integer', minimum=0)]}],
            'backend_requirement_ids': ['REQ-01', 'REQ-02', 'REQ-03'], 'browser_requirement_ids': ['REQ-04'],
            'cases': [
                dict(method='POST', path='/api/allocate', values={'people': '23', 'groups': '4'}, status=200,
                     expected={'counts': [6, 6, 6, 5], 'total': 23}, requirement_ids=['REQ-01']),
                dict(method='POST', path='/api/allocate', values={'people': '23', 'groups': '0'}, status=400, requirement_ids=['REQ-02']),
                dict(method='POST', path='/api/allocate', values={'people': '-1', 'groups': '2'}, status=400, requirement_ids=['REQ-02']),
                dict(method='GET', path='/api/state', status=200, expected={'counts': [6, 6, 6, 5], 'total': 23},
                     requirement_ids=['REQ-03'])]}},
    'domain': '''def allocate(people, groups):
    size, extra = divmod(people, groups)
    return [size + 1 if index < extra else size for index in range(groups)]


def handle(method, path, values, state):
    if method == 'GET' and path == '/api/state':
        return 200, {'counts': state.get('counts', []), 'total': state.get('total', 0)}
    if method == 'POST' and path == '/api/allocate':
        people, groups = int(values['people']), int(values['groups'])
        if groups > people and people:
            return 422, {'error': 'More groups than people'}
        state['counts'], state['total'] = allocate(people, groups), people
        return 200, {'counts': state['counts'], 'total': people}
    return 404, {'error': 'Unknown route'}
''',
    'tests': HELPER + '''

def allocate(people, groups):
    return request('/api/allocate', 'POST', {'people': people, 'groups': groups})


@pytest.mark.parametrize('people,groups,counts', [(23, 4, [6, 6, 6, 5]), (12, 3, [4, 4, 4]), (7, 7, [1] * 7), (0, 3, [0, 0, 0])])
def test_REQ_01_groups_are_balanced_and_sum_to_people(people, groups, counts):
    status, body = allocate(people, groups)
    assert status == 200 and body == {'counts': counts, 'total': people}
    assert sum(body['counts']) == people and max(counts) - min(counts) <= 1


@pytest.mark.parametrize('people,groups', [(23, 0), (-1, 2), (5, 'two'), (5, 1.5)])
def test_REQ_02_invalid_input_keeps_the_last_allocation(people, groups):
    allocate(23, 4)
    assert allocate(people, groups)[0] == 400
    assert request('/api/state') == (200, {'counts': [6, 6, 6, 5], 'total': 23})


def test_REQ_03_state_starts_empty_then_persists():
    assert request('/api/state') == (200, {'counts': [], 'total': 0})
    allocate(10, 4)
    assert request('/api/state') == (200, {'counts': [3, 3, 2, 2], 'total': 10})
''',
    'html': HEAD.format(title='Fair Groups', body='<form id="split"><label>People<input id="people" type="number" min="0" '
                        'max="1000" required></label><label>Groups<input id="groups" type="number" min="1" max="100" '
                        'required></label><button>Split</button></form><output id="message" aria-live="polite"></output>'
                        '<ol id="counts"></ol>'),
    'js': '''const field = (id) => document.getElementById(id);
function render(data) {
  field('counts').replaceChildren(...data.counts.map((size, index) => {
    const item = document.createElement('li');
    item.textContent = 'Group ' + (index + 1) + ': ' + size;
    return item;
  }));
  field('message').textContent = data.counts.length ? data.total + ' people in ' + data.counts.length + ' groups' : '';
}
async function split(event) {
  event.preventDefault();
  const body = new URLSearchParams({people: field('people').value, groups: field('groups').value});
  const response = await fetch('api/allocate', {method: 'POST', body});
  const data = await response.json();
  if (response.ok) render(data); else field('message').textContent = 'Check the numbers; your last split is kept.';
}
field('split').addEventListener('submit', split);
fetch('api/state').then((response) => response.json()).then(render);
''',
    'checks': 10,  # 9 independent Quality tests + 1 immutable approved-case sequence
}
CASES = {'quiz': QUIZ, 'groups': GROUPS}


class Fixture(FixtureProvider):
    def __init__(self, case):
        self.case = case

    def complete(self, stage, schema, context, system):
        case, ids = self.case, [r['id'] for r in self.case['plan']['requirements']]
        sources = {'domain.py': case['domain'], 'static/index.html': case['html'], 'static/style.css': CSS, 'static/app.js': case['js']}
        value = {
            'planning': case['plan'],
            'custom_source': {'path': context.get('target_file'), 'content': sources.get(context.get('target_file'))},
            'custom_backend_tests': {'path': 'tests/test_app.py', 'content': case['tests'],
                                     'requirement_ids': case['plan']['api_contract']['backend_requirement_ids']},
            'documentation': Documentation(user_guide='Use the form; results update from the Python API. ' + ', '.join(ids) + '.',
                                           developer_guide='Domain logic is in domain.py; routes are in API_CONTRACT.json.').model_dump(),
            'custom_quality_review': {'ready': True, 'requirement_ids': ids, 'blockers': []},
        }[stage]
        return schema.model_validate(value).model_dump(), 0


def build(case):
    provider = Fixture(case)

    def call(agent, stage, schema, context, prompt):
        return schema.model_validate(provider.complete(stage, schema, context, prompt)[0])
    context = {'plan': embed(APIPlan.model_validate(case['plan'])).model_dump(), 'repair_attempt': 0}
    return context, backend_tests(call, context, backend(call, context)), call


@pytest.mark.parametrize('name', CASES)
def test_sources_pass_every_static_screen(name):
    context, output, call = build(CASES[name])
    validate_v2(frontend(call, context, output).files, context['plan'])


@pytest.mark.parametrize('name', CASES)
def test_case_completes_through_the_service_with_three_agents_only(service, name):
    service.provider = Fixture(CASES[name])
    service.settings.local_call_limit = 100
    project, _ = service.create(CreateProject(idea=CASES[name]['plan']['summary'], kind='web', web_profile='custom',
                                              custom_api_contract=True, request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    snap = service.snapshot(project)
    assert snap['state'] == 'awaiting_approval', snap['error']
    service.approve(project, ApprovePlan(version=1, digest=snap['plan_digest'], requirements_approved=True, design_approved=True))
    run, _ = service.queue(project)
    service.execute(run)
    final = service.snapshot(project)
    assert final['state'] == 'completed' and final['repairs'] == 0, final['error']
    assert {a['name'] for a in final['agents']} == {'Planning', 'Development', 'Quality'}


@pytest.mark.docker
@pytest.mark.parametrize('name', CASES)
def test_case_passes_in_actual_restricted_docker(tmp_path, name):
    if os.environ.get('RUN_DOCKER_TESTS') != '1':
        pytest.skip('Requires restricted Docker')
    context, output, call = build(CASES[name])
    store, run, sandbox = ArtifactStore(tmp_path / 'artifacts'), uid(), DockerSandbox(Settings())
    store.write(run, 300, output.files)
    first = sandbox.check(store.directory(run, 300))
    assert first.executed and first.status == 'passed', first.log
    output = frontend(call, context, output)
    store.write(run, 0, output.files)
    final = sandbox.check(store.directory(run, 0))
    assert final.executed and final.status == 'passed', final.log
    assert f"{CASES[name]['checks']} passed" in final.log
