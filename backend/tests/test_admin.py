"""Admin & finance: RBAC, CMS, settings, coupons, payouts, refunds, staff, reports, audit."""

import io
import uuid
from datetime import UTC, datetime, timedelta

from openpyxl import load_workbook
from sqlalchemy import select

from app.core.crypto import encrypt_str
from app.core.db import SessionLocal
from app.main import app
from app.modules.ledger.models import SellerWallet
from app.modules.notifications.models import NotificationDelivery
from app.modules.orders.fulfilment import release_matured_funds
from app.modules.orders.models import SellerOrder
from app.modules.platform.models import AuditLog
from app.modules.sellers.models import SellerPayoutAccount
from tests.checkout_helpers import add, buyer, place
from tests.factories import make_product, make_seller
from tests.helpers import PASSWORD, client_for, drain_outbox, login_client, unique_email


async def admin():
    return await client_for(app, "admin")


async def add_bank(seller_id) -> None:
    async with SessionLocal() as s:
        s.add(
            SellerPayoutAccount(
                seller_id=seller_id,
                account_holder="Test Artist",
                account_number_encrypted=encrypt_str("123456789012"),
                account_last4="9012",
                ifsc="HDFC0001234",
                bank_name="HDFC Bank",
            )
        )
        await s.commit()


async def delivered_cod_order(seller_user, seller, *, price=300000):
    """A COD order shipped and delivered: seller earnings are accrued (pending)."""
    _, v = await make_product(seller, price=price, stock=5)
    c, _, addr = await buyer()
    await add(c, v)
    order = (await place(c, addr, "cod")).json()["order"]
    so_id = order["seller_orders"][0]["id"]
    sc = await login_client(app, seller_user.email)
    await sc.post(f"/api/v1/seller/orders/{so_id}/accept", json={})
    await sc.post(
        f"/api/v1/seller/orders/{so_id}/ship", json={"carrier": "DTDC", "tracking_number": "D1234567"}
    )
    await sc.post(f"/api/v1/seller/orders/{so_id}/deliver")
    return c, order, so_id


# ---------------------------------------------------------------- RBAC


async def test_admin_endpoints_are_permission_scoped():
    customer, _ = await client_for(app, "customer")
    support, _ = await client_for(app, "support")
    moderator, _ = await client_for(app, "catalog_moderator")
    finance, _ = await client_for(app, "finance")
    for url in (
        "/api/v1/admin/orders",
        "/api/v1/admin/finance/summary",
        "/api/v1/admin/settings",
        "/api/v1/admin/dashboard",
    ):
        assert (await customer.get(url)).status_code == 403, url
    assert (await support.get("/api/v1/admin/orders")).status_code == 200
    assert (await support.get("/api/v1/admin/settings")).status_code == 403
    assert (await support.get("/api/v1/admin/finance/payouts")).status_code == 403
    assert (await moderator.get("/api/v1/admin/finance/summary")).status_code == 403
    assert (await moderator.get("/api/v1/admin/dashboard")).status_code == 403
    assert (await finance.get("/api/v1/admin/finance/summary")).status_code == 200
    assert (await finance.get("/api/v1/admin/dashboard")).status_code == 200
    assert (
        await finance.post("/api/v1/admin/cms/faqs", json={"question": "Is it real?", "answer": "Yes"})
    ).status_code == 403


# ---------------------------------------------------------------- CMS


async def test_cms_pages_faqs_and_banners(client):
    a, _ = await admin()
    slug = f"about-{uuid.uuid4().hex[:6]}"
    r = await a.post(
        "/api/v1/admin/cms/pages",
        json={"slug": slug, "title": "About us", "body_html": "<p>Hello<script>alert(1)</script></p>"},
    )
    assert r.status_code == 201
    page = r.json()
    assert "<script" not in page["body_html"]
    assert (await client.get(f"/api/v1/cms/pages/{slug}")).status_code == 404  # draft
    await a.put(f"/api/v1/admin/cms/pages/{page['id']}", json={**page, "is_published": True})
    assert (await client.get(f"/api/v1/cms/pages/{slug}")).json()["title"] == "About us"
    assert slug in [p["slug"] for p in (await client.get("/api/v1/cms/pages")).json()]
    dup = await a.post("/api/v1/admin/cms/pages", json={"slug": slug, "title": "Dup"})
    assert dup.status_code == 409
    assert (
        await a.post("/api/v1/admin/cms/pages", json={"slug": "Bad Slug", "title": "x y"})
    ).status_code == 422

    q = f"How long does shipping take {uuid.uuid4().hex[:4]}?"
    await a.post("/api/v1/admin/cms/faqs", json={"question": q, "answer": "5-7 days", "category": "Shipping"})
    await a.post(
        "/api/v1/admin/cms/faqs", json={"question": "Hidden question?", "answer": "x", "is_published": False}
    )
    faqs = [f["question"] for f in (await client.get("/api/v1/cms/faqs")).json()]
    assert q in faqs and "Hidden question?" not in faqs

    bad = await a.post(
        "/api/v1/admin/cms/banners", json={"title": "Eid sale", "link_url": "javascript:alert(1)"}
    )
    assert bad.status_code == 422
    title = f"Ramadan {uuid.uuid4().hex[:4]}"
    await a.post("/api/v1/admin/cms/banners", json={"title": title, "link_url": "/c/quranic-calligraphy"})
    await a.post(
        "/api/v1/admin/cms/banners",
        json={"title": "Expired", "ends_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()},
    )
    home = (await client.get("/api/v1/cms/home")).json()
    titles = [b["title"] for b in home["banners"]]
    assert title in titles and "Expired" not in titles
    assert home["hero_title"]


# ---------------------------------------------------------------- settings & coupons


async def test_settings_are_validated_and_take_effect():
    a, _ = await admin()
    bad = await a.put("/api/v1/admin/settings/shipping", json={"default_flat_paise": -5})
    assert bad.status_code == 422
    assert (await a.put("/api/v1/admin/settings/nope", json={})).status_code == 404
    try:
        r = await a.put(
            "/api/v1/admin/settings/shipping",
            json={"default_flat_paise": 4900, "free_shipping_above_paise": None},
        )
        assert r.status_code == 200 and r.json()["default_flat_paise"] == 4900
        _, s = await make_seller()
        _, v = await make_product(s, price=900000)
        c, _, _ = await buyer()
        await add(c, v)
        assert (await c.get("/api/v1/checkout/quote")).json()["shipping_paise"] == 4900
    finally:
        await a.put(
            "/api/v1/admin/settings/shipping",
            json={"default_flat_paise": 9900, "free_shipping_above_paise": 249900},
        )
    async with SessionLocal() as s:
        assert await s.scalar(select(AuditLog).where(AuditLog.action == "settings.update").limit(1))


async def test_coupon_crud():
    a, _ = await admin()
    code = f"ADM{uuid.uuid4().hex[:6]}".upper()
    body = {"code": code, "discount_type": "percent", "value": 1500, "max_discount_paise": 50000}
    r = await a.post("/api/v1/admin/coupons", json=body)
    assert r.status_code == 201 and r.json()["times_used"] == 0
    assert (await a.post("/api/v1/admin/coupons", json=body)).status_code == 409
    assert (
        await a.post("/api/v1/admin/coupons", json={**body, "code": "X" + code, "value": 20000})
    ).status_code == 422
    r = await a.put(f"/api/v1/admin/coupons/{r.json()['id']}", json={**body, "is_active": False})
    assert r.json()["is_active"] is False


# ---------------------------------------------------------------- payouts & refunds


async def test_payout_lifecycle():
    seller_user, s = await make_seller()
    a, _ = await client_for(app, "finance")
    _, _, so_id = await delivered_cod_order(seller_user, s)
    async with SessionLocal() as sess:
        so = await sess.get(SellerOrder, uuid.UUID(so_id))
        so.delivered_at = datetime.now(UTC) - timedelta(days=10)
        await sess.commit()
    await release_matured_funds(SessionLocal)
    async with SessionLocal() as sess:
        available = (
            await sess.scalar(select(SellerWallet).where(SellerWallet.seller_id == s.id))
        ).available_paise
    assert available > 0

    r = await a.post("/api/v1/admin/finance/payouts", json={"seller_id": str(s.id)})
    assert r.status_code == 422 and r.json()["code"] == "no_payout_account"
    await add_bank(s.id)
    r = await a.post(
        "/api/v1/admin/finance/payouts", json={"seller_id": str(s.id), "amount_paise": available + 1}
    )
    assert r.json()["code"] == "insufficient_balance"

    eligible = (await a.get("/api/v1/admin/finance/balances", params={"eligible": True})).json()
    assert str(s.id) in [b["seller_id"] for b in eligible["items"]]
    p1 = (await a.post("/api/v1/admin/finance/payouts", json={"seller_id": str(s.id)})).json()
    assert p1["amount_paise"] == available and p1["account"]["last4"] == "9012"
    assert "account_number" not in str(p1)
    r = await a.post(
        f"/api/v1/admin/finance/payouts/{p1['id']}/cancel",
        json={"reason": "Bank details mismatch", "failed": True},
    )
    assert r.json()["status"] == "failed"
    p2 = (await a.post("/api/v1/admin/finance/payouts", json={"seller_id": str(s.id)})).json()
    assert p2["amount_paise"] == available  # re-credited by the cancellation
    r = await a.post(f"/api/v1/admin/finance/payouts/{p2['id']}/paid", json={"utr": "hdfc12345678"})
    assert r.json()["status"] == "paid" and r.json()["utr"] == "HDFC12345678"
    assert (
        await a.post(f"/api/v1/admin/finance/payouts/{p2['id']}/paid", json={"utr": "AGAIN123456"})
    ).status_code == 409

    async with SessionLocal() as sess:
        w = await sess.scalar(select(SellerWallet).where(SellerWallet.seller_id == s.id))
        assert w.available_paise == 0 and w.lifetime_paid_paise == available
    sc = await login_client(app, seller_user.email)
    mine = (await sc.get("/api/v1/seller/finance/payouts")).json()
    assert [p["status"] for p in mine["items"]] == ["paid", "failed"]
    await drain_outbox()
    async with SessionLocal() as sess:
        sent = (
            await sess.scalars(
                select(NotificationDelivery.template).where(NotificationDelivery.user_id == seller_user.id)
            )
        ).all()
        assert "payout_paid" in sent


async def test_goodwill_refund_on_cod_order_is_manual():
    seller_user, s = await make_seller()
    a, _ = await admin()
    _, order, so_id = await delivered_cod_order(seller_user, s)
    r = await a.post(
        f"/api/v1/admin/orders/{order['id']}/refunds",
        json={
            "amount_paise": 20000,
            "reason": "Frame corner chipped",
            "seller_order_id": so_id,
            "charge_seller": True,
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert r.status_code == 200, r.text
    detail = r.json()
    refund = detail["refunds"][0]
    assert refund["manual"] and refund["status"] == "pending"
    assert detail["payment_status"] == "partially_refunded"
    async with SessionLocal() as sess:
        w = await sess.scalar(select(SellerWallet).where(SellerWallet.seller_id == s.id))
        so = await sess.get(SellerOrder, uuid.UUID(so_id))
        assert w.pending_paise == so.seller_net_paise - 20000

    pending = (
        await a.get("/api/v1/admin/finance/refunds", params={"manual": True, "status": "pending"})
    ).json()
    assert refund["id"] in [x["id"] for x in pending["items"]]
    r = await a.post(
        f"/api/v1/admin/finance/refunds/{refund['id']}/mark-processed", json={"reference": "UPI998877"}
    )
    assert r.json()["status"] == "processed"
    assert (
        await a.post(
            f"/api/v1/admin/finance/refunds/{refund['id']}/mark-processed", json={"reference": "UPI998877"}
        )
    ).status_code == 422


async def test_admin_can_cancel_parcel_and_see_full_detail():
    _, s = await make_seller()
    _, v = await make_product(s, stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    order = (await place(c, addr, "cod")).json()["order"]
    a, _ = await admin()
    listing = (await a.get("/api/v1/admin/orders", params={"q": order["order_number"]})).json()
    assert [o["id"] for o in listing["items"]] == [order["id"]]
    so_id = order["seller_orders"][0]["id"]
    r = await a.post(
        f"/api/v1/admin/orders/{order['id']}/parcels/{so_id}/cancel", json={"reason": "Fraud check failed"}
    )
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "cancelled" and d["customer"]["email"]
    assert any(h["actor_role"] == "admin" for h in d["history"])


# ---------------------------------------------------------------- customers & staff


async def test_suspending_a_customer_blocks_login():
    a, _ = await admin()
    _, user = await client_for(app, "customer")
    found = (await a.get("/api/v1/admin/customers", params={"q": user.email})).json()
    assert [u["id"] for u in found["items"]] == [str(user.id)]
    r = await a.post(
        f"/api/v1/admin/users/{user.id}/status", json={"status": "suspended", "reason": "Chargeback abuse"}
    )
    assert r.json()["status"] == "suspended"
    from httpx import ASGITransport

    from tests.helpers import SessionClient

    async with SessionClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        r = await anon.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
        assert r.status_code == 403
    detail = (await a.get(f"/api/v1/admin/customers/{user.id}")).json()
    assert detail["status"] == "suspended"


async def test_staff_invite_and_role_rules():
    sa, _ = await client_for(app, "super_admin")
    adm, adm_user = await admin()
    email = unique_email("staff")
    r = await adm.post(
        "/api/v1/admin/staff", json={"email": email, "full_name": "New Hire", "roles": ["admin"]}
    )
    assert r.status_code == 403  # only super admins grant admin
    r = await adm.post(
        "/api/v1/admin/staff", json={"email": email, "full_name": "New Hire", "roles": ["support"]}
    )
    assert r.status_code == 201 and r.json()["roles"] == ["support"]
    staff_id = r.json()["id"]
    assert (
        await adm.post("/api/v1/admin/staff", json={"email": email, "full_name": "x y", "roles": ["support"]})
    ).status_code == 409
    await drain_outbox()
    async with SessionLocal() as s:
        d = await s.scalar(select(NotificationDelivery).where(NotificationDelivery.recipient == email))
        assert d.template == "staff_invite" and d.status == "sent"

    r = await adm.put(f"/api/v1/admin/staff/{staff_id}/roles", json={"roles": ["support", "finance"]})
    assert r.json()["roles"] == ["finance", "support"]
    assert (await adm.put(f"/api/v1/admin/staff/{adm_user.id}/roles", json={"roles": []})).status_code == 422
    r = await sa.put(f"/api/v1/admin/staff/{staff_id}/roles", json={"roles": ["admin"]})
    assert r.json()["roles"] == ["admin"]
    assert (await adm.put(f"/api/v1/admin/staff/{staff_id}/roles", json={"roles": []})).status_code == 403
    staff = (await sa.get("/api/v1/admin/staff")).json()
    assert staff_id in [u["id"] for u in staff]
    roles = (await sa.get("/api/v1/admin/roles")).json()
    assert "refunds:issue" in next(r for r in roles if r["code"] == "finance")["permissions"]


# ---------------------------------------------------------------- reports, dashboard, audit


async def test_reports_export_and_seller_scoping():
    seller_user, s = await make_seller()
    other_user, other = await make_seller()
    await delivered_cod_order(seller_user, s, price=123400)
    await delivered_cod_order(other_user, other, price=777700)
    a, _ = await client_for(app, "finance")

    by_seller = (await a.get("/api/v1/admin/reports/sales-by-seller")).json()
    assert {"key": "commission_paise", "label": "Commission"} in by_seller["columns"]
    csv_resp = await a.get("/api/v1/admin/reports/order-lines", params={"format": "csv"})
    assert csv_resp.status_code == 200 and csv_resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_resp.headers["content-disposition"]
    assert "Unit price (₹)" in csv_resp.content.decode("utf-8-sig").splitlines()[0]
    xlsx = await a.get("/api/v1/admin/reports/sales-by-day", params={"format": "xlsx"})
    ws = load_workbook(io.BytesIO(xlsx.content)).active
    assert ws.cell(1, 1).value == "Date"
    assert (await a.get("/api/v1/admin/reports/nope")).status_code == 404
    bad = await a.get(
        "/api/v1/admin/reports/sales-by-day", params={"date_from": "2026-12-01", "date_to": "2026-01-01"}
    )
    assert bad.status_code == 422

    sc = await login_client(app, seller_user.email)
    mine = (await sc.get("/api/v1/seller/reports/order-lines")).json()
    assert mine["rows"] and all(r["unit_price_paise"] == 123400 for r in mine["rows"])
    assert "commission_paise" not in [
        c["key"] for c in (await sc.get("/api/v1/seller/reports/sales-by-category")).json()["columns"]
    ]
    assert (await sc.get("/api/v1/seller/reports/seller-balances")).status_code == 404

    dash = (await a.get("/api/v1/admin/dashboard")).json()
    assert dash["orders_30d"] >= 2 and "seller_applications" in dash["queues"]


async def test_audit_log_is_filterable():
    a, user = await admin()
    code = f"AUD{uuid.uuid4().hex[:6]}".upper()
    await a.post("/api/v1/admin/coupons", json={"code": code, "discount_type": "fixed", "value": 5000})
    log = (await a.get("/api/v1/admin/audit", params={"action": "coupon.", "actor": user.email})).json()
    assert log["items"][0]["action"] == "coupon.create" and log["items"][0]["after"]["code"] == code
    support, _ = await client_for(app, "support")
    assert (await support.get("/api/v1/admin/audit")).status_code == 403
