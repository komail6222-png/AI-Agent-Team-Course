"""Exercise reviewed presentation variants in actual network-free Docker previews on port 8002.

Run while the workspace is stopped, to retain the dedicated approved preview origin.
This uses fixed controller test fixtures, not AI responses or the main database.
"""

import json
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

from app.artifacts import ArtifactStore, validate_code
from app.config import Settings
from app.db import uid
from app.preview import PreviewManager
from app.preview_gateway import PreviewGateway, ORIGIN
from app.runtime import RuntimeKeeper
from app.web_application import ApplicationSpec, compile_application


def main():
    output = Path(".local/presentation-browser")
    output.mkdir(exist_ok=True)
    settings = Settings()
    keeper = RuntimeKeeper(settings)
    manager = PreviewManager(settings)
    gateway = PreviewGateway(manager)
    keeper.start()
    results = []
    try:
        ready, message = manager.sandbox.readiness()
        assert ready, message
        gateway.start()
        assert gateway.ready, "Stop the workspace first; the preview port is already occupied."
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            errors, remote = [], []
            context.on("page", lambda page: page.on("pageerror", lambda error: errors.append(str(error))))
            context.on("request", lambda request: remote.append(request.url)
                       if request.url.startswith(("http:", "https:")) and not request.url.startswith(ORIGIN + "/") else None)
            for style, title, collection in [("editorial", "ShelfSpace", "Books"), ("service", "WashPilot", "Wash services")]:
                spec = ApplicationSpec.model_validate({
                    "title": title, "home_title": "A place for your next chapter" if style == "editorial" else "Every visit, well organized",
                    "tagline": "Discover and manage a considered reading collection." if style == "editorial" else "A clear service catalogue for a small car-wash team.",
                    "theme": "slate" if style == "editorial" else "teal", "requirement_ids": ["REQ-01"],
                    "presentation": {"style": style, "typography": "serif" if style == "editorial" else "humanist",
                                     "rationale": "Readable browsing for a library." if style == "editorial" else "Clear operations and welcoming service details."},
                    "entities": [{"key": "catalogue", "label": collection, "description": "Manage your collection with clear details and useful search.",
                                  "title_field": "name", "layout": "cards" if style == "editorial" else "table",
                                  "fields": [{"name": "name", "label": "Book title" if style == "editorial" else "Service name"},
                                             {"name": "details", "label": "Author" if style == "editorial" else "Service details", "type": "text"}]}]})
                plan = {"kind": "web", "design": "Reviewed local runtime with a domain-specific presentation.", "assumptions": [],
                        "requirements": [{"id": "REQ-01", "description": "Manage catalogue records", "acceptance": "CRUD persists and CSV contains saved data"}]}
                code = compile_application(spec, plan)
                validate_code(code, {"REQ-01"})
                store = ArtifactStore(output / "artifacts")
                run_id = uid()
                records = store.write(run_id, 0, code.files)
                manifest = {record["path"]: record["sha256"] for record in records}
                key = manager.create(store.directory(run_id, 0), True, manifest)
                page = context.new_page()
                url = f"{ORIGIN}/sessions/{key}/view/"
                response = page.goto(url, timeout=60000)
                assert "connect-src 'self'" in response.headers["content-security-policy"]
                expect(page.locator("#brand")).to_have_text(title, timeout=60000)
                font = page.evaluate("getComputedStyle(document.body).fontFamily")
                assert ("Georgia" if style == "editorial" else "Segoe UI") in font
                page.screenshot(path=str(output / (style + "-home.png")), full_page=True)
                page.locator('nav a[href="#catalogue"]').click()
                page.get_by_role("button", name="+ New record", exact=True).click()
                fields = page.locator("#fields input")
                fields.nth(0).fill("The next chapter" if style == "editorial" else "Premium wash")
                fields.nth(1).fill("Team library" if style == "editorial" else "Inside and outside cleaning")
                page.locator("#save").click()
                expect(page.locator("#editor")).not_to_be_visible(timeout=60000)
                expect(page.locator("#page")).to_contain_text("The next chapter" if style == "editorial" else "Premium wash")
                page.reload(timeout=60000)
                expect(page.locator("#page")).to_contain_text("The next chapter" if style == "editorial" else "Premium wash", timeout=60000)
                with page.expect_download() as download:
                    page.get_by_role("link", name="Export CSV").click()
                path = output / (style + ".csv")
                download.value.save_as(path)
                assert ("The next chapter" if style == "editorial" else "Premium wash") in path.read_text(encoding="utf-8-sig")
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+2")
                page.screenshot(path=str(output / (style + "-mobile.png")), full_page=True)
                page.close()
                manager.close(key)
                results.append({"style": style, "crud_reload_csv_mobile": "passed", "actual_backend": "isolated Docker"})
            assert not errors and not remote, (errors, remote)
            browser.close()
        report = {"cases": results, "browser_errors": len(errors), "external_requests": len(remote),
                  "ai_requests": 0, "fixture_note": "Fixed controller fixtures; not live-model outputs or main database projects."}
        (output / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))
    finally:
        gateway.close()
        keeper.close()


if __name__ == "__main__":
    main()
