"""Binding regression checks use authored fixtures; generated application Python is never run here."""
from copy import deepcopy
from urllib.parse import parse_qs

import pytest
from playwright.sync_api import expect, sync_playwright

from app.custom_api import validate_bindings
from app.custom_web import validate_piece
from app.frontend_bindings import binding_contract, form_markup, prepare_binding_markup
from app.frontend_runtime import authored_draft, compile_js, contract
from app.providers import ProviderError
from test_custom_api import api


HTML = '''<html><body><form id="scale">
<input name="amount" required><input name="factor" required>
<button id="calculate">Calculate</button><button id="reset" type="reset">Clear</button>
</form><p id="status" role="status"></p><output id="result" aria-live="polite">Previous</output></body></html>'''
DRAFT = '''bindAction0((data,result)=>{result.textContent=data.last.toFixed(2);},
{pending:'Calculating',success:'Done',error:'Failed'});
restoreAgentState(requestRoute1,(data,result)=>{result.textContent=data.last;},
document.getElementById('status'),document.getElementById('result'));
'''


def test_markup_recipe_is_executable_structure_with_exact_names_bounds_and_feedback():
    from app.frontend_runtime import validate_markup
    specification = api()
    original = specification.model_dump_json()
    recipes = form_markup(specification)
    assert len(recipes) == 1
    markup = recipes[0]['source']
    assert 'class="app-stack"' in markup
    assert markup.count('class="app-field"') == len(specification.endpoints[0].request)
    assert '<button id="submit0" type="submit"' in markup
    assert '<button id="clear0" type="reset"' in markup
    assert 'name="amount"' in markup and 'step="any"' in markup
    assert 'role="status"' in markup and '<output' in markup
    validate_markup(markup, specification)
    assert binding_contract(markup, specification)['actions'][0]['button'] == 'submit0'
    assert specification.model_dump_json() == original


def test_indexed_runtime_binding_uses_only_the_declared_action_list():
    indexed = DRAFT.replace('bindAction0(', 'compiled_frontend_runtime.bindings.actions[0](')
    source, _ = compile_js(indexed, api(), HTML)
    assert 'const compiled_frontend_runtime={bindings:{actions:[bindAction0]}};' in source
    with pytest.raises(ProviderError):
        compile_js(indexed.replace('actions[0]', 'actions[1]'), api(), HTML)


def test_previous_v2_prefix_is_still_recoverable_after_adding_the_indexed_runtime():
    from app.frontend_runtime import support
    prefix, _, _ = support(api(), HTML, indexed_actions=False)
    assert prefix.startswith('// frontend-runtime-v2:')
    assert authored_draft(prefix + DRAFT, api(), HTML) == DRAFT


def test_binding_contract_uses_actual_dom_ids_and_preserves_api():
    specification = api()
    original = deepcopy(specification.model_dump())
    bindings = binding_contract(HTML, specification)
    action = bindings['actions'][0]
    assert action == {
        'function': 'bindAction0', 'request_function': 'requestRoute0',
        'method': 'POST', 'path': '/api/scale', 'form': 'scale', 'button': 'calculate',
        'status': 'status', 'result': 'result', 'request_names': ['amount', 'factor'],
        'response_names': ['last'],
    }
    assert specification.model_dump() == original
    source, evidence = compile_js(DRAFT, specification, HTML)
    assert evidence['version'] == 'frontend-runtime-v3'
    assert len(source) <= 8000 and source.endswith(DRAFT)
    validate_piece('static/app.js', source)
    validate_bindings({'static/index.html': HTML, 'static/app.js': source}, specification)
    assert authored_draft(source, specification, HTML) == DRAFT
    assert contract(specification, HTML)['bindings'] == bindings


@pytest.mark.parametrize('markup', [
    HTML.replace('id="calculate"', ''),
    HTML.replace('id="scale"', ''),
    HTML.replace('<button id="calculate">Calculate</button>', '<div id="calculate">Calculate</div>'),
    HTML.replace('name="amount"', 'name="wrong"'),
    HTML.replace('name="amount"', 'name="amount" disabled'),
    HTML.replace('<input name="amount" required>', '<fieldset disabled><input name="amount" required></fieldset>'),
    HTML.replace('id="status"', 'id="result"'),
    HTML.replace('role="status"', ''),
    HTML.replace('type="reset"', 'type="button"'),
    HTML.replace('name="amount"', 'id="reportValidity" name="amount"'),
])
def test_binding_contract_rejects_known_broken_controls_before_script_generation(markup):
    with pytest.raises(ProviderError):
        binding_contract(markup, api())


def test_ambiguous_routes_need_explicit_form_and_feedback_associations():
    specification = api()
    second = specification.endpoints[0].model_copy(update={'path': '/api/other'})
    specification = specification.model_copy(update={'endpoints': [specification.endpoints[0], second]})
    markup = HTML + HTML.replace('id="scale"', 'id="other"').replace('id="calculate"', 'id="runOther"').replace(
        'id="reset"', 'id="clearOther"').replace('id="status"', 'id="otherStatus"').replace('id="result"', 'id="otherResult"')
    with pytest.raises(ProviderError, match='uniquely matching'):
        binding_contract(markup, specification)
    markup = markup.replace('id="scale"', 'id="scale" data-agent-route="/api/scale" data-agent-status="status" data-agent-result="result"')
    markup = markup.replace('id="other"', 'id="other" data-agent-route="/api/other" data-agent-status="otherStatus" data-agent-result="otherResult"')
    actions = binding_contract(markup, specification)['actions']
    assert [(action['path'], action['form'], action['result']) for action in actions] == [
        ('/api/scale', 'scale', 'result'), ('/api/other', 'other', 'otherResult')]


def test_new_draft_adds_a_unique_id_without_rewriting_the_submit_tag():
    draft = HTML.replace('<button id="calculate">', '<BUTTON\r\n class="primary">')
    draft = draft.replace('</form>', '</form><aside id="agent-submit-0"></aside>')
    prepared = prepare_binding_markup(draft, api())
    assert prepared == draft.replace('<BUTTON', '<BUTTON id="agent-submit-0-1"')
    assert binding_contract(prepared, api())['actions'][0]['button'] == 'agent-submit-0-1'
    assert prepare_binding_markup(prepared, api()) == prepared


@pytest.mark.parametrize('draft', [
    HTML.replace('id="calculate"', 'id'),
    HTML.replace('id="calculate"', 'id=""'),
    HTML.replace('id="calculate"', 'type="button" type="submit"'),
    HTML.replace('id="calculate"', 'disabled'),
    HTML.replace('id="calculate"', '').replace('</form>', '<button>Other</button></form>'),
    HTML.replace('</body>', '<form id="other"><input name="amount"><input name="factor"><button>Other</button></form></body>'),
    HTML.replace('id="calculate"', '').replace('id="status"', 'id="result"'),
])
def test_new_draft_keeps_ambiguous_and_invalid_bindings_blocked(draft):
    with pytest.raises(ProviderError):
        prepare_binding_markup(draft, api())


@pytest.mark.parametrize('draft', [
    HTML.replace('<form id="scale">', '<form id="earlier" id="scale">'),
    HTML.replace('name="amount"', 'name="earlier" name="amount"'),
])
def test_new_draft_rejects_duplicate_attributes_before_browser_binding(draft):
    # Stored artifacts retain their original binding contract; new drafts cannot rely on parser-specific choices.
    assert binding_contract(draft, api())['actions'][0]['form'] == 'scale'
    with pytest.raises(ProviderError, match='Each HTML attribute may appear only once'):
        prepare_binding_markup(draft, api())


def test_external_form_controls_are_associated_by_their_form_attribute():
    markup = HTML.replace('<input name="amount" required>', '')
    markup += '<input form="scale" name="amount" required>'
    assert binding_contract(markup, api())['actions'][0]['form'] == 'scale'
    with pytest.raises(ProviderError):
        binding_contract(markup.replace('form="scale"', 'form="missing"'), api())


@pytest.mark.parametrize('draft', [
    DRAFT.replace('bindAction0(', 'bindAction9('),
    DRAFT.replace('bindAction0(', 'bindAgentForm('),
    DRAFT + 'const bindAction0=()=>{};',
    DRAFT + "fetch('api/scale');",
    DRAFT.replace('bindAction0(', 'unused('),
])
def test_compiled_bindings_reject_missing_invented_or_redeclared_actions(draft):
    with pytest.raises(ProviderError):
        compile_js(draft, api(), HTML)


def test_v1_source_is_recoverable_for_new_generation_without_rewriting_accepted_bytes():
    from test_frontend_runtime import DRAFT as legacy_draft
    source, _ = compile_js(legacy_draft, api())
    assert authored_draft(source, api(), '<html></html>') == legacy_draft
    assert source.startswith('// frontend-runtime-v1:')


@pytest.mark.parametrize(('indexed', 'missing_id'), [(False, False), (True, False), (True, True)])
def test_browser_compiled_binding_handles_early_mount_rebinding_pending_errors_and_native_reset(indexed, missing_id):
    # The fixture has no initial GET; isolate the submit/reset mechanics from restoration.
    draft = DRAFT.split('restoreAgentState', 1)[0]
    if indexed:
        draft = draft.replace('bindAction0(', 'compiled_frontend_runtime.bindings.actions[0](')
    specification = api().model_copy(update={'endpoints': [api().endpoints[0]]})
    markup = HTML.replace(' id="calculate"', '') if missing_id else HTML
    markup = prepare_binding_markup(markup, specification)
    button_id = binding_contract(markup, specification)['actions'][0]['button']
    source, _ = compile_js(draft, specification, markup)
    with sync_playwright() as p:
        # Edge is optional (Windows); fall back to Playwright's bundled Chromium on macOS/Linux/CI.
        try:
            browser = p.chromium.launch(channel='msedge')
        except Exception:
            browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        pending = []
        def respond(route):
            if route.request.method == 'POST':
                pending.append(route)
            else:
                route.fulfill(content_type='text/html', body=markup)
        page.route('http://127.0.0.1:8002/**', respond)
        page.add_init_script(source + '\n' + draft)  # Rebinding must replace the earlier listeners.
        page.goto('http://127.0.0.1:8002/')
        page.locator('[name=amount]').fill('4')
        page.locator('[name=factor]').fill('2')
        page.evaluate("document.getElementById('scale').requestSubmit();document.getElementById('scale').requestSubmit()")
        button = page.locator(f'#{button_id}')
        expect(button).to_be_disabled()
        page.wait_for_timeout(50)
        assert len(pending) == 1
        assert parse_qs(pending[0].request.post_data) == {'amount': ['4'], 'factor': ['2']}
        page.locator('#reset').click()
        expect(page.locator('[name=amount]')).to_have_value('4')
        pending.pop().fulfill(json={'last': 8})
        expect(page.locator('#result')).to_have_text('8.00')
        expect(button).to_be_enabled()
        button.click()
        expect(button).to_be_disabled()
        page.wait_for_timeout(50)
        assert len(pending) == 1
        pending.pop().fulfill(status=400, json={'error': 'Invalid quantity'})
        expect(page.locator('#status')).to_have_text('Invalid quantity')
        expect(page.locator('#result')).to_have_text('8.00')
        expect(page.locator('[name=amount]')).to_have_value('4')
        page.locator('#reset').click()
        expect(page.locator('[name=amount]')).to_have_value('')
        expect(page.locator('#result')).to_have_text('')
        expect(page.locator('#status')).to_have_text('')
        browser.close()


def test_valueless_html_attributes_use_html_defaults_instead_of_crashing():
    # Small models sometimes emit bare attributes. HTML treats a valueless/empty button type as submit.
    from app.frontend_engineering import review
    from app.frontend_runtime import validate_markup
    bare = HTML.replace('<button id="calculate">', '<button id="calculate" type>')
    assert binding_contract(bare, api())['actions'][0]['button'] == 'calculate'
    validate_markup(bare, api())
    findings = review({'static/index.html': '<html lang="en"><meta name><meta content>' + bare, 'static/style.css': ''})
    assert isinstance(findings, dict)
    with pytest.raises(ProviderError):
        binding_contract(bare.replace('<input name="factor" required>', '<input name required>'), api())
