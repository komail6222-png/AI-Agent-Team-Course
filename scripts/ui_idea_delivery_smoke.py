"""Verify any completed experience-v1 app: source ZIP, isolated UI and real forms; no AI calls."""
import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    base = "http://127.0.0.1:8000"
    output = Path(".local/idea-delivery") / args.project
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        page = context.new_page()
        errors, external = [], []
        context.on("page", lambda item: item.on("pageerror", lambda error: errors.append(str(error))))
        context.on("request", lambda request: external.append(request.url) if request.url.startswith(("https:", "http:")) and not request.url.startswith((base + "/", "http://127.0.0.1:8002/")) else None)
        before = context.request.get(base + "/api/provider-status").json()["live_attempts_used"]
        snapshot = context.request.get(base + "/api/projects/" + args.project).json()
        assert snapshot["state"] == "completed" and snapshot["approved"] and snapshot["build_strategy"] == "application"
        page.goto(base + "/?project=" + args.project)
        expect(page.locator("#state-badge")).to_have_text("Completed", timeout=30000)
        assert page.locator(".agent-evidence-card h3").all_text_contents() == ["Planning", "Development", "Quality"]
        with page.expect_download() as download:
            page.locator("#download").click()
        target = output / "complete-project.zip"
        download.value.save_as(target)
        with zipfile.ZipFile(target) as archive:
            assert {"APPLICATION_SPEC.json", "APPROVED_PLAN.json", "QUALITY.json", "AGENT_EVIDENCE.json", "USER_GUIDE.md", "DEVELOPER_GUIDE.md", "static/experience.js", "static/experience.css"} <= set(archive.namelist())
            assert "state.json" not in archive.namelist()
            for file in snapshot["files"]:
                if file["attempt"] == snapshot["repairs"]:
                    assert hashlib.sha256(archive.read(file["path"])).hexdigest() == file["sha256"]
            spec = json.loads(archive.read("APPLICATION_SPEC.json"))
            if spec.get('traces'):
                report = json.loads(archive.read('REQUIREMENT_TRACEABILITY.json'))
                assert report['status'] == 'structurally_validated'
                assert {entry['requirement_id'] for entry in report['requirements']} == set(spec['requirement_ids'])
            evidence = json.loads(archive.read("AGENT_EVIDENCE.json"))
            assert len(evidence["agents"]) == 3 and spec["experience"]
        page.locator("#show-web").click()
        expect(page.frame_locator("#preview-frame").locator("#experience-primary")).to_be_visible(timeout=60000)
        url = page.locator("#preview-frame").get_attribute("src")
        embedded = next(frame for frame in page.frames if frame.url.startswith("http://127.0.0.1:8002/"))
        assert embedded.evaluate("(()=>{try{return parent.document.title}catch(e){return e.name}})()") == "SecurityError"
        assert embedded.evaluate("fetch('http://127.0.0.1:8000/api/projects').then(()=>false).catch(()=>true)")
        website = context.new_page()
        website.goto(url)
        expect(website.locator("#experience-primary")).to_have_text(spec["experience"]["primary_label"], timeout=60000)
        website.screenshot(path=str(output / "desktop.png"), full_page=True)
        if spec['experience'].get('primary_action') == 'create':
            website.locator('#experience-primary').click()
            expect(website.locator('#editor')).to_be_visible()
            website.locator('#close-editor').click()
        titles = []

        def fill_form(entity, title, variant=0):
            state = website.evaluate("fetch('api/state').then(r=>r.json())")
            for field in entity['fields']:
                control = website.locator('#fields [name="' + field['name'] + '"]')
                kind = field['type']
                if kind == 'reference':
                    control.select_option(str(state['records'][field['reference']][0]['id']))
                elif kind == 'choice':
                    control.select_option(field['choices'][min(variant, len(field['choices']) - 1)])
                elif kind == 'date':
                    same_group = entity['layout'] == 'calendar' and field['name'] == entity['group_field']
                    control.fill('2026-11-02' if not variant or same_group else '2026-11-03')
                elif kind == 'number':
                    control.fill(str(max(field['minimum'], min(1 + variant, field['maximum']))))
                else:
                    control.fill(title if field['name'] == entity['title_field'] else 'Verified through the actual isolated application.')

        for index, entity in enumerate(spec["entities"]):
            website.locator('nav a[href="#' + entity["key"] + '"]').click()
            website.locator(".page-title button").click()
            expect(website.locator("#editor")).to_be_visible()
            title = "Browser acceptance " + str(index + 1)
            titles.append(title)
            fill_form(entity, title)
            website.locator("#save").click()
            expect(website.locator("#editor")).not_to_be_visible(timeout=60000)
            expect(website.locator("#page")).to_contain_text(title)
        # Exercise the actual generated search/filter/sort controls using distinct records.
        last = spec['entities'][-1]
        second = 'Browser acceptance Z'
        website.locator('.page-title button').click()
        fill_form(last, second, 1)
        website.locator('#save').click()
        expect(website.locator('#editor')).not_to_be_visible(timeout=60000)
        search = website.locator('#page input[type=search]')
        search.fill(second)
        expect(website.locator('#page')).to_contain_text('1 of')
        search.fill('')
        choice = next((field for field in last['fields'] if field['type'] == 'choice' and len(field['choices']) >= 2), None)
        if choice:
            selector = website.locator('[aria-label="Filter records"]')
            selector.select_option(json.dumps([choice['name'], choice['choices'][1]], ensure_ascii=False, separators=(',', ':')))
            expect(website.locator('#page')).to_contain_text('1 of')
            selector.select_option('')
        status = None
        if last['layout'] == 'board':
            group = next(field for field in last['fields'] if field['name'] == last['group_field'])
            status = group['choices'][0]
            if len(group['choices']) > 1:
                original_heading = website.get_by_role('heading', name=re.compile(
                    r'^' + re.escape(group['choices'][1]) + r' · \d+$'))
                original_lane = website.locator('.lane').filter(has=original_heading)
                expect(original_lane.get_by_role('heading', name=second, exact=True)).to_be_visible()
                website.get_by_role('combobox', name='Status for ' + second).select_option(status)
                lane_title = website.get_by_role('heading', name=re.compile(r'^' + re.escape(status) + r' · \d+$'))
                expect(website.locator('.lane').filter(has=lane_title).get_by_role(
                    'heading', name=second, exact=True)).to_be_visible()
        # A board or agenda orders cards within each group. Compare records
        # in the same group and skip sorting on the group field itself.
        sort_fields = [last['title_field']]
        sort_fields += [
            field['name'] for field in last['fields']
            if field['name'] != last.get('group_field')
            and (field['type'] == 'date' or (
                field['type'] == 'number'
                and max(field['minimum'], min(1, field['maximum'])) < max(field['minimum'], min(2, field['maximum']))
            ))
        ]
        for field in sort_fields:
            for direction in ('asc', 'desc'):
                website.locator('[aria-label="Sort records"]').select_option(field + ':' + direction)
                names = website.locator('.card h3, tbody tr td:first-child').all_text_contents()
                assert (names.index(titles[-1]) < names.index(second)) == (direction == 'asc'), (field, direction, names)
        website.reload(timeout=60000)
        expect(website.locator("#page")).to_contain_text(titles[-1], timeout=60000)
        if status is not None:
            expect(website.get_by_role('combobox', name='Status for ' + second)).to_have_value(status)
        with website.expect_download() as download:
            website.get_by_role("link", name="Export CSV", exact=True).click()
        csv_path = output / "data.csv"
        download.value.save_as(csv_path)
        assert titles[-1] in csv_path.read_text(encoding="utf-8-sig")
        website.locator('nav a[href="#home"]').click()
        website.set_viewport_size({"width": 390, "height": 844})
        assert website.evaluate("document.documentElement.scrollWidth<=innerWidth+2")
        website.screenshot(path=str(output / "mobile.png"), full_page=True)
        website.close()
        page.locator("#close-preview").click()
        after = context.request.get(base + "/api/provider-status").json()["live_attempts_used"]
        assert before == after and not errors and not external, (before, after, errors, external)
        result = {"project_id": args.project, "plan_version": snapshot["plan_version"], "title": spec["title"],
                  "zip_source_hashes": "passed", "exactly_three_agents": True, "isolated_controller_boundary": "passed",
                  "all_collection_forms_reload_csv_mobile": "passed", "browser_errors": errors, "external_requests": external,
                  "search_and_sort": "passed", "varied_choice_filter": 'passed' if choice else 'not applicable to this fixture',
                  "sort_fields_checked": sort_fields,
                  "traceability_archive": 'passed' if spec.get('traces') else 'legacy absent',
                  "ai_attempts_consumed": after - before, "backend": "Actual non-root network-free Docker",
                  "review_note": "Source comes from the explicitly engineering-reviewed approved plan; this is not an autonomous planning-success claim."}
        (output / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result))
        browser.close()


if __name__ == "__main__":
    main()
