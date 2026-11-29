"""Local evaluation of Quality's independent calculations, with Qwen thinking off and on.

Runs fixed, engineer-written probes through the two Quality stages that calculate expected values, using the
project's own Ollama provider, prompts and expertise text, and scores every answer against a small Python reference:

* custom_backend_expected (bound oracle): Quality receives a fixed input, judges validity and calculates the response.
* custom_backend_cases (default path): Quality writes its own case sequence. Each case is replayed against the
  reference, so a case counts as correct only if it would pass against a correct implementation.

Local loopback Ollama only. It makes no database, workspace-ledger, Docker or cloud call and executes no generated
code: case data is read with the project's AST parser. Results are written to .local/quality-eval/. A small fixed set
measured on one computer is evidence for a configuration choice, not a reliability claim.

    uv run python -m scripts.quality_eval --model qwen3.5:9b --model qwen3.5:35b-a3b-q4_K_M
"""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import re
import time

import httpx
from pydantic import ValidationError

from app.bound_quality import calculate_expected, expected_schema
from app.config import Settings
from app.custom_api import APIPlan, approved_api, embed
from app.expertise import registry
from app.providers import (LOCAL_REASONING_STAGES, OllamaProvider, ProviderError, provider_failure,
                           source_validation_feedback)
from app.quality_cases import generate_independent_tests, independent_cases
from app.traceability import validation_feedback

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = '\n\nCustom API contract (custom-api-v2):\n'
INTEGER = re.compile(r'[+-]?\d+')


def _requirements(*items):
    return [{'id': f'REQ-0{n}', 'description': d, 'acceptance': a} for n, (d, a) in enumerate(items, 1)]


def _numbers():
    return [dict(name='amount', type='number', minimum=0.0001, maximum=100000),
            dict(name='from_servings', type='integer', minimum=1, maximum=100),
            dict(name='to_servings', type='integer', minimum=1, maximum=100)]


# Engineer-written plans, copied from tests/test_acceptance_matrix.py and tests/test_ratiolab_acceptance.py.
GROUPS_PLAN = {
    'title': 'Fair Groups', 'kind': 'web', 'summary': 'Split participants into balanced groups.',
    'requirements': _requirements(
        ('Allocate participants into balanced groups.', '23 people in 4 groups gives 6, 6, 6 and 5, summing to 23.'),
        ('Reject zero groups and negative participants.', 'Invalid input returns 400 and keeps the last allocation.'),
        ('Show the last allocation after reload.', 'GET /api/state returns the saved counts and total.'),
        ('Clear, accessible allocation form.', 'Checked separately in a browser.')),
    'design': 'Python domain API computes and stores the allocation; a form shows group sizes as a list.',
    'assumptions': ['Group sizes only; no participant names.'],
    'api_contract': {
        'endpoints': [
            {'method': 'POST', 'path': '/api/allocate',
             'request': [dict(name='people', type='integer', minimum=0, maximum=1000),
                         dict(name='groups', type='integer', minimum=1, maximum=100)],
             'response': [dict(name='counts', type='array'), dict(name='total', type='integer', minimum=0)]},
            {'method': 'GET', 'path': '/api/state',
             'response': [dict(name='counts', type='array'), dict(name='total', type='integer', minimum=0)]}],
        'backend_requirement_ids': ['REQ-01', 'REQ-02', 'REQ-03'], 'browser_requirement_ids': ['REQ-04'],
        'cases': [
            dict(method='POST', path='/api/allocate', values={'people': '23', 'groups': '4'}, status=200,
                 expected={'counts': [6, 6, 6, 5], 'total': 23}, requirement_ids=['REQ-01']),
            dict(method='POST', path='/api/allocate', values={'people': '23', 'groups': '0'}, status=400,
                 requirement_ids=['REQ-02']),
            dict(method='POST', path='/api/allocate', values={'people': '-1', 'groups': '2'}, status=400,
                 requirement_ids=['REQ-02']),
            dict(method='GET', path='/api/state', status=200, expected={'counts': [6, 6, 6, 5], 'total': 23},
                 requirement_ids=['REQ-03'])]},
}
_SCALE = {'name': 'Flour', 'amount': '125', 'from_servings': '4', 'to_servings': '6'}
RATIO_PLAN = {
    'title': 'RatioLab', 'kind': 'web', 'summary': 'Scale recipe ingredient amounts between serving counts.',
    'requirements': _requirements(
        ('Scale an ingredient amount between serving counts.', '125 g for 4 servings becomes 187.5 g for 6 servings.'),
        ('Reject invalid input without losing the saved result.',
         'Empty names, fractional or out-of-range servings and non-finite amounts return 400.'),
        ('Keep the last saved scaling after reload.', 'GET /api/state returns the last saved name and result.'),
        ('Preview a scaling without saving it.', 'GET /api/preview returns the result and does not change saved state.'),
        ('Accessible form with visible result and errors.', 'Keyboard users can submit; checked separately in a browser.')),
    'design': 'Python domain API for scaling, preview and saved state; small accessible form.',
    'assumptions': ['Single local user; no accounts.'],
    'api_contract': {
        'endpoints': [
            {'method': 'POST', 'path': '/api/scale', 'request': [dict(name='name', type='string'), *_numbers()],
             'response': [dict(name='name', type='string'), dict(name='result', type='number')]},
            {'method': 'GET', 'path': '/api/preview', 'request': _numbers(),
             'response': [dict(name='result', type='number')]},
            {'method': 'GET', 'path': '/api/state',
             'response': [dict(name='name', type='string', nullable=True),
                          dict(name='result', type='number', nullable=True)]}],
        'backend_requirement_ids': ['REQ-01', 'REQ-02', 'REQ-03', 'REQ-04'], 'browser_requirement_ids': ['REQ-05'],
        'cases': [
            dict(method='GET', path='/api/state', status=200, expected={'name': None, 'result': None},
                 requirement_ids=['REQ-03']),
            dict(method='GET', path='/api/preview',
                 values={k: _SCALE[k] for k in ('amount', 'from_servings', 'to_servings')},
                 status=200, expected={'result': 187.5}, requirement_ids=['REQ-04', 'REQ-01']),
            dict(method='GET', path='/api/state', status=200, expected={'name': None, 'result': None},
                 requirement_ids=['REQ-04']),
            dict(method='POST', path='/api/scale', values=_SCALE, status=200, expected={'name': 'Flour', 'result': 187.5},
                 requirement_ids=['REQ-01']),
            dict(method='POST', path='/api/scale', values={**_SCALE, 'name': ' '}, status=400, requirement_ids=['REQ-02']),
            dict(method='POST', path='/api/scale', values={**_SCALE, 'to_servings': '2.5'}, status=400,
                 requirement_ids=['REQ-02']),
            dict(method='POST', path='/api/scale', values={**_SCALE, 'amount': 'inf'}, status=400,
                 requirement_ids=['REQ-02']),
            dict(method='GET', path='/api/state', status=200, expected={'name': 'Flour', 'result': 187.5},
                 requirement_ids=['REQ-03'])]},
}


def _integer(value):
    text = str(value).strip()
    if not INTEGER.fullmatch(text):
        raise ValueError(text)
    return int(text)


class FairGroups:
    """Reference for the approved Fair Groups rules; bounds come from the API contract."""
    plan = GROUPS_PLAN
    write = ('POST', '/api/allocate')

    def __init__(self):
        self.state, self.known = {'counts': [], 'total': 0}, True

    def respond(self, method, path, values):
        if (method, path) == ('GET', '/api/state'):
            return (200, dict(self.state)) if self.known else (None, None)
        if (method, path) != self.write:
            return 404, None
        try:
            people, groups = _integer(values['people']), _integer(values['groups'])
        except (KeyError, ValueError):
            return 400, None
        if not (0 <= people <= 1000 and 1 <= groups <= 100):
            return 400, None
        if 0 < people < groups:
            # Empty groups are not covered by the approved requirements: not scored, later state unknown.
            self.known = False
            return None, None
        size, extra = divmod(people, groups)
        self.state = {'counts': [size + 1 if i < extra else size for i in range(groups)], 'total': people}
        self.known = True
        return 200, dict(self.state)


class RatioLab:
    """Reference for the approved RatioLab rules; bounds come from the API contract. Rounding is not approved,
    so results are compared within 0.0001."""
    plan = RATIO_PLAN
    write = ('POST', '/api/scale')

    def __init__(self):
        self.state = {'name': None, 'result': None}

    def respond(self, method, path, values):
        if (method, path) == ('GET', '/api/state'):
            return 200, dict(self.state)
        if (method, path) not in {('GET', '/api/preview'), self.write}:
            return 404, None
        try:
            amount = float(str(values['amount']).strip())
            before, after = _integer(values['from_servings']), _integer(values['to_servings'])
        except (KeyError, ValueError):
            return 400, None
        if not (math.isfinite(amount) and 0.0001 <= amount <= 100000 and 1 <= before <= 100 and 1 <= after <= 100):
            return 400, None
        result = amount * after / before
        if path == '/api/preview':
            return 200, {'result': result}
        name = str(values.get('name', '')).strip()
        if not name:
            return 400, None
        self.state = {'name': name, 'result': result}
        return 200, dict(self.state)


REFERENCES = (FairGroups, RatioLab)
# Fixed inputs for the bound oracle: the Mac failures (99 in 5 groups, 250.5 scaled 4 -> 8 servings, a valid rice
# input judged invalid), more calculations, and inputs the approved rules reject.
BOUND_PROBES = [
    (FairGroups, {'people': '99', 'groups': '5'}),
    (FairGroups, {'people': '100', 'groups': '7'}),
    (FairGroups, {'people': '47', 'groups': '6'}),
    (FairGroups, {'people': '1000', 'groups': '3'}),
    (FairGroups, {'people': '58', 'groups': '9'}),
    (FairGroups, {'people': '40', 'groups': '0'}),
    (FairGroups, {'people': '-5', 'groups': '3'}),
    (RatioLab, {'name': 'Rice', 'amount': '100', 'from_servings': '4', 'to_servings': '8'}),
    (RatioLab, {'name': 'Flour', 'amount': '250.5', 'from_servings': '4', 'to_servings': '8'}),
    (RatioLab, {'name': 'Butter', 'amount': '90', 'from_servings': '6', 'to_servings': '4'}),
    (RatioLab, {'name': 'Milk', 'amount': '0.75', 'from_servings': '3', 'to_servings': '12'}),
    (RatioLab, {'name': 'Oats', 'amount': '37.5', 'from_servings': '5', 'to_servings': '2'}),
    (RatioLab, {'name': 'Rice', 'amount': '100', 'from_servings': '4', 'to_servings': '0'}),
    (RatioLab, {'name': 'Rice', 'amount': '100', 'from_servings': '2.5', 'to_servings': '4'}),
    (RatioLab, {'name': ' ', 'amount': '100', 'from_servings': '4', 'to_servings': '8'}),
    (RatioLab, {'name': 'Salt', 'amount': '-3', 'from_servings': '2', 'to_servings': '4'}),
]


def matches(want, got, tolerance=1e-4):
    """True when got contains every field of want; numbers may differ only within the tolerance."""
    if isinstance(want, dict):
        return isinstance(got, dict) and all(k in got and matches(v, got[k], tolerance) for k, v in want.items())
    if isinstance(want, list):
        return (isinstance(got, list) and len(want) == len(got)
                and all(matches(w, g, tolerance) for w, g in zip(want, got)))
    if isinstance(want, bool) or isinstance(got, bool):
        return want is got
    if isinstance(want, (int, float)) and isinstance(got, (int, float)):
        return math.isclose(want, got, rel_tol=0, abs_tol=tolerance)
    if isinstance(want, str) and isinstance(got, str):
        return want.strip() == got.strip()
    return want == got


def embedded(plan):
    return embed(APIPlan.model_validate(plan)).model_dump()


def bound_probe(call, reference, values):
    """Ask Quality for one fixed input exactly as app.bound_quality does and score its validity and answer."""
    plan = embedded(reference.plan)
    method, path = reference.write
    write = next(e for e in approved_api(plan).endpoints if (e.method, e.path) == (method, path))
    context = {'requirements': plan['requirements'], 'endpoint': write.model_dump(), 'fixed_input': dict(values),
               'approved_design': plan['design'].split(CONTRACT, 1)[0]}
    status, want = reference().respond(method, path, values)
    row = {'stage': 'custom_backend_expected', 'plan': reference.plan['title'], 'input': dict(values),
           'reference_status': status, 'reference': want}
    captured = {}

    def recording(*args):
        captured['result'] = call(*args)
        return captured['result']

    try:
        row['answer'], row['judged'] = calculate_expected(recording, expected_schema(write), context), 'valid'
    except ProviderError as error:
        result = captured.get('result')
        if result is None or result.input_is_valid:
            return {**row, 'correct': False, 'error': str(error)[:300]}
        row['answer'], row['judged'] = None, 'invalid'
    if status is None:
        row['correct'] = None
    elif status >= 400:
        row['correct'] = row['judged'] == 'invalid'
    else:
        row['correct'] = row['judged'] == 'valid' and matches(want, row['answer'])
    return row


def score_cases(reference, cases):
    """Replay a case sequence against the reference; a case is correct only if it passes against correct code."""
    model, rows = reference(), []
    for index, case in enumerate(cases, 1):
        status, body = model.respond(case['method'], case['path'], case.get('values') or {})
        if status is None:
            correct = None
        elif status >= 400:
            correct = case['status'] >= 400
        else:
            correct = case['status'] < 300 and matches(case.get('expected') or {}, body)
        rows.append({'index': index, 'method': case['method'], 'path': case['path'], 'values': case.get('values'),
                     'status': case['status'], 'expected': case.get('expected'), 'reference_status': status,
                     'reference': body, 'correct': correct})
    scored = [row for row in rows if row['correct'] is not None]
    return {'cases': rows, 'scored': len(scored), 'correct': sum(row['correct'] for row in scored),
            'suite_passes': bool(scored) and all(row['correct'] for row in scored)}


def case_suite(call, reference):
    """Let Quality write its own independent cases for the plan, then replay them against the reference."""
    row = {'stage': 'custom_backend_cases', 'plan': reference.plan['title']}
    try:
        source = generate_independent_tests(call, embedded(reference.plan))
    except ProviderError as error:
        return {**row, 'error': str(error)[:300], 'scored': 0, 'correct': 0, 'suite_passes': False}
    return {**row, **score_cases(reference, independent_cases(source.content) or [])}


def local(settings, path, payload=None):
    """A request to the loopback Ollama server checked by Settings; no proxies, redirects or credentials."""
    with httpx.Client(timeout=60, trust_env=False, follow_redirects=False) as client:
        url = settings.ollama_url.rstrip('/') + path
        response = client.post(url, json=payload) if payload is not None else client.get(url)
        response.raise_for_status()
        return response.json()


def make_call(settings, calls):
    """The same steps as app.service._call, without its database ledger: add the reviewed expertise text, call the
    provider, validate its JSON, and retry once (PROVIDER_RETRIES) with the same validation feedback or length note."""
    provider = OllamaProvider(settings)
    thinking = bool(settings.ollama_reasoning and provider.model.startswith('qwen3'))

    def call(agent, stage, schema, context, prompt):
        prompt, _ = registry().augment(agent, stage, context, prompt)
        attempt_context = context
        last_error = ProviderError('Provider request failed.')
        for attempt in range(settings.provider_retries + 1):
            started, entry = time.monotonic(), {'stage': stage, 'attempt': attempt + 1,
                                                'thinking': thinking and stage in LOCAL_REASONING_STAGES}
            try:
                value, entry['tokens'] = provider.complete(stage, schema, attempt_context, prompt)
                output = schema.model_validate_json(value) if isinstance(value, str) else schema.model_validate(value)
                calls.append({**entry, 'seconds': round(time.monotonic() - started, 1), 'outcome': 'validated'})
                return output
            except ValidationError as error:
                findings = validation_feedback(error) or source_validation_feedback(error, schema)
                if findings:
                    attempt_context = {**context, 'validation_feedback': findings}
                last_error = ProviderError('Provider returned invalid JSON or schema output.'
                                           + (' Validation review: ' + '; '.join(findings) if findings else ''),
                                           retryable=True)
            except ProviderError as error:
                last_error = error
                if str(error).startswith('Local model completion limit reached'):
                    attempt_context = {**context, 'retry_note': 'The previous answer was cut off at the length limit. '
                                       'Answer compactly, without repeating any item or value.'}
            except Exception as error:  # connection or timeout: the provider's own safe categories
                last_error = provider_failure(error)
            calls.append({**entry, 'seconds': round(time.monotonic() - started, 1), 'outcome': 'failed',
                          'error': str(last_error)[:300]})
            if not last_error.retryable:
                break
        raise last_error
    return call


def describe(row):
    took = f" ({row['seconds']}s)" if 'seconds' in row else ''
    if row['stage'] == 'custom_backend_expected':
        verdict = {True: 'OK   ', False: 'WRONG', None: 'n/a  '}[row['correct']]
        detail = row.get('error') or (row['answer'] if row['judged'] == 'valid' else 'judged invalid')
        return f"bound {row['plan']:<11} {json.dumps(row['input'], ensure_ascii=False)}: {verdict} {detail}{took}"
    if row.get('error'):
        return f"cases {row['plan']:<11}: ERROR {row['error']}{took}"
    wrong = [f"#{c['index']} {c['method']} {c['path']} {c['values']} -> {c['status']} {c['expected']}"
             for c in row['cases'] if c['correct'] is False]
    return (f"cases {row['plan']:<11}: {row['correct']}/{row['scored']} cases correct{took}"
            + (f"; wrong: {'; '.join(wrong)}" if wrong else ''))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--model', action='append', help='Ollama model, repeatable (default: OLLAMA_MODEL)')
    parser.add_argument('--thinking', choices=['off', 'on', 'both'], default='both')
    parser.add_argument('--stage', choices=['bound', 'cases', 'all'], default='all')
    args = parser.parse_args()
    base = Settings()
    report = {'started': datetime.now().astimezone().isoformat(timespec='seconds'),
              'ollama_version': local(base, '/api/version').get('version'), 'runs': []}
    out = ROOT / '.local' / 'quality-eval'
    out.mkdir(parents=True, exist_ok=True)
    path = out / f'quality-eval-{datetime.now():%Y%m%d-%H%M%S}.json'

    def record(run, row, first_call, started):
        # Saved after every probe, so a stopped run keeps its results and timings.
        row['seconds'] = round(sum(c['seconds'] for c in run['calls'][first_call:]), 1)
        run['results'].append(row)
        run['seconds'] = round(time.monotonic() - started, 1)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        print('  ' + describe(row), flush=True)

    for model in args.model or [base.ollama_model]:
        for thinking in {'off': [False], 'on': [True], 'both': [False, True]}[args.thinking]:
            settings = Settings(ollama_model=model, ollama_reasoning=thinking)
            run = {'model': model, 'thinking': thinking, 'results': [], 'calls': [], 'seconds': 0}
            report['runs'].append(run)
            call = make_call(settings, run['calls'])
            print(f'== {model}, thinking {"on" if thinking else "off"}', flush=True)
            started = time.monotonic()
            if args.stage in {'bound', 'all'}:
                for reference, values in BOUND_PROBES:
                    first = len(run['calls'])
                    record(run, bound_probe(call, reference, values), first, started)
            if args.stage in {'cases', 'all'}:
                for reference in REFERENCES:
                    first = len(run['calls'])
                    record(run, case_suite(call, reference), first, started)
        local(base, '/api/generate', {'model': model, 'keep_alive': 0})  # free memory before the next model
    print('\nmodel | thinking | bound correct | own cases correct | suites passing | minutes')
    for run in report['runs']:
        bound = [r for r in run['results'] if r['stage'] == 'custom_backend_expected' and r['correct'] is not None]
        cases = [r for r in run['results'] if r['stage'] == 'custom_backend_cases']
        print(f"{run['model']} | {'on' if run['thinking'] else 'off'} | "
              f"{sum(r['correct'] for r in bound)}/{len(bound)} | "
              f"{sum(r['correct'] for r in cases)}/{sum(r['scored'] for r in cases)} | "
              f"{sum(r['suite_passes'] for r in cases)}/{len(cases)} | {run['seconds'] / 60:.1f}")
    print(f'\nDetails: {path.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
