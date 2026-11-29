import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs

import pytest

from app import browser_acceptance
from app.browser_plan import PREFIX, create_list_check, preserve_requested_check
from app.custom_api import APIPlan, embed
from app.custom_web import validate_piece
from app.frontend_runtime import compile_js
from app.quality_cases import generate_independent_tests, independent_cases
from app.schemas import FixedFeedback


DESCRIPTOR = {
    'kind': 'create_list', 'route': '/api/reports', 'field': 'title',
    'sample': 'إصلاح مصباح المختبر', 'blank_message': 'أدخل عنوان البلاغ.',
    'save_requirement': 'REQ-03', 'reject_requirement': 'REQ-04',
}


def maintenance_plan():
    def case(method, status, values, expected):
        return dict(method=method, path='/api/reports', status=status, values=values, expected=expected,
                    requirement_ids=['REQ-01' if method == 'POST' else 'REQ-02'])

    marker = PREFIX + json.dumps(DESCRIPTOR, ensure_ascii=False)
    return APIPlan.model_validate({
        'title': 'بلاغات الصيانة',
        'kind': 'web',
        'assumptions': [],
        'summary': 'سجل بلاغات الصيانة وعرضها مباشرة.',
        'design': preserve_requested_check('واجهة عربية تعرض نموذجًا وقائمة.', marker),
        'requirements': [
            {'id': f'REQ-{index:02}', 'description': definition, 'acceptance': definition}
            for index, definition in enumerate(
                ('يحفظ الخادم البلاغ.', 'يعيد الخادم قائمة البلاغات.',
                 'تظهر الإضافة بدون تحديث.', 'يظهر تنبيه عند العنوان الفارغ.'), 1)
        ],
        'api_contract': {
            'endpoints': [
                {'method': 'POST', 'path': '/api/reports', 'request': [{'name': 'title', 'type': 'string'}],
                 'response': [{'name': 'message', 'type': 'string'}]},
                {'method': 'GET', 'path': '/api/reports', 'response': [{'name': 'reports', 'type': 'array'}]},
            ],
            'backend_requirement_ids': ['REQ-01', 'REQ-02'],
            'browser_requirement_ids': ['REQ-03', 'REQ-04'],
            'cases': [
                case('GET', 200, {}, {'reports': []}),
                case('POST', 201, {'title': 'A lamp'}, {'message': 'Saved'}),
                case('GET', 200, {}, {'reports': ['A lamp']}),
                case('POST', 400, {'title': ''}, {}),
            ],
        },
    })


def test_planned_check_rejects_a_field_outside_the_approved_route():
    plan = maintenance_plan()
    invalid = PREFIX + json.dumps({**DESCRIPTOR, 'field': 'unapproved'})
    with pytest.raises(FixedFeedback, match='required string'):
        create_list_check(invalid, plan.api_contract)


@pytest.mark.parametrize('list_items', [None, 'input_text'])
def test_quality_suggests_a_new_title_when_browser_sample_is_already_approved(list_items):
    plan = maintenance_plan()
    line = PREFIX + json.dumps({**DESCRIPTOR, 'sample': 'A lamp', 'list_items': list_items})
    plan = APIPlan.model_validate({**plan.model_dump(), 'design': preserve_requested_check(plan.design, line)})

    def call(agent, stage, schema, context, prompt):
        assert context['fixed_successful_input'] == {'title': 'A lamp 2'}
        expected = {'post_response': {'message': 'Saved'}}
        if list_items is None:
            expected['list_after_save'] = ['A lamp 2']
        else:
            assert 'list_after_save' not in schema.model_fields
        return schema.model_validate(expected)

    result = generate_independent_tests(call, embed(plan).model_dump())
    cases = independent_cases(result.content)
    assert cases[1]['values'] == {'title': 'A lamp 2'}
    assert cases[2]['expected'] == cases[4]['expected'] == {'reports': ['A lamp 2']}


@pytest.mark.parametrize('pre_rendered_sample', [False, True])
def test_maintenance_browser_check_runs_from_the_approved_plan(monkeypatch, pre_rendered_sample):
    plan = maintenance_plan()
    assert browser_acceptance.scenario(embed(plan).model_dump()) == 'create_list'
    check, status = create_list_check(plan.design, plan.api_contract)
    markup = '''<html lang="ar"><meta charset="utf-8"><script src="static/app.js" defer></script>
<form id="report" data-agent-route="/api/reports" data-agent-status="status" data-agent-result="result">
<label>عنوان البلاغ <input name="title" required></label><button id="save" type="submit">إرسال</button>
<p id="status" role="status" aria-live="polite"></p><output id="result" aria-live="polite"></output></form>
<ul id="reports" data-acceptance-list></ul></html>'''
    if pre_rendered_sample:
        markup = markup.replace('</ul>', f'<li>{DESCRIPTOR["sample"]}</li></ul>')
    draft = '''function render(data) {
  const list = document.getElementById('reports');
  list.replaceChildren(...data.reports.map(title => {
    const row = document.createElement('li');
    row.textContent = title;
    return row;
  }));
}
bindAction0(render, {success: 'تم إرسال البلاغ.'});
restoreAgentState(requestRoute1, render, document.getElementById('status'), document.getElementById('result'));
'''
    source, _ = compile_js(draft, plan.api_contract, markup, list_check=check)
    validate_piece('static/app.js', source)
    reports = [DESCRIPTOR['sample']] if pre_rendered_sample else []
    writes = []

    class Fixture(BaseHTTPRequestHandler):
        def send(self, status, kind, body):
            self.send_response(status)
            self.send_header('Content-Type', kind + '; charset=utf-8')
            self.end_headers()
            self.wfile.write(body.encode('utf-8'))

        def do_GET(self):
            if self.path.endswith('/api/reports'):
                self.send(200, 'application/json', json.dumps({'reports': reports}))
            elif self.path.endswith('/static/app.js'):
                self.send(200, 'application/javascript', source)
            else:
                self.send(200, 'text/html', markup)

        def do_POST(self):
            values = parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode())
            reports.append(values['title'][0])
            writes.append(values['title'][0])
            self.send(201, 'application/json', '{"message":"Saved"}')

    with ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
        origin = f'http://127.0.0.1:{server.server_port}'
        monkeypatch.setattr(browser_acceptance, 'ORIGIN', origin)
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            expected = ('failed', 'appearance') if pre_rendered_sample else ('passed', 'all')
            assert browser_acceptance.run(origin + '/fixture/view/', 'create_list', (check, status)) == expected
            assert writes == ([] if pre_rendered_sample else [DESCRIPTOR['sample']])
            assert reports == [DESCRIPTOR['sample']]
        finally:
            server.shutdown()
            thread.join()
