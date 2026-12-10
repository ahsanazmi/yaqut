"""Checkout, seller-wise order splitting, coupons, payments, webhooks, expiry and ledger."""

import asyncio
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.db import SessionLocal
from app.main import app
from app.modules.inventory.models import Inventory
from app.modules.ledger.models import SellerWallet, WalletTransaction
from app.modules.orders.models import Order
from app.modules.orders.service import expire_unpaid_orders
from app.modules.payments.models import Refund
from app.modules.payments.razorpay import RazorpayClient
from app.modules.promotions.models import Coupon
from app.modules.promotions.service import allocate
from tests.factories import make_product, make_seller
from tests.helpers import client_for

KEY_SECRET = "test_secret_123"
WEBHOOK_SECRET = "whsec_test_456"


class FakeRazorpay:
    """In-memory stand-in for the Razorpay REST API, wired in via httpx.MockTransport."""

    def __init__(self) -> None:
        self.orders: dict[str, dict] = {}
        self.payments: dict[str, dict] = {}
        self.refunds: list[dict] = []
        self.auto_capture = True

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1")
        body = json.loads(request.content) if request.content else {}
        if request.method == "POST" and path == "/orders":
            oid = f"order_{uuid.uuid4().hex[:14]}"
            self.orders[oid] = {
                "id": oid,
                "amount": body["amount"],
                "status": "created",
                "notes": body["notes"],
            }
            return httpx.Response(200, json=self.orders[oid])
        if request.method == "GET" and path.startswith("/payments/"):
            pid = path.split("/")[2]
            if pid not in self.payments:
                return httpx.Response(
                    400, json={"error": {"code": "BAD_REQUEST_ERROR", "description": "no such payment"}}
                )
            return httpx.Response(200, json=self.payments[pid])
        if request.method == "POST" and path.endswith("/capture"):
            pid = path.split("/")[2]
            self.payments[pid]["status"] = "captured"
            return httpx.Response(200, json=self.payments[pid])
        if request.method == "POST" and path.endswith("/refund"):
            pid = path.split("/")[2]
            r = {
                "id": f"rfnd_{uuid.uuid4().hex[:14]}",
                "payment_id": pid,
                "amount": body["amount"],
                "status": "processed",
            }
            self.refunds.append(r)
            return httpx.Response(200, json=r)
        return httpx.Response(404, json={"error": {"description": "not found"}})

    def pay(self, provider_order_id: str, *, status: str | None = None, amount: int | None = None) -> str:
        pid = f"pay_{uuid.uuid4().hex[:14]}"
        self.payments[pid] = {
            "id": pid,
            "order_id": provider_order_id,
            "amount": amount if amount is not None else self.orders[provider_order_id]["amount"],
            "currency": "INR",
            "method": "upi",
            "status": status or ("captured" if self.auto_capture else "authorized"),
            "email": "buyer@example.com",
            "contact": "+919999999999",
        }
        return pid


def sign(order_id: str, payment_id: str) -> str:
    return hmac.new(KEY_SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def webhook_headers(body: bytes, event_id: str | None = None) -> dict:
    return {
        "X-Razorpay-Signature": hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest(),
        "X-Razorpay-Event-Id": event_id or f"evt_{uuid.uuid4().hex}",
        "Content-Type": "application/json",
    }


@pytest.fixture
def rzp(monkeypatch):
    fake = FakeRazorpay()
    monkeypatch.setattr(settings, "razorpay_key_id", "rzp_test_dummy")
    monkeypatch.setattr(settings, "razorpay_key_secret", __import__("pydantic").SecretStr(KEY_SECRET))
    monkeypatch.setattr(settings, "razorpay_webhook_secret", __import__("pydantic").SecretStr(WEBHOOK_SECRET))
    monkeypatch.setattr(RazorpayClient, "transport", httpx.MockTransport(fake.handler))
    return fake


async def buyer():
    c, user = await client_for(app, "customer")
    r = await c.post(
        "/api/v1/account/addresses",
        json={
            "full_name": "Ayesha Khan",
            "phone": "9876543210",
            "line1": "12 Charminar Road",
            "city": "Hyderabad",
            "state": "Telangana",
            "postal_code": "500002",
        },
    )
    assert r.status_code == 201, r.text
    return c, user, r.json()["id"]


async def add(c, variant, qty=1):
    r = await c.post("/api/v1/cart/items", json={"variant_id": str(variant.id), "quantity": qty})
    assert r.status_code in (200, 201), r.text


async def place(c, address_id, method="cod", key=None):
    return await c.post(
        "/api/v1/checkout/orders",
        json={"address_id": address_id, "payment_method": method},
        headers={"Idempotency-Key": key or uuid.uuid4().hex},
    )


async def stock(variant_id) -> Inventory:
    async with SessionLocal() as s:
        return await s.get(Inventory, variant_id)


# ---------------------------------------------------------------- pure functions


def test_allocate_is_exact_and_deterministic():
    assert allocate(100, [1, 1, 1]) == [34, 33, 33]
    assert allocate(1000, [0, 300, 700]) == [0, 300, 700]
    parts = allocate(9999, [12345, 67890, 3])
    assert sum(parts) == 9999 and parts == allocate(9999, [12345, 67890, 3])
    assert allocate(0, [5, 5]) == [0, 0]


# ---------------------------------------------------------------- quote, split, COD


async def test_cod_order_is_split_per_seller_and_commits_stock():
    _, s1 = await make_seller()
    _, s2 = await make_seller()
    _, v1 = await make_product(s1, price=100000, stock=5)
    _, v2 = await make_product(s2, price=300000, stock=5)
    c, user, addr = await buyer()
    await add(c, v1, 2)
    await add(c, v2, 1)

    q = (await c.get("/api/v1/checkout/quote")).json()
    assert len(q["groups"]) == 2
    by_total = {g["subtotal_paise"]: g for g in q["groups"]}
    assert by_total[200000]["shipping_paise"] == 9900  # under the free-shipping threshold
    assert by_total[300000]["shipping_paise"] == 0
    assert q["total_paise"] == 200000 + 300000 + 9900
    assert q["cod_available"] is True

    r = await place(c, addr, "cod")
    assert r.status_code == 201, r.text
    order = r.json()["order"]
    assert order["status"] == "placed" and order["payment_status"] == "cod_pending"
    assert order["order_number"].startswith("CAL-")
    subs = order["seller_orders"]
    assert len(subs) == 2
    assert sorted(so["sub_order_number"][-1] for so in subs) == ["A", "B"]
    assert all(so["status"] == "awaiting_acceptance" for so in subs)
    assert sum(so["total_paise"] for so in subs) == order["total_paise"]

    inv1 = await stock(v1.id)
    assert (inv1.on_hand, inv1.reserved) == (3, 0)
    assert (await c.get("/api/v1/cart")).json()["item_count"] == 0

    detail = (await c.get(f"/api/v1/account/orders/{order['order_number']}")).json()
    assert [h["to_status"] for h in detail["history"] if h["seller_order_id"] is None][:2] == [
        "pending_payment",
        "placed",
    ]
    listing = (await c.get("/api/v1/account/orders")).json()
    assert listing["total"] == 1 and listing["items"][0]["store_count"] == 2

    other, _ = await client_for(app, "customer")
    assert (await other.get(f"/api/v1/account/orders/{order['id']}")).status_code == 404


async def test_order_creation_is_idempotent():
    _, s = await make_seller()
    _, v = await make_product(s, stock=5)
    c, user, addr = await buyer()
    await add(c, v)
    key = uuid.uuid4().hex
    r1 = await place(c, addr, key=key)
    r2 = await place(c, addr, key=key)
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["order"]["id"] == r2.json()["order"]["id"]
    async with SessionLocal() as sess:
        assert await sess.scalar(select(func.count()).where(Order.customer_id == user.id)) == 1
    assert (await place(c, addr)).json()["code"] == "cart_empty"


async def test_idempotency_key_required():
    _, s = await make_seller()
    _, v = await make_product(s)
    c, _, addr = await buyer()
    await add(c, v)
    r = await c.post("/api/v1/checkout/orders", json={"address_id": addr, "payment_method": "cod"})
    assert r.status_code == 422


async def test_last_unit_cannot_be_sold_twice():
    _, s = await make_seller()
    _, v = await make_product(s, stock=1)
    buyers = [await buyer() for _ in range(4)]
    for c, _, _ in buyers:
        await add(c, v)
    results = await asyncio.gather(*(place(c, addr) for c, _, addr in buyers))
    codes = sorted(r.status_code for r in results)
    assert codes.count(201) == 1, [r.text for r in results]
    assert all(code == 409 for code in codes if code != 201)
    inv = await stock(v.id)
    assert (inv.on_hand, inv.reserved) == (0, 0)


async def test_address_must_belong_to_customer():
    _, s = await make_seller()
    _, v = await make_product(s)
    _, _, foreign_addr = await buyer()
    c, _, _ = await buyer()
    await add(c, v)
    assert (await place(c, foreign_addr)).status_code == 404


# ---------------------------------------------------------------- coupons


async def test_platform_coupon_is_allocated_pro_rata_and_limited_per_user():
    _, s1 = await make_seller()
    _, s2 = await make_seller()
    _, v1 = await make_product(s1, price=100000)
    _, v2 = await make_product(s2, price=200000)
    code = f"EID{uuid.uuid4().hex[:6]}".upper()
    async with SessionLocal() as sess:
        sess.add(
            Coupon(code=code, discount_type="percent", value=1000, max_discount_paise=25000, per_user_limit=1)
        )
        await sess.commit()
    c, _, addr = await buyer()
    await add(c, v1)
    await add(c, v2)

    assert (await c.post("/api/v1/checkout/coupon", json={"code": "NOPE"})).json()["code"] == "coupon_invalid"
    q = (await c.post("/api/v1/checkout/coupon", json={"code": code.lower()})).json()
    assert q["discount_paise"] == 25000  # 10% of 3000 = 300, capped at 250
    discounts = sorted(g["discount_paise"] for g in q["groups"])
    assert discounts == [8333, 16667] and sum(discounts) == 25000

    order = (await place(c, addr)).json()["order"]
    assert order["discount_paise"] == 25000 and order["coupon_code"] == code
    # platform-funded: sellers are not charged for it
    async with SessionLocal() as sess:
        o = await sess.get(Order, uuid.UUID(order["id"]))
        assert all(so.seller_discount_paise == 0 for so in o.seller_orders)

    await add(c, v1)
    r = await c.post("/api/v1/checkout/coupon", json={"code": code})
    assert r.status_code == 422 and "already used" in r.json()["detail"]


async def test_seller_coupon_only_discounts_that_sellers_items():
    _, s1 = await make_seller()
    _, s2 = await make_seller()
    _, v1 = await make_product(s1, price=100000)
    _, v2 = await make_product(s2, price=100000)
    code = f"ART{uuid.uuid4().hex[:6]}".upper()
    async with SessionLocal() as sess:
        sess.add(Coupon(code=code, owner_type="seller", seller_id=s1.id, discount_type="fixed", value=10000))
        await sess.commit()
    c, _, addr = await buyer()
    await add(c, v1)
    await add(c, v2)
    await c.post("/api/v1/checkout/coupon", json={"code": code})
    order = (await place(c, addr)).json()["order"]
    async with SessionLocal() as sess:
        o = await sess.get(Order, uuid.UUID(order["id"]))
        by_seller = {so.seller_id: so for so in o.seller_orders}
        assert by_seller[s1.id].discount_paise == 10000 and by_seller[s1.id].seller_discount_paise == 10000
        assert by_seller[s2.id].discount_paise == 0
        # commission is charged on the discounted price for seller-funded discounts
        assert by_seller[s1.id].commission_paise == 90000 * 1500 // 10000


# ---------------------------------------------------------------- online payment


async def test_razorpay_checkout_verify_places_order_and_credits_wallet(rzp):
    _, s = await make_seller()
    _, v = await make_product(s, price=300000, stock=3)
    c, _, addr = await buyer()
    await add(c, v, 2)
    r = await place(c, addr, "razorpay")
    assert r.status_code == 201, r.text
    body = r.json()
    order = body["order"]
    assert order["status"] == "pending_payment" and order["can_pay"] is True
    pay = body["payment"]
    assert pay["key_id"] == "rzp_test_dummy" and pay["amount_paise"] == 600000
    assert "secret" not in json.dumps(pay).lower()
    inv = await stock(v.id)
    assert (inv.on_hand, inv.reserved) == (3, 2)

    # retrying payment reuses the same provider order
    again = (await c.post(f"/api/v1/account/orders/{order['id']}/pay")).json()
    assert again["provider_order_id"] == pay["provider_order_id"]

    pid = rzp.pay(pay["provider_order_id"])
    bad = await c.post(
        f"/api/v1/account/orders/{order['id']}/payment/verify",
        json={
            "razorpay_order_id": pay["provider_order_id"],
            "razorpay_payment_id": pid,
            "razorpay_signature": "0" * 64,
        },
    )
    assert bad.status_code == 422 and bad.json()["code"] == "signature_invalid"

    ok_body = {
        "razorpay_order_id": pay["provider_order_id"],
        "razorpay_payment_id": pid,
        "razorpay_signature": sign(pay["provider_order_id"], pid),
    }
    ok = await c.post(f"/api/v1/account/orders/{order['id']}/payment/verify", json=ok_body)
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "placed" and ok.json()["payment_status"] == "paid"
    inv = await stock(v.id)
    assert (inv.on_hand, inv.reserved) == (1, 0)

    # replay is harmless
    assert (
        await c.post(f"/api/v1/account/orders/{order['id']}/payment/verify", json=ok_body)
    ).status_code == 200

    async with SessionLocal() as sess:
        wallet = await sess.scalar(select(SellerWallet).where(SellerWallet.seller_id == s.id))
        txs = (
            await sess.scalars(select(WalletTransaction).where(WalletTransaction.wallet_id == wallet.id))
        ).all()
        kinds = {t.type: t.amount_paise for t in txs}
        assert kinds["sale_credit"] == 600000  # free shipping above threshold
        assert kinds["commission_debit"] == -90000
        assert kinds["tcs_debit"] == -3000 and kinds["tds_debit"] == -600
        assert len(txs) == 4
        assert wallet.pending_paise == 600000 - 90000 - 3000 - 600
        o = await sess.get(Order, uuid.UUID(order["id"]))
        assert o.seller_orders[0].seller_net_paise == wallet.pending_paise


async def test_authorized_payment_is_captured_by_server(rzp):
    rzp.auto_capture = False
    _, s = await make_seller()
    _, v = await make_product(s, stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    pay = (await place(c, addr, "razorpay")).json()["payment"]
    pid = rzp.pay(pay["provider_order_id"])
    r = await c.post(
        f"/api/v1/account/orders/{pay['order_id']}/payment/verify",
        json={
            "razorpay_order_id": pay["provider_order_id"],
            "razorpay_payment_id": pid,
            "razorpay_signature": sign(pay["provider_order_id"], pid),
        },
    )
    assert r.status_code == 200 and r.json()["payment_status"] == "paid"
    assert rzp.payments[pid]["status"] == "captured"


async def test_amount_mismatch_is_rejected(rzp):
    _, s = await make_seller()
    _, v = await make_product(s, stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    pay = (await place(c, addr, "razorpay")).json()["payment"]
    pid = rzp.pay(pay["provider_order_id"], amount=100)
    r = await c.post(
        f"/api/v1/account/orders/{pay['order_id']}/payment/verify",
        json={
            "razorpay_order_id": pay["provider_order_id"],
            "razorpay_payment_id": pid,
            "razorpay_signature": sign(pay["provider_order_id"], pid),
        },
    )
    assert r.status_code == 422 and r.json()["code"] == "amount_mismatch"


async def test_online_payment_unavailable_without_keys():
    _, s = await make_seller()
    _, v = await make_product(s)
    c, _, addr = await buyer()
    await add(c, v)
    assert (await c.get("/api/v1/checkout/quote")).json()["online_payment_available"] is False
    r = await place(c, addr, "razorpay")
    assert r.status_code == 422 and r.json()["code"] == "online_payment_unavailable"


# ---------------------------------------------------------------- webhooks


async def test_webhook_signature_dedupe_and_capture(rzp, client):
    _, s = await make_seller()
    _, v = await make_product(s, stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    pay = (await place(c, addr, "razorpay")).json()["payment"]
    pid = rzp.pay(pay["provider_order_id"])
    event = {
        "event": "payment.captured",
        "payload": {"payment": {"entity": rzp.payments[pid]}},
        "created_at": 1,
    }
    body = json.dumps(event).encode()

    bad = await client.post(
        "/api/v1/payments/razorpay/webhook",
        content=body,
        headers={**webhook_headers(body), "X-Razorpay-Signature": "deadbeef"},
    )
    assert bad.status_code == 400

    headers = webhook_headers(body, "evt_fixed_" + pid)
    r = await client.post("/api/v1/payments/razorpay/webhook", content=body, headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "ok"
    r = await client.post("/api/v1/payments/razorpay/webhook", content=body, headers=headers)
    assert r.json()["status"] == "duplicate"

    detail = (await c.get(f"/api/v1/account/orders/{pay['order_id']}")).json()
    assert detail["status"] == "placed" and detail["payment_status"] == "paid"


async def test_failed_payment_webhook_lets_customer_retry(rzp, client):
    _, s = await make_seller()
    _, v = await make_product(s, stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    pay = (await place(c, addr, "razorpay")).json()["payment"]
    pid = rzp.pay(pay["provider_order_id"], status="failed")
    entity = {**rzp.payments[pid], "error_description": "Payment declined by bank"}
    body = json.dumps({"event": "payment.failed", "payload": {"payment": {"entity": entity}}}).encode()
    assert (
        await client.post("/api/v1/payments/razorpay/webhook", content=body, headers=webhook_headers(body))
    ).status_code == 200
    detail = (await c.get(f"/api/v1/account/orders/{pay['order_id']}")).json()
    assert (
        detail["status"] == "pending_payment" and detail["payment_status"] == "failed" and detail["can_pay"]
    )
    assert (await c.post(f"/api/v1/account/orders/{pay['order_id']}/pay")).status_code == 200


# ---------------------------------------------------------------- expiry & late payments


async def _expire(order_id: str):
    async with SessionLocal() as sess:
        o = await sess.get(Order, uuid.UUID(order_id))
        o.payment_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await sess.commit()
    return await expire_unpaid_orders(SessionLocal)


async def test_unpaid_order_expires_and_releases_stock(rzp):
    _, s = await make_seller()
    _, v = await make_product(s, stock=2)
    c, _, addr = await buyer()
    await add(c, v, 2)
    order = (await place(c, addr, "razorpay")).json()["order"]
    assert (await stock(v.id)).reserved == 2
    assert await _expire(order["id"]) >= 1
    inv = await stock(v.id)
    assert (inv.on_hand, inv.reserved) == (2, 0)
    detail = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert detail["status"] == "cancelled" and detail["payment_status"] == "expired" and not detail["can_pay"]


async def test_late_payment_revives_expired_order_when_stock_remains(rzp, client):
    _, s = await make_seller()
    _, v = await make_product(s, stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    pay = (await place(c, addr, "razorpay")).json()["payment"]
    await _expire(pay["order_id"])
    pid = rzp.pay(pay["provider_order_id"])
    body = json.dumps(
        {"event": "payment.captured", "payload": {"payment": {"entity": rzp.payments[pid]}}}
    ).encode()
    assert (
        await client.post("/api/v1/payments/razorpay/webhook", content=body, headers=webhook_headers(body))
    ).status_code == 200
    detail = (await c.get(f"/api/v1/account/orders/{pay['order_id']}")).json()
    assert detail["status"] == "placed" and detail["payment_status"] == "paid"
    inv = await stock(v.id)
    assert (inv.on_hand, inv.reserved) == (1, 0)


async def test_late_payment_is_refunded_when_stock_is_gone(rzp, client):
    _, s = await make_seller()
    _, v = await make_product(s, stock=1)
    c, _, addr = await buyer()
    await add(c, v)
    pay = (await place(c, addr, "razorpay")).json()["payment"]
    await _expire(pay["order_id"])
    c2, _, addr2 = await buyer()  # someone else buys the last unit meanwhile
    await add(c2, v)
    assert (await place(c2, addr2, "cod")).status_code == 201

    pid = rzp.pay(pay["provider_order_id"])
    body = json.dumps(
        {"event": "payment.captured", "payload": {"payment": {"entity": rzp.payments[pid]}}}
    ).encode()
    assert (
        await client.post("/api/v1/payments/razorpay/webhook", content=body, headers=webhook_headers(body))
    ).status_code == 200

    detail = (await c.get(f"/api/v1/account/orders/{pay['order_id']}")).json()
    assert detail["status"] == "cancelled" and detail["payment_status"] == "refunded"
    assert len(rzp.refunds) == 1 and rzp.refunds[0]["amount"] == pay["amount_paise"]
    async with SessionLocal() as sess:
        refund = await sess.scalar(select(Refund).where(Refund.order_id == uuid.UUID(pay["order_id"])))
        assert refund.status == "processed" and refund.provider_refund_id == rzp.refunds[0]["id"]
    assert (await stock(v.id)).on_hand == 0


async def test_customer_can_cancel_unpaid_order(rzp):
    _, s = await make_seller()
    _, v = await make_product(s, stock=3)
    c, _, addr = await buyer()
    await add(c, v, 3)
    order = (await place(c, addr, "razorpay")).json()["order"]
    r = await c.post(f"/api/v1/account/orders/{order['id']}/cancel", json={"reason": "Changed my mind"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (await stock(v.id)).reserved == 0
    assert (await c.post(f"/api/v1/account/orders/{order['id']}/cancel")).status_code == 422


async def test_unverified_customer_cannot_place_order():
    _, s = await make_seller()
    _, v = await make_product(s)
    c, _ = await client_for(app, "customer", verified=False)
    await add(c, v)
    r = await c.post(
        "/api/v1/checkout/orders",
        json={"address_id": str(uuid.uuid4()), "payment_method": "cod"},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert r.status_code == 403 and r.json()["code"] == "email_not_verified"


async def test_order_events_notify_customer_and_seller():
    from app.modules.notifications.models import Notification, NotificationDelivery
    from app.modules.platform.models import OutboxEvent
    from tests.helpers import drain_outbox

    seller_user, s = await make_seller()
    _, v = await make_product(s)
    c, user, addr = await buyer()
    await add(c, v)
    assert (await place(c, addr)).status_code == 201
    await drain_outbox()
    async with SessionLocal() as sess:
        failed = await sess.scalar(
            select(func.count()).where(OutboxEvent.published_at.is_(None), OutboxEvent.attempts > 0)
        )
        assert failed == 0
        types = set(
            (
                await sess.scalars(
                    select(Notification.type).where(Notification.user_id.in_([user.id, seller_user.id]))
                )
            ).all()
        )
        assert {"order.placed", "seller_order.placed"} <= types
        templates = set(
            (
                await sess.scalars(
                    select(NotificationDelivery.template).where(
                        NotificationDelivery.user_id.in_([user.id, seller_user.id])
                    )
                )
            ).all()
        )
        assert {"order_placed", "seller_order_placed"} <= templates
