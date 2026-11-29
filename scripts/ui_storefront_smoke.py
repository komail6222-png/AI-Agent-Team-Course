"""Verify an existing storefront in a temporary isolated session; no model calls or real payment."""

import argparse
from pathlib import Path
import json
import zipfile
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project", required=True, help="Existing completed storefront project ID")
project = parser.parse_args().project
out = Path(".local/storefront-browser")
out.mkdir(exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1080}, accept_downloads=True)
    errors = []
    remote = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "request",
        lambda r: (
            remote.append(r.url)
            if r.url.startswith(("http:", "https:"))
            and not r.url.startswith(("http://127.0.0.1:8000/", "http://127.0.0.1:8002/"))
            else None
        ),
    )
    page.goto("http://127.0.0.1:8000/?project=" + project)
    expect(page.locator("#state-badge")).to_have_text("Completed", timeout=30000)
    assert page.locator(".agent-evidence-card h3").all_text_contents() == [
        "Planning",
        "Development",
        "Quality",
    ]
    page.locator("#show-web").click()
    expect(page.locator("#preview-frame")).to_be_visible()
    frame = page.frame_locator("#preview-frame")
    expect(frame.locator(".game-card").first).to_be_visible(timeout=40000)
    url = page.locator("#preview-frame").get_attribute("src")
    real = next(f for f in page.frames if f.url.startswith("http://127.0.0.1:8002/"))
    assert (
        real.evaluate("(()=>{try{return parent.document.title}catch(e){return e.name}})()") == "SecurityError"
    )
    assert (
        real.evaluate("fetch('http://127.0.0.1:8000/api/projects').then(()=>false).catch(()=>true)") is True
    )
    expect(page.locator("#preview-new-tab")).to_be_visible()
    store_page = browser.new_page(viewport={"width": 1440, "height": 1080})
    store_page.goto(url)
    expect(store_page.locator(".game-card").first).to_be_visible(timeout=30000)
    frame = store_page
    real = store_page
    state = page.request.get(url + "api/state").json()
    product = next(p for p in state["products"] if p["stock"] >= 2)
    original_stock = product["stock"]
    identity = product["id"]
    expect(frame.locator(".game-card")).to_have_count(len(state["products"]))
    for cover in real.locator(".cover-button img").all():
        cover.scroll_into_view_if_needed()
        assert cover.evaluate("(img)=>img.decode().then(()=>img.naturalWidth>0).catch(()=>false)")
    frame.locator("#search").fill(product["title"])
    expect(frame.locator(".game-card")).to_have_count(1)
    frame.locator("#reset").click()
    frame.locator("#platform").select_option(product["platform"])
    expect(frame.locator(".game-card")).to_have_count(
        sum(p["platform"] == product["platform"] for p in state["products"])
    )
    frame.locator("#reset").click()
    frame.locator("#sort").select_option("price-low")
    ids = frame.locator(".game-card").evaluate_all("(cards)=>cards.map(c=>c.dataset.id)")
    prices = {p["id"]: p["price_cents"] for p in state["products"]}
    assert [prices[i] for i in ids] == sorted(prices.values())
    card = frame.locator('.game-card[data-id="' + identity + '"]')
    card.locator(".cover-button").click()
    expect(frame.locator("#details")).to_be_visible()
    expect(frame.locator("#detail-title")).to_have_text(product["title"])
    frame.locator("#details-close").click()
    card.locator(".heart").click()
    expect(frame.locator("#fav-count")).to_have_text("1", timeout=30000)
    frame.locator("[data-view=favourites]").click()
    expect(frame.locator(".game-card")).to_have_count(1)
    frame.locator("[data-view=catalogue]").click()
    card.locator(".add-button").click()
    expect(frame.locator("#cart-count")).to_have_text("1", timeout=30000)
    real.goto(url)
    expect(frame.locator("#cart-count")).to_have_text("1", timeout=30000)
    expect(frame.locator("#fav-count")).to_have_text("1")
    frame.locator("#cart-open").click()
    frame.get_by_role("button", name="Increase " + product["title"], exact=True).click()
    expect(frame.locator("#cart-count")).to_have_text("2", timeout=30000)
    after = page.request.get(url + "api/state").json()
    assert after["total_cents"] == product["price_cents"] * 2
    frame.locator("#customer").fill("University demo customer")
    frame.locator("#checkout-button").click()
    expect(frame.locator("#order-section")).to_be_visible(timeout=30000)
    expect(frame.locator(".order")).to_have_count(1)
    expect(frame.locator("#cart-count")).to_have_text("0")
    expect(frame.locator(".order")).to_contain_text("No payment taken")
    final = page.request.get(url + "api/state").json()
    assert final["orders"][0]["total_cents"] == product["price_cents"] * 2
    assert next(p for p in final["products"] if p["id"] == identity)["stock"] == original_stock - 2
    real.goto(url)
    expect(frame.locator(".game-card").first).to_be_visible(timeout=30000)
    frame.locator("[data-view=orders]").click()
    expect(frame.locator(".order")).to_have_count(1)
    frame.locator("[data-view=catalogue]").click()
    direct = store_page
    expect(direct.locator(".game-card").first).to_be_visible(timeout=30000)
    for cover in direct.locator(".cover-button img").all():
        cover.scroll_into_view_if_needed()
        assert cover.evaluate("(img)=>img.decode().then(()=>img.naturalWidth>0).catch(()=>false)")
    direct.screenshot(path=str(out / "storefront-desktop.png"), full_page=True)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert real.evaluate("document.documentElement.scrollWidth<=innerWidth")
    direct.set_viewport_size({"width": 390, "height": 844})
    assert direct.evaluate("document.documentElement.scrollWidth<=innerWidth")
    direct.screenshot(path=str(out / "storefront-mobile.png"), full_page=True)
    direct.close()
    page.set_viewport_size({"width": 1440, "height": 1080})
    with page.expect_download() as event:
        page.locator("#download").click()
    event.value.save_as(str(out / "GameVault.zip"))
    with zipfile.ZipFile(out / "GameVault.zip") as archive:
        assert {
            "static/app.js",
            "static/style.css",
            "STORE_SPEC.json",
            "app.py",
            "tests/test_app.py",
            "USER_GUIDE.md",
            "AGENT_EVIDENCE.json",
        } <= set(archive.namelist())
        assert archive.testzip() is None
    page.locator("#close-preview").click()
    assert not errors, errors
    assert not remote, remote
    evidence = {
        "project_id": project,
        "three_agents": True,
        "cross_origin_parent_blocked": True,
        "controller_fetch_blocked": True,
        "search_filter_sort": True,
        "details": True,
        "local_covers": True,
        "cart_quantity_totals": True,
        "favourites": True,
        "reload_persistence": True,
        "demo_order_history": True,
        "stock_decrement": True,
        "desktop_mobile_no_overflow": True,
        "complete_zip": True,
        "javascript_errors": errors,
        "external_requests": remote,
    }
    Path(".local/storefront-browser-evidence.json").write_text(json.dumps(evidence, indent=2))
    print(
        "Interactive storefront end-to-end passed: real backend, browser UI, persistence, checkout, isolation and ZIP."
    )
    browser.close()
