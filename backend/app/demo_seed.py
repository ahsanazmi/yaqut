# ruff: noqa: S105, S311, E501  (fixed demo password, non-crypto randomness for artwork, prose strings)
"""Demo data for local testing: `python -m app.cli seed-demo`.

Creates staff, artists, customers, a catalogue with generated artwork, and orders in
every state, plus reviews, messages, a coupon and CMS content. Everything is written
through the same services and API endpoints the apps use, so stock, order splitting,
ledger entries and ratings are consistent.

Refuses to run when ENVIRONMENT=production. Safe to run twice: it stops if the demo
admin already exists.
"""

import io
import math
import random
import uuid
from datetime import UTC, datetime

from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.core.storage import ensure_buckets, upload_public_image
from app.modules.catalog import service as catalog
from app.modules.catalog.models import Category, ProductImage
from app.modules.catalog.schemas import ProductIn
from app.modules.cms.models import CmsPage, Faq
from app.modules.identity.models import CustomerProfile, Role, User
from app.modules.promotions.models import Coupon
from app.modules.sellers.models import SellerProfile, SellerStore

PASSWORD = "Demo1234"
API = "/api/v1"
ADMIN_EMAIL = "admin@example.com"

# ----------------------------------------------------------------- artwork

PALETTES = [
    ("#F7F1E3", "#0F5132", "#C9A227"),  # ivory, emerald, gold
    ("#F3EBDD", "#1E3A5F", "#C9A227"),  # parchment, lapis, gold
    ("#FBF6EC", "#7A1F2B", "#B8892B"),  # cream, garnet, old gold
    ("#EFE6D2", "#123B33", "#D4AF37"),  # sand, deep teal, gold
    ("#F8F3E8", "#2B2B2B", "#B08D57"),  # ivory, ink, bronze
    ("#F1E9DA", "#4B2E83", "#C9A227"),  # parchment, indigo, gold
]


def _star(cx: float, cy: float, r_out: float, r_in: float, points: int = 8, rot: float = 0.0):
    pts = []
    for i in range(points * 2):
        r = r_out if i % 2 == 0 else r_in
        a = rot + math.pi * i / points
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def artwork(seed: int, size=(1200, 1500)) -> bytes:
    """A framed geometric composition: arch, rosette and a star lattice. No text."""
    rnd = random.Random(seed)
    bg, ink, gold = PALETTES[seed % len(PALETTES)]
    w, h = size
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    m = 60
    d.rectangle([m, m, w - m, h - m], outline=ink, width=14)
    d.rectangle([m + 28, m + 28, w - m - 28, h - m - 28], outline=gold, width=4)

    # faint star lattice
    step = rnd.choice([110, 130, 150])
    for y in range(m + 40, h - m - 20, step):
        for x in range(m + 40, w - m - 20, step):
            d.polygon(_star(x, y, step * 0.28, step * 0.14), outline=gold)

    # pointed arch
    ax0, ax1, ay = 220, w - 220, 640
    rad = (ax1 - ax0) * 0.62
    left = [
        (ax0 + rad - rad * math.cos(math.radians(t)), ay - rad * math.sin(math.radians(t)) * 0.9)
        for t in range(0, 61)
    ]
    right = [
        (ax1 - rad + rad * math.cos(math.radians(t)), ay - rad * math.sin(math.radians(t)) * 0.9)
        for t in range(60, -1, -1)
    ]
    arch = [(ax0, h - 230), *left, *right, (ax1, h - 230)]
    d.polygon(arch, fill=ink)
    inset = [(x + (18 if x < w / 2 else -18), y + 18) for x, y in arch]
    d.line([*inset, inset[0]], fill=gold, width=5)

    # rosette
    cx, cy = w / 2, 820
    for k, (ro, ri) in enumerate([(300, 150), (230, 120), (160, 80)]):
        d.polygon(_star(cx, cy, ro, ri, 8, math.pi / 8 * k), outline=gold, fill=None, width=6 - k)
    d.ellipse([cx - 52, cy - 52, cx + 52, cy + 52], fill=gold)
    d.ellipse([cx - 30, cy - 30, cx + 30, cy + 30], fill=ink)

    # stroke flourishes, like a reed pen sweep, varied per piece
    for _ in range(3):
        y = rnd.randint(1090, 1180)
        d.arc([300, y - 60, w - 300, y + 60], start=200, end=340, fill=gold, width=rnd.randint(8, 16))

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def logo(seed: int) -> bytes:
    bg, ink, gold = PALETTES[seed % len(PALETTES)]
    img = Image.new("RGB", (400, 400), ink)
    d = ImageDraw.Draw(img)
    d.polygon(_star(200, 200, 170, 90), outline=gold, width=8)
    d.ellipse([160, 160, 240, 240], fill=bg)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def banner(seed: int) -> bytes:
    bg, ink, gold = PALETTES[seed % len(PALETTES)]
    img = Image.new("RGB", (1600, 400), ink)
    d = ImageDraw.Draw(img)
    for x in range(-40, 1700, 120):
        for y in range(-40, 460, 120):
            d.polygon(_star(x, y, 46, 22), outline=gold, width=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ----------------------------------------------------------------- data

SELLERS = [
    {
        "email": "noor@example.com",
        "name": "Noor Fatima",
        "store": ("noor-calligraphy-studio", "Noor Calligraphy Studio", "Hyderabad"),
        "tagline": "Thuluth and Naskh in gold leaf, written by hand in Hyderabad",
        "description": "Noor trained under a master khattat in Istanbul and has written Quranic verses for "
        "homes and masjids across India for twelve years. Every piece is drafted with a qalam, "
        "illuminated with 24k gold leaf and signed.",
    },
    {
        "email": "zaid@example.com",
        "name": "Zaid Rahman",
        "store": ("zaid-khattat-atelier", "Zaid Khattat Atelier", "Lucknow"),
        "tagline": "Nastaliq poetry and carved wood from Lucknow",
        "description": "A small family atelier carrying on Lucknow's Nastaliq tradition: Urdu couplets, names "
        "and duas on handmade paper, plus CNC-cut and hand-finished sheesham panels.",
    },
]

PENDING_SELLER = {"email": "hamza@example.com", "name": "Hamza Siddiqui", "legal": "Hamza Siddiqui"}
CUSTOMERS = [("ayesha@example.com", "Ayesha Khan"), ("imran@example.com", "Imran Ali")]

SIZES = {"name": "Size", "values": ["12 × 16 in", "18 × 24 in"]}


def _p(seller, cat, title, subtitle, desc, price, stock, script, lang, materials, **kw):
    return dict(
        seller=seller,
        cat=cat,
        title=title,
        subtitle=subtitle,
        desc=desc,
        price=price,
        stock=stock,
        script=script,
        lang=lang,
        materials=materials,
        **kw,
    )


PRODUCTS = [
    _p(
        0,
        "quranic-calligraphy",
        "Ayat al-Kursi in Gold Leaf Thuluth",
        "آية الكرسي",
        "The Throne Verse written in classical Thuluth and illuminated with 24k gold leaf on hand-burnished "
        "ahar paper. Mounted on acid-free board and framed in walnut.",
        850000,
        3,
        "thuluth",
        "arabic",
        "Ahar paper, 24k gold leaf, walnut frame",
        featured=True,
        sizes=True,
    ),
    _p(
        0,
        "islamic-calligraphy",
        "Bismillah Roundel, Emerald and Gold",
        "بسم الله الرحمن الرحيم",
        "A circular Bismillah composition in jali Thuluth, emerald ground with gold outlines. A calm, "
        "welcoming piece for an entrance or reading corner.",
        320000,
        6,
        "thuluth",
        "arabic",
        "Archival pigment, gold ink, MDF board",
        featured=True,
    ),
    _p(
        0,
        "canvas-calligraphy",
        "Surah Al-Ikhlas on Stretched Canvas",
        "سورة الإخلاص",
        "Surah Al-Ikhlas in flowing Naskh with geometric borders, painted with acrylic and metallic leaf on "
        "gallery-wrapped cotton canvas. Ready to hang.",
        450000,
        5,
        "naskh",
        "arabic",
        "Cotton canvas, acrylic, metallic leaf",
        sizes=True,
    ),
    _p(
        0,
        "handmade-calligraphy",
        "Original: Allah in Diwani Jali (one of a kind)",
        "الله",
        "A single original study of the Name in Diwani Jali, ink and gold on marbled (ebru) paper made in "
        "the studio. There is only one; it will not be reproduced.",
        1250000,
        1,
        "diwani",
        "arabic",
        "Ebru paper, sumi ink, 22k shell gold",
        featured=True,
    ),
    _p(
        0,
        "islamic-wall-art",
        "Kufic Square: The 99 Names Grid",
        "أسماء الله الحسنى",
        "Square Kufic composition weaving the Names into an interlocking maze. Screen-printed in gold on deep "
        "emerald linen board, a modern take on a 13th-century form.",
        280000,
        10,
        "kufic",
        "arabic",
        "Linen board, gold screen ink",
    ),
    _p(
        0,
        "calligraphy-frames",
        "Mashallah Mini Frame, Set of Two",
        "ما شاء الله",
        "Two small framed pieces in Ruq'ah, perfect for gifting at a new home or a new baby. Brass-finish "
        "frames, glass front.",
        180000,
        12,
        "ruqah",
        "arabic",
        "Paper, brass-finish frame, glass",
    ),
    _p(
        1,
        "urdu-calligraphy",
        "Ghalib Couplet in Nastaliq",
        "ہزاروں خواہشیں ایسی کہ ہر خواہش پہ دم نکلے",
        "Mirza Ghalib's most loved sher written in Lucknawi Nastaliq on handmade wasli paper with a hand-ruled "
        "jadwal border in gold.",
        240000,
        7,
        "nastaliq",
        "urdu",
        "Wasli paper, carbon ink, gold jadwal",
        featured=True,
    ),
    _p(
        1,
        "wooden-calligraphy",
        "Ayatul Kursi Carved Sheesham Panel",
        "آية الكرسي",
        "CNC-cut and hand-finished Indian rosewood (sheesham) panel with Ayat al-Kursi in a circular layout. "
        "Natural oil finish, wall cleat included.",
        560000,
        4,
        "thuluth",
        "arabic",
        "Sheesham wood, natural oil",
        sizes=True,
    ),
    _p(
        1,
        "customized-calligraphy",
        "Your Name in Nastaliq (made to order)",
        "آپ کا نام",
        "Send us a name or a short phrase in Urdu, Arabic or English and we will write it in Nastaliq on "
        "handmade paper, framed. We share a draft photo before finishing.",
        190000,
        0,
        "nastaliq",
        "urdu",
        "Handmade paper, ink, oak frame",
        custom=True,
        product_type="made_to_order",
    ),
    _p(
        1,
        "calligraphy-boards",
        "Rabbi Zidni Ilma Study Board",
        "رَبِّ زِدْنِي عِلْمًا",
        '"My Lord, increase me in knowledge." A lightweight acrylic-faced board for a study desk or '
        "classroom, in clean modern Naskh.",
        140000,
        20,
        "modern",
        "arabic",
        "Acrylic, printed paper, MDF",
    ),
    _p(
        1,
        "arabic-calligraphy",
        "Diwani Wa Huwa Ma'akum Print",
        "وهو معكم أين ما كنتم",
        '"And He is with you wherever you are." Giclée print of an original Diwani piece, signed and '
        "numbered (edition of 100).",
        95000,
        25,
        "diwani",
        "arabic",
        "Hahnemühle cotton rag paper",
    ),
    _p(
        1,
        "islamic-wall-art",
        "Lucknow Arch Triptych",
        "",
        "Three tall panels echoing the arches of the Bara Imambara, with Nastaliq bands of Surah Al-Fatiha "
        "running across all three.",
        720000,
        2,
        "nastaliq",
        "arabic",
        "Canvas, acrylic, gold leaf",
    ),
]

FAQS = [
    (
        "Orders",
        "How is my order shipped if I buy from two artists?",
        "Each artist packs and ships their own pieces, so you may receive more than one parcel. You can "
        "track every parcel separately from My orders.",
    ),
    (
        "Orders",
        "Can I pay cash on delivery?",
        "Yes, on orders up to ₹15,000. Larger orders are paid online through Razorpay.",
    ),
    (
        "Returns",
        "What if my piece arrives damaged?",
        "Open the order within the return window and request a return with photos. The artist responds "
        "within two working days and you are refunded once the piece is back.",
    ),
    (
        "Custom work",
        "How do personalised pieces work?",
        "Enter the name or verse on the product page. The artist may message you with a draft before "
        "finishing. Personalised pieces cannot be returned unless they arrive damaged.",
    ),
]

PAGES = [
    (
        "shipping-policy",
        "Shipping policy",
        "<p>Artists dispatch ready pieces within their stated lead time, usually 2–5 days. Made-to-order "
        "pieces take longer and say so on the product page.</p><p>Every parcel is tracked; you get an email "
        "when it ships.</p>",
    ),
    (
        "returns-policy",
        "Returns & refunds",
        "<p>Most pieces can be returned within 7 days of delivery. Personalised and one-of-a-kind items are "
        "returnable only if damaged in transit.</p><p>Refunds go back to the original payment method.</p>",
    ),
    (
        "about",
        "About us",
        "<p>We bring together independent calligraphers from across India and give them a fair, simple "
        "place to sell their work.</p>",
    ),
]


# ----------------------------------------------------------------- helpers


class Client(AsyncClient):
    """In-process API client that logs in and echoes the CSRF cookie, like the browser app."""

    async def request(self, method, url, **kw):
        token = self.cookies.get("csrf_token")
        if token:
            self.headers["X-CSRF-Token"] = token
        r = await super().request(method, url, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {url} -> {r.status_code}: {r.text[:400]}")
        return r


async def login(app, email: str) -> Client:
    c = Client(transport=ASGITransport(app=app), base_url="http://demo")
    await c.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    return c


async def make_user(session, email: str, name: str, *roles: str) -> User:
    role_rows = (await session.scalars(select(Role).where(Role.code.in_(roles)))).all()
    user = User(
        email=email,
        full_name=name,
        password_hash=hash_password(PASSWORD),
        email_verified_at=datetime.now(UTC),
        roles=list(role_rows),
    )
    session.add(user)
    await session.flush()
    session.add(CustomerProfile(user_id=user.id))
    return user


# ----------------------------------------------------------------- main


async def seed_demo() -> None:
    if settings.is_production:
        raise SystemExit("seed-demo is for development only and refuses to run in production.")
    from app.main import app

    async with SessionLocal() as s:
        if await s.scalar(select(User.id).where(User.email == ADMIN_EMAIL)):
            raise SystemExit("Demo data already exists (admin@example.com). Nothing to do.")

    ensure_buckets()
    print("Creating users, stores and products…")
    async with SessionLocal() as s:
        admin = await make_user(s, ADMIN_EMAIL, "Demo Admin", "super_admin")
        await make_user(s, "support@example.com", "Sana Support", "support")
        sellers: list[SellerProfile] = []
        for i, spec in enumerate(SELLERS):
            u = await make_user(s, spec["email"], spec["name"], "customer", "seller")
            sp = SellerProfile(
                user_id=u.id,
                legal_name=spec["name"],
                contact_phone=f"98765{43210 + i}",
                pan_last4="234F",
                status="approved",
                address={
                    "line1": "Studio 4, Old City",
                    "city": spec["store"][2],
                    "state": "Telangana" if i == 0 else "Uttar Pradesh",
                    "postal_code": "500002" if i == 0 else "226003",
                },
                submitted_at=datetime.now(UTC),
                approved_at=datetime.now(UTC),
                approved_by=admin.id,
            )
            s.add(sp)
            await s.flush()
            slug, name, city = spec["store"]
            s.add(
                SellerStore(
                    seller_id=sp.id,
                    slug=slug,
                    name=name,
                    city=city,
                    tagline=spec["tagline"],
                    description=spec["description"],
                    logo_key=upload_public_image(logo(i), "stores").key,
                    banner_key=upload_public_image(banner(i + 2), "stores").key,
                    policies={
                        "shipping": "Dispatched in 3–5 days, insured courier.",
                        "returns": "7-day returns on ready pieces.",
                    },
                )
            )
            sellers.append(sp)

        pu = await make_user(s, PENDING_SELLER["email"], PENDING_SELLER["name"], "customer")
        pending = SellerProfile(
            user_id=pu.id,
            legal_name=PENDING_SELLER["legal"],
            contact_phone="9123456780",
            pan_last4="567K",
            status="submitted",
            submitted_at=datetime.now(UTC),
            address={
                "line1": "22 Park Street",
                "city": "Kolkata",
                "state": "West Bengal",
                "postal_code": "700016",
            },
        )
        s.add(pending)
        await s.flush()
        s.add(
            SellerStore(seller_id=pending.id, slug="hamza-ink-house", name="Hamza Ink House", city="Kolkata")
        )

        for email, name in CUSTOMERS:
            await make_user(s, email, name, "customer")

        cats = {c.slug: c.id for c in (await s.scalars(select(Category))).all()}
        products = []
        for n, spec in enumerate(PRODUCTS):
            seller = sellers[spec["seller"]]
            prefix = "NCS" if spec["seller"] == 0 else "ZKA"
            base = dict(
                weight_grams=1800,
                length_mm=500,
                width_mm=400,
                height_mm=40,
                stock=spec["stock"],
                tracking_mode="made_to_order" if spec.get("custom") else "tracked",
            )
            if spec.get("sizes"):
                variants = [
                    dict(
                        sku=f"{prefix}-{n:02d}-S",
                        option1=SIZES["values"][0],
                        price_paise=spec["price"],
                        **base,
                    ),
                    dict(
                        sku=f"{prefix}-{n:02d}-L",
                        option1=SIZES["values"][1],
                        price_paise=int(spec["price"] * 1.45),
                        **{**base, "weight_grams": 2600},
                    ),
                ]
            else:
                variants = [
                    dict(
                        sku=f"{prefix}-{n:02d}",
                        price_paise=spec["price"],
                        compare_at_price_paise=int(spec["price"] * 1.2) if n % 4 == 1 else None,
                        **base,
                    )
                ]
            data = ProductIn(
                title=spec["title"],
                subtitle=spec["subtitle"] or None,
                description=f"<p>{spec['desc']}</p>",
                category_id=cats[spec["cat"]],
                product_type=spec.get("product_type", "physical"),
                script_style=spec["script"],
                language=spec["lang"],
                materials=spec["materials"],
                hsn_code="4911",
                tax_rate_bps=1200,
                lead_time_days=10 if spec.get("custom") else 3,
                tags=["gift", spec["script"], spec["lang"]],
                options=[SIZES] if spec.get("sizes") else [],
                variants=variants,
                custom_fields=[
                    dict(
                        label="Name or phrase to write",
                        field_type="text",
                        required=True,
                        max_length=60,
                        rtl=False,
                    )
                ]
                if spec.get("custom")
                else [],
            )
            p = await catalog.create_product(s, seller, data, seller.user_id)
            for k in range(2):
                obj = upload_public_image(artwork(n * 7 + k * 3 + 1), f"products/{p.id}")
                p.images.append(
                    ProductImage(
                        storage_key=obj.key,
                        width=obj.width,
                        height=obj.height,
                        alt_text=spec["title"],
                        sort_order=k,
                    )
                )
            await s.flush()
            await catalog.submit_for_review(p)
            catalog.approve(p)
            p.is_featured = bool(spec.get("featured"))
            products.append(p)

        # one product left in the moderation queue
        draft = ProductIn(
            title="Shahada Panel in Square Kufic",
            description="<p>The Shahada in square Kufic, laser-engraved on brass and set in teak.</p>",
            category_id=cats["islamic-wall-art"],
            script_style="kufic",
            language="arabic",
            variants=[
                dict(
                    sku="ZKA-90",
                    price_paise=380000,
                    stock=3,
                    weight_grams=2000,
                    length_mm=450,
                    width_mm=450,
                    height_mm=30,
                )
            ],
        )
        dp = await catalog.create_product(s, sellers[1], draft, sellers[1].user_id)
        obj = upload_public_image(artwork(99), f"products/{dp.id}")
        dp.images.append(ProductImage(storage_key=obj.key, width=obj.width, height=obj.height, sort_order=0))
        await s.flush()
        await catalog.submit_for_review(dp)

        s.add(
            Coupon(
                code="WELCOME10",
                description="10% off your first order (max ₹500)",
                owner_type="platform",
                discount_type="percent",
                value=1000,
                max_discount_paise=50000,
                min_order_paise=100000,
                per_user_limit=1,
                created_by=admin.id,
            )
        )
        for i, (cat, q, a) in enumerate(FAQS):
            s.add(Faq(category=cat, question=q, answer=a, sort_order=i))
        for slug, title, body in PAGES:
            if not await s.scalar(select(CmsPage.id).where(CmsPage.slug == slug)):
                s.add(CmsPage(slug=slug, title=title, body_html=body, is_published=True, updated_by=admin.id))
        await s.commit()
        variants = {p.title: [v.id for v in p.variants] for p in products}
        product_ids = {p.title: p.id for p in products}

    print("Placing orders and moving them through fulfilment…")
    noor = await login(app, SELLERS[0]["email"])
    zaid = await login(app, SELLERS[1]["email"])

    async def buyer(email, name, city, state, pin):
        c = await login(app, email)
        addr = (
            await c.post(
                f"{API}/account/addresses",
                json={
                    "full_name": name,
                    "phone": "9876501234",
                    "line1": "12 Charminar Road",
                    "city": city,
                    "state": state,
                    "postal_code": pin,
                    "is_default_shipping": True,
                },
            )
        ).json()["id"]
        return c, addr

    async def order(c, addr, titles: list[str]):
        for t in titles:
            await c.post(f"{API}/cart/items", json={"variant_id": str(variants[t][0]), "quantity": 1})
        r = await c.post(
            f"{API}/checkout/orders",
            json={"address_id": addr, "payment_method": "cod"},
            headers={"Idempotency-Key": uuid.uuid4().hex},
        )
        return r.json()["order"]

    async def advance(so, to: str):
        sc = noor if so["items"][0]["sku"].startswith("NCS") else zaid
        await sc.post(f"{API}/seller/orders/{so['id']}/accept", json={})
        if to in ("shipped", "delivered"):
            await sc.post(
                f"{API}/seller/orders/{so['id']}/ship",
                json={"carrier": "Delhivery", "tracking_number": f"DL{random.randint(10**9, 10**10)}"},
            )
        if to == "delivered":
            await sc.post(f"{API}/seller/orders/{so['id']}/deliver")

    ayesha, a_addr = await buyer(*CUSTOMERS[0], "Hyderabad", "Telangana", "500002")
    imran, i_addr = await buyer(*CUSTOMERS[1], "Lucknow", "Uttar Pradesh", "226001")

    # Ayesha: a two-artist order, delivered (split into two parcels) → reviews
    o1 = await order(ayesha, a_addr, ["Bismillah Roundel, Emerald and Gold", "Ghalib Couplet in Nastaliq"])
    for so in o1["seller_orders"]:
        await advance(so, "delivered")
    # Ayesha: shipped, and a brand-new one the seller still has to accept
    o2 = await order(ayesha, a_addr, ["Kufic Square: The 99 Names Grid"])
    await advance(o2["seller_orders"][0], "shipped")
    await order(ayesha, a_addr, ["Rabbi Zidni Ilma Study Board"])
    # Imran: delivered (left unreviewed so you can write one), accepted, and new
    o4 = await order(imran, i_addr, ["Mashallah Mini Frame, Set of Two", "Diwani Wa Huwa Ma'akum Print"])
    for so in o4["seller_orders"]:
        await advance(so, "delivered")
    o5 = await order(imran, i_addr, ["Surah Al-Ikhlas on Stretched Canvas"])
    await advance(o5["seller_orders"][0], "accepted")
    await order(imran, i_addr, ["Ayatul Kursi Carved Sheesham Panel"])

    print("Adding reviews, replies and messages…")
    items = {
        i["product_title"]: i["order_item_id"]
        for i in (await ayesha.get(f"{API}/account/reviews/eligible")).json()
    }
    r1 = (
        await ayesha.post(
            f"{API}/account/reviews",
            json={
                "order_item_id": items["Bismillah Roundel, Emerald and Gold"],
                "rating": 5,
                "title": "Even better in person",
                "body": "The gold outlines catch the light beautifully and it arrived wrapped like a gift. "
                "Hangs in our entrance now.",
            },
        )
    ).json()
    await ayesha.post(
        f"{API}/account/reviews/{r1['id']}/images",
        files={"file": ("photo.png", artwork(4242, (900, 900)), "image/png")},
    )
    r2 = (
        await ayesha.post(
            f"{API}/account/reviews",
            json={
                "order_item_id": items["Ghalib Couplet in Nastaliq"],
                "rating": 4,
                "title": "Lovely hand, slow dispatch",
                "body": "The Nastaliq is graceful and the paper feels wonderful. It took a week longer than "
                "I expected to ship.",
            },
        )
    ).json()
    await noor.put(
        f"{API}/seller/reviews/{r1['id']}/reply",
        json={"body": "JazakAllah khair, Ayesha! So happy it found a place by your door."},
    )
    await imran.post(f"{API}/reviews/{r2['id']}/helpful")
    await imran.post(
        f"{API}/reviews/{r2['id']}/report",
        json={"reason": "other", "details": "Demo report so the moderation queue has something in it."},
    )

    t = (
        await ayesha.post(
            f"{API}/account/messages",
            json={
                "product_id": str(product_ids["Ayat al-Kursi in Gold Leaf Thuluth"]),
                "body": "Assalamu alaikum! Could you do the larger size with a black frame instead of walnut?",
            },
        )
    ).json()
    await noor.post(
        f"{API}/seller/messages/{t['id']}",
        json={
            "body": "Wa alaikum assalam! Yes, black frame is no extra cost. It adds about 3 days to dispatch."
        },
    )
    await imran.post(
        f"{API}/account/messages",
        json={
            "store_slug": SELLERS[1]["store"][0],
            "body": "Do you take commissions for a nikah gift? A couplet with two names.",
        },
    )

    from app.events.bus import relay_once

    await relay_once(SessionLocal, limit=1000)
    for c in (noor, zaid, ayesha, imran):
        await c.aclose()

    print(f"""
Demo data ready. Every account's password is {PASSWORD}

  Admin     {ADMIN_EMAIL}     → /admin  (super admin)
  Support   support@example.com   → /admin  (support role, limited menu)
  Artist    noor@example.com      → /seller (Noor Calligraphy Studio)
  Artist    zaid@example.com      → /seller (Zaid Khattat Atelier)
  Applicant hamza@example.com     → seller application waiting in /admin/sellers
  Customer  ayesha@example.com    → delivered, shipped and new orders; 2 reviews; a message thread
  Customer  imran@example.com     → delivered order waiting for a review (/account/reviews)

Coupon WELCOME10 · 12 live products · 1 product in moderation · 1 reported review · emails in Mailpit (:8025)
""")
