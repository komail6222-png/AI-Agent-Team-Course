"""Domain-neutral online store profile (shop-v1).

Planning proposes the opening catalogue (products, categories, sizes, prices) before approval and
embeds it in the design as a versioned contract. Development compiles exactly that approved
contract through a reviewed WSGI/JavaScript runtime with original local SVG product images.
Model drafts are normalised deterministically; values are never silently replaced by another
business domain.
"""

import html
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from app.schemas import CodeOutput, Documentation, Plan, SourceFile, StrictModel


SHOP_MARKER = "\n\nStore catalogue contract (shop-v1):\n"

Motif = Literal["tshirt", "shirt", "hoodie", "jacket", "dress", "abaya", "thobe", "trousers", "skirt",
                "shoes", "bag", "hat", "scarf", "watch", "perfume", "book", "gadget", "box"]
Palette = Literal["black", "white", "navy", "blue", "red", "green", "beige", "pink", "grey", "brown",
                  "yellow", "purple", "olive"]


class ShopProduct(StrictModel):
    title: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=10, max_length=400)
    category: str = Field(min_length=1, max_length=40)
    price_cents: int = Field(ge=100, le=10_000_000)
    variants: list[str] = Field(default_factory=list, max_length=10)
    stock: int = Field(default=12, ge=0, le=999)
    motif: Motif = "box"
    palette: Palette = "navy"

    @model_validator(mode="after")
    def coherent(self):
        if any(not v or v != v.strip() or len(v) > 20 for v in self.variants):
            raise ValueError("Variants must be trimmed labels of 1-20 characters")
        if len({v.casefold() for v in self.variants}) != len(self.variants):
            raise ValueError("Variants must be unique")
        return self


class ShopSpec(StrictModel):
    version: Literal["shop-v1"] = "shop-v1"
    title: str = Field(min_length=2, max_length=80)
    tagline: str = Field(min_length=5, max_length=180)
    hero_title: str = Field(min_length=5, max_length=120)
    language: Literal["en", "ar"] = "en"
    currency: Literal["SAR"] = "SAR"
    variant_label: str = Field(default="Size", min_length=1, max_length=30)
    categories: list[str] = Field(min_length=1, max_length=8)
    products: list[ShopProduct] = Field(min_length=4, max_length=12)
    requirement_ids: list[str] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def coherent(self):
        if len({c.casefold() for c in self.categories}) != len(self.categories):
            raise ValueError("Categories must be unique")
        if any(p.category not in self.categories for p in self.products):
            raise ValueError("Every product must use a listed category")
        if len({p.title.casefold() for p in self.products}) != len(self.products):
            raise ValueError("Product titles must be unique")
        if not any(p.stock >= 2 for p in self.products):
            raise ValueError("At least one product needs two or more items in stock")
        if len(set(self.requirement_ids)) != len(self.requirement_ids):
            raise ValueError("Requirement IDs must be unique")
        return self


# ---------------------------------------------------------------------------
# Model draft: deliberately small and lenient; normalise_draft() makes it strict.


class DraftProduct(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(max_length=1000)
    category: str = Field(max_length=100)
    price_sar: float = Field(ge=0, le=1_000_000)
    sizes: list[str] = Field(default_factory=list, max_length=8)
    color: str = Field(default="", max_length=60)
    item_type: str = Field(default="", max_length=80)


class ShopDraft(StrictModel):
    store_name: str = Field(min_length=1, max_length=120)
    tagline: str = Field(default="", max_length=300)
    hero_title: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=2000)
    size_label: str = Field(default="", max_length=40)
    # The bounds also constrain local structured decoding, so a draft cannot collapse to a token catalogue.
    products: list[DraftProduct] = Field(min_length=6, max_length=10)
    not_supported: list[str] = Field(default_factory=list, max_length=8)


CATALOGUE_PROMPT = """You are Planning, one of exactly three product agents (Planning, Development, Quality).
Propose the opening catalogue for the user's ONLINE STORE. Read the audience, outcome and actions,
including Arabic. Products must be exactly what THIS store sells: a clothing shop sells garments,
a perfume shop sells perfumes. Never turn the idea into a game, task tracker or another business.
A brand/store name says nothing about the domain; do not infer products from it.
Write store_name, tagline, hero_title, summary, product names, descriptions, categories and size_label
in the SAME language as the user's brief (Arabic brief -> Arabic text).
Return 6-8 products in 2-4 categories. Every product must be a DIFFERENT kind of item (never three bags or
three shirts), and most products must be the store's main goods. For a clothing store mix garments such as
t-shirts, shirts, trousers or jeans, dresses or abayas, a hoodie or jacket, and shoes. Keep each description under 20 words. Invent original product names; no real brands or trademarks.
price_sar is a realistic Saudi riyal price such as 79 or 149.5 (not cents).
sizes: clothing uses S, M, L, XL (or XS-XXL); shoes use 39-44; one-size items use []. size_label names
the option (e.g. "Size" / "المقاس"). color is a plain colour word. item_type is ONE short English noun for the
product picture: t-shirt, shirt, hoodie, jacket, dress, abaya, thobe, trousers, jeans, skirt, shoes,
bag, cap, scarf, watch, perfume, book, phone or box.
The reviewed store runtime provides: product cards with original illustrations, category/size filters,
search, price sorting, product details, size selection, cart with quantities, favourites,
server-calculated SAR totals, stock limits, demo checkout and order history, Arabic RTL or English.
List in not_supported only features the user explicitly asked for that this runtime cannot do
(real payment, accounts/login, shipping tracking, uploads, admin dashboards, reviews, external APIs).
JSON only, matching the supplied schema."""


ARABIC = re.compile(r"[؀-ۿ]")

MOTIF_WORDS = [
    ("hoodie", r"hood|sweat|هودي|هوديز|سويت"),
    ("jacket", r"jacket|coat|blazer|parka|جاكيت|جاكت|معطف|بليزر|كوت"),
    ("tshirt", r"t-?shirt|tee\b|polo|top\b|bodysuit|تيشيرت|تي شيرت|تيشرت|بلوزة|بلوزه|بولو|بادي|البادى|بودي"),
    ("shirt", r"shirt|blouse|قميص|شيرت"),
    ("abaya", r"abaya|عباي|عبايه|عباءة"),
    ("thobe", r"thobe|thawb|kandura|dishdash|ثوب|دشداش|كندور|جلابي"),
    ("dress", r"dress|gown|فستان|فساتين"),
    ("skirt", r"skirt|تنور|جونل"),
    ("trousers", r"trouser|pant|jean|short|legging|chino|بنطلون|بنطال|جينز|شورت|سروال|ليقنز"),
    ("shoes", r"shoe|sneaker|boot|sandal|heel|trainer|حذاء|أحذية|احذية|جزم|كوتشي|صندل|نعال|بوت"),
    ("bag", r"bag|purse|backpack|wallet|tote|شنط|حقيب|محفظ"),
    ("hat", r"hat|cap\b|beanie|قبع|كاب|طاقي"),
    ("scarf", r"scarf|shemagh|ghutra|hijab|shawl|وشاح|شماغ|غتر|حجاب|شال|طرح"),
    ("watch", r"watch|ساع"),
    ("perfume", r"perfume|fragrance|oud|cologne|عطر|عطور|عود|بخور|دهن"),
    ("book", r"book|novel|كتاب|كتب|رواي"),
    ("gadget", r"phone|tablet|laptop|headphone|earbud|gadget|جوال|هاتف|سماع|لابتوب|جهاز"),
]
GARMENTS = {"tshirt", "shirt", "hoodie", "jacket", "dress", "abaya", "thobe", "trousers", "skirt"}

COLOUR_WORDS = [
    ("black", r"black|أسود|اسود|سوداء"), ("white", r"white|ivory|cream|أبيض|ابيض|بيضاء|سكري"),
    ("navy", r"navy|كحلي"), ("blue", r"blue|denim|indigo|أزرق|ازرق|زرقاء|سماوي|جينز"),
    ("red", r"red|maroon|burgundy|أحمر|احمر|حمراء|عنابي|خمري"), ("green", r"green|mint|أخضر|اخضر|خضراء|زيتي"),
    ("beige", r"beige|camel|sand|khaki|بيج|رملي|كاكي|عسلي"), ("pink", r"pink|rose|blush|وردي|زهري"),
    ("grey", r"gr[ae]y|silver|charcoal|رمادي|فضي"), ("brown", r"brown|chocolate|tan|coffee|بني|شوكولات"),
    ("yellow", r"yellow|gold|mustard|أصفر|اصفر|ذهبي|خردلي"), ("purple", r"purple|violet|lilac|lavender|بنفسجي|موف|ليلكي"),
    ("olive", r"olive|زيتوني"),
]
CYCLE = ["navy", "beige", "black", "green", "pink", "grey", "brown", "blue", "red", "purple", "olive", "white"]

COMMERCE = re.compile(
    r"متجر|تسوق|تسوّق|سلة\s*(?:ال)?(?:شراء|مشتريات)|لبيع|يبيع|نبيع|بيع\s|يشتر|نشتري|الشراء|بوتيك|"
    r"e-?commerce|online\s+(?:shop|store|boutique)|web\s?shop|storefront|\bshopping\b|"
    r"\bsell(?:s|ing)?\s+(?!tickets?\b|services?\b)\w+",
    re.I,
)
STORE_CONTEXT = re.compile(r"\b(?:store|shop|boutique)\b[^.\n]{0,80}\b(?:buy|purchase|sell|prices?|cart|checkout|products?)\b|"
                           r"\b(?:buy|purchase|sell|prices?|cart|checkout|products?)\b[^.\n]{0,80}\b(?:store|shop|boutique)\b", re.I)
CLOTHING = re.compile(r"cloth|apparel|fashion|garment|wear\b|outfit|ملابس|ملبوس|أزياء|ازياء|موضة|عباي|فستان|"
                      r"تيشيرت|ثياب|بدل|قمصان|أقمشة", re.I)


BOOKING = re.compile(r"reserv|booking|appointment|schedul|حجز|حجوزات|موعد|مواعيد", re.I)
PURCHASE = re.compile(r"\bcart\b|checkout|\bbuy|purchas|e-?commerce|online\s+(?:shop|store)|\bsell|متجر|يشتر|تسوق|سلة", re.I)


def commerce_brief(idea):
    """True for briefs that ask for a shop where people browse and buy products."""
    if BOOKING.search(idea) and not PURCHASE.search(idea):
        return False
    return bool(COMMERCE.search(idea) or STORE_CONTEXT.search(idea))


def brief_language(text):
    return "ar" if len(ARABIC.findall(text)) >= 8 else "en"


def _match(table, text, default):
    for value, pattern in table:
        if re.search(pattern, text, re.I):
            return value
    return default


def _clip(text, limit):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


LETTER_SIZE = re.compile(r"^(?:X{0,2}S|M|X{0,3}L|[2-4]XL)$", re.I)
GENERIC_CATEGORY = re.compile(r"^(?:عام|عامة|أخرى|اخرى|متنوع|منوعات|الكل|ملابس|منتجات|general|other|misc|all|clothing|clothes|products?)$", re.I)
MOTIF_CATEGORY = {
    "tshirt": ("قطع علوية", "Tops"), "shirt": ("قطع علوية", "Tops"), "hoodie": ("قطع علوية", "Tops"),
    "jacket": ("جاكيتات", "Outerwear"), "trousers": ("قطع سفلية", "Bottoms"), "skirt": ("قطع سفلية", "Bottoms"),
    "dress": ("فساتين وعبايات", "Dresses & abayas"), "abaya": ("فساتين وعبايات", "Dresses & abayas"),
    "thobe": ("ثياب", "Thobes"), "shoes": ("أحذية", "Shoes"), "bag": ("إكسسوارات", "Accessories"),
    "hat": ("إكسسوارات", "Accessories"), "scarf": ("إكسسوارات", "Accessories"), "watch": ("إكسسوارات", "Accessories"),
}


def _sizes(values):
    """Keep plausible size labels; drop runaway sequences such as XXXXXXL."""
    result = []
    for value in values:
        value = _clip(value, 20)
        letters = bool(re.fullmatch(r"[A-Za-z0-9]+", value)) and not value.isdigit()
        if not value or (letters and not LETTER_SIZE.match(value)) or (value.isdigit() and len(value) > 3):
            continue
        value = value.upper() if letters else value
        if value.casefold() not in {s.casefold() for s in result}:
            result.append(value)
    return result[:8]


UNSIZED = {"bag", "scarf", "watch", "perfume", "book", "gadget"}


def catalogue_findings(spec, idea):
    """Fixed, reviewable quality findings for a valid catalogue; empty means it is a good proposal."""
    findings = []
    motifs = [p.motif for p in spec.products]
    if CLOTHING.search(idea) and sum(m in GARMENTS or m == "shoes" for m in motifs) * 5 < len(motifs) * 3:
        findings.append("Most products must be garments or shoes for this clothing store")
    if len(set(motifs)) < min(4, len(motifs)) or max(motifs.count(m) for m in set(motifs)) > 2:
        findings.append("Use different kinds of items; at most two products of the same kind")
    if len(spec.categories) < 2:
        findings.append("Group products into 2-4 meaningful categories")
    if len(spec.products) < 6:
        findings.append("Propose 6-8 distinct products")
    return findings


def normalise_draft(draft, *, idea, requirement_ids, brand=None):
    """Turn a lenient model draft into a strict ShopSpec or raise ValueError with a fixed finding."""
    language = brief_language(idea)
    arabic = language == "ar"
    clothing = bool(CLOTHING.search(idea))
    products, seen = [], set()
    for index, item in enumerate(draft.products):
        title = _clip(item.name, 80)
        if len(title) < 2 or title.casefold() in seen or item.price_sar <= 0:
            continue
        seen.add(title.casefold())
        hint = " ".join([item.item_type, item.name, item.category, item.description])
        motif = _match(MOTIF_WORDS, item.item_type, None) or _match(MOTIF_WORDS, hint, "box")
        sizes = [] if motif in UNSIZED else _sizes(item.sizes)
        if not sizes and clothing and motif in GARMENTS:
            sizes = ["S", "M", "L", "XL"]
        if not sizes and clothing and motif == "shoes":
            sizes = ["40", "41", "42", "43", "44"]
        category = _clip(item.category, 40)
        if (not category or GENERIC_CATEGORY.match(category)) and motif in MOTIF_CATEGORY:
            category = MOTIF_CATEGORY[motif][0 if arabic else 1]
        category = category or ("عام" if arabic else "General")
        description = _clip(item.description, 400)
        if len(description) < 10:
            description = (f"{title} من تشكيلة {category}." if arabic else f"{title} from our {category} collection.")
        products.append(ShopProduct(
            title=title, description=description, category=category,
            price_cents=min(10_000_000, max(100, round(item.price_sar * 100))), variants=sizes[:10],
            stock=12, motif=motif, palette=_match(COLOUR_WORDS, item.color + " " + item.name, CYCLE[index % len(CYCLE)])))
    products = products[:12]
    if len(products) < 4:
        raise ValueError("The catalogue needs at least four distinct priced products")
    categories = list(dict.fromkeys(p.category for p in products))
    if len(categories) > 8:
        keep = categories[:7]
        other = "منتجات أخرى" if arabic else "More products"
        products = [p if p.category in keep else p.model_copy(update={"category": other}) for p in products]
        categories = keep + [other]
    title = _clip(brand or draft.store_name, 80)
    if len(title) < 2:
        title = "المتجر" if arabic else "Online store"
    tagline = _clip(draft.tagline, 180)
    if len(tagline) < 5:
        tagline = "تسوّق تشكيلتنا بسهولة واختر ما يناسبك." if arabic else "Browse the collection and pick what suits you."
    hero = _clip(draft.hero_title, 120)
    if len(hero) < 5:
        hero = "اكتشف تشكيلتنا الجديدة" if arabic else "Discover the new collection"
    label = _clip(draft.size_label, 30) or ("المقاس" if arabic else "Size")
    return ShopSpec(title=title, tagline=tagline, hero_title=hero, language=language, variant_label=label,
                    categories=categories, products=products, requirement_ids=list(requirement_ids))


STARTER_CLOTHING = {
    "en": [("Everyday Cotton Tee", "Tops", 59, "tshirt", "white", "Soft breathable cotton tee for daily wear."),
           ("Linen Summer Shirt", "Tops", 129, "shirt", "beige", "Light linen shirt with a relaxed fit for warm days."),
           ("Cloud Fleece Hoodie", "Tops", 169, "hoodie", "grey", "Warm brushed fleece hoodie with a front pocket."),
           ("City Denim Jeans", "Bottoms", 149, "trousers", "blue", "Straight-leg denim jeans with a comfortable stretch."),
           ("Pleated Midi Skirt", "Bottoms", 119, "skirt", "olive", "Flowing pleated midi skirt for day or evening."),
           ("Evening Wrap Dress", "Dresses", 239, "dress", "red", "Elegant wrap dress with a tie waist."),
           ("Classic Black Abaya", "Dresses", 289, "abaya", "black", "Lightweight flowing abaya with a clean modern cut."),
           ("Canvas Street Sneakers", "Shoes", 199, "shoes", "navy", "Comfortable everyday sneakers with a cushioned sole.")],
    "ar": [("تيشيرت قطني يومي", "قطع علوية", 59, "tshirt", "white", "تيشيرت قطني ناعم ومريح للاستخدام اليومي."),
           ("قميص كتان صيفي", "قطع علوية", 129, "shirt", "beige", "قميص كتان خفيف بقصة مريحة للأيام الحارة."),
           ("هودي صوف ناعم", "قطع علوية", 169, "hoodie", "grey", "هودي دافئ بجيب أمامي وخامة ناعمة."),
           ("بنطلون جينز كلاسيكي", "قطع سفلية", 149, "trousers", "blue", "جينز بقصة مستقيمة ومرونة مريحة."),
           ("تنورة ميدي بكسرات", "قطع سفلية", 119, "skirt", "olive", "تنورة ميدي انسيابية تناسب النهار والمساء."),
           ("فستان سهرة ملفوف", "فساتين وعبايات", 239, "dress", "red", "فستان أنيق بخصر مربوط."),
           ("عباية سوداء كلاسيكية", "فساتين وعبايات", 289, "abaya", "black", "عباية خفيفة وانسيابية بقصة عصرية."),
           ("حذاء رياضي كانفس", "أحذية", 199, "shoes", "navy", "حذاء مريح للاستخدام اليومي بنعل مبطّن.")],
}


def starter_draft(idea, brand=None):
    """Reviewed starter catalogue for clothing briefs, used only when model drafts stay invalid."""
    if not CLOTHING.search(idea):
        return None
    language = brief_language(idea)
    arabic = language == "ar"
    return ShopDraft(
        store_name=brand or ("متجر الملابس" if arabic else "Clothing store"),
        tagline="ملابس مختارة بأسعار واضحة ومقاسات متعددة." if arabic else "Curated clothing with clear prices and sizes.",
        hero_title="تشكيلة ملابس تناسب يومك" if arabic else "Clothing that fits your day",
        size_label="المقاس" if arabic else "Size",
        products=[DraftProduct(name=n, category=c, price_sar=p, item_type=m, color=col, description=d,
                               sizes=["40", "41", "42", "43", "44"] if m == "shoes" else ["S", "M", "L", "XL"])
                  for n, c, p, m, col, d in STARTER_CLOTHING[language]])


def complete_with_starter(spec, idea, brand=None):
    """Keep the model's distinct, clean products and fill the gaps from the reviewed starter catalogue.

    Returns None when no reviewed starter exists for this kind of store.
    """
    draft = starter_draft(idea, brand)
    if draft is None:
        return None
    starter = normalise_draft(draft, idea=idea, requirement_ids=spec.requirement_ids, brand=brand)
    kept, motifs, extras = [], set(), 0
    for product in spec.products:
        mixed = spec.language == "ar" and re.search(r"[A-Za-z]", product.title) and ARABIC.search(product.title)
        main = product.motif in GARMENTS or product.motif == "shoes"
        if mixed or product.motif == "box" or product.motif in motifs or (not main and extras):
            continue
        kept.append(product)
        motifs.add(product.motif)
        extras += not main
    titles = {p.title.casefold() for p in kept}
    for product in starter.products:
        if len(kept) >= 8:
            break
        if product.motif not in motifs and product.title.casefold() not in titles:
            kept.append(product)
            motifs.add(product.motif)
    return spec.model_copy(update={"products": kept, "categories": list(dict.fromkeys(p.category for p in kept))[:8]})


# ---------------------------------------------------------------------------
# Plan built from the catalogue: requirements describe the reviewed runtime exactly.


def _requirements(spec):
    ar = spec.language == "ar"
    n, label = len(spec.products), spec.variant_label
    rows = [
        ("يعرض المتجر كل المنتجات ببطاقات فيها صورة المنتج واسمه وفئته وسعره بالريال.",
         f"عند فتح المتجر تظهر {n} منتجات، ولكل منتج صورة محلية وسعر وفئة.",
         "The store shows every product as a card with its picture, name, category and SAR price.",
         f"Opening the store lists all {n} products, each with a local image, price and category."),
        (f"يستطيع المتسوق البحث بالاسم والتصفية حسب الفئة و{label} والترتيب حسب السعر أو الاسم.",
         "البحث والتصفية والترتيب تغيّر القائمة المعروضة، وزر إعادة الضبط يعيد كل المنتجات.",
         f"Shoppers search by name, filter by category and {label.lower()}, and sort by price or name.",
         "Search, filters and sorting change the visible list; reset shows every product again."),
        (f"صفحة تفاصيل المنتج تعرض الوصف و{label} المتاحة، ويجب اختيار {label} قبل الإضافة للسلة.",
         f"إضافة منتج له خيارات {label} بدون اختيار تُرفض، وإضافة خيار غير موجود تُرفض بدون تغيير البيانات.",
         f"Product details show the description and available {label.lower()} options; a {label.lower()} is required before adding to the cart.",
         f"Adding a product with {label.lower()} options without a valid choice is rejected and changes nothing."),
        ("السلة تحفظ الكمية لكل منتج وخيار، والإجمالي يُحسب في الخادم بالريال مع احترام المخزون.",
         "تغيير الكمية يحدّث الإجمالي، والكمية فوق المخزون أو فوق 10 تُرفض بدون تغيير.",
         "The cart keeps quantities per product and option; the server calculates SAR totals and enforces stock.",
         "Changing quantities updates the total; quantities above stock or ten are rejected without changes."),
        ("يستطيع المتسوق إضافة المنتجات للمفضلة وتبقى بعد تحديث الصفحة.",
         "المفضلة تتبدل بالضغط وتبقى محفوظة بعد إعادة التحميل.",
         "Shoppers can favourite products and favourites persist after reload.",
         "Favourites toggle on click and remain after a reload."),
        ("إتمام طلب تجريبي باسم وهمي يسجل الطلب في سجل الطلبات ويخصم المخزون بدون أي دفع حقيقي.",
         "الطلب يظهر في سجل الطلبات برقم متزايد وإجمالي صحيح، والسلة تفرغ، ولا يتم أي دفع.",
         "A demo checkout with a fictional name records an order, reduces stock and takes no real payment.",
         "The order appears in order history with an increasing number and correct total; the cart empties; no payment is taken."),
        ("الواجهة تعمل على الجوال والكمبيوتر وتدعم " + ("العربية من اليمين لليسار." if ar else "الإنجليزية."),
         "الصفحة تتكيف مع عرض الجوال بدون تمرير أفقي، واتجاه النص يناسب لغة المتجر.",
         "The interface works on phones and desktops in " + ("Arabic right-to-left." if ar else "English."),
         "The page adapts to phone width without horizontal scrolling and uses the store language direction."),
    ]
    return [{"id": f"REQ-{i:02d}", "description": r[0] if ar else r[2], "acceptance": r[1] if ar else r[3]}
            for i, r in enumerate(rows, 1)]


SCOPE = ("No real payment, accounts, delivery, uploads, admin dashboard or external services: checkout records a demo order only.",
         "Product pictures are original local illustrations generated for this prototype, not photographs.",
         "Stock is tracked per product across its options. Demo data resets when a fresh preview opens.")


def shop_plan(spec, draft, *, notes=()):
    ar = spec.language == "ar"
    requirements = _requirements(spec)
    spec = spec.model_copy(update={"requirement_ids": [r["id"] for r in requirements]})
    by_category = "; ".join(f"{c} ({sum(p.category == c for p in spec.products)})" for c in spec.categories)
    summary = _clip(draft.summary, 1500)
    if len(summary) < 10:
        summary = (f"متجر {spec.title} الإلكتروني: يتصفح المتسوق المنتجات بالصور والأسعار و{spec.variant_label}، "
                   "يضيف للسلة والمفضلة، ثم يكمل طلبًا تجريبيًا." if ar else
                   f"{spec.title} online store: shoppers browse products with pictures, prices and "
                   f"{spec.variant_label.lower()} options, use cart and favourites, then place a demo order.")
    design = (
        f"Interactive online store '{spec.title}' ({'Arabic RTL' if ar else 'English'}). Pages: catalogue home with hero, "
        f"search, category/{spec.variant_label} filters and sorting; product details dialog with {spec.variant_label} selection; "
        "favourites view; cart drawer with quantities and server totals; demo checkout and order history. "
        f"Catalogue: {len(spec.products)} products in {len(spec.categories)} categories: {by_category}. "
        "Reviewed standard-library Python WSGI JSON API with session JSON persistence and a separate JavaScript/CSS "
        "frontend on the isolated preview origin. Original SVG product images are generated locally from each product's "
        "type and colour. Quality runs backend acceptance tests in restricted Docker before preview."
    )
    assumptions = list(dict.fromkeys(list(SCOPE) + [_clip("Not included in this prototype (requested): " + item, 400)
                                                     for item in draft.not_supported if item.strip()] + list(notes)))[:20]
    plan = Plan(title=spec.title, kind="web", summary=summary, requirements=requirements,
                design=design + SHOP_MARKER + spec.model_dump_json(), assumptions=assumptions, clarifications=[])
    return plan


def approved_shop_spec(plan):
    design = plan["design"] if isinstance(plan, dict) else plan.design
    if design.count(SHOP_MARKER) != 1:
        raise ValueError("Online store plans require exactly one catalogue contract")
    return ShopSpec.model_validate_json(design.split(SHOP_MARKER, 1)[1])


def has_shop_contract(plan):
    return SHOP_MARKER in (plan.get("design", "") if isinstance(plan, dict) else plan.design)


# ---------------------------------------------------------------------------
# Original product illustrations.

PALETTES = {
    "black": ("#2b2d33", "#15161a", "#e9ebef"), "white": ("#f7f5f0", "#c9c3b8", "#dfe7ee"),
    "navy": ("#26385f", "#172341", "#e6ebf5"), "blue": ("#3d7fd6", "#285aa3", "#e4eefb"),
    "red": ("#c9463d", "#922f29", "#fae8e5"), "green": ("#3f8a5a", "#2a603e", "#e4f2e8"),
    "beige": ("#d8c19c", "#ae9670", "#f5efe4"), "pink": ("#e88aa6", "#bf6282", "#fcebf1"),
    "grey": ("#8d939c", "#62686f", "#eceef1"), "brown": ("#8a5a3c", "#62402a", "#f3eae2"),
    "yellow": ("#e7b832", "#b58b17", "#fcf4da"), "purple": ("#7d5bc4", "#583e94", "#eee8fa"),
    "olive": ("#7b8a40", "#58632c", "#f0f2e2"),
}

SHAPES = {
    "tshirt": '<path d="M195 215L255 182Q300 222 345 182L405 215L472 292L420 330L400 310V548H200V310L180 330L128 292Z"/>',
    "shirt": '<path d="M200 205L262 178L300 222L338 178L400 205L470 480L428 492L402 335V566H198V335L172 492L130 480Z"/>'
             '<path d="M262 178L300 250L338 178" fill="none" stroke="{dark}" stroke-width="6"/>'
             '<g fill="{dark}"><circle cx="300" cy="300" r="6"/><circle cx="300" cy="360" r="6"/><circle cx="300" cy="420" r="6"/><circle cx="300" cy="480" r="6"/></g>',
    "hoodie": '<path d="M200 215L250 190Q300 120 350 190L400 215L468 485L428 496L402 340V560H198V340L172 496L132 485Z"/>'
              '<path d="M250 192Q300 150 350 192Q300 250 250 192Z" fill="{dark}"/>'
              '<path d="M235 450H365L350 520H250Z" fill="none" stroke="{dark}" stroke-width="6"/>',
    "jacket": '<path d="M198 205L262 178L300 230L338 178L402 205L470 488L428 498L404 340V570H196V340L172 498L130 488Z"/>'
              '<path d="M262 178L285 300L300 570M338 178L315 300L300 570" fill="none" stroke="{dark}" stroke-width="7"/>',
    "dress": '<path d="M262 170H338L352 265L442 568H158L248 265Z"/><path d="M248 265H352" stroke="{dark}" stroke-width="12"/>'
             '<path d="M262 170L270 130M338 170L330 130" stroke="{dark}" stroke-width="6"/>',
    "abaya": '<path d="M255 165Q300 145 345 165L398 220L478 330L430 360L400 300L462 612H138L200 300L170 360L122 330L202 220Z"/>'
             '<path d="M300 170V612" stroke="{dark}" stroke-width="5"/>',
    "thobe": '<path d="M238 170L272 160Q300 186 328 160L362 170L432 262L400 284L386 254L392 612H208L214 254L200 284L168 262Z"/>'
             '<path d="M300 182V320" stroke="{dark}" stroke-width="6"/><g fill="{dark}"><circle cx="300" cy="215" r="5"/><circle cx="300" cy="260" r="5"/></g>',
    "trousers": '<path d="M218 185H382L398 590H318L300 310L282 590H202Z"/><path d="M218 210H382" stroke="{dark}" stroke-width="10"/>',
    "skirt": '<path d="M238 225H362L432 525H168Z"/><path d="M238 240H362" stroke="{dark}" stroke-width="14"/>'
             '<path d="M270 255L240 520M300 255V520M330 255L360 520" stroke="{dark}" stroke-width="3" opacity=".5"/>',
    "shoes": '<path d="M140 470Q150 385 225 382L300 404Q365 425 428 432Q480 442 480 485V505H140Z"/>'
             '<rect x="132" y="500" width="356" height="28" rx="12" fill="{dark}"/>'
             '<path d="M250 395L275 440M285 405L305 445M320 414L338 450" stroke="#fff" stroke-width="6" opacity=".8"/>',
    "bag": '<path d="M178 300H422L446 572H154Z"/><path d="M240 300Q240 210 300 210Q360 210 360 300" fill="none" stroke="{dark}" stroke-width="16"/>'
           '<rect x="270" y="340" width="60" height="30" rx="8" fill="{dark}"/>',
    "hat": '<path d="M180 400Q190 250 300 250Q410 250 420 400Z"/><path d="M380 395Q470 395 495 425H380Z" fill="{dark}"/>'
           '<circle cx="300" cy="252" r="10" fill="{dark}"/>',
    "scarf": '<path d="M140 220H460L300 560Z"/><path d="M160 240H440M200 300H400M240 360H360M280 420H320" stroke="{dark}" stroke-width="5" opacity=".6"/>',
    "watch": '<rect x="262" y="170" width="76" height="380" rx="20" fill="{dark}"/><circle cx="300" cy="360" r="95"/>'
             '<circle cx="300" cy="360" r="72" fill="#fff"/><path d="M300 360V310M300 360L335 380" stroke="{dark}" stroke-width="8" stroke-linecap="round"/>',
    "perfume": '<rect x="190" y="245" width="220" height="300" rx="40"/><rect x="265" y="185" width="70" height="60" rx="8" fill="{dark}"/>'
               '<rect x="230" y="345" width="140" height="80" rx="10" fill="#fff" opacity=".7"/>',
    "book": '<rect x="185" y="170" width="250" height="380" rx="10"/><rect x="165" y="170" width="40" height="380" rx="8" fill="{dark}"/>'
            '<path d="M240 260H400M240 300H380" stroke="#fff" stroke-width="10" opacity=".8"/>',
    "gadget": '<rect x="210" y="160" width="180" height="390" rx="34" fill="{dark}"/><rect x="226" y="196" width="148" height="310" rx="12"/>',
    "box": '<path d="M170 280L300 220L430 280V480L300 545L170 480Z"/><path d="M170 280L300 340L430 280M300 340V545" fill="none" stroke="{dark}" stroke-width="6"/>'
           '<path d="M235 250L365 310" stroke="#fff" stroke-width="14" opacity=".7"/>',
}


def product_svg(product):
    main, dark, tint = PALETTES[product.palette]
    shape = SHAPES[product.motif].replace("{dark}", dark)
    hanger = ('<path d="M300 150V128Q300 108 316 108Q330 108 330 122" fill="none" stroke="#5f646d" stroke-width="6" stroke-linecap="round"/>'
              '<path d="M300 150L205 198M300 150L395 198" stroke="#5f646d" stroke-width="6" stroke-linecap="round"/>'
              if product.motif in GARMENTS else "")
    label = html.escape(product.title[:60])
    # A soft highlight over the main silhouette (first element, without its own paint).
    highlight = re.sub(r'\s(?:fill|stroke|stroke-width|opacity)="[^"]*"', "", shape.split("/>")[0]) + "/>"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="720" viewBox="0 0 600 720" role="img" aria-label="{label}">'
            f'<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{tint}"/>'
            f'<stop offset="1" stop-color="#ffffff"/></linearGradient><linearGradient id="shine" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0" stop-color="#fff" stop-opacity=".28"/><stop offset=".55" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>'
            '<rect width="600" height="720" fill="url(#bg)"/><ellipse cx="300" cy="640" rx="190" ry="22" fill="#000" opacity=".08"/>'
            f'{hanger}<g fill="{main}" stroke="{dark}" stroke-width="3" stroke-linejoin="round">{shape}</g>'
            f'<g fill="url(#shine)" stroke="none">{highlight}</g></svg>')


# ---------------------------------------------------------------------------
# Compiler and reviewed guides.


def compile_shop(spec, plan):
    spec = ShopSpec.model_validate(spec.model_dump())
    ids = [r["id"] for r in plan["requirements"]]
    if plan.get("kind", "web") != "web" or set(spec.requirement_ids) != set(ids) or len(spec.requirement_ids) != len(ids):
        raise ValueError("The store catalogue must trace every approved requirement exactly once")
    if has_shop_contract(plan) and approved_shop_spec(plan) != spec:
        raise ValueError("Store catalogue differs from the approved contract")
    base = Path(__file__).parent / "templates" / "shop"
    files = [SourceFile(path=target, content=(base / source).read_text(encoding="utf-8")) for target, source in {
        "app.py": "app.py.txt", "tests/test_app.py": "tests.py.txt", "static/index.html": "index.html",
        "static/app.js": "app.js", "static/style.css": "style.css"}.items()]
    files.append(SourceFile(path="STORE_SPEC.json", content=json.dumps(spec.model_dump(), indent=2, ensure_ascii=False)))
    for index, product in enumerate(spec.products, 1):
        files.append(SourceFile(path=f"static/products/{index}.svg", content=product_svg(product)))
    return CodeOutput(files=files, requirement_ids=spec.requirement_ids)


def shop_guides(context):
    files = {f["path"]: f["content"] for f in context["files"]}
    spec = ShopSpec.model_validate_json(files["STORE_SPEC.json"])
    expected = compile_shop(spec, context["plan"])
    if set(files) != {f.path for f in expected.files} or any(files[f.path] != f.content for f in expected.files):
        raise ValueError("Store guides require the exact tested reviewed source")
    if context["quality"]["status"] != "passed" or not context["quality"]["executed"]:
        raise ValueError("Store guides require executed passing tests")
    trace = "\n".join(f"- {r['id']}: {r['description']}" for r in context["plan"]["requirements"])
    catalogue = "\n".join(f"- {p.title} ({p.category}) · SAR {p.price_cents / 100:.2f}"
                          + (f" · {spec.variant_label}: {', '.join(p.variants)}" if p.variants else "") for p in spec.products)
    arabic = ("\n## بالعربي\n\nافتح المعاينة، تصفح المنتجات، اختر " + spec.variant_label + " ثم أضف للسلة. "
              "إتمام الطلب تجريبي فقط باسم وهمي ولا يتم أي دفع. البيانات مؤقتة وتعود للبداية عند فتح معاينة جديدة.\n"
              if spec.language == "ar" else "")
    return Documentation(
        user_guide=f"""# {spec.title}

Open the web preview after completion. Browse product cards, search by name, filter by category or
{spec.variant_label.lower()} and sort by price or name. Open a product to see its description and choose a
{spec.variant_label.lower()}, then add it to the cart or favourites. In the cart adjust quantities or remove lines.
Checkout records a DEMO order with a fictional name only: no money, cards or personal data. Orders lists past demo orders.
Stock and totals are validated by the Python backend; data lasts for this preview session (one hour / 240 requests).

## Catalogue

{catalogue}
{arabic}
Planning proposed the catalogue, Development compiled the approved contract and Quality executed the tests.
Provider: {context["provider"]}. AI-assisted reviewed runtime, not unrestricted code generation.
""",
        developer_guide=f"""# Developer guide

app.py exports the WSGI application. static/index.html, app.js and style.css implement the browser UI;
static/products/*.svg are original product illustrations. STORE_SPEC.json (shop-v1) is the approved catalogue:
products, categories, {spec.variant_label} options, integer SAR cents prices, stock and trace IDs.
state.json in the working directory stores stock, cart lines (product + option), favourites and orders.
GET /api/state; POST /api/cart (id, variant, quantity); POST /api/favourite (id); POST /api/checkout (customer).
Invalid input returns 400/404 JSON and never mutates state. Run `python -m pytest tests/test_app.py -q`
only inside the isolated Docker sandbox. Browser scripts run on the separate loopback preview origin with a strict CSP.
No authentication, real payment, delivery, uploads or production deployment.

## Approved requirements
{trace}

QUALITY.json contains the executed evidence. Passing checks do not prove arbitrary software correctness.
""",
    )
