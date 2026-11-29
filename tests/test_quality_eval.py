"""The local Quality evaluation scores answers against its references without a model, database or Docker."""
import json

from app.custom_api import approved_api
import scripts.quality_eval as quality_eval
from scripts.quality_eval import BOUND_PROBES, REFERENCES, FairGroups, RatioLab, bound_probe, embedded, matches, score_cases


def answer(reference, values):
    status, body = reference().respond(*reference.write, values)

    def call(agent, stage, schema, context, prompt):
        assert (agent, stage) == ('Quality', 'custom_backend_expected') and context['fixed_input'] == values
        return schema.model_validate({'input_is_valid': status == 200, 'expected': body if status == 200 else None})
    return call


def test_plans_embed_and_references_follow_the_approved_examples():
    for reference in REFERENCES:
        approved_api(embedded(reference.plan))
        replay = score_cases(reference, reference.plan['api_contract']['cases'])
        assert replay['suite_passes'] and replay['correct'] == replay['scored'] == len(reference.plan['api_contract']['cases'])
    assert FairGroups().respond('POST', '/api/allocate', {'people': '99', 'groups': '5'}) == (
        200, {'counts': [20, 20, 20, 20, 19], 'total': 99})
    assert RatioLab().respond('POST', '/api/scale', {'name': 'Rice', 'amount': '100', 'from_servings': '4',
                                                     'to_servings': '8'}) == (200, {'name': 'Rice', 'result': 200.0})


def test_reference_answers_score_correct_and_known_mistakes_score_wrong():
    assert all(bound_probe(answer(reference, values), reference, values)['correct'] for reference, values in BOUND_PROBES)

    def uneven(agent, stage, schema, context, prompt):
        return schema.model_validate({'input_is_valid': True, 'expected': {'counts': [20, 20, 19, 19, 21], 'total': 99}})

    def rejects(agent, stage, schema, context, prompt):
        return schema.model_validate({'input_is_valid': False, 'expected': None})
    assert bound_probe(uneven, FairGroups, {'people': '99', 'groups': '5'})['correct'] is False
    rice = bound_probe(rejects, RatioLab, {'name': 'Rice', 'amount': '100', 'from_servings': '4', 'to_servings': '8'})
    assert rice['judged'] == 'invalid' and rice['correct'] is False
    assert bound_probe(rejects, FairGroups, {'people': '40', 'groups': '0'})['correct'] is True


def test_replay_checks_state_after_rejections_and_tolerates_rounding_only():
    cases = [dict(method='POST', path='/api/scale', values={'name': 'Oats', 'amount': '10', 'from_servings': '3',
                                                           'to_servings': '1'}, status=200, expected={'result': 3.3333}),
             dict(method='POST', path='/api/scale', values={'name': 'Oats', 'amount': '10', 'from_servings': '0',
                                                           'to_servings': '1'}, status=400, expected={}),
             dict(method='GET', path='/api/state', status=200, expected={'name': 'Oats', 'result': 3.34})]
    result = score_cases(RatioLab, cases)
    assert [case['correct'] for case in result['cases']] == [True, True, False] and not result['suite_passes']
    assert matches({'counts': [1, 2]}, {'counts': [1, 2], 'total': 3}) and not matches({'counts': [1, 2]}, {'counts': [2, 1]})


def test_command_saves_every_probe_with_its_time_and_frees_the_model(tmp_path, monkeypatch, capsys):
    requests = []
    monkeypatch.setattr(quality_eval, 'ROOT', tmp_path)
    monkeypatch.setattr(quality_eval, 'local', lambda settings, path, payload=None: requests.append((path, payload)) or {'version': 'test'})

    def make_call(settings, calls):
        def call(agent, stage, schema, context, prompt):
            reference = FairGroups if context['endpoint']['path'] == '/api/allocate' else RatioLab
            calls.append({'stage': stage, 'attempt': 1, 'thinking': False, 'tokens': 1, 'seconds': 0.5, 'outcome': 'validated'})
            return answer(reference, context['fixed_input'])(agent, stage, schema, context, prompt)
        return call
    monkeypatch.setattr(quality_eval, 'make_call', make_call)
    monkeypatch.setattr('sys.argv', ['quality_eval', '--model', 'qwen3.5:9b', '--thinking', 'off', '--stage', 'bound'])
    quality_eval.main()
    report = json.loads(next((tmp_path / '.local' / 'quality-eval').glob('*.json')).read_text(encoding='utf-8'))
    rows = report['runs'][0]['results']
    assert len(rows) == len(BOUND_PROBES) and all(row['correct'] and row['seconds'] == 0.5 for row in rows)
    assert requests[-1] == ('/api/generate', {'model': 'qwen3.5:9b', 'keep_alive': 0})
    assert f'{len(BOUND_PROBES)}/{len(BOUND_PROBES)}' in capsys.readouterr().out
