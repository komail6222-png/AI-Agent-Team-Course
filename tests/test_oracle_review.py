"""Disputed independent Quality oracles and forgotten standard-library imports (live RatioLab, 9 November)."""
import json

import pytest
from sqlalchemy import select

from app.custom_api import CustomAPI, approved_api
from app.custom_web import add_missing_imports
from app.db import Artifact, uid
from app.quality_cases import approved_repair_cases, backend_repair_cases, compile_independent_tests, disputed_values, independent_cases, review_disputed_oracle
from app.schemas import ApprovePlan, CreateProject, QualityResult, SourceFile
from test_constrained_planning import declarations
from test_custom_api import APIProvider, api, proposed
from test_quality_cases import new_cases, plan


def wrong_cases():
    """Quality's oracle with one arithmetic slip: 4.5 * 2 recorded as 10 instead of 9."""
    cases = new_cases()
    index = next(i for i, case in enumerate(cases) if case['method'] == 'POST' and case['expected'].get('last') == 9)
    cases[index]['expected']['last'] = 10
    return cases, index


def later_reads(cases, index):
    return [i for i, case in enumerate(cases) if i > index and case['method'] == 'GET' and case['expected'].get('last') == 9]


def compiled(cases):
    return compile_independent_tests(CustomAPI.model_validate({**api().model_dump(), 'cases': cases}))


def failure_log(mismatches, approved_failed=False):
    return ('.F\nFAILED tests/test_app.py::test_independent_API_sequence - AssertionError\n'
            + ('FAILED tests/test_api_contract.py::test_approved_API_sequence\n' if approved_failed else '')
            + 'E       AssertionError: Independent Quality expected results failed: '
            + json.dumps(mismatches, sort_keys=True) + '\n1 failed, 1 passed')


def value(index, actual, field='last'):
    return {'actual': actual, 'case': index, 'field': field, 'kind': 'expected'}


def blind(changes):
    """Blind recheck that returns new_cases() with the given {case: last} overrides."""
    def call(agent, stage, schema, context, prompt):
        assert (agent, stage) == ('Quality', 'custom_backend_cases_recheck')
        # Blind: neither the earlier oracle nor the implementation output is visible.
        assert all('expected' not in case and 'status' not in case for case in context['cases_to_recompute'])
        assert 'domain_source' not in context and 'actual' not in json.dumps(context)
        assert context['approved_examples'] and all('expected' in case for case in context['approved_examples'])
        cases = new_cases()
        for index, last in changes.items():
            cases[index]['expected']['last'] = last
        return schema.model_validate({'cases': cases})
    return call


def test_compiled_v3_oracle_reports_every_mismatch_and_round_trips_its_data():
    cases, index = wrong_cases()
    source = compiled(cases)
    assert source.startswith('# quality-cases-v3:') and 'enumerate(CASES)' in source and 'mismatches.append' in source
    assert independent_cases(source) == cases
    assert independent_cases(source.replace('quality-cases-v3', 'quality-cases-v1')) is None
    report = disputed_values(failure_log([value(index, 9)]))
    assert report == {'mismatches': [value(index, 9)], 'approved_passed': True}
    assert disputed_values(failure_log([value(index, 9)], approved_failed=True))['approved_passed'] is False
    assert disputed_values('1 failed') is None


def test_backend_repair_joins_runtime_mismatch_to_frozen_case():
    cases,index=wrong_cases()
    actual=9.999999999999998
    log=failure_log([value(index,actual),value(-1,0),value(index,0,'unknown')])
    assert backend_repair_cases(compiled(cases),log)==[{
        'suite':'independent','case':index,'method':'POST','path':'/api/scale','inputs':cases[index]['values'],
        'kind':'expected','field':'last','expected':10,'actual':actual,
        'prior_cases':[{'case':0,'method':'GET','path':'/api/state','inputs':{},'expected_status':200}],
    }]


def test_approved_repair_status_uses_the_plan_case():
    log=('E       AssertionError: Approved API mismatch: {"case": 3, "kind": "status", "actual": 200}\n'
         'FAILED tests/test_api_contract.py::test_approved_API_sequence - AssertionError')
    assert approved_repair_cases(plan(),log)==[{
        'suite':'approved','case':3,'method':'POST','path':'/api/scale',
        'inputs':{'amount':'-1','factor':'2'},'kind':'status','field':'status','expected':400,'actual':200,
        'prior_cases':[
            {'case':0,'method':'GET','path':'/api/state','inputs':{},'expected_status':200},
            {'case':1,'method':'POST','path':'/api/scale','inputs':{'amount':'3.5','factor':'2'},'expected_status':200},
            {'case':2,'method':'GET','path':'/api/state','inputs':{},'expected_status':200},
        ],
    }]


@pytest.mark.parametrize('recheck,decision', [(9, 'oracle_error'), (10, 'implementation_defect'), (11, 'unresolved')])
def test_blind_recomputation_settles_each_disputed_value_by_majority(recheck, decision):
    cases, index = wrong_cases()
    review = review_disputed_oracle(blind({index: recheck}), plan(), compiled(cases), failure_log([value(index, 9)]))
    assert review['decision'] == decision
    vote = review['values'][0]
    assert (vote['quality_expected'], vote['implementation_actual'], vote['blind_recheck']) == (10, 9, recheck)
    if decision == 'oracle_error':
        corrected = independent_cases(review['tests'].content)
        assert corrected[index]['expected']['last'] == 9
        assert [c for i, c in enumerate(corrected) if i != index] == [c for i, c in enumerate(cases) if i != index]
    else:
        assert 'tests' not in review


def test_values_the_implementation_matched_are_never_replaced_by_blind_mistakes():
    cases, index = wrong_cases()
    reads = later_reads(cases, index)
    assert reads, 'fixture needs a later read of the calculation'
    for i in reads:
        cases[i]['expected']['last'] = 10  # The slip is repeated in a later state read.
    # The blind recheck fixes the slip but invents an error in an undisputed case.
    other = next(i for i, case in enumerate(cases) if i not in [index, *reads] and 'last' in case['expected'])
    recheck = {index: 9, **{i: 9 for i in reads}, other: 1234}
    mismatches = [value(index, 9), *[value(i, 9) for i in reads]]
    review = review_disputed_oracle(blind(recheck), plan(), compiled(cases), failure_log(mismatches))
    assert review['decision'] == 'oracle_error' and len(review['values']) == 1 + len(reads)
    corrected = independent_cases(review['tests'].content)
    assert corrected[other] == cases[other]  # Not disputed by the implementation, so the original stands.
    assert all(corrected[i]['expected']['last'] == 9 for i in [index, *reads])


def test_mixed_and_status_mismatches_still_need_development():
    cases, index = wrong_cases()
    other = later_reads(cases, index)[0]
    log = failure_log([value(index, 9), value(other, 3), {'case': 0, 'kind': 'status', 'actual_status': 400,
                                                           'expected_status': 200, 'method': 'GET', 'path': '/api/state', 'values': {}}])
    review = review_disputed_oracle(blind({index: 9}), plan(), compiled(cases), log)
    assert review['decision'] == 'mixed'
    assert [(v['field'], v['verdict']) for v in review['values']] == [
        ('last', 'oracle_error'), ('last', 'implementation_defect'), ('status', 'implementation_defect')]


def test_a_valid_input_that_quality_marked_invalid_is_corrected_by_status_vote():
    cases = new_cases()
    success = next(case for case in cases if case['method'] == 'POST' and case['status'] < 300)
    extra = {**success, 'values': {'amount': '5', 'factor': '3'}, 'expected': {'last': 15}}
    truth = [*cases, extra]
    wrong = [*cases, {**extra, 'status': 400, 'expected': {}}]  # Valid input misclassified as invalid.
    index = len(cases)
    log = failure_log([{'case': index, 'kind': 'status', 'actual_status': success['status'], 'expected_status': 400,
                        'method': 'POST', 'path': success['path'], 'values': extra['values']}])
    def call(agent, stage, schema, context, prompt):
        assert all('status' not in case for case in context['cases_to_recompute'])
        return schema.model_validate({'cases': truth})
    review = review_disputed_oracle(call, plan(), compiled(wrong), log)
    assert review['decision'] == 'oracle_error' and review['values'][0]['field'] == 'status'
    assert independent_cases(review['tests'].content)[index] == extra  # Blind status and values restored.


def test_recheck_with_changed_inputs_cannot_settle_a_dispute():
    cases, index = wrong_cases()
    def call(agent, stage, schema, context, prompt):
        changed = new_cases()
        changed[index]['values'] = {'amount': '5', 'factor': '2'}
        return schema.model_validate({'cases': changed})
    assert review_disputed_oracle(call, plan(), compiled(cases), failure_log([value(index, 9)]))['decision'] == 'unresolved'


class DisputeSandbox:
    """Controller double: reports disputed oracle values, then passes. It never executes generated code."""

    def __init__(self, mismatches, approved_failed=False):
        self.mismatches, self.calls, self.tests, self.approved_failed = mismatches, 0, [], approved_failed

    def readiness(self):
        return True, 'Controller test double; no sandbox execution'

    def check(self, directory):
        self.calls += 1
        self.tests.append((directory / 'tests/test_app.py').read_text(encoding='utf-8'))
        if self.calls == 1:
            return QualityResult(status='failed', executed=True, exit_code=1,
                                 log=failure_log(self.mismatches, self.approved_failed), backend='test-double')
        return QualityResult(status='passed', executed=True, exit_code=0, log='SIMULATED pass', backend='test-double')


def run_pipeline(service, approved_failed, decision='oracle_error'):
    cases, index = wrong_cases()
    reads = later_reads(cases, index)
    for i in reads:
        cases[i]['expected']['last'] = 10
    repair_findings = []

    class Provider(APIProvider):
        def complete(self, stage, schema, context, system):
            if stage == 'planning':
                return {k: v for k, v in proposed().model_dump().items() if k != 'api_contract'}, 0
            if stage in {'custom_api_routes', 'custom_api_cases'}:
                return (declarations() if stage == 'custom_api_routes' else {'cases': [c.model_dump() for c in api().cases]}), 0
            if stage == 'custom_backend_cases':
                return {'cases': cases}, 0
            if stage == 'custom_backend_cases_recheck':
                return {'cases': new_cases()}, 0
            if stage == 'custom_source' and context.get('target_file') == 'domain.py' and context.get('repair_attempt'):
                repair_findings.extend(f['message'] for f in context['quality']['findings'])
            if stage == 'custom_source' and context.get('target_file') in {'static/index.html', 'static/app.js'}:
                from test_frontend_runtime import HTML, BOUND_DRAFT
                path = context['target_file']
                return {'path': path, 'content': HTML if path.endswith('.html') else BOUND_DRAFT}, 0
            return super().complete(stage, schema, context, system)

    service.provider = Provider()
    service.sandbox = DisputeSandbox([value(index, 9), *[value(i, 9) for i in reads]], approved_failed)
    service.settings.local_call_limit = 100
    project, _ = service.create(CreateProject(idea='Build a calculation application with persisted quantities', kind='web',
        web_profile='custom', custom_api_contract=True, custom_planning='constrained', request_key=uid()))
    service.make_plan(service.snapshot(project)['run_id'])
    snap = service.snapshot(project)
    service.approve(project, ApprovePlan(version=1, digest=snap['plan_digest'], requirements_approved=True, design_approved=True))
    run, _ = service.queue(project)
    service.execute(run)
    final = service.snapshot(project)
    assert final['state'] == 'needs_review', final['error']
    assert final['repairs'] == 0  # Disputes cannot consume repairs to install a different oracle.
    failure = final['backend_quality'][0]['failed_backend_cases'][0]
    assert failure['inputs'] == cases[index]['values']
    assert (failure['suite'], failure['expected'], failure['actual']) == ('independent', 10, 9)
    reviews = [e['oracle_review'] for e in final['events'] if 'oracle_review' in e]
    assert len(reviews) == 1 and reviews[0]['decision'] == decision
    assert reviews[0]['advisory_only'] and reviews[0]['tests_unchanged']
    assert len(service.sandbox.tests) == 1
    first = independent_cases(service.sandbox.tests[0])
    assert all(first[i]['expected']['last'] == 10 for i in [index, *reads])
    assert service.store.read(run, 300, 'tests/test_app.py') == service.sandbox.tests[0]
    assert not service.store.directory(run, 301).exists()
    with service.sessions() as db:
        assert not list(db.scalars(select(Artifact).where(Artifact.run_id == run)))
    assert not any(path and path.startswith('static/') for stage,path in service.provider.stages)
    assert approved_api(final['plan']).cases == api().cases  # Human-approved cases are untouched.
    return [s for s in service.provider.stages if s == ('custom_source', 'domain.py')], repair_findings


def test_pipeline_halts_on_oracle_dispute_without_replacing_tests_or_repairing_correct_source(service):
    domain_calls, findings = run_pipeline(service, approved_failed=False)
    assert len(domain_calls) == 1 and not findings  # Development was never asked to "repair" correct code.


def test_disputed_oracle_also_blocks_repair_when_approved_tests_failed(service):
    domain_calls, findings = run_pipeline(service, approved_failed=True)
    assert len(domain_calls) == 1 and not findings


@pytest.mark.parametrize('decision',['mixed','unresolved'])
def test_conflicting_reviews_never_install_proposed_test_bytes(service,monkeypatch,decision):
    import app.service as module
    monkeypatch.setattr(module,'review_disputed_oracle',lambda *args: {
        'decision':decision,'approved_passed':False,'values':[],
        'tests':SourceFile(path='tests/test_app.py',content='def test_replacement():\n    assert True\n')})
    calls,findings=run_pipeline(service,approved_failed=True,decision=decision)
    assert len(calls)==1 and not findings


def test_missing_standard_library_imports_are_added_visibly_and_only_when_unbound():
    source = 'def handle(method, path, values, state):\n    return 200, {"ok": math.isfinite(1.0), "r": round(1.5)}\n'
    fixed = add_missing_imports(source)
    assert fixed.startswith('# Platform added missing') and 'import math\n' in fixed and fixed.endswith(source)
    assert add_missing_imports('import math\n' + source) == 'import math\n' + source
    shadowed = 'def handle(method, path, values, state):\n    math = values\n    return 200, {"x": math.get("a")}\n'
    assert add_missing_imports(shadowed) == shadowed
    assert add_missing_imports('def f():\n    return os.getcwd()\n') == 'def f():\n    return os.getcwd()\n'
    assert add_missing_imports('def broken(:\n') == 'def broken(:\n'


def test_inline_styles_are_removed_and_hiding_is_preserved_but_scripts_still_fail():
    from app.custom_web import strip_inline_styles, validate_piece
    from app.providers import ProviderError
    html = ('<!doctype html><html><head><link rel="stylesheet" href="static/style.css"><script src="static/app.js" defer></script>'
            '</head><body><div id="a" class="x" style="display:none; gap:0.5rem;"><p style=\'color:red\'>Hi</p></div>'
            '<div id="b" hidden style="display: none">x</div></body></html>')
    cleaned = strip_inline_styles(html)
    assert 'style=' not in cleaned and '<div id="a" class="x" hidden>' in cleaned and "<p>Hi</p>" in cleaned
    assert '<div id="b" hidden>' in cleaned  # No duplicate hidden attribute.
    validate_piece('static/index.html', cleaned)
    with pytest.raises(ProviderError, match='Inline browser code'):
        validate_piece('static/index.html', strip_inline_styles(html.replace('<p ', '<p onclick="go()" ')))


def test_root_relative_local_paths_become_relative_but_remote_urls_still_fail():
    from app.custom_web import relative_local_paths, validate_piece
    from app.providers import ProviderError
    html = ('<!doctype html><html><head><link rel="stylesheet" href="/static/style.css"><script src="static/app.js" defer></script>'
            '</head><body><form id="f" action="/api/scale"><button type="submit">Go</button></form></body></html>')
    cleaned = relative_local_paths(html)
    assert 'href="static/style.css"' in cleaned and 'action="api/scale"' in cleaned
    validate_piece('static/index.html', cleaned)
    for remote in ['href="//evil.example/x.css"', 'href="https://evil.example/x.css"']:
        with pytest.raises(ProviderError, match='local relative'):
            validate_piece('static/index.html', relative_local_paths(html.replace('href="/static/style.css"', remote)))


def test_an_invalid_case_cannot_reuse_a_successful_input():
    from app.providers import ProviderError
    from app.quality_cases import generate_independent_tests
    cases = new_cases()
    success = next(case for case in cases if case['method'] == 'POST' and case['status'] < 300)
    invalid = next(i for i, case in enumerate(cases) if case['method'] == 'POST' and case['status'] in {400, 422})
    bad = [dict(case) for case in cases]
    bad[invalid] = {**bad[invalid], 'values': dict(success['values'])}
    stages = []
    def call(agent, stage, schema, context, prompt):
        stages.append(stage)
        return schema.model_validate({'cases': bad if stage == 'custom_backend_cases' else cases})
    generate_independent_tests(call, plan())
    assert stages == ['custom_backend_cases', 'custom_backend_cases_correction']
    def always_bad(agent, stage, schema, context, prompt):
        return schema.model_validate({'cases': bad})
    with pytest.raises(ProviderError, match='successful case cannot return 400/422'):
        generate_independent_tests(always_bad, plan())


def test_rounding_ties_accept_either_valid_reading_for_that_value_only():
    from app.quality_cases import rounding_tie
    rounds = [{'description': 'Results are rounded to 2 decimals.', 'acceptance': 'Rounded.'}]
    assert rounding_tie(44.63, 44.62, rounds) and rounding_tie(2.5, 2.4, rounds) and rounding_tie(10, 9.99, rounds) is False
    assert not rounding_tie(44.63, 44.6, rounds) and not rounding_tie(44.63, 44.61, rounds)
    assert not rounding_tie(44.63, 44.62, [{'description': 'Totals.', 'acceptance': 'Exact.'}])  # No rounding rule.
    assert not rounding_tie(True, 44.62, rounds) and not rounding_tie('44.63', 44.62, rounds)
    cases, index = wrong_cases()
    tie_plan = {**plan(), 'requirements': [dict(r, description=r['description'] + ' Results are rounded.') for r in plan()['requirements']]}
    cases[index]['expected']['last'] = 9.01
    review = review_disputed_oracle(blind({index: 9.01}), tie_plan, compiled(cases), failure_log([value(index, 9.0)]))
    assert review['decision'] == 'oracle_error' and review['values'][0]['verdict'] == 'ambiguous_rounding'
    corrected = independent_cases(review['tests'].content)
    assert corrected[index]['expected']['last'] == 9.0  # Both 9.01 (half-up) and 9.0 satisfy the ambiguous rule.
    assert [c for i, c in enumerate(corrected) if i != index] == [c for i, c in enumerate(cases) if i != index]
