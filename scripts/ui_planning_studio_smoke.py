"""Verify bilingual UI, version comparison and intercepted revision submission without model calls."""

import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project", required=True)
args = parser.parse_args()
out = Path(".local/planning-studio")
out.mkdir(parents=True, exist_ok=True)
base = "http://127.0.0.1:8000"
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1440, "height": 1000}, reduced_motion="reduce")
    page = context.new_page()
    errors = []
    requests = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    before = context.request.get(base + "/api/provider-status").json()["live_attempts_used"]

    def revision(route):
        requests.append(route.request.post_data_json)
        route.fulfill(status=409, json={"detail": "Browser fixture: no actual plan revision"})

    page.route("**/api/projects/*/revise", revision)
    page.goto(base)
    expect(page.locator("#language-toggle")).to_be_visible()
    page.locator("#language-toggle").click()
    expect(page.locator("html")).to_have_attribute("dir", "rtl")
    expect(page.locator("html")).to_have_attribute("lang", "ar")
    expect(page.locator("#create-button")).to_contain_text("إنشاء المشروع")
    page.locator("#idea").fill("ابن تطبيقًا محليًا لتنظيم مواعيد مغسلة سيارات")
    original = page.locator("#idea").input_value()
    page.reload()
    expect(page.locator("html")).to_have_attribute("dir", "rtl")
    expect(page.locator("#idea")).to_have_value(original)
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(out / "arabic-desktop.png"), full_page=True)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.locator("#toggle-sidebar").click()
    expect(page.locator("#project-search")).to_be_focused()
    assert page.locator("#project-library").evaluate("(el)=>el.getBoundingClientRect().right") <= 390
    page.keyboard.press("Escape")
    page.screenshot(path=str(out / "arabic-mobile.png"), full_page=True)
    page.set_viewport_size({"width": 1440, "height": 1000})
    snapshot = context.request.get(base + "/api/projects/" + args.project).json()
    page.goto(base + "/?project=" + args.project)
    expect(page.locator("#planning-conversation")).to_be_visible(timeout=30000)
    expect(page.locator("#planning-conversation h2")).to_have_text("تحدث مع التخطيط")
    assert page.locator("#project-title").inner_text() == snapshot["plan"]["title"]
    requirement = page.locator(".requirement").first.inner_text()
    page.locator("#version-comparison summary").click()
    page.locator("#compare-versions").click()
    expect(page.locator("#compare-results")).to_contain_text("التصميم", timeout=30000)
    page.locator("#planning-message").fill("حافظ على الحقول السابقة ووضح قواعد منع حجز الموعد نفسه")
    page.locator("#send-planning-message").click()
    expect(page.locator("#planning-message-status")).to_contain_text("Browser fixture")
    assert len(requests) == 1 and requests[0]["version"] == snapshot["plan_version"]
    assert requests[0]["feedback"].startswith("حافظ")
    after_snapshot = context.request.get(base + "/api/projects/" + args.project).json()
    assert (
        after_snapshot["plan_digest"] == snapshot["plan_digest"]
        and after_snapshot["run_id"] == snapshot["run_id"]
    )
    page.locator("#language-toggle").click()
    expect(page.locator("html")).to_have_attribute("dir", "ltr")
    expect(page.locator("#planning-conversation h2")).to_have_text("Talk to Planning")
    assert page.locator(".requirement").first.inner_text() == requirement
    page.screenshot(path=str(out / "conversation-comparison.png"), full_page=True)
    after = context.request.get(base + "/api/provider-status").json()["live_attempts_used"]
    assert before == after and not errors, errors
    result = {
        "arabic_english_toggle": True,
        "rtl_mobile_no_overflow": True,
        "language_persisted": True,
        "draft_text_preserved": True,
        "approved_artifact_text_not_translated": True,
        "version_compare_read_only": True,
        "conversation_post_version_bound": True,
        "revision_intercepted": True,
        "model_calls": 0,
        "javascript_errors": errors,
    }
    (out / "evidence.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    browser.close()
