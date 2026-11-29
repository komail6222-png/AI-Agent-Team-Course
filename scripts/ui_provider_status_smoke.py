"""Verify the actual paused UI, plus status failure handling. Never sends an AI request."""

import json
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright


def main():
    base = "http://127.0.0.1:8000"
    before = httpx.get(base + "/api/provider-status", timeout=15).raise_for_status().json()
    if before["state"] != "paused" or before["can_call"]:
        raise SystemExit("This check requires the live experiment to be paused; no mutation was attempted.")
    output = Path(".local/ui-provider-status")
    output.mkdir(parents=True, exist_ok=True)
    errors, mutations = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1080})
        page.on("pageerror", lambda error: errors.append(str(error)))

        def protect(route):
            if route.request.method != "GET":
                mutations.append(route.request.url)
                route.fulfill(status=403, json={"detail": "Regression test forbids mutations"})
            else:
                route.continue_()

        page.route("**/api/**", protect)
        page.goto(base, wait_until="networkidle")
        page.locator("#new-project").click()
        page.locator("#provider-status-title").get_by_text("Live AI paused", exact=True).wait_for()
        assert f"{before['live_attempts_used']} / {before['live_attempt_limit']}" in page.locator("#provider-status-usage").inner_text()
        page.locator("#idea").fill("This request must stay blocked while the experiment is paused.")
        page.locator("#create-button").click()
        page.locator("#error").get_by_text("paused", exact=False).wait_for()
        assert not mutations
        page.screenshot(path=str(output / "desktop-paused.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=str(output / "mobile-paused.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

        # Simulate a missing/down status endpoint: UI must block requests, never infer successful access.
        page.route("**/api/provider-status", lambda route: route.fulfill(
            status=503, json={"detail": "Status unavailable"},
        ))
        page.evaluate("providerStatus()")
        page.locator("#provider-status-title").get_by_text("AI status unavailable", exact=True).wait_for()
        page.locator("#create-button").click()
        page.locator("#error").get_by_text("AI status cannot be checked", exact=False).wait_for()
        assert not mutations
        browser.close()
    after = httpx.get(base + "/api/provider-status", timeout=15).raise_for_status().json()
    assert after["live_attempts_used"] == before["live_attempts_used"]
    assert not errors, errors
    print(json.dumps({"ui_paused": True, "unavailable_status_blocks_requests": True,
                      "mutations_sent": len(mutations), "paid_requests_sent": 0,
                      "mobile_overflow": False, "javascript_errors": errors}))


if __name__ == "__main__":
    main()
