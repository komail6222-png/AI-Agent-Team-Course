"""Read-only desktop/mobile UX checks; no AI requests or project mutations."""

import argparse
from pathlib import Path
import json
import re
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project", required=True, help="An existing completed StudyBoard project ID")
args = parser.parse_args()
out = Path(".local/ui-redesign")
out.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(
        viewport={"width": 1440, "height": 1000}, permissions=["clipboard-read", "clipboard-write"]
    )
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:8000")
    expect(page.locator("#provider-badge")).to_contain_text("Local", timeout=30000)
    page.locator("#new-project").click()
    expect(page.locator("#welcome")).to_be_visible()
    page.locator("#idea-examples summary").click()
    page.locator("#web-sample").click()
    expect(page.locator("#idea")).to_have_value(re.compile("StudyBoard"), timeout=10000)
    assert "StudyBoard" in page.locator("#idea").input_value()
    assert page.locator("#kind").input_value() == "web"
    assert "Guided web mode" in page.locator("#mode-explanation").inner_text()
    assert not page.locator("#system-details").is_visible()
    page.screenshot(path=str(out / "desktop-start.png"), full_page=True)
    page.goto("http://127.0.0.1:8000/?project=" + args.project)
    expect(page.locator("#state-badge")).to_have_text("Completed", timeout=30000)
    assert page.locator(".agent-evidence-card h3").all_text_contents() == [
        "Planning",
        "Development",
        "Quality",
    ]
    expect(page.locator("#next-step-title")).to_have_text("Your prototype is ready")
    page.locator("#next-step-action").click()
    expect(page.locator("#panel-preview")).to_be_visible()
    expect(page.locator("#preview-frame")).to_be_visible(timeout=30000)
    page.locator("#close-preview").click()
    page.locator("[data-tab=plan]").click()
    page.locator("[data-tab=plan]").focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator("[data-tab=files]")).to_be_focused()
    page.get_by_role("button", name="USER_GUIDE.md", exact=True).click()
    expect(page.locator("#file-content")).to_contain_text("no separate image download")
    page.locator("#copy-file").click()
    expect(page.locator("#toast")).to_have_text("File copied to clipboard.")
    assert page.evaluate("navigator.clipboard.readText()").startswith("# StudyBoard")
    page.locator("[data-tab=quality]").click()
    expect(page.locator("#quality-content")).to_contain_text("8 acceptance checks")
    page.screenshot(path=str(out / "desktop-project.png"), full_page=True)
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator("#toggle-sidebar").click()
    expect(page.locator("#project-search")).to_be_focused()
    assert page.locator("#toggle-sidebar").get_attribute("aria-expanded") == "true"
    page.screenshot(path=str(out / "mobile-library.png"))
    page.keyboard.press("Escape")
    expect(page.locator("#toggle-sidebar")).to_be_focused()
    assert not page.locator("#sidebar-overlay").is_visible()
    page.locator("#system-toggle").click()
    expect(page.locator("#provider-status-title")).to_contain_text("Local AI")
    page.locator("#system-toggle").click()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.screenshot(path=str(out / "mobile-project.png"), full_page=True)
    page.locator("#toggle-sidebar").click()
    page.locator("#new-project").click()
    expect(page.locator("#idea")).to_be_focused()
    assert not page.locator("#sidebar-overlay").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.screenshot(path=str(out / "mobile-start.png"), full_page=True)
    assert not errors, errors
    Path(".local/ui-redesign-result.json").write_text(
        json.dumps(
            {
                "desktop": "1440x1000",
                "mobile": "390x844",
                "verified": [
                    "sample without AI request",
                    "next step",
                    "three agents",
                    "keyboard tabs",
                    "latest guides",
                    "clipboard",
                    "quality evidence",
                    "mobile drawer",
                    "Escape focus restoration",
                    "mobile no overflow",
                ],
                "javascript_errors": errors,
            },
            indent=2,
        )
    )
    print("Workspace UI review passed: desktop/mobile, navigation, tabs, files, clipboard and evidence.")
    browser.close()
