"""Two different idea-specific experiences with actual isolated backends, without inference.

Stop the workspace first: only the approved preview origin on 8002 is used.
"""
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from app.artifacts import ArtifactStore, validate_code
from app.config import Settings
from app.db import uid
from app.preview import PreviewManager
from app.preview_gateway import ORIGIN, PreviewGateway
from app.runtime import RuntimeKeeper
from app.web_application import ApplicationSpec, compile_application


def fixture(mode):
    catalogue = mode == "catalogue"
    key, plural, singular = ("varieties", "Seed varieties", "Seed variety") if catalogue else ("opportunities", "Volunteer opportunities", "Opportunity")
    return ApplicationSpec.model_validate({
        "title": "SeedCircle" if catalogue else "VolunteerHub", "theme": "slate" if catalogue else "amber",
        "home_title": "Small seeds, a shared beginning" if catalogue else "Find your next way to help",
        "tagline": "Discover growing notes and organize a community seed collection." if catalogue else "Explore opportunities and keep volunteer interests organized.",
        "requirement_ids": ["REQ-01"],
        "presentation": {"style": "editorial" if catalogue else "service", "typography": "serif" if catalogue else "humanist",
                         "rationale": "A readable introduction and clear forms for this community."},
        "entities": [
            {"key": key, "label": plural, "description": "Discover and maintain items in this community collection.",
             "title_field": "name", "layout": "cards", "fields": [{"name": "name", "label": singular + " name"}, {"name": "notes", "label": "Growing notes" if catalogue else "How to help", "type": "longtext"}]},
            {"key": "interests", "label": "Expressions of interest", "description": "Record interest in an existing community item.",
             "title_field": "name", "fields": [{"name": "name", "label": "Display name"}, {"name": "item", "label": singular, "type": "reference", "reference": key}]}
        ],
        "experience": {"mode": mode, "audience": "Community gardeners" if catalogue else "Volunteers and local organizers",
                       "primary_goal": "Find a variety and learn what it needs." if catalogue else "Find an opportunity and record your interest.",
                       "home_label": "Discover", "primary_entity": key, "primary_label": "Explore seeds" if catalogue else "Find an opportunity",
                       "sections": [{"heading": "Start with one small step", "body": "Browse the available collection and add your first contribution."}],
                       "entities": [{"key": key, "singular": singular, "create_label": "Add a variety" if catalogue else "Create an opportunity",
                                     "empty_title": "A new collection starts with you", "empty_body": "Add the first item and give your community something useful to explore."},
                                    {"key": "interests", "singular": "Expression of interest", "create_label": "Record an interest",
                                     "empty_title": "Every contribution starts with interest", "empty_body": "Choose an existing item and record a display name to begin."}]}
    })


def main():
    output = Path(".local/experience-browser")
    output.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    keeper, manager = RuntimeKeeper(settings), PreviewManager(settings)
    gateway = PreviewGateway(manager)
    keeper.start()
    active = []
    try:
        ready, message = manager.sandbox.readiness()
        assert ready, message
        gateway.start()
        assert gateway.ready, "Stop the workspace first; preview origin is already occupied."
        results = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            errors, external, failed_assets = [], [], []
            context.on("page", lambda page: page.on("pageerror", lambda error: errors.append(str(error))))
            context.on("request", lambda request: external.append(request.url) if request.url.startswith(("https:", "http:")) and not request.url.startswith(ORIGIN + "/") else None)
            context.on("response", lambda response: failed_assets.append(response.url) if "/static/" in response.url and response.status != 200 else None)
            for mode in ("catalogue", "portal"):
                spec = fixture(mode)
                plan = {"kind": "web", "design": "Reviewed domain-specific experience with actual collection actions.", "assumptions": [],
                        "requirements": [{"id": "REQ-01", "description": "Manage the community collection and expressions of interest", "acceptance": "CRUD, relationships, persistence and CSV work"}]}
                code = compile_application(spec, plan)
                validate_code(code, {"REQ-01"})
                store, run_id = ArtifactStore(output / "artifacts"), uid()
                manifest = {record["path"]: record["sha256"] for record in store.write(run_id, 0, code.files)}
                key = manager.create(store.directory(run_id, 0), True, manifest)
                active.append(key)
                page = context.new_page()
                response = page.goto(f"{ORIGIN}/sessions/{key}/view/", timeout=60000)
                assert "connect-src 'self'" in response.headers["content-security-policy"]
                expect(page.locator("#experience-primary")).to_have_text(spec.experience.primary_label, timeout=60000)
                assert page.locator("body").get_attribute("data-experience") == mode
                expect(page.locator('nav a[href="#home"]')).to_have_text("Discover")
                page.screenshot(path=str(output / (mode + "-desktop.png")), full_page=True)
                # Missing dependencies lead to useful navigation, never a dead form.
                page.locator('nav a[href="#interests"]').click()
                page.locator(".page-title button").click()
                expect(page.locator("#editor")).not_to_be_visible()
                expect(page.locator(".dependency-help")).to_contain_text(spec.entities[0].label)
                page.locator(".dependency-help a").click()
                create = spec.experience.entities[0].create_label
                page.locator(".page-title button").click()
                expect(page.locator("#editor-title")).to_have_text(create)
                page.locator('[name="name"]').fill("Basil" if mode == "catalogue" else "Community garden day")
                page.locator('[name="notes"]').fill("A useful contribution with clear, friendly details.")
                page.locator("#save").click()
                expect(page.locator("#editor")).not_to_be_visible(timeout=60000)
                page.locator('nav a[href="#interests"]').click()
                page.locator(".page-title button").click()
                page.locator('[name="name"]').fill("Community member")
                page.locator('[name="item"]').select_option("1")
                page.locator("#save").click()
                expect(page.locator("#editor")).not_to_be_visible(timeout=60000)
                page.reload(timeout=60000)
                expect(page.locator("#page")).to_contain_text("Community member", timeout=60000)
                with page.expect_download() as download:
                    page.get_by_role("link", name="Export CSV", exact=True).click()
                target = output / (mode + ".csv")
                download.value.save_as(target)
                assert "Community member" in target.read_text(encoding="utf-8-sig")
                page.locator('nav a[href="#home"]').click()
                # Model-authored copy stays inert even when it contains markup-looking text.
                page.evaluate("spec.experience.sections[0].body='<img src=\"https://example.invalid/x\" onerror=\"alert(1)\">';render()")
                expect(page.locator(".experience-sections")).to_contain_text("<img")
                assert page.locator(".experience-sections img").count() == 0
                page.evaluate("spec.experience.sections[0].body='Browse the available collection and add your first contribution.';render()")
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+2")
                page.screenshot(path=str(output / (mode + "-mobile.png")), full_page=True)
                page.close()
                manager.close(key)
                active.remove(key)
                results.append({"mode": mode, "title": spec.title, "domain_navigation_forms_dependencies_reload_csv_mobile": "passed"})
            assert not errors and not external and not failed_assets, (errors, external, failed_assets)
            browser.close()
        report = {"cases": results, "ai_requests": 0, "main_database_mutations": 0, "browser_errors": errors,
                  "external_requests": external, "failed_assets": failed_assets, "backend": "Non-root network-free Docker",
                  "source": "Fixed controller fixtures; not live-model outputs."}
        (output / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))
    finally:
        for key in active:
            manager.close(key)
        gateway.close()
        keeper.close()


if __name__ == "__main__":
    main()
