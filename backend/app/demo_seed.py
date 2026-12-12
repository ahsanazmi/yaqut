# ruff: noqa: S105, S311, E501  (fixed demo password, non-crypto randomness for artwork, prose strings)
"""Demo data for local testing: `python -m app.cli seed-demo`.

Creates YAQUT staff, two customers, a catalogue with generated placeholder artwork, and
orders in several fulfilment states, plus a support thread, a coupon and CMS content.
Everything goes through the same services and API endpoints the apps use, so stock,
order history and notifications are consistent.

Everything it creates is labelled as demo data: SKUs start with DEMO-, tracking numbers
use a "Demo courier" with no tracking link, and emails use example.com. It writes no
reviews: reviews must come from real customers, so leave one yourself from a delivered
demo order.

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

PASSWORD = "Demo1234"
API = "/api/v1"
ADMIN_EMAIL = "admin@example.com"

# ----------------------------------------------------------------- artwork

PALETTES = [
    ("#F7F1E6", "#6E1E2B", "#B8964E"),  # warm ivory, deep burgundy, muted gold
    ("#EFE6D6", "#2A2626", "#B8964E"),  # neutral beige, charcoal, muted gold
    ("#FBF7EF", "#5A1823", "#C4A465"),  # ivory, dark burgundy, light gold
    ("#E8DCC8", "#3A2F2A", "#A8843F"),  # sand, warm charcoal, old gold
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


# ----------------------------------------------------------------- data

STAFF = [
    ("admin@example.com", "Demo Owner", "super_admin"),
    ("support@example.com", "Demo Support", "support"),
    ("catalogue@example.com", "Demo Catalogue", "catalog_manager"),
]
CUSTOMERS = [("ayesha@example.com", "Ayesha Khan"), ("imran@example.com", "Imran Ali")]

SIZES = {"name": "Size", "values": ["12 × 16 in", "18 × 24 in"]}


def _p(cat, title, subtitle, desc, price, stock, script, lang, materials, **kw):
    return dict(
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
        "canvas-artwork",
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
        "urdu-calligraphy",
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
        "canvas-artwork",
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
        "islamic-calligraphy",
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
        "customised-calligraphy-gifts",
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
        "arabic-calligraphy",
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
        "canvas-artwork",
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
        "When will my order ship?",
        "Ready pieces are packed and dispatched within the time shown on the product page. Personalised "
        "pieces take longer and say so before you order. You get an email with the tracking number when "
        "your order ships.",
    ),
    (
        "Orders",
        "Can I pay cash on delivery?",
        "Yes, on orders up to the limit shown at checkout. Larger orders are paid online.",
    ),
    (
        "Returns",
        "What if my piece arrives damaged?",
        "Request a return from your order page within the return window and add photos. We will arrange "
        "a replacement or a refund once we have checked the claim.",
    ),
    (
        "Custom work",
        "How do personalised pieces work?",
        "Enter the name or verse on the product page. Personalised pieces cannot be returned unless they "
        "arrive damaged or incorrect.",
    ),
]

# Placeholder policy text. Square-bracketed fields are for the owner to complete with verified
# business details; nothing here is a real address, phone number or registration.
PAGES = [
    (
        "shipping-policy",
        "Shipping policy",
        "<p>[DEMO TEXT: the owner must review this page before launch.]</p><p>Ready pieces are "
        "dispatched within [X] working days from [DISPATCH CITY]. Personalised pieces take [Y] working "
        "days. Every order is shipped with a tracking number.</p>",
    ),
    (
        "returns-policy",
        "Returns & refunds",
        "<p>[DEMO TEXT: the owner must review this page before launch.]</p><p>Most pieces can be "
        "returned within [N] days of delivery. Personalised pieces are returnable only if they arrive "
        "damaged or incorrect. Refunds go back to the original payment method.</p>",
    ),
    (
        "about",
        "About YAQUT",
        "<p>[DEMO TEXT: the owner must review this page before launch.]</p><p>YAQUT makes and sells "
        "calligraphy for the home from Aligarh. [BRAND STORY TO BE WRITTEN BY THE OWNER.]</p>",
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
    print("Creating users and products…")
    async with SessionLocal() as s:
        staff = {}
        for email, name, role in STAFF:
            staff[role] = await make_user(s, email, name, role)
        admin = staff["super_admin"]
        for email, name in CUSTOMERS:
            await make_user(s, email, name, "customer")

        cats = {c.slug: c.id for c in (await s.scalars(select(Category))).all()}
        products = []
        for n, spec in enumerate(PRODUCTS):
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
                        sku=f"DEMO-{n:02d}-S", option1=SIZES["values"][0], price_paise=spec["price"], **base
                    ),
                    dict(
                        sku=f"DEMO-{n:02d}-L",
                        option1=SIZES["values"][1],
                        price_paise=int(spec["price"] * 1.45),
                        **{**base, "weight_grams": 2600},
                    ),
                ]
            else:
                variants = [
                    dict(
                        sku=f"DEMO-{n:02d}",
                        price_paise=spec["price"],
                        compare_at_price_paise=int(spec["price"] * 1.2) if n % 4 == 1 else None,
                        **base,
                    )
                ]
            data = ProductIn(
                title=spec["title"],
                subtitle=spec["subtitle"] or None,
                description=f"<p>{spec['desc']}</p><p><em>Demo product for testing.</em></p>",
                category_id=cats[spec["cat"]],
                product_type=spec.get("product_type", "physical"),
                script_style=spec["script"],
                language=spec["lang"],
                materials=spec["materials"],
                care_instructions="Dust gently with a soft dry cloth. Keep away from damp walls and direct sun.",
                shipping_note="Packed in bubble wrap and a rigid carton.",
                hsn_code="4911",
                tax_rate_bps=1200,
                lead_time_days=10 if spec.get("custom") else 3,
                tags=["demo", spec["script"], spec["lang"]],
                options=[SIZES] if spec.get("sizes") else [],
                variants=variants,
                is_featured=bool(spec.get("featured")),
                custom_fields=[
                    dict(label="Name or phrase to write", field_type="text", required=True, max_length=60)
                ]
                if spec.get("custom")
                else [],
            )
            p = await catalog.create_product(s, data, admin.id)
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
            catalog.publish(p)
            products.append(p)

        # one unpublished draft, to show the draft state in the admin
        draft = ProductIn(
            title="Shahada Panel in Square Kufic",
            description="<p>The Shahada in square Kufic, engraved on brass and set in teak.</p>"
            "<p><em>Demo product for testing.</em></p>",
            category_id=cats["wooden-calligraphy"],
            script_style="kufic",
            language="arabic",
            variants=[
                dict(
                    sku="DEMO-90",
                    price_paise=380000,
                    stock=3,
                    weight_grams=2000,
                    length_mm=450,
                    width_mm=450,
                    height_mm=30,
                )
            ],
        )
        await catalog.create_product(s, draft, admin.id)

        s.add(
            Coupon(
                code="WELCOME10",
                description="DEMO: 10% off your first order (max ₹500)",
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
    team = await login(app, "support@example.com")
    tracking = iter(range(1, 100))

    async def buyer(email, name, city, state, pin):
        c = await login(app, email)
        addr = (
            await c.post(
                f"{API}/account/addresses",
                json={
                    "full_name": name,
                    "phone": "9876501234",
                    "line1": "12 Demo Street",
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

    async def advance(o, to: str):
        base = f"{API}/admin/orders/{o['id']}"
        for step in ("processing", "packed", "ready_for_dispatch"):
            await team.post(f"{base}/advance", json={"status": step})
            if step == to:
                return
        await team.post(
            f"{base}/ship", json={"carrier": "Demo courier", "tracking_number": f"DEMO-{next(tracking):04d}"}
        )
        if to == "delivered":
            await team.post(f"{base}/deliver")

    ayesha, a_addr = await buyer(*CUSTOMERS[0], "Aligarh", "Uttar Pradesh", "202001")
    imran, i_addr = await buyer(*CUSTOMERS[1], "Lucknow", "Uttar Pradesh", "226001")

    # Cash-on-delivery orders (no online payment without Razorpay test keys), each within the
    # default ₹3,000 COD limit.
    o1 = await order(ayesha, a_addr, ["Mashallah Mini Frame, Set of Two", "Diwani Wa Huwa Ma'akum Print"])
    await advance(o1, "delivered")
    o2 = await order(ayesha, a_addr, ["Ghalib Couplet in Nastaliq"])
    await advance(o2, "shipped")
    await order(ayesha, a_addr, ["Rabbi Zidni Ilma Study Board"])  # new: waiting in "To process"
    o4 = await order(imran, i_addr, ["Kufic Square: The 99 Names Grid"])
    await advance(o4, "delivered")
    o5 = await order(imran, i_addr, ["Diwani Wa Huwa Ma'akum Print"])
    await advance(o5, "packed")

    print("Adding a support conversation…")
    t = (
        await ayesha.post(
            f"{API}/account/messages",
            json={
                "product_id": str(product_ids[PRODUCTS[0]["title"]]),
                "body": "Assalamu alaikum! Could you do the larger size with a black frame instead of walnut?",
            },
        )
    ).json()
    await team.post(
        f"{API}/admin/messages/{t['id']}",
        json={"body": "Wa alaikum assalam! (Demo reply) Yes, we can do a black frame."},
    )

    from app.events.bus import relay_once

    await relay_once(SessionLocal, limit=1000)
    for c in (team, ayesha, imran):
        await c.aclose()

    print(f"""
Demo data ready. Every account's password is {PASSWORD}

  Owner      {ADMIN_EMAIL}        → /admin  (super admin)
  Support    support@example.com      → /admin  (orders, returns, messages, reviews)
  Catalogue  catalogue@example.com    → /admin  (products, categories, stock)
  Customer   ayesha@example.com       → delivered, shipped and new orders; a support thread
  Customer   imran@example.com        → delivered and packed orders

{len(PRODUCTS)} live demo products (SKUs DEMO-…) · 1 draft · coupon WELCOME10 · emails in Mailpit (:8025)
No reviews are seeded: sign in as a customer with a delivered order and write one at /account/reviews.
""")
