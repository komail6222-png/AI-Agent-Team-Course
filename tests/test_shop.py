import json
import os

import pytest
from fastapi.testclient import TestClient

from app.agents import DevelopmentAgent, PlanningAgent, QualityAgent
from app.artifacts import ArtifactStore, validate_code
from app.commerce import (DraftProduct, ShopDraft, ShopSpec, approved_shop_spec, commerce_brief, compile_shop,
                          normalise_draft, product_svg, shop_guides)
from app.config import Settings
from app.db import uid
from app.main import create_app
from app.preview import PreviewManager
from app.preview_gateway import gateway_app
from app.providers import MockProvider, ProviderError
from app.sandbox import DockerSandbox
from app.schemas import ApprovePlan, CreateProject

CLOTHING_BRIEF = ("Build gatcha, a web prototype for متجر لبيع الملابس.\n"
                  "Main outcome: راح يكون معروضين صور لملابس والسعر موجود عليهم عشان الناس تشتريها.\n"
                  "Required actions and rules: تدخل وتشيك على الملابس والصور والاحجام وانواعها وتشتري الى يعجبها.\n"
                  "Planning should propose suitable pages, data and a user journey for this particular idea.")


def arabic_draft(**changes):
    products = [
        DraftProduct(name="تيشيرت قطني أبيض", category="تيشيرتات", price_sar=59, color="أبيض", item_type="t-shirt",
                     sizes=["S", "m", "L"], description="تيشيرت قطني مريح للاستخدام اليومي"),
        DraftProduct(name="فستان صيفي وردي", category="فساتين", price_sar=189.5, color="وردي", item_type="dress", description=""),
        DraftProduct(name="جينز أزرق", category="بناطيل", price_sar=149, item_type="jeans", sizes=["30", "32", "34"],
                     description="جينز مريح"),
        DraftProduct(name="عباية سوداء", category="فساتين", price_sar=249, item_type="abaya", color="أسود", description="عباية"),
        DraftProduct(name="جينز أزرق", category="بناطيل", price_sar=99, item_type="jeans", description=""),  # duplicate title
        DraftProduct(name="حذاء رياضي", category="أحذية", price_sar=0, item_type="shoes", description=""),  # unpriced
        DraftProduct(name="هودي رمادي", category="عام", price_sar=169, item_type="hoodie", color="رمادي", description="",
                     sizes=["M", "L", "XXXXXXL", "XL"]),
        DraftProduct(name="جاكيت شتوي", category="جاكيتات", price_sar=299, item_type="jacket", description="جاكيت دافئ للشتاء"),
    ]
    if "products" in changes:  # Thin drafts bypass schema bounds to exercise the normaliser itself.
        return ShopDraft.model_construct(**{**arabic_draft().model_dump(), **changes})
    return ShopDraft(**{"store_name": "متجر الأزياء", "tagline": "أزياء يومية بأسعار واضحة", "hero_title": "تشكيلة الموسم الجديد",
                        "size_label": "المقاس", "products": products, "not_supported": ["دفع إلكتروني حقيقي"], **changes})


class FakeCall:
    def __init__(self, *outputs):
        self.outputs, self.stages = list(outputs), []

    def __call__(self, agent, stage, schema, context, prompt):
        self.stages.append((agent, stage, context))
        value = self.outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def test_shop_briefs_are_detected_without_capturing_other_ideas():
    for idea in [CLOTHING_BRIEF, "An online shop for handmade candles", "I want to sell perfumes online",
                 "A shop where customers buy shoes", "متجر عطور مع سلة شراء"]:
        assert commerce_brief(idea), idea
    for idea in ["A task tracker to store my notes", "Booking for a barber shop", "A library app to store books",
                 "Coffee shop table reservations with prices", "Workshop scheduling for a car wash"]:
        assert not commerce_brief(idea), idea


def test_draft_normalisation_repairs_small_model_mistakes_and_keeps_the_domain():
    spec = normalise_draft(arabic_draft(), idea=CLOTHING_BRIEF, requirement_ids=["REQ-01"], brand="gatcha")
    assert spec.title == "gatcha" and spec.language == "ar" and spec.variant_label == "المقاس"
    assert [p.title for p in spec.products] == ["تيشيرت قطني أبيض", "فستان صيفي وردي", "جينز أزرق", "عباية سوداء", "هودي رمادي", "جاكيت شتوي"]
    tee, dress, jeans, abaya, hoodie, _ = spec.products
    assert hoodie.category == "قطع علوية" and hoodie.variants == ["M", "L", "XL"] and hoodie.palette == "grey"
    assert (tee.motif, tee.palette, tee.variants) == ("tshirt", "white", ["S", "M", "L"])
    assert dress.price_cents == 18950 and dress.variants == ["S", "M", "L", "XL"] and dress.palette == "pink"
    assert jeans.motif == "trousers" and abaya.motif == "abaya" and abaya.palette == "black"
    assert spec.categories == ["تيشيرتات", "فساتين", "بناطيل", "قطع علوية", "جاكيتات"]
    assert all(len(p.description) >= 10 for p in spec.products)
    with pytest.raises(ValueError, match="four"):
        normalise_draft(arabic_draft(products=arabic_draft().products[:3]), idea=CLOTHING_BRIEF, requirement_ids=["REQ-01"])


def test_planning_proposes_catalogue_from_the_brief_not_the_brand():
    call = FakeCall(arabic_draft())
    plan = PlanningAgent().execute(call, {"idea": CLOTHING_BRIEF, "kind": "web", "feedback": "", "build_strategy": "storefront"})
    stage_context = call.stages[0][2]
    assert call.stages[0][:2] == ("Planning", "store_catalogue")
    assert "gatcha" not in stage_context["idea"] and "الملابس" in stage_context["idea"]
    spec = approved_shop_spec(plan.model_dump())
    assert plan.title == "gatcha" and plan.kind == "web" and plan.clarifications == []
    assert [r.id for r in plan.requirements] == spec.requirement_ids == [f"REQ-{i:02d}" for i in range(1, 8)]
    assert "المقاس" in plan.requirements[2].description and len(spec.products) == 6
    assert any("دفع إلكتروني حقيقي" in a for a in plan.assumptions)


def test_planning_revision_receives_previous_catalogue_and_retries_invalid_drafts():
    first = PlanningAgent().execute(FakeCall(arabic_draft()), {"idea": CLOTHING_BRIEF, "kind": "web", "build_strategy": "storefront"})
    too_small = arabic_draft(products=arabic_draft().products[:2])
    call = FakeCall(too_small, arabic_draft(store_name="ignored"))
    revised = PlanningAgent().execute(call, {"idea": CLOTHING_BRIEF, "kind": "web", "feedback": "أضف عباية",
                                             "build_strategy": "storefront", "previous_plan": first.model_dump()})
    assert [stage for _, stage, _ in call.stages] == ["store_catalogue", "store_catalogue_correction"]
    assert call.stages[0][2]["previous_catalogue"]["title"] == "gatcha"
    assert "four" in call.stages[1][2]["review_finding"]
    assert approved_shop_spec(revised.model_dump()).title == "gatcha"


def test_catalogue_review_requests_one_targeted_correction_and_keeps_the_better_draft():
    bags = [DraftProduct(name=f"حقيبة {n}", category="حقائب", price_sar=49 + i, item_type="bag", description="حقيبة يد", sizes=["S"])
            for i, n in enumerate(["صغيرة", "كبيرة", "متوسطة", "سفر", "ظهر", "يد"])]
    call = FakeCall(arabic_draft(products=bags), arabic_draft())
    plan = PlanningAgent().execute(call, {"idea": CLOTHING_BRIEF, "kind": "web", "build_strategy": "storefront"})
    finding = call.stages[1][2]["review_finding"]
    assert "garments" in finding and "different kinds" in finding and call.stages[1][2]["proposed_catalogue"]
    assert approved_shop_spec(plan.model_dump()).products[0].motif == "tshirt"
    weak = PlanningAgent().execute(FakeCall(arabic_draft(products=bags), arabic_draft(products=bags)),
                                   {"idea": CLOTHING_BRIEF, "kind": "web", "build_strategy": "storefront"})
    products = approved_shop_spec(weak.model_dump()).products
    assert [p.motif for p in products].count("bag") == 1 and not products[0].variants  # one bag, one size
    assert len(products) == 8 and len({p.motif for p in products}) == 8
    assert any("completed the catalogue" in a for a in weak.assumptions)


def test_planning_falls_back_to_reviewed_clothing_starter_only_for_clothing():
    # Invalid output is recoverable; terminal provider failures must stop Planning.
    failure = ProviderError("Provider returned invalid JSON or schema output.", retryable=True)
    plan = PlanningAgent().execute(FakeCall(failure, failure), {"idea": CLOTHING_BRIEF, "kind": "web", "build_strategy": "storefront"})
    spec = approved_shop_spec(plan.model_dump())
    assert len(spec.products) == 8 and spec.language == "ar" and spec.title == "gatcha"
    assert all(p.variants for p in spec.products) and any("starter" in a for a in plan.assumptions)
    with pytest.raises(ProviderError, match="products you sell"):
        PlanningAgent().execute(FakeCall(failure, failure), {"idea": "An online shop for handmade candles", "kind": "web",
                                                             "build_strategy": "storefront"})


def approved_plan():
    return PlanningAgent().execute(FakeCall(arabic_draft()), {"idea": CLOTHING_BRIEF, "kind": "web", "build_strategy": "storefront"}).model_dump()


def test_development_compiles_the_approved_catalogue_without_a_model_call_and_guides_check_source():
    plan = approved_plan()
    output = DevelopmentAgent().execute(FakeCall(), {"plan": plan, "build_strategy": "storefront"})
    validate_code(output, {r["id"] for r in plan["requirements"]})
    paths = {f.path for f in output.files}
    assert {"app.py", "tests/test_app.py", "static/index.html", "static/app.js", "static/style.css", "STORE_SPEC.json",
            "static/products/1.svg", "static/products/4.svg"} <= paths
    assert json.loads(next(f.content for f in output.files if f.path == "STORE_SPEC.json"))["version"] == "shop-v1"
    context = {"files": [f.model_dump() for f in output.files], "plan": plan,
               "quality": {"status": "passed", "executed": True}, "provider": "ollama"}
    guides = QualityAgent().document(FakeCall(), context)
    assert "gatcha" in guides.user_guide and "بالعربي" in guides.user_guide and "REQ-07" in guides.developer_guide
    context["files"][0]["content"] += "\n# changed"
    with pytest.raises(ValueError, match="exact tested"):
        shop_guides(context)
    changed = {**plan, "design": plan["design"].replace('"gatcha"', '"other"')}
    with pytest.raises(ValueError):
        compile_shop(approved_shop_spec(plan), changed)


def test_product_art_is_static_svg_for_every_motif_and_palette():
    base = approved_shop_spec(approved_plan()).products[0]
    for motif in ShopSpec.model_fields["products"].annotation.__args__[0].model_fields["motif"].annotation.__args__:
        svg = product_svg(base.model_copy(update={"motif": motif}))
        assert svg.startswith("<svg") and "<script" not in svg and "{dark}" not in svg and "href" not in svg


def test_service_routes_shop_briefs_and_shows_catalogue_images(service):
    class LocalFixture(MockProvider):
        name = "ollama"

        def complete(self, stage, schema, context, system):
            assert stage == "store_catalogue"
            return arabic_draft().model_dump(), 10

    service.provider = LocalFixture()
    service.settings.local_call_limit = 100  # Allow the fixture call instead of falling back at cap zero.
    request = CreateProject(idea=CLOTHING_BRIEF, kind="web", web_profile="application", request_key="shop-routing-test")
    project_id, created = service.create(request)
    assert created and service.create(request) == (project_id, False)
    snapshot = service.snapshot(project_id)
    assert snapshot["web_profile"] == "storefront"
    assert any("online store profile" in e["message"] for e in snapshot["events"])
    service.make_plan(snapshot["run_id"])
    snapshot = service.snapshot(project_id)
    assert snapshot["state"] == "awaiting_approval" and snapshot["plan"]["title"] == "gatcha"
    with TestClient(create_app(service.settings, service)) as client:
        image = client.get(f"/api/projects/{project_id}/catalogue/1.svg")
        assert image.status_code == 200 and image.headers["content-type"].startswith("image/svg+xml")
        assert client.get(f"/api/projects/{project_id}/catalogue/99.svg").status_code == 404
    service.approve(project_id, ApprovePlan(version=1, digest=snapshot["plan_digest"], requirements_approved=True,
                                            design_approved=True))
    run_id, queued = service.queue(project_id)
    assert queued
    service.execute(run_id)
    final = service.snapshot(project_id)
    assert final["state"] == "completed", final.get("error")
    assert {"USER_GUIDE.md", "STORE_SPEC.json", "static/products/1.svg"} <= {f["path"] for f in final["files"]}


def test_shop_preview_assets_are_served_from_the_isolated_origin(tmp_path):
    plan = approved_plan()
    output = compile_shop(approved_shop_spec(plan), plan)
    store = ArtifactStore(tmp_path / "artifacts")
    run = uid()
    records = store.write(run, 0, output.files)
    manager = PreviewManager(Settings(_env_file=None))
    key = manager.create(store.directory(run, 0), True, {f["path"]: f["sha256"] for f in records})
    with TestClient(gateway_app(manager)) as client:
        for path in ["static/app.js", "static/style.css", "static/products/1.svg"]:
            assert client.get(f"/sessions/{key}/view/{path}").status_code == 200


@pytest.mark.docker
def test_actual_shop_acceptance_in_restricted_docker(tmp_path):
    if os.environ.get("RUN_DOCKER_TESTS") != "1":
        pytest.skip("Requires trusted Docker sandbox")
    plan = approved_plan()
    output = compile_shop(approved_shop_spec(plan), plan)
    store = ArtifactStore(tmp_path / "artifacts")
    run = uid()
    store.write(run, 0, output.files)
    result = DockerSandbox(Settings()).check(store.directory(run, 0))
    assert result.executed and result.status == "passed", result.log
