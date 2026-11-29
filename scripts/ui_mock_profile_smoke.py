"""Browser-only mock-mode UI regression; intercepted requests never create real projects or call AI."""

import json
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    errors = []
    submissions = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def metadata(route):
        original = route.fetch().json()
        original["provider"] = "mock"
        route.fulfill(json=original)

    def projects(route):
        if route.request.method == "POST":
            submissions.append(route.request.post_data_json)
            route.fulfill(status=409, json={"detail": "Browser fixture: no project created"})
        else:
            route.fulfill(json=[])

    page.route("**/api/meta", metadata)
    page.route("**/api/projects", projects)
    page.goto("http://127.0.0.1:8000")
    expect(page.locator("#provider-badge")).to_have_text("Deterministic mock")
    for _ in range(2):
        expect(page.locator("#web-profile")).to_have_value("collection")
        assert page.locator("#web-profile option[value=application]").evaluate("(option)=>option.disabled"), (
            page.locator("#web-profile").evaluate("(el)=>el.outerHTML")
        )
        assert page.locator("#web-profile option[value=storefront]").evaluate("(option)=>option.disabled")
        expect(page.locator("#mode-explanation")).to_contain_text("fixed task-tracker")
        page.locator("#new-project").click()
    page.locator("#idea").fill("Build a local task tracker example")
    page.locator("#create-button").click()
    expect(page.locator("#error")).to_contain_text("Browser fixture")
    assert len(submissions) == 1 and submissions[0]["web_profile"] == "collection"
    assert not errors, errors
    proof = {
        "mock_default_collection": True,
        "new_project_preserves_mock_profile": True,
        "unsupported_options_disabled": True,
        "form_payload_collection": True,
        "actual_backend_mutations": 0,
        "model_calls": 0,
        "javascript_errors": errors,
    }
    Path(".local/mock-profile-evidence.json").write_text(json.dumps(proof, indent=2))
    print(json.dumps(proof))
    browser.close()
