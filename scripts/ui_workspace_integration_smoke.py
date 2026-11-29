"""Offline workspace behavioral checks; all page HTTP uses isolated controller fixtures."""

import argparse
import json
from pathlib import Path
import sys
from copy import deepcopy
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright
from sqlalchemy import select

from app.config import Settings
from app.db import Base, QualityRecord, database
from app.main import create_app
from app.schemas import ApprovePlan, CreateProject
from app.web_application import ReviseApplicationContract, approved_application_spec
from app.service import ProjectService


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser-executable', type=Path, required=True)
    parser.add_argument('--group', choices=['a', 'all'], default='all')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'tests'))
    from conftest import SimulatedSandbox
    from test_custom_api import create as custom_project
    from test_workspace_integration_batch9c import application_project, CriticalSandbox

    folder = root / '.local/workspace-integration-ui' / uuid4().hex
    folder.mkdir(parents=True)
    settings = Settings(_env_file=None, local_preview=True, database_url='sqlite:///' + str(folder / 'test.db'),
                        artifact_root=folder / 'artifacts', live_control_path=folder / 'control.json')
    engine, sessions = database(settings.database_url)
    Base.metadata.create_all(engine)
    service = ProjectService(sessions, settings, SimulatedSandbox())
    try:
        with TestClient(create_app(settings, service)) as client, sync_playwright() as playwright:
            service.provider.name = 'ollama'
            failed, _ = service.create(CreateProject(idea='Manage related project records', kind='web',
                web_profile='application', request_key=uuid4().hex))
            service.make_plan(service.snapshot(failed)['run_id'])
            blocked = custom_project(service)
            service.sandbox = SimulatedSandbox(['passed', 'blocked'])
            run, _ = service.queue(blocked)
            service.execute(run)
            pending = application_project(service, ['Which review status should the team use?', 'Which fields are optional?'], conflict=True)
            service.settings.local_call_limit = 0
            service.sandbox.results = ['blocked']
            browser = playwright.chromium.launch(headless=True, executable_path=str(args.browser_executable))
            context = browser.new_context(viewport={'width':1280, 'height':700})
            page = context.new_page()
            errors, unexpected, mutations = [], [], []
            stale_on_approve = None
            page.on('pageerror', lambda error: errors.append(str(error)))

            def intercept(route):
                nonlocal stale_on_approve
                request = route.request
                url = urlsplit(request.url)
                if url.netloc != '127.0.0.1:8000' or url.path == '/api/studio':
                    unexpected.append(request.url)
                    route.abort()
                    return
                if request.method != 'GET':
                    assert request.method == 'POST'
                    mutations.append((url.path, json.loads(request.post_data or '{}')))
                    if stale_on_approve and url.path == f'/api/projects/{stale_on_approve}/approve':
                        current = service.snapshot(stale_on_approve)
                        service.revise_application_contract(stale_on_approve, ReviseApplicationContract(
                            version=current['plan_version'], specification=approved_application_spec(current['plan'])))
                        stale_on_approve = None
                response = client.request(request.method, url.path + ('?' + url.query if url.query else ''),
                    content=request.post_data, headers={'content-type':request.headers.get('content-type', 'application/json')})
                route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

            context.route('**/*', intercept)
            base = 'http://127.0.0.1:8000/?project='
            page.goto(base + failed)
            expect(page.locator('#state-badge')).to_have_text('Needs human review')
            expect(page.locator('#workflow-bar .done')).to_have_count(0)

            page.goto(base + blocked)
            page.locator('#tab-plan').click()
            with page.expect_response(lambda response: response.url.endswith(f'/api/projects/{blocked}/build')) as response:
                page.locator('#retry-checks').click()
            assert response.value.status == 200
            expect(page.locator('#retry-checks')).to_be_enabled()
            assert service.sandbox.calls == 3 and service.snapshot(blocked)['repairs'] == 0

            if args.group == 'all':
                page.locator('#new-project').click()
                page.locator('#idea').fill('Manage related project records')
                page.locator('#create-button').click()
                expect(page.locator('#welcome .action-error')).to_be_visible()

            page.goto(base + pending)
            page.locator('#tab-plan').click()
            page.locator('#review-clarifications').click()
            dialog = page.locator('#clarification-review-dialog')
            expect(dialog.locator('.clarification-select')).to_have_count(2)
            dialog.locator('.clarification-select').first.check()
            answer = 'Use the status values already displayed in this design.'
            dialog.locator('textarea').first.fill(answer)
            dialog.get_by_role('button', name='Cancel', exact=True).click()
            page.locator('#review-clarifications').click()
            expect(dialog.locator('textarea').first).to_have_value(answer)
            expect(dialog.locator('.clarification-select').first).to_be_checked()
            dialog.locator('#clarification-review-confirm').check()
            with page.expect_response(lambda response: response.url.endswith('/resolve-clarifications')) as response:
                dialog.get_by_role('button', name='Save reviewed answers').click()
            assert response.value.status == 200
            expect(dialog).not_to_be_visible()
            after = service.snapshot(pending)
            assert after['plan_version'] == 2 and not after['approved'] and len(after['plan']['clarifications']) == 2
            assert mutations[-1][1]['answers'] == [{'question':'Which review status should the team use?', 'answer':answer}]
            expect(page.locator('#approve-requirements')).to_have_count(0)
            result = {'fixture_only':True, 'group_a':'passed', 'group_b':'not-run', 'page_errors':errors,
                      'page_network_requests_forwarded':0, 'real_ai_requests':0, 'generated_code_executed':False}
            if args.group == 'all':
                checks = {}
                defect = application_project(service)
                service.sandbox = CriticalSandbox()
                snap = service.snapshot(defect)
                service.approve(defect, ApprovePlan(version=1, digest=snap['plan_digest'], requirements_approved=True, design_approved=True))
                defect_run, _ = service.queue(defect)
                service.execute(defect_run)
                page.goto(base + defect)
                page.locator('#tab-quality').click()
                expect(page.locator('.quality-findings')).to_contain_text('C9-INDEPENDENT-DEFECT')
                checks['severity_visible'] = page.locator('.finding-severity').count() == 1
                artifact = page.get_by_role('button', name='app.py', exact=True)
                page.locator('.quality-artifacts summary').click()
                checks['eligible_artifact_reference'] = artifact.count() == 1
                if artifact.count():
                    artifact.click()
                    expect(page.locator('#file-heading')).to_contain_text('app.py')
                    expect(page.locator('#file-content')).not_to_have_text('Loading file…')
                with sessions() as db:
                    recorded = deepcopy(db.scalar(select(QualityRecord).where(QualityRecord.run_id == defect_run)).result)
                for variant in ['legacy', 'wrong-run', 'wrong-hash']:
                    evidence = deepcopy(recorded)
                    if variant == 'legacy':
                        evidence.pop('defect_report')
                    elif variant == 'wrong-run':
                        evidence['defect_report']['run_id'] = str(uuid4())
                    else:
                        for file in evidence['defect_report']['artifacts']:
                            if file['path'] == 'app.py':
                                file['sha256'] = '0' * 64
                    with sessions.begin() as db:
                        db.scalar(select(QualityRecord).where(QualityRecord.run_id == defect_run)).result = evidence
                    page.goto(base + defect)
                    page.locator('#tab-quality').click()
                    expect(page.locator('.quality-findings')).to_contain_text('C9-INDEPENDENT-DEFECT')
                    checks[variant + '_no_eligible_app_link'] = page.get_by_role('button', name='app.py', exact=True).count() == 0
                with sessions.begin() as db:
                    db.scalar(select(QualityRecord).where(QualityRecord.run_id == defect_run)).result = recorded
                page.goto(base + defect)
                page.locator('#tab-quality').click()
                page.locator('#language-toggle').click()
                expect(page.locator('.finding-severity')).to_have_text('حرج')
                checks['arabic_preserves_evidence'] = page.locator('.finding-message').inner_text() == 'C9-INDEPENDENT-DEFECT'
                page.locator('#language-toggle').click()

                stale = application_project(service)
                page.goto(base + stale)
                page.locator('#tab-plan').click()
                revision = page.locator('details.revision').first
                revision.locator('summary').click()
                draft = 'Keep this unsent revision draft while reviewing the stale approval.'
                revision.locator('textarea').fill(draft)
                conversation_draft = 'Keep this separate Planning conversation draft too.'
                page.locator('#planning-message').fill(conversation_draft)
                page.locator('#approve-requirements').check()
                page.locator('#approve-design').check()
                stale_on_approve = stale
                before = len(mutations)
                page.get_by_role('button', name='Approve this plan', exact=True).click()
                alert = page.locator('[role=alert]').filter(has_text='Plan version changed').first
                expect(alert).to_be_visible()
                rect = alert.bounding_box()
                checks['actionable_visible_error'] = page.locator('.action-error').count() == 1 and 0 <= rect['y'] < 700
                refresh = page.get_by_role('button', name='Refresh current plan', exact=True)
                checks['refresh_control'] = refresh.count() == 1
                if refresh.count():
                    refresh.click()
                    expect(page.locator('#project-kind')).to_contain_text('PLAN V2')
                    checks['fresh_approval_for_identical_digest'] = not page.locator('#approve-requirements').is_checked()
                    saved = page.locator('.saved-revision-draft textarea')
                    checks['draft_preserved'] = sorted(saved.evaluate_all('(nodes)=>nodes.map(node=>node.value)')) == sorted([draft, conversation_draft])
                checks['no_mutation_replay'] = len(mutations) == before + 1
                page.locator('#language-toggle').click()
                expect(page.locator('html')).to_have_attribute('dir','rtl')
                page.locator('#tab-plan').focus()
                page.locator('#tab-plan').press('ArrowRight')
                checks['rtl_keyboard'] = page.locator('.tab[aria-selected=true]').get_attribute('id') == 'tab-preview'
                page.locator('#tab-plan').click()
                page.locator('#edit-application-contract').click()
                dialog = page.locator('#contract-editor-dialog')
                labelledby = dialog.get_attribute('aria-labelledby')
                checks['contract_dialog_named'] = bool(labelledby and page.locator('#'+labelledby).text_content())
                for _ in range(20):
                    page.keyboard.press('Tab')
                    assert dialog.evaluate('(e)=>e.contains(document.activeElement)'), 'Dialog keyboard focus escaped'
                page.keyboard.press('Escape')
                checks['dialog_focus_return'] = page.locator('#edit-application-contract').evaluate('(e)=>e===document.activeElement')
                page.locator('#edit-requirements').click()
                checks['requirements_dialog_named'] = bool(page.locator('#requirements-dialog').get_attribute('aria-labelledby'))
                page.keyboard.press('Escape')
                page.locator('#language-toggle').click()
                expect(page.locator('html')).to_have_attribute('dir','ltr')
                page.locator('#tab-plan').focus()
                page.locator('#tab-plan').press('ArrowRight')
                checks['english_keyboard'] = page.locator('.tab[aria-selected=true]').get_attribute('id') == 'tab-files'
                page.locator('#tab-files').press('End')
                expect(page.locator('#tab-preview')).to_be_focused()
                page.locator('#tab-preview').press('Home')
                expect(page.locator('#tab-plan')).to_be_focused()
                result['group_b_checks'] = checks
                result['group_b'] = 'passed' if all(checks.values()) else 'failed'
                print(json.dumps(checks))
                assert all(checks.values()), checks
            assert not errors and not unexpected, (errors, unexpected)
            (folder / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps(result))
            browser.close()
    finally:
        service.close()
        engine.dispose()


if __name__ == '__main__':
    main()
