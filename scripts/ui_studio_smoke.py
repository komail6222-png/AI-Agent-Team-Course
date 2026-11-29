"""Exercise friendly workspace tools and a real preview; intercept creation to send no AI request."""

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project", required=True, help="An existing completed interactive web project")
args = parser.parse_args()
out = Path(".local/studio-ui")
out.mkdir(parents=True, exist_ok=True)
base = "http://127.0.0.1:8000"
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1440, "height": 1100}, accept_downloads=True)
    page = context.new_page()
    errors, submissions, previews = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    before = context.request.get(base + "/api/provider-status").json()["live_attempts_used"]

    def creation(route):
        if route.request.method == "POST":
            submissions.append(route.request.post_data_json)
            route.fulfill(status=409, json={"detail": "UI verification: no real project was created"})
        else:
            route.continue_()

    page.route("**/api/projects", creation)
    page.on(
        "request",
        lambda request: (
            previews.append(request.url)
            if request.method == "POST" and request.url.endswith("/preview")
            else None
        ),
    )
    page.goto(base)
    expect(page.locator("#provider-badge")).to_contain_text("Local", timeout=30000)
    page.locator("#new-project").click()
    expect(page.locator(".idea-example")).to_have_count(5)
    page.locator("#idea-examples summary").click()
    page.locator("#car-wash-sample").click()
    expect(page.locator("#toast")).to_be_visible()
    expect(page.locator("#idea")).to_have_value(re.compile("Build ShineFlow"))
    expect(page.locator("#car-wash-sample")).to_have_attribute("aria-pressed", "true")
    assert "bay+date+time" in page.locator("#idea").input_value()
    assert not submissions
    car_wash = page.locator("#idea").input_value()
    page.reload()
    expect(page.locator("#idea")).to_have_value(car_wash)
    expect(page.locator("#web-profile")).to_have_value("application")
    expect(page.locator("#draft-status")).to_contain_text("saved draft")
    page.locator("#clear-brief").click()
    expect(page.locator("#idea")).to_have_value("")
    assert page.evaluate("localStorage.getItem('agent-team-brief-v1')") is None
    page.locator("#brief-composer summary").click()
    page.locator("#compose-brief").click()
    expect(page.locator("#brief-compose-error")).to_be_visible()
    for identity, value in {
        "brief-name": "FreshFlow",
        "brief-users": "the car-wash receptionist",
        "brief-pages": "Services, Wash Bays and Bookings",
        "brief-rules": "Create appointments and track cars. Reject duplicate bay/date/time bookings.",
    }.items():
        page.locator("#" + identity).fill(value)
    page.locator("#compose-brief").click()
    expect(page.locator("#idea")).to_have_value(re.compile("Build FreshFlow"))
    assert not submissions
    page.locator("#idea").press("Control+Enter")
    expect(page.locator("#error")).to_contain_text("UI verification")
    assert len(submissions) == 1 and submissions[0]["web_profile"] == "application"
    assert "the car-wash receptionist" in submissions[0]["idea"]
    page.locator("#idea-examples summary").click()
    page.locator("#car-wash-sample").click()
    expect(page.locator("#idea")).to_have_value(car_wash)
    expect(page.locator("#toast")).to_be_visible()
    expect(page.locator("#toast")).to_be_hidden(timeout=7000)
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(out / "desktop-start.png"), full_page=True, animations="disabled")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(out / "mobile-start.png"), full_page=True, animations="disabled")
    page.locator("#idea-form").screenshot(path=str(out / "mobile-brief.png"), animations="disabled")
    page.locator("#toggle-sidebar").click()
    expect(page.locator("#project-search")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("#toggle-sidebar")).to_be_focused()
    page.set_viewport_size({"width": 1440, "height": 1100})
    page.goto(base + "/?project=" + args.project)
    expect(page.locator("#state-badge")).to_have_text("Completed", timeout=30000)
    assert page.locator(".agent-evidence-card h3").all_text_contents() == [
        "Planning",
        "Development",
        "Quality",
    ]
    page.locator("#show-web").click()
    iframe = page.locator("#preview-frame")
    expect(page.frame_locator("#preview-frame").locator("#brand")).to_be_visible(timeout=45000)
    expect(page.frame_locator("#preview-frame").locator("#page h1")).to_be_visible(timeout=45000)
    url = iframe.get_attribute("src")
    page.locator("#preview-mobile").click()
    expect(page.locator("#preview-mobile")).to_have_attribute("aria-pressed", "true")
    expect(iframe).to_have_css("width", "390px")
    assert iframe.evaluate("el => el.getBoundingClientRect().width") <= 390
    assert iframe.get_attribute("src") == url and len(previews) == 1
    assert set(iframe.get_attribute("sandbox").split()) == {
        "allow-forms",
        "allow-same-origin",
        "allow-downloads",
        "allow-scripts",
    }
    page.screenshot(path=str(out / "mobile-viewport-desktop.png"), full_page=True)
    page.locator("#preview-desktop").click()
    assert iframe.get_attribute("src") == url and len(previews) == 1
    page.locator("#close-preview").click()
    expect(page.locator(".preview-devices")).to_be_hidden()
    after = context.request.get(base + "/api/provider-status").json()["live_attempts_used"]
    assert before == after, "UI helpers must not send model requests"
    assert not errors, errors
    proof = {
        "sample_cards": 5,
        "car_wash_sample": True,
        "brief_helper": True,
        "draft_restore_clear": True,
        "keyboard_submission_intercepted": True,
        "mobile_no_overflow": True,
        "mobile_drawer_focus": True,
        "preview_viewports_same_session": True,
        "preview_sandbox_preserved": True,
        "exactly_three_agents": True,
        "model_calls": 0,
        "project_creations": 0,
        "actual_isolated_preview": True,
        "javascript_errors": errors,
    }
    (out / "evidence.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof, indent=2))
    browser.close()
