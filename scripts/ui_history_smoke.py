"""Verify version browsing and draft retention with mock AI and real local Docker."""

import io
from pathlib import Path
import zipfile

import httpx
from playwright.sync_api import sync_playwright


def main():
    base = "http://127.0.0.1:8000"
    meta = httpx.get(base + "/api/meta", timeout=30).raise_for_status().json()
    if meta["provider"] != "mock" or not meta["sandbox_ready"]:
        raise SystemExit("This check requires mock mode and a ready Docker sandbox; no project created.")
    output = Path(".local/ui-history")
    output.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1080})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base, wait_until="networkidle")
        page.locator("#new-project").click()
        page.locator("#idea").fill("A CLI task tracker to verify preserved project versions.")
        page.locator("#kind").select_option("cli")
        page.locator("#create-button").click()
        page.locator("#approve-requirements").wait_for(timeout=30000)
        page.locator("#approve-requirements").check()
        page.locator("#approve-design").check()
        page.locator(".revision summary").click()
        feedback = "Keep the original results and clarify the revised requirements."
        page.get_by_label("Plan revision feedback").fill(feedback)
        page.evaluate("refresh(true)")
        assert page.locator("#approve-requirements").is_checked()
        assert page.locator("#approve-design").is_checked()
        assert page.get_by_label("Plan revision feedback").input_value() == feedback
        page.get_by_role("button", name="Approve this plan", exact=True).click()
        page.get_by_role("button", name="Start development", exact=False).click()
        page.locator("#state-badge").get_by_text("Completed", exact=True).wait_for(timeout=120000)
        first_run = page.locator("#run-version").input_value()
        page.locator(".revision summary").click()
        assert page.get_by_label("Plan revision feedback").input_value() == feedback
        page.get_by_role("button", name="Send to Planning", exact=True).click()
        page.locator("#approve-requirements").wait_for(timeout=30000)
        assert page.locator("#project-kind").inner_text().endswith("PLAN V2")
        assert not page.locator("#approve-requirements").is_checked()
        assert page.get_by_label("Plan revision feedback").input_value() == ""
        page.locator("#run-version").select_option(first_run)
        page.locator("#history-note").wait_for(state="visible")
        assert page.locator("#project-kind").inner_text().endswith("PLAN V1")
        assert page.locator("#approve-requirements").count() == 0
        assert page.get_by_role("button", name="Send to Planning", exact=True).count() == 0
        page.get_by_role("tab", name="Quality results", exact=True).click()
        assert page.locator("#quality-content").get_by_text("PASSED", exact=True).count() == 1
        page.get_by_role("tab", name="Generated files", exact=True).click()
        page.get_by_role("button", name="app.py", exact=True).click()
        page.wait_for_function("() => document.querySelector('#file-content').textContent.includes('import')")
        with page.expect_download() as download:
            page.locator("#download").click()
        archive_path = output / "previous-version.zip"
        download.value.save_as(str(archive_path))
        with zipfile.ZipFile(io.BytesIO(archive_path.read_bytes())) as archive:
            assert {"app.py", "USER_GUIDE.md", "DEVELOPER_GUIDE.md"} <= set(archive.namelist())
        page.screenshot(path=str(output / "desktop-history.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=str(output / "mobile-history.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.locator("#current-version").click()
        page.get_by_role("tab", name="Plan & approval", exact=True).click()
        page.locator("#approve-requirements").wait_for()
        assert page.locator("#project-kind").inner_text().endswith("PLAN V2")
        assert not page.locator("#history-note").is_visible()
        browser.close()
    assert not errors, errors
    print("History, prior ZIP, read-only controls, draft retention and mobile layout passed. Mock AI; real Docker.")


if __name__ == "__main__":
    main()
