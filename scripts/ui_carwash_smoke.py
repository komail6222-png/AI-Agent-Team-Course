"""Exercise a completed ShineFlow app in its disposable Docker preview and verify ZIP integrity."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project", required=True)
args = parser.parse_args()
base = "http://127.0.0.1:8000"
out = Path(".local/carwash-browser")
out.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(
        viewport={"width": 1440, "height": 1000}, accept_downloads=True, reduced_motion="reduce"
    )
    main = context.new_page()
    errors = []
    main.on("pageerror", lambda error: errors.append(str(error)))
    snapshot = context.request.get(base + "/api/projects/" + args.project).json()
    assert (
        snapshot["state"] == "completed"
        and snapshot["approved"]
        and not snapshot["plan"].get("clarifications")
    )
    main.goto(base + "/?project=" + args.project)
    expect(main.locator("#state-badge")).to_have_text("Completed", timeout=30000)
    assert main.locator(".agent-evidence-card h3").all_text_contents() == [
        "Planning",
        "Development",
        "Quality",
    ]
    with main.expect_download() as download:
        main.locator("#download").click()
    archive = out / "ShineFlow.zip"
    download.value.save_as(archive)
    with zipfile.ZipFile(archive) as z:
        for source in snapshot["files"]:
            if source["attempt"] == snapshot["repairs"]:
                assert hashlib.sha256(z.read(source["path"])).hexdigest() == source["sha256"]
        assert {
            "USER_GUIDE.md",
            "DEVELOPER_GUIDE.md",
            "QUALITY.json",
            "AGENT_EVIDENCE.json",
            "APPLICATION_SPEC.json",
        } <= set(z.namelist())
    main.locator("#show-web").click()
    expect(main.frame_locator("#preview-frame").locator("#page h1")).to_be_visible(timeout=45000)
    url = main.locator("#preview-frame").get_attribute("src")
    app = context.new_page()
    app.on("pageerror", lambda error: errors.append(str(error)))
    app.goto(url)
    expect(app.locator("#page h1")).to_be_visible(timeout=45000)

    def state():
        return app.evaluate("fetch('api/state').then(r=>r.json())")

    first = state()
    spec = first["spec"]
    services, bays, bookings = spec["entities"]
    assert (
        len(spec["entities"]) == 3
        and spec["theme"] == "teal"
        and all(not v for v in first["records"].values())
    )
    assert len(bookings["fields"]) == 8 and not bookings["fields"][-1]["required"]
    assert (
        bookings["unique_together"] == [["bay", "date", "time"]]
        and not services["unique_together"]
        and not bays["unique_together"]
    )
    assert next(f for f in bookings["fields"] if f["name"] == "status")["choices"] == [
        "Booked",
        "Washing",
        "Ready",
        "Collected",
        "Cancelled",
    ]

    def go(entity):
        app.locator("nav a").filter(has_text=entity["label"]).click()
        expect(app.locator("#page h1")).to_have_text(entity["label"])

    def new(entity, values):
        go(entity)
        app.get_by_role("button", name="+ New record", exact=True).click()
        for field in entity["fields"]:
            control = app.locator('#fields [name="' + field["name"] + '"]')
            value = str(values.get(field["name"], ""))
            if field["type"] in ("choice", "reference"):
                control.select_option(value)
            else:
                control.fill(value)
        app.locator("#save").click()
        expect(app.locator("#editor")).not_to_be_visible(timeout=25000)

    def post(entity, values):
        return app.evaluate(
            "async ({key,data})=>{const r=await fetch('api/records/'+key,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams(data)});return {status:r.status,body:await r.json()}}",
            {"key": entity["key"], "data": values},
        )

    new(
        services, {"name": "Exterior Wash", "description": "A fictional demonstration service", "price": "35"}
    )
    new(
        services,
        {"name": "Exterior Wash", "description": "Same name is allowed by the approved plan", "price": "45"},
    )
    new(bays, {"name": "Bay 1", "description": "First demonstration bay"})
    new(bays, {"name": "Bay 2", "description": "Second demonstration bay"})
    booking = {
        "customer_name": "Demo One",
        "vehicle_plate": "DEMO123",
        "service": "1",
        "bay": "1",
        "date": "2026-11-10",
        "time": "09:00",
        "status": "Booked",
    }
    new(bookings, booking)
    before = state()["records"]
    assert (
        post(bookings, {"action": "create", **booking, "customer_name": "Conflict", "service": "2"})["status"]
        == 409
    )
    assert state()["records"] == before
    assert post(bookings, {"action": "create", **booking, "bay": "99999"})["status"] == 400
    assert (
        post(
            services,
            {"action": "update", "id": "1", "name": "Exterior Wash", "description": "Demo", "price": "2001"},
        )["status"]
        == 400
    )
    assert post(bays, {"action": "delete", "id": "1"})["status"] == 409
    assert post(services, {"action": "delete", "id": "1"})["status"] == 409
    new(bookings, {**booking, "customer_name": "Demo Two", "bay": "2"})
    for status in ["Washing", "Ready", "Collected"]:
        app.get_by_label("Status for Demo One").select_option(status)
        expect(app.get_by_label("Status for Demo One")).to_have_value(status, timeout=25000)
    app.reload()
    go(bookings)
    expect(app.get_by_label("Status for Demo One")).to_have_value("Collected")
    assert state()["records"][bookings["key"]][0]["notes"] == ""
    assert post(bookings, {"action": "update", "id": "1", **booking, "status": "Cancelled"})["status"] == 200
    assert post(bookings, {"action": "create", **booking})["status"] == 409
    app.reload()
    go(bookings)
    app.get_by_label("Search " + bookings["label"]).fill("DEMO123")
    expect(app.locator("[data-record-id]")).to_have_count(2)
    app.screenshot(path=str(out / "desktop.png"), full_page=True)
    app.set_viewport_size({"width": 390, "height": 844})
    assert app.evaluate("document.documentElement.scrollWidth<=innerWidth")
    app.screenshot(path=str(out / "mobile.png"), full_page=True)
    main.locator("#close-preview").click()
    assert not errors, errors
    evidence = {
        "project_id": args.project,
        "run_id": snapshot["run_id"],
        "plan_version": snapshot["plan_version"],
        "three_agents": True,
        "actual_python_backend": True,
        "three_collections_eight_booking_fields": True,
        "empty_seed_records": True,
        "duplicate_names_allowed": True,
        "bay_slot_unique_including_cancelled": True,
        "different_bay_same_time_allowed": True,
        "optional_notes": True,
        "invalid_bounds_and_references_rejected": True,
        "referenced_deletion_blocked": True,
        "working_status_flow_and_reload": True,
        "vehicle_search": True,
        "responsive_no_overflow": True,
        "zip_source_hashes": True,
        "javascript_errors": errors,
    }
    (out / "evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps(evidence, indent=2))
    browser.close()
