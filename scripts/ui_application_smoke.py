"""Verify two completed application-profile samples using real isolated previews, without AI calls."""

from pathlib import Path
import argparse
import csv
import io
import json
import re
import zipfile

from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--booking-project", required=True, help="Completed StudioBook sample project ID")
parser.add_argument("--board-project", required=True, help="Completed LaunchDesk sample project ID")
args = parser.parse_args()
projects = {"StudioBook": args.booking_project, "LaunchDesk": args.board_project}
out = Path(".local/general-browser")
out.mkdir(exist_ok=True)
proof = {}

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1440, "height": 1080}, accept_downloads=True)
    errors = []
    remote = []
    context.on("page", lambda page: page.on("pageerror", lambda e: errors.append(str(e))))
    context.on(
        "request",
        lambda r: (
            remote.append(r.url)
            if r.url.startswith(("http:", "https:"))
            and not r.url.startswith(("http://127.0.0.1:8000/", "http://127.0.0.1:8002/"))
            else None
        ),
    )
    main = context.new_page()
    main.goto("http://127.0.0.1:8000")
    expect(main.locator("#provider-badge")).to_contain_text("Local", timeout=30000)
    main.locator("#new-project").click()
    assert main.locator("#web-profile").input_value() == "application"
    assert main.locator("#kind").input_value() == "web"
    main.locator("#idea-examples summary").click()
    main.locator("#store-sample").click()
    expect(main.locator("#web-profile")).to_have_value("storefront")
    main.locator("#new-project").click()
    expect(main.locator("#web-profile")).to_have_value("application")
    assert main.evaluate("document.documentElement.scrollWidth<=innerWidth")

    for name, project in projects.items():
        snapshot = context.request.get("http://127.0.0.1:8000/api/projects/" + project).json()
        assert (
            snapshot["state"] == "completed"
            and snapshot["approved"]
            and snapshot["build_strategy"] == "application"
        )
        main.goto("http://127.0.0.1:8000/?project=" + project)
        expect(main.locator("#state-badge")).to_have_text("Completed", timeout=30000)
        assert main.locator(".agent-evidence-card h3").all_text_contents() == [
            "Planning",
            "Development",
            "Quality",
        ]
        expect(main.locator(".contract-page")).to_have_count(2)
        assert (
            "optional" in main.locator(".application-contract").inner_text() if name == "LaunchDesk" else True
        )
        with main.expect_download() as download_event:
            main.locator("#download").click()
        download = download_event.value
        archive_path = out / (name + ".zip")
        download.save_as(archive_path)
        with zipfile.ZipFile(archive_path) as archive:
            required = {
                "app.py",
                "static/app.js",
                "static/index.html",
                "static/style.css",
                "APPLICATION_SPEC.json",
                "tests/test_app.py",
                "USER_GUIDE.md",
                "DEVELOPER_GUIDE.md",
                "APPROVED_PLAN.json",
                "AGENT_EVIDENCE.json",
                "QUALITY.json",
            }
            assert required <= set(archive.namelist()), archive.namelist()
            assert "state.json" not in archive.namelist()
            for f in snapshot["files"]:
                if f["attempt"] == snapshot["repairs"]:
                    import hashlib

                    assert hashlib.sha256(archive.read(f["path"])).hexdigest() == f["sha256"]
        main.locator("#show-web").click()
        frame = main.frame_locator("#preview-frame")
        expect(frame.locator("#brand")).to_be_visible(timeout=45000)
        url = main.locator("#preview-frame").get_attribute("src")
        embedded = next(f for f in main.frames if f.url.startswith("http://127.0.0.1:8002/"))
        assert (
            embedded.evaluate("(()=>{try{return parent.document.title}catch(e){return e.name}})()")
            == "SecurityError"
        )
        assert embedded.evaluate(
            "fetch('http://127.0.0.1:8000/api/projects').then(()=>false).catch(()=>true)"
        )
        website = context.new_page()
        website.goto(url)
        expect(website.locator("#brand")).to_be_visible(timeout=40000)

        def state():
            return website.evaluate("fetch('api/state').then(r=>r.json())")

        data = state()
        spec = data["spec"]
        entities = spec["entities"]
        assert len(entities) == 2 and all(not rows for rows in data["records"].values())
        root, child = entities
        assert root["layout"] == "cards"

        def fields(e):
            return {f["name"]: f for f in e["fields"]}

        def go(e):
            website.locator("nav a").filter(has_text=re.compile("^" + re.escape(e["label"]) + "$")).click()
            expect(website.locator("h1")).to_have_text(e["label"])

        def new(e, values, success=True):
            go(e)
            website.get_by_role("button", name="+ New record", exact=True).click()
            for f in e["fields"]:
                value = values.get(f["name"], "")
                control = website.locator('#fields [name="' + f["name"] + '"]')
                if f["type"] in ("choice", "reference"):
                    control.select_option(str(value))
                else:
                    control.fill(str(value))
            website.locator("#save").click()
            if success:
                expect(website.locator("#editor")).not_to_be_visible(timeout=25000)
            else:
                expect(website.locator("#form-error")).to_be_visible(timeout=25000)

        def post(e, values):
            return website.evaluate(
                "async ({key,data})=>{const r=await fetch('api/records/'+key,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams(data)});return {status:r.status,body:await r.json()}}",
                {"key": e["key"], "data": values},
            )

        def remove(e, identity):
            go(e)
            website.locator('[data-record-id="' + str(identity) + '"]').get_by_role(
                "button", name="Delete", exact=True
            ).click()
            expect(website.locator("#delete-dialog")).to_be_visible()
            website.get_by_role("button", name="Delete record", exact=True).click()
            expect(website.locator("#delete-dialog")).not_to_be_visible(timeout=25000)

        if name == "StudioBook":
            assert spec["theme"] == "teal" and child["layout"] == "calendar"
            sf = fields(root)
            af = fields(child)
            price = next(f for f in root["fields"] if f["type"] == "number")
            assert price["minimum"] == 0 and price["maximum"] == 5000
            ref = next(f for f in child["fields"] if f["type"] == "reference")
            day = next(f for f in child["fields"] if f["type"] == "date")
            time = next(f for f in child["fields"] if f.get("choices") == ["09:00", "10:00", "11:00"])
            status = next(
                f for f in child["fields"] if f.get("choices") == ["Booked", "Completed", "Cancelled"]
            )
            assert child["unique_together"] == [[ref["name"], day["name"], time["name"]]]
            assert (
                all(f["required"] for f in root["fields"] + child["fields"]) and not root["unique_together"]
            )
            values = {root["title_field"]: "Design Consultation", price["name"]: "150"}
            values.update(
                {f["name"]: "Prototype interface review" for f in root["fields"] if f["type"] == "longtext"}
            )
            new(root, values)
            assert state()["records"][root["key"]][0][price["name"]] == "150"
            appointment = {
                child["title_field"]: "Aster Demo",
                ref["name"]: "1",
                day["name"]: "2026-11-10",
                time["name"]: "09:00",
                status["name"]: "Booked",
            }
            new(child, appointment)
            new(child, {**appointment, child["title_field"]: "Conflicting appointment"}, success=False)
            expect(website.locator("#form-error")).to_contain_text("unique combination")
            website.locator("#cancel-editor").click()
            before = state()["records"]
            invalid = post(root, {"action": "create", **values, price["name"]: "5001"})
            assert invalid["status"] == 400 and state()["records"] == before
            invalid = post(child, {"action": "create", **appointment, ref["name"]: "999999"})
            assert invalid["status"] == 400 and state()["records"] == before
            cancelled = post(
                child, {"action": "update", "id": "1", **appointment, status["name"]: "Cancelled"}
            )
            assert cancelled["status"] == 200
            before = state()["records"]
            assert post(child, {"action": "create", **appointment})["status"] == 409
            assert state()["records"] == before
            assert post(root, {"action": "delete", "id": "1"})["status"] == 409
            website.reload()
            go(child)
            expect(website.locator('[data-record-id="1"]')).to_contain_text("Cancelled")
            filters = website.get_by_label("Filter records")
            filters.select_option(json.dumps([status["name"], "Booked"], separators=(",", ":")))
            expect(website.locator("[data-record-id]")).to_have_count(0)
            filters.select_option("")
            website.get_by_label("Search " + child["label"]).fill("Aster")
            expect(website.locator("[data-record-id]")).to_have_count(1)
            website.get_by_label("Search " + child["label"]).fill("")
            website.get_by_label("Sort records").select_option(day["name"] + ":asc")
            with website.expect_download() as exported:
                website.get_by_role("link", name="Export CSV").click()
            csv_path = out / (name + ".csv")
            exported.value.save_as(csv_path)
            csv_rows = list(csv.DictReader(io.StringIO(csv_path.read_text(encoding="utf-8-sig"))))
            assert csv_rows[0][child["title_field"]] == "Aster Demo"
            proof[name] = {
                "booking_unique_even_cancelled": True,
                "numeric_bound_validation": True,
                "foreign_key_validation": True,
                "referenced_deletion_blocked": True,
                "agenda_and_filter": True,
                "csv": True,
            }
        else:
            assert spec["theme"] == "violet" and child["layout"] == "board"
            assert all(not e["unique_together"] for e in entities)
            tf = fields(child)
            due = next(f for f in child["fields"] if f["type"] == "date")
            notes = next(f for f in child["fields"] if f["type"] == "longtext")
            assert not due["required"] and not notes["required"]
            new(
                root,
                {
                    root["title_field"]: "Orbit Lab",
                    next(
                        f["name"] for f in root["fields"] if f["type"] == "longtext"
                    ): "A focused local demo sprint",
                },
            )
            ref = next(f for f in child["fields"] if f["type"] == "reference")
            status = next(
                f for f in child["fields"] if f.get("choices") == ["Backlog", "In progress", "Done"]
            )
            priority = next(f for f in child["fields"] if f.get("choices") == ["Low", "Normal", "High"])
            task = {
                child["title_field"]: "Ship interface",
                ref["name"]: "1",
                status["name"]: "Backlog",
                priority["name"]: "Normal",
            }
            new(child, task)
            new(child, {**task, child["title_field"]: "Write acceptance tests", priority["name"]: "High"})
            assert len(state()["records"][child["key"]]) == 2
            website.get_by_label("Status for Ship interface").select_option("Done")
            expect(
                website.locator(".lane")
                .filter(has=website.locator("h2").filter(has_text="Done"))
                .locator(".card")
            ).to_have_count(1, timeout=25000)
            website.reload()
            go(child)
            expect(website.get_by_label("Status for Ship interface")).to_have_value("Done")
            assert state()["records"][child["key"]][0][due["name"]] == ""
            before = state()["records"]
            assert post(child, {"action": "create", **task, ref["name"]: "99999"})["status"] == 400
            assert state()["records"] == before
            remove(root, 1)
            expect(website.locator("#error")).to_contain_text("Delete related records first", timeout=25000)
            assert len(state()["records"][root["key"]]) == 1
            go(child)
            website.get_by_label("Filter records").select_option(
                json.dumps([priority["name"], "High"], separators=(",", ":"))
            )
            expect(website.locator("[data-record-id]")).to_have_count(1)
            website.get_by_label("Filter records").select_option("")
            row = website.locator('[data-record-id="2"]')
            row.get_by_role("button", name="Edit", exact=True).click()
            website.locator('#fields [name="' + child["title_field"] + '"]').fill(
                "Review acceptance evidence"
            )
            website.locator("#save").click()
            expect(website.locator("#editor")).not_to_be_visible(timeout=25000)
            expect(website.locator('[data-record-id="2"]')).to_contain_text("Review acceptance evidence")
            website.locator('[data-record-id="2"]').get_by_role("button", name="Delete", exact=True).click()
            website.get_by_role("button", name="Keep record", exact=True).click()
            assert len(state()["records"][child["key"]]) == 2
            remove(child, 2)
            expect(website.locator('[data-record-id="2"]')).to_have_count(0)
            website.reload()
            go(child)
            assert len(state()["records"][child["key"]]) == 1
            new(child, {**task, child["title_field"]: "Write handover notes"})
            assert [row["id"] for row in state()["records"][child["key"]]] == [1, 3]
            proof[name] = {
                "multiple_tasks_same_project_status": True,
                "optional_fields_empty": True,
                "status_transition_persistence": True,
                "foreign_key_validation": True,
                "referenced_deletion_blocked": True,
                "board_filter": True,
                "edit_form": True,
                "cancel_and_confirm_delete": True,
                "deleted_ids_not_reused": True,
            }

        website.screenshot(path=str(out / (name + "-desktop.png")), full_page=True)
        website.set_viewport_size({"width": 390, "height": 844})
        assert website.evaluate("document.documentElement.scrollWidth<=innerWidth")
        website.screenshot(path=str(out / (name + "-mobile.png")), full_page=True)
        website.locator('nav a[href="#home"]').click()
        expect(website.locator("h1")).to_have_text(spec["home_title"])
        website.screenshot(path=str(out / (name + "-home.png")), full_page=True)
        proof[name].update(
            {
                "responsive_no_overflow": True,
                "separate_origin_isolation": True,
                "exactly_three_agents": True,
                "approval_contract_cards": True,
                "zip_source_integrity": True,
                "actual_python_backend": True,
                "project_id": project,
                "run_id": snapshot["run_id"],
                "plan_version": snapshot["plan_version"],
            }
        )
        main.locator("#close-preview").click()
        expect(main.locator("#preview-frame")).not_to_be_visible()
        website.close()

    assert not errors, errors
    assert not remote, remote
    proof["javascript_errors"] = errors
    proof["external_requests"] = remote
    Path(".local/general-browser-evidence.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof, indent=2))
    browser.close()
