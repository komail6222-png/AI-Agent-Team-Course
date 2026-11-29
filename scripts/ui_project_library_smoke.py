"""Verify reversible organization of an idle project; never generates a plan or sends AI requests."""

from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import sync_playwright


def main():
    base = "http://127.0.0.1:8000"
    output = Path(".local/ui-library")
    output.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=base, timeout=15) as client:
        usage = client.get("/api/provider-status").raise_for_status().json()["live_attempts_used"]
        choices = client.get("/api/projects", params={"state": "completed"}).raise_for_status().json()
        if not choices:
            raise SystemExit("A completed project is required for this reversible UI check; none was created.")
        project = choices[0]
        project_id = project["id"]
        before = client.get(f"/api/projects/{project_id}").raise_for_status().json()
        name = "Library QA 100%_" + uuid4().hex[:8]
        errors = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 1080})
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(base, wait_until="networkidle")
                page.locator("#project-filter-state").select_option("completed")
                page.locator(f'#project-list button[data-project-id="{project_id}"]').click()
                # Match the selected project before mutating metadata.
                page.wait_for_function("id => current === id", arg=project_id)
                page.locator("#manage-project").click()
                page.locator("#manage-name").fill(name)
                page.locator("#save-project-name").click()
                page.locator("#project-title").get_by_text(name, exact=True).wait_for()
                page.locator("#project-search").fill(name)
                page.locator("#project-list button").get_by_text(name, exact=True).wait_for()
                page.wait_for_function("() => document.querySelectorAll('#project-list button').length === 1")
                assert page.locator("#project-list button").count() == 1
                page.locator("#manage-project").click()
                page.locator("#archive-project").click()
                page.locator("#project-kind").get_by_text("ARCHIVED", exact=False).wait_for()
                assert page.locator("#project-scope").input_value() == "archived"
                assert page.get_by_role("button", name="Send to Planning", exact=True).count() == 0
                with page.expect_download() as download:
                    page.locator("#download").click()
                download.value.save_as(str(output / "archived-project.zip"))
                page.screenshot(path=str(output / "desktop-archive.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                page.screenshot(path=str(output / "mobile-archive.png"), full_page=True)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                page.locator("#manage-project").click()
                page.locator("#archive-project").click()
                page.wait_for_function("() => !snapshot.archived")
                assert page.locator("#project-scope").input_value() == "workspace"
                browser.close()
            after = client.get(f"/api/projects/{project_id}").raise_for_status().json()
            assert after["plan_digest"] == before["plan_digest"] and after["files"] == before["files"]
            assert not errors, errors
        finally:
            current_name = client.get(f"/api/projects/{project_id}").raise_for_status().json()["display_name"]
            if current_name not in {before["display_name"], name}:
                raise SystemExit("The project name changed independently; the new user value was preserved.")
            client.post(f"/api/projects/{project_id}/organize", json={
                "display_name": before["display_name"], "archived": before["archived"],
            }).raise_for_status()
        assert client.get("/api/provider-status").raise_for_status().json()["live_attempts_used"] == usage
    print("Search, rename, archive, download, restore and mobile layout passed. Original metadata restored; zero AI calls.")


if __name__ == "__main__":
    main()
