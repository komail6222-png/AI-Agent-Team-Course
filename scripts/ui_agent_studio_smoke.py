"""Read-only desktop/mobile checks of skills and local AI status. No inference requests."""

import json
from pathlib import Path

from playwright.sync_api import sync_playwright, expect


def main():
    output = Path(".local/agent-studio-ui")
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        errors = []
        mutations = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: mutations.append(request.url) if request.method != "GET" else None)
        base = "http://127.0.0.1:8000"
        before = context.request.get(base + "/api/provider-status").json()["live_attempts_used"]
        page.goto(base)
        page.locator("#agent-studio-open").click()
        expect(page.locator(".agent-craft")).to_have_count(3, timeout=15000)
        expect(page.locator(".runtime-state")).to_be_visible()
        assert page.locator("#agent-studio-dialog").evaluate("e=>e.scrollWidth<=e.clientWidth+2")
        page.screenshot(path=str(output / "desktop.png"), full_page=True)
        page.keyboard.press("Escape")
        expect(page.locator("#agent-studio-dialog")).not_to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator("#language-toggle").click()
        page.locator("#agent-studio-open").click()
        expect(page.locator("#agent-studio-title")).to_have_text("فريقك، بمهارات واضحة")
        expect(page.locator(".agent-craft")).to_have_count(3)
        assert page.locator("#agent-studio-dialog").evaluate("e=>e.scrollWidth<=e.clientWidth+2")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+2")
        page.screenshot(path=str(output / "mobile-ar.png"), full_page=True)
        page.locator("#agent-studio-close").click()
        after = context.request.get(base + "/api/provider-status").json()["live_attempts_used"]
        assert before == after and not mutations and not errors, (mutations, errors)
        result = {"desktop_mobile": "passed", "arabic_rtl": "passed", "agent_count": 3,
                  "browser_errors": len(errors), "ai_attempts_consumed": after - before}
        (output / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result))
        browser.close()


if __name__ == "__main__":
    main()
