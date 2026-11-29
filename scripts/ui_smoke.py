"""Exercise the actual UI and capture desktop/mobile evidence on the local application."""

import json
from pathlib import Path
from playwright.sync_api import sync_playwright

output = Path(".local/ui")
output.mkdir(parents=True, exist_ok=True)
errors = []
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1080})
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("http://127.0.0.1:8000", wait_until="networkidle")
    page.get_by_text("Deterministic mock", exact=True).wait_for()
    page.screenshot(path=str(output / "desktop-start.png"), full_page=True)
    page.locator("#idea").fill("A task tracker for our university team: add and list tasks.")
    page.locator("#kind").select_option("web")
    page.locator("#create-button").click()
    page.locator("#approve-requirements").wait_for(timeout=30000)
    assert page.get_by_role("button", name="Approve this plan", exact=True).is_disabled()
    page.screenshot(path=str(output / "desktop-plan.png"), full_page=True)
    page.locator("#approve-requirements").check()
    page.locator("#approve-design").check()
    page.get_by_role("button", name="Approve this plan", exact=True).click()
    page.get_by_role("button", name="Start development", exact=False).click()
    page.locator("#state-badge").get_by_text("Completed", exact=True).wait_for(timeout=120000)
    page.get_by_role("tab", name="Quality results", exact=True).click()
    assert page.locator("#quality-content").get_by_text("PASSED", exact=True).count() == 1
    page.screenshot(path=str(output / "desktop-quality.png"), full_page=True)
    page.get_by_role("tab", name="Generated files", exact=True).click()
    page.get_by_role("button", name="app.py", exact=True).click()
    page.locator("#file-content").get_by_text("import html", exact=False).wait_for()
    with page.expect_download() as download:
        page.locator("#download").click()
    download.value.save_as(str(output / "ui-project.zip"))
    page.set_viewport_size({"width": 390, "height": 844})
    page.screenshot(path=str(output / "mobile-files.png"), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile page overflow"
    page.locator("#new-project").click()
    page.screenshot(path=str(output / "mobile-start.png"), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile start overflow"
    browser.close()
assert not errors, errors
evidence = {
    "browser": "Chromium",
    "desktop": "1440x1080",
    "mobile": "390x844",
    "javascript_errors": errors,
    "verified": [
        "creation",
        "plan review",
        "explicit approval",
        "Docker-passed build",
        "quality display",
        "file preview",
        "ZIP download",
        "mobile no horizontal overflow",
    ],
}
Path("docs/evidence").mkdir(parents=True, exist_ok=True)
Path("docs/evidence/ui.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
print(
    "Browser journey passed; desktop/mobile screenshots are in .local/ui; evidence in docs/evidence/ui.json."
)
