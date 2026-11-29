"""Typed AI storefront specification and reviewed, independently tested web compiler."""

import html
import json
from pathlib import Path
from typing import Literal

from pydantic import Field
from app.schemas import StrictModel, CodeOutput, SourceFile, Documentation


class StoreProduct(StrictModel):
    title: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=20, max_length=600)
    genre: Literal["Action", "RPG", "Racing", "Adventure", "Strategy", "Sports"]
    platform: Literal["PC", "PS5", "Xbox", "Switch"]
    price_cents: int = Field(ge=100, le=100000)
    stock: int = Field(default=20, ge=0, le=999)
    cover: Literal["violet", "mint", "amber", "blue", "rose"] = "violet"


class StorefrontSpec(StrictModel):
    version: Literal["storefront-v1"] = "storefront-v1"
    title: str = Field(min_length=3, max_length=80)
    tagline: str = Field(min_length=10, max_length=160)
    hero_title: str = Field(min_length=10, max_length=100)
    products: list[StoreProduct] = Field(min_length=4, max_length=8)
    requirement_ids: list[str] = Field(min_length=1, max_length=20)
    unsupported_requirements: list[str] = Field(default_factory=list, max_length=20)


STOREFRONT_PROMPT = """You are Development, exactly one of the three product identities.
IMPORTANT: invent demo game titles. Do not use existing commercial games such as Fortnite, Zelda,
Mario, Red Dead Redemption, Cyberpunk, Spider-Man, Doom or Final Fantasy. Example hypothetical names:
Quartz Harbor, Moss Circuit, Cobalt Sprint, Orbit Guild. Descriptions must describe invented demo games.
Translate the approved storefront plan into storefront-v1. This reviewed compiler delivers a real
WSGI backend, JavaScript frontend, product cards with original local abstract SVG covers, detail dialog,
search/platform/genre filtering and price sorting, stock checks, persistent cart quantities and favourites,
server-calculated integer-cent totals, demo checkout and order history. Use 4-8 fictional games, varied genres
and platforms, prices in SAR cents (19900 = SAR 199), stock up to 999 and the allowed cover palettes.
Use approved branding. Keep every requirement ID, list unsupported IDs instead of claiming unsupported features.
No accounts, real payments, external services, downloads, uploads or production deployment. This is explicitly
AI-selected specification plus reviewed application scaffold, not arbitrary handwritten model source.
Return exactly the supplied JSON schema."""


def compile_storefront(spec, plan):
    ids = {r["id"] for r in plan["requirements"]}
    if (
        set(spec.requirement_ids) != ids
        or len(spec.requirement_ids) != len(ids)
        or spec.unsupported_requirements
    ):
        raise ValueError("Storefront specification must support and trace every approved requirement")
    if len({p.title.casefold() for p in spec.products}) != len(spec.products):
        raise ValueError("Storefront product titles must be unique")
    if not any(p.stock >= 2 for p in spec.products):
        raise ValueError("Storefront needs at least one stocked product for acceptance checks")
    base = Path(__file__).parent / "templates" / "storefront"
    mapping = {
        "app.py": "app.py.txt",
        "tests/test_app.py": "tests.py.txt",
        "static/index.html": "index.html",
        "static/app.js": "app.js",
        "static/style.css": "style.css",
    }
    files = [
        SourceFile(path=target, content=(base / source).read_text(encoding="utf-8"))
        for target, source in mapping.items()
    ]
    files.append(
        SourceFile(
            path="STORE_SPEC.json", content=json.dumps(spec.model_dump(), indent=2, ensure_ascii=False)
        )
    )
    colors = {
        "violet": "#a78bfa",
        "mint": "#abf183",
        "amber": "#f9c35d",
        "blue": "#62c2ef",
        "rose": "#f28ba7",
    }
    for index, product in enumerate(spec.products, 1):
        color = colors[product.cover]
        title = html.escape(product.title[:45])
        cover = f'''<svg xmlns="http://www.w3.org/2000/svg" width="640" height="760" viewBox="0 0 640 760">
<rect width="640" height="760" fill="#111720"/><circle cx="380" cy="300" r="260" fill="{color}" opacity=".12"/>
<path d="M80 540L310 100L555 540Z" fill="none" stroke="{color}" stroke-width="3"/>
<path d="M130 490L310 160L505 490Z" fill="{color}" opacity=".2"/>
<circle cx="315" cy="325" r="105" fill="#131c25" stroke="{color}" stroke-width="2"/>
<path d="M245 340L300 240L285 315L370 285L315 410L328 330Z" fill="{color}"/>
<text x="42" y="650" font-family="Arial,sans-serif" font-size="28" fill="white">{title}</text>
<text x="44" y="700" font-family="Arial,sans-serif" font-size="16" fill="{color}">ORIGINAL DEMO ART · {html.escape(product.platform)}</text></svg>'''
        files.append(SourceFile(path=f"static/covers/{index}.svg", content=cover))
    return CodeOutput(files=files, requirement_ids=spec.requirement_ids)


def storefront_guides(context):
    files = {f["path"]: f["content"] for f in context["files"]}
    spec = StorefrontSpec.model_validate_json(files["STORE_SPEC.json"])
    expected = compile_storefront(spec, context["plan"])
    if any(files.get(f.path) != f.content for f in expected.files):
        raise ValueError("Storefront guides require the exact tested reviewed source")
    if context["quality"]["status"] != "passed" or not context["quality"]["executed"]:
        raise ValueError("Storefront guides require executed passing tests")
    trace = "\n".join(f"- {r['id']}: {r['description']}" for r in context["plan"]["requirements"])
    return Documentation(
        user_guide=f"""# {spec.title}

Choose View generated website after completion. Browse cards, search titles, filter genre/platform and sort prices.
Open a game for details. Favourite it or add it to your cart, then adjust quantities or remove items.
Checkout records a DEMO order only: enter a fictional name, confirm, and inspect Orders. No money, keys or payment data.
Stock and totals are validated by the Python backend. Favourites, cart and orders persist across page reloads
within this isolated demo session. Closing/reopening the preview resets demo data. Download ZIP exports source,
seed specification, tests and guides, not session customer data. Interactive previews last one hour / 240 backend requests.
Exactly three identities: Planning approves the plan, Development selects the app specification, Quality executes tests
and reviews delivery. Provider: {context["provider"]}. AI-assisted reviewed scaffold, not unrestricted generation.
""",
        developer_guide=f"""# Developer guide

app.py exports the WSGI application. static/index.html, app.js, style.css and original SVG covers implement the browser UI.
STORE_SPEC.json contains the versioned AI-selected branding/products and trace IDs. prices are integer SAR cents.
state.json in the writable working directory stores stock, cart, favourites, orders and monotonic next_order_id.
GET /api/state returns current state. POST /api/cart accepts id and quantity, /api/favourite accepts id,
and /api/checkout accepts a fictional customer name. Invalid input never mutates state.
The application has no external runtime dependencies. Use the platform isolated preview, not host execution.
Within the approved sandbox run python -m pytest tests/test_app.py -q. Browser JS executes on a separate loopback
origin with a restrictive CSP; it cannot access controller APIs. Python always executes in non-root network-free Docker.
No authentication, shared customer sessions, real payment, production deployment or external integrations are provided.

## Approved requirements
{trace}

QUALITY.json contains actual executed evidence. Passing checks do not prove arbitrary software correctness.
""",
    )
