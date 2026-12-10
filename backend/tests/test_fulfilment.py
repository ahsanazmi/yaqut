"""Seller fulfilment, cancellations, returns, refunds and seller earnings."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.modules.ledger.models import SellerWallet
from app.modules.orders.fulfilment import auto_cancel_unaccepted, release_matured_funds
from app.modules.orders.models import Order, SellerOrder
from tests.checkout_helpers import add, buyer, place, sign, stock
from tests.factories import make_product, make_seller
from tests.helpers import login_client


async def seller_client(user):
    return await login_client(app, user.email)


async def paid_order(rzp, c, addr):
    """Place an online order and complete payment through the fake Razorpay."""
    body = (await place(c, addr, "razorpay")).json()
    pay = body["payment"]
    pid = rzp.pay(pay["provider_order_id"])
    r = await c.post(
        f"/api/v1/account/orders/{pay['order_id']}/payment/verify",
        json={
            "razorpay_order_id": pay["provider_order_id"],
            "razorpay_payment_id": pid,
            "razorpay_signature": sign(pay["provider_order_id"], pid),
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def parcel_for(order: dict, store_slug: str | None = None) -> dict:
    subs = order["seller_orders"]
    return next(s for s in subs if store_slug is None or s["store_slug"] == store_slug)


async def wallet(seller_id) -> SellerWallet | None:
    async with SessionLocal() as s:
        return await s.scalar(select(SellerWallet).where(SellerWallet.seller_id == seller_id))


async def ship_and_deliver(sc, so_id: str) -> dict:
    assert (await sc.post(f"/api/v1/seller/orders/{so_id}/accept", json={})).status_code == 200
    assert (await sc.post(f"/api/v1/seller/orders/{so_id}/ready")).status_code == 200
    r = await sc.post(
        f"/api/v1/seller/orders/{so_id}/ship",
        json={"carrier": "Delhivery", "tracking_number": "DLV123456789", "weight_grams": 1800},
    )
    assert r.status_code == 200, r.text
    r = await sc.post(f"/api/v1/seller/orders/{so_id}/deliver")
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- forward flow


async def test_cod_fulfilment_end_to_end_accrues_on_delivery():
    seller_user, s = await make_seller()
    _, v = await make_product(s, price=300000, stock=4)
    c, _, addr = await buyer()
    await add(c, v, 2)
    order = (await place(c, addr, "cod")).json()["order"]
    so_id = parcel_for(order)["id"]
    sc = await seller_client(seller_user)

    listing = (await sc.get("/api/v1/seller/orders", params={"tab": "new"})).json()
    assert [o["id"] for o in listing["items"]] == [so_id]
    detail = (await sc.get(f"/api/v1/seller/orders/{so_id}")).json()
    assert detail["allowed_actions"] == ["accept", "reject"]
    assert detail["shipping_address"]["line1"] == "12 Charminar Road"

    # cannot skip acceptance
    r = await sc.post(
        f"/api/v1/seller/orders/{so_id}/ship", json={"carrier": "DTDC", "tracking_number": "D1234567"}
    )
    assert r.status_code == 409 and r.json()["code"] == "invalid_transition"

    assert await wallet(s.id) is None or (await wallet(s.id)).pending_paise == 0
    done = await ship_and_deliver(sc, so_id)
    assert done["status"] == "delivered"
    assert done["shipments"][0]["tracking_url"] == "https://www.delhivery.com/track/package/DLV123456789"
    assert [h["to_status"] for h in done["history"]] == [
        "awaiting_acceptance",
        "accepted",
        "ready_to_ship",
        "shipped",
        "delivered",
    ]

    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["status"] == "delivered" and cust["payment_status"] == "cod_collected"
    assert cust["seller_orders"][0]["shipments"][0]["carrier"] == "Delhivery"
    assert cust["seller_orders"][0]["items"][0]["returnable_quantity"] == 2

    w = await wallet(s.id)
    assert w.pending_paise == done["seller_net_paise"] > 0


async def test_parent_status_follows_parcels():
    su1, s1 = await make_seller()
    su2, s2 = await make_seller()
    _, v1 = await make_product(s1)
    _, v2 = await make_product(s2)
    c, _, addr = await buyer()
    await add(c, v1)
    await add(c, v2)
    order = (await place(c, addr, "cod")).json()["order"]
    sc1 = await seller_client(su1)
    so1 = next(p for p in order["seller_orders"] if p["store_slug"] != "")
    # find which parcel belongs to which seller
    async with SessionLocal() as sess:
        o = await sess.get(Order, uuid.UUID(order["id"]))
        mine = next(so for so in o.seller_orders if so.seller_id == s1.id)
        theirs = next(so for so in o.seller_orders if so.seller_id == s2.id)
    assert so1
    await sc1.post(f"/api/v1/seller/orders/{mine.id}/accept", json={})
    await sc1.post(
        f"/api/v1/seller/orders/{mine.id}/ship", json={"carrier": "DTDC", "tracking_number": "D99887766"}
    )
    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["status"] == "partially_shipped"

    # the other seller cannot see or act on this seller's parcel
    sc2 = await seller_client(su2)
    assert (await sc2.get(f"/api/v1/seller/orders/{mine.id}")).status_code == 404
    assert (await sc2.post(f"/api/v1/seller/orders/{mine.id}/deliver")).status_code == 404
    # customers cannot use seller endpoints
    assert (await c.get("/api/v1/seller/orders")).status_code == 403

    await sc2.post(f"/api/v1/seller/orders/{theirs.id}/reject", json={"reason": "Out of gold leaf"})
    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["status"] == "shipped"


# ---------------------------------------------------------------- cancellations


async def test_seller_rejection_refunds_parcel_restocks_and_reverses_ledger(rzp):
    su1, s1 = await make_seller()
    _, s2 = await make_seller()
    _, v1 = await make_product(s1, price=300000, stock=3)
    _, v2 = await make_product(s2, price=300000, stock=3)
    c, _, addr = await buyer()
    await add(c, v1, 2)
    await add(c, v2, 1)
    order = await paid_order(rzp, c, addr)
    assert (await wallet(s1.id)).pending_paise > 0
    async with SessionLocal() as sess:
        o = await sess.get(Order, uuid.UUID(order["id"]))
        mine = next(so for so in o.seller_orders if so.seller_id == s1.id)

    sc = await seller_client(su1)
    r = await sc.post(f"/api/v1/seller/orders/{mine.id}/reject", json={"reason": "Damaged in studio"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"

    assert len(rzp.refunds) == 1 and rzp.refunds[0]["amount"] == mine.total_paise
    inv = await stock(v1.id)
    assert (inv.on_hand, inv.reserved) == (3, 0)
    assert (await wallet(s1.id)).pending_paise == 0
    assert (await wallet(s2.id)).pending_paise > 0
    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["status"] == "placed" and cust["payment_status"] == "partially_refunded"
    assert cust["refunded_paise"] == mine.total_paise


async def test_customer_can_cancel_parcel_only_before_acceptance(rzp):
    su, s = await make_seller()
    _, v = await make_product(s, stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    order = await paid_order(rzp, c, addr)
    so_id = parcel_for(order)["id"]
    assert order["seller_orders"][0]["can_cancel"] is True
    r = await c.post(
        f"/api/v1/account/orders/{order['id']}/parcels/{so_id}/cancel", json={"reason": "Ordered twice"}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "cancelled" and body["payment_status"] == "refunded"
    assert (await stock(v.id)).on_hand == 2

    await add(c, v)
    order2 = await paid_order(rzp, c, addr)
    so2 = parcel_for(order2)["id"]
    await (await seller_client(su)).post(f"/api/v1/seller/orders/{so2}/accept", json={})
    r = await c.post(f"/api/v1/account/orders/{order2['id']}/parcels/{so2}/cancel")
    assert r.status_code == 422 and r.json()["code"] == "not_cancellable"


async def test_unaccepted_orders_are_auto_cancelled(rzp):
    _, s = await make_seller()
    _, v = await make_product(s, stock=1)
    c, _, addr = await buyer()
    await add(c, v)
    order = await paid_order(rzp, c, addr)
    async with SessionLocal() as sess:
        o = await sess.get(Order, uuid.UUID(order["id"]))
        o.placed_at = datetime.now(UTC) - timedelta(hours=80)
        await sess.commit()
    refunds = await auto_cancel_unaccepted(SessionLocal)
    assert len(refunds) >= 1
    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["status"] == "cancelled" and "within 72 hours" in cust["seller_orders"][0]["cancel_reason"]
    assert (await stock(v.id)).on_hand == 1


# ---------------------------------------------------------------- returns


async def test_return_flow_partial_then_full_refund(rzp):
    su, s = await make_seller()
    _, v = await make_product(s, price=300000, stock=5)
    c, _, addr = await buyer()
    await add(c, v, 2)
    order = await paid_order(rzp, c, addr)
    so_id = parcel_for(order)["id"]
    item_id = parcel_for(order)["items"][0]["id"]
    sc = await seller_client(su)

    early = await c.post(
        f"/api/v1/account/orders/{order['id']}/returns",
        json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"},
    )
    assert early.status_code == 422 and early.json()["code"] == "not_delivered"

    await ship_and_deliver(sc, so_id)
    pending_before = (await wallet(s.id)).pending_paise

    r = await c.post(
        f"/api/v1/account/orders/{order['id']}/returns",
        json={"order_item_id": item_id, "quantity": 1, "reason": "damaged"},
    )
    assert r.status_code == 422 and r.json()["code"] == "details_required"
    r = await c.post(
        f"/api/v1/account/orders/{order['id']}/returns",
        json={
            "order_item_id": item_id,
            "quantity": 1,
            "reason": "damaged",
            "details": "Glass cracked in transit",
        },
    )
    assert r.status_code == 201, r.text
    rr = r.json()
    assert rr["refund_amount_paise"] == 300000
    too_many = await c.post(
        f"/api/v1/account/orders/{order['id']}/returns",
        json={"order_item_id": item_id, "quantity": 2, "reason": "changed_mind"},
    )
    assert too_many.status_code == 422

    seller_returns = (await sc.get("/api/v1/seller/returns", params={"status": "open"})).json()
    assert [x["id"] for x in seller_returns["items"]] == [rr["id"]]
    assert (await sc.post(f"/api/v1/seller/returns/{rr['id']}/receive", json={})).status_code == 409
    assert (
        await sc.post(f"/api/v1/seller/returns/{rr['id']}/decision", json={"approve": True})
    ).status_code == 200
    r = await sc.post(f"/api/v1/seller/returns/{rr['id']}/receive", json={"restock": True})
    assert r.status_code == 200 and r.json()["status"] == "refunded"

    assert rzp.refunds[-1]["amount"] == 300000
    assert (await stock(v.id)).on_hand == 4  # 5 - 2 sold + 1 restocked
    w = await wallet(s.id)
    # seller loses the item's sale value net of the commission and taxes reversed
    assert w.pending_paise == pending_before - 300000 + 45000 + 1500 + 300

    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["payment_status"] == "partially_refunded"
    assert cust["seller_orders"][0]["items"][0]["returnable_quantity"] == 1

    rr2 = (
        await c.post(
            f"/api/v1/account/orders/{order['id']}/returns",
            json={"order_item_id": item_id, "quantity": 1, "reason": "quality", "details": "Smudged ink"},
        )
    ).json()
    await sc.post(f"/api/v1/seller/returns/{rr2['id']}/decision", json={"approve": True})
    await sc.post(f"/api/v1/seller/returns/{rr2['id']}/receive", json={"restock": False})
    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["payment_status"] == "refunded"
    assert cust["seller_orders"][0]["status"] == "refunded"
    assert (await stock(v.id)).on_hand == 4
    mine = (await c.get("/api/v1/account/returns")).json()
    assert {x["status"] for x in mine["items"]} == {"refunded"}


async def test_rejected_and_withdrawn_returns():
    su, s = await make_seller()
    _, v = await make_product(s, stock=3)
    c, _, addr = await buyer()
    await add(c, v)
    order = (await place(c, addr, "cod")).json()["order"]
    so_id, item_id = parcel_for(order)["id"], parcel_for(order)["items"][0]["id"]
    sc = await seller_client(su)
    await ship_and_deliver(sc, so_id)
    url = f"/api/v1/account/orders/{order['id']}/returns"
    rr = (await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"})).json()
    r = await sc.post(
        f"/api/v1/seller/returns/{rr['id']}/decision", json={"approve": False, "note": "Custom piece"}
    )
    assert r.json()["status"] == "rejected"
    rr2 = (await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"})).json()
    assert (await c.post(f"/api/v1/account/returns/{rr2['id']}/cancel")).json()["status"] == "cancelled"

    async with SessionLocal() as sess:
        so = await sess.get(SellerOrder, uuid.UUID(so_id))
        so.delivered_at = datetime.now(UTC) - timedelta(days=8)
        await sess.commit()
    late = await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"})
    assert late.status_code == 422 and late.json()["code"] == "return_window_closed"


# ---------------------------------------------------------------- earnings


async def test_funds_released_after_return_window_unless_return_open(rzp):
    su, s = await make_seller()
    _, v = await make_product(s, price=300000, stock=5)
    sc = await seller_client(su)
    c, _, addr = await buyer()

    await add(c, v)
    o1 = await paid_order(rzp, c, addr)
    await add(c, v)
    o2 = await paid_order(rzp, c, addr)
    for o in (o1, o2):
        await ship_and_deliver(sc, parcel_for(o)["id"])
    # an open return holds back the second order's funds
    await c.post(
        f"/api/v1/account/orders/{o2['id']}/returns",
        json={"order_item_id": parcel_for(o2)["items"][0]["id"], "quantity": 1, "reason": "changed_mind"},
    )
    async with SessionLocal() as sess:
        for o in (o1, o2):
            so = await sess.get(SellerOrder, uuid.UUID(parcel_for(o)["id"]))
            so.delivered_at = datetime.now(UTC) - timedelta(days=8)
        await sess.commit()

    before = await wallet(s.id)
    assert await release_matured_funds(SessionLocal) >= 1
    after = await wallet(s.id)
    net1 = parcel_for(o1)["total_paise"] - 45000 - 1500 - 300
    assert after.available_paise == before.available_paise + net1
    assert after.pending_paise == before.pending_paise - net1
    assert await release_matured_funds(SessionLocal) == 0  # idempotent

    fin = (await sc.get("/api/v1/seller/finance/wallet")).json()
    assert fin["available_paise"] == net1
    tx = (await sc.get("/api/v1/seller/finance/transactions", params={"bucket": "available"})).json()
    assert tx["items"][0]["type"] == "release" and tx["items"][0]["amount_paise"] == net1
    dash = (await sc.get("/api/v1/seller/dashboard")).json()
    assert dash["orders_30d"] == 2 and dash["open_returns"] == 1
    assert dash["wallet"]["available_paise"] == net1


async def test_fulfilment_events_deliver_without_errors(rzp):
    from sqlalchemy import func

    from app.modules.notifications.models import NotificationDelivery
    from app.modules.platform.models import OutboxEvent
    from tests.helpers import drain_outbox

    su, s = await make_seller()
    _, v = await make_product(s, stock=3)
    c, user, addr = await buyer()
    await add(c, v)
    order = await paid_order(rzp, c, addr)
    sc = await seller_client(su)
    so_id = parcel_for(order)["id"]
    await ship_and_deliver(sc, so_id)
    item_id = parcel_for(order)["items"][0]["id"]
    rr = (
        await c.post(
            f"/api/v1/account/orders/{order['id']}/returns",
            json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"},
        )
    ).json()
    await sc.post(f"/api/v1/seller/returns/{rr['id']}/decision", json={"approve": True})
    await drain_outbox()
    async with SessionLocal() as sess:
        stuck = await sess.scalar(
            select(func.count()).where(OutboxEvent.published_at.is_(None), OutboxEvent.attempts > 0)
        )
        assert stuck == 0
        templates = set(
            (
                await sess.scalars(
                    select(NotificationDelivery.template).where(NotificationDelivery.user_id == user.id)
                )
            ).all()
        )
        assert {"order_placed", "order_shipped"} <= templates
