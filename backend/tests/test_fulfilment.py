"""Order fulfilment by YAQUT staff: processing, packing, dispatch, delivery, cancellation, returns."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.modules.orders.models import Order
from tests.checkout_helpers import add, buyer, place, sign, stock
from tests.factories import make_product
from tests.helpers import client_for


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


async def staff_client(role: str = "support"):
    c, _ = await client_for(app, role)
    return c


async def ship_and_deliver(sc, order_id: str) -> dict:
    base = f"/api/v1/admin/orders/{order_id}"
    for status in ("processing", "packed", "ready_for_dispatch"):
        r = await sc.post(f"{base}/advance", json={"status": status})
        assert r.status_code == 200, r.text
    r = await sc.post(
        f"{base}/ship", json={"carrier": "Delhivery", "tracking_number": "DLV123456789", "weight_grams": 1800}
    )
    assert r.status_code == 200, r.text
    r = await sc.post(f"{base}/deliver")
    assert r.status_code == 200, r.text
    return r.json()


async def backdate_delivery(order_id: str, days: int) -> None:
    async with SessionLocal() as sess:
        o = await sess.get(Order, uuid.UUID(order_id))
        o.delivered_at = datetime.now(UTC) - timedelta(days=days)
        await sess.commit()


# ---------------------------------------------------------------- forward flow


async def test_cod_fulfilment_end_to_end():
    _, v = await make_product(price=100000, stock=4)
    c, _, addr = await buyer()
    await add(c, v, 2)
    order = (await place(c, addr, "cod")).json()["order"]
    sc = await staff_client()

    queue = (
        await sc.get("/api/v1/admin/orders", params={"queue": "to_process", "q": order["order_number"]})
    ).json()
    assert [o["id"] for o in queue["items"]] == [order["id"]]
    counts = (await sc.get("/api/v1/admin/orders/counts")).json()
    assert counts["to_process"] >= 1
    detail = (await sc.get(f"/api/v1/admin/orders/{order['id']}")).json()
    assert detail["allowed_actions"] == ["start", "pack", "ready", "ship", "cancel"]
    assert detail["shipping_address"]["line1"] == "12 Charminar Road"
    assert detail["customer"]["email"]

    # delivery can't be confirmed before dispatch
    r = await sc.post(f"/api/v1/admin/orders/{order['id']}/deliver")
    assert r.status_code == 409 and r.json()["code"] == "invalid_transition"

    # tracking numbers are validated, never invented
    r = await sc.post(
        f"/api/v1/admin/orders/{order['id']}/ship", json={"carrier": "DTDC", "tracking_number": "bad #"}
    )
    assert r.status_code == 422

    done = await ship_and_deliver(sc, order["id"])
    assert done["status"] == "delivered" and done["payment_status"] == "cod_collected"
    assert done["shipments"][0]["tracking_url"] == "https://www.delhivery.com/track/package/DLV123456789"
    assert [h["to_status"] for h in done["history"]] == [
        "pending_payment",
        "confirmed",
        "processing",
        "packed",
        "ready_for_dispatch",
        "shipped",
        "delivered",
    ]
    assert done["allowed_actions"] == []

    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["status"] == "delivered"
    assert cust["shipments"][0]["carrier"] == "Delhivery"
    assert cust["items"][0]["returnable_quantity"] == 2
    assert cust["return_deadline"]
    assert "internal_note" not in cust


async def test_out_for_delivery_and_internal_note():
    _, v = await make_product(stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    order = (await place(c, addr, "cod")).json()["order"]
    sc = await staff_client()
    base = f"/api/v1/admin/orders/{order['id']}"
    r = await sc.put(f"{base}/note", json={"note": "Gift wrap requested by phone"})
    assert r.status_code == 200
    await sc.post(f"{base}/ship", json={"carrier": "India Post", "tracking_number": "EK123456789IN"})
    r = await sc.post(f"{base}/out-for-delivery")
    assert r.status_code == 200 and r.json()["status"] == "out_for_delivery"
    assert r.json()["internal_note"] == "Gift wrap requested by phone"
    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["status"] == "out_for_delivery"


async def test_staff_permissions():
    _, v = await make_product(stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    order = (await place(c, addr, "cod")).json()["order"]
    # customers cannot use the admin console
    assert (await c.get("/api/v1/admin/orders")).status_code == 403
    assert (
        await c.post(f"/api/v1/admin/orders/{order['id']}/advance", json={"status": "processing"})
    ).status_code == 403
    # read-only finance staff can view but not act
    fin = await staff_client("finance")
    assert (await fin.get(f"/api/v1/admin/orders/{order['id']}")).status_code == 200
    r = await fin.post(f"/api/v1/admin/orders/{order['id']}/advance", json={"status": "processing"})
    assert r.status_code == 403


# ---------------------------------------------------------------- cancellations


async def test_staff_cancellation_refunds_and_restocks(rzp):
    _, v = await make_product(price=100000, stock=3)
    c, _, addr = await buyer()
    await add(c, v, 2)
    order = await paid_order(rzp, c, addr)
    assert (await stock(v.id)).on_hand == 1
    sc = await staff_client()
    base = f"/api/v1/admin/orders/{order['id']}"
    await sc.post(f"{base}/advance", json={"status": "packed"})
    r = await sc.post(f"{base}/cancel", json={"reason": "Frame cracked during packing"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled" and r.json()["payment_status"] == "refunded"
    assert len(rzp.refunds) == 1 and rzp.refunds[0]["amount"] == order["total_paise"]
    inv = await stock(v.id)
    assert (inv.on_hand, inv.reserved) == (3, 0)
    # cancelling twice is refused, and nothing is refunded twice
    assert (await sc.post(f"{base}/cancel", json={"reason": "again"})).status_code == 409
    assert len(rzp.refunds) == 1


async def test_customer_can_cancel_only_before_processing(rzp):
    _, v = await make_product(stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    order = await paid_order(rzp, c, addr)
    assert order["can_cancel"] is True
    r = await c.post(f"/api/v1/account/orders/{order['id']}/cancel", json={"reason": "Ordered twice"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "cancelled" and body["payment_status"] == "refunded"
    assert (await stock(v.id)).on_hand == 2

    await add(c, v)
    order2 = await paid_order(rzp, c, addr)
    sc = await staff_client()
    await sc.post(f"/api/v1/admin/orders/{order2['id']}/advance", json={"status": "processing"})
    r = await c.post(f"/api/v1/account/orders/{order2['id']}/cancel")
    assert r.status_code == 422 and r.json()["code"] == "not_cancellable"


async def test_shipped_order_cannot_be_cancelled():
    _, v = await make_product(stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    order = (await place(c, addr, "cod")).json()["order"]
    sc = await staff_client()
    base = f"/api/v1/admin/orders/{order['id']}"
    await sc.post(f"{base}/ship", json={"carrier": "DTDC", "tracking_number": "D99887766"})
    r = await sc.post(f"{base}/cancel", json={"reason": "Customer called"})
    assert r.status_code == 409


# ---------------------------------------------------------------- returns


async def test_return_flow_partial_then_full_refund(rzp):
    _, v = await make_product(price=150000, stock=5)  # 2 x 1,500: free shipping
    c, _, addr = await buyer()
    await add(c, v, 2)
    order = await paid_order(rzp, c, addr)
    item_id = order["items"][0]["id"]
    sc = await staff_client()
    url = f"/api/v1/account/orders/{order['id']}/returns"

    early = await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"})
    assert early.status_code == 422 and early.json()["code"] == "not_delivered"

    await ship_and_deliver(sc, order["id"])

    r = await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "damaged"})
    assert r.status_code == 422 and r.json()["code"] == "details_required"
    r = await c.post(
        url,
        json={
            "order_item_id": item_id,
            "quantity": 1,
            "reason": "damaged",
            "details": "Glass cracked in transit",
        },
    )
    assert r.status_code == 201, r.text
    rr = r.json()
    assert rr["refund_amount_paise"] == 150000
    too_many = await c.post(url, json={"order_item_id": item_id, "quantity": 2, "reason": "changed_mind"})
    assert too_many.status_code == 422

    open_returns = (await sc.get("/api/v1/admin/returns", params={"status": "open"})).json()
    assert rr["id"] in [x["id"] for x in open_returns["items"]]
    assert (
        await sc.post(f"/api/v1/admin/returns/{rr['id']}/receive", json={"restock": True})
    ).status_code == 409
    assert (
        await sc.post(f"/api/v1/admin/returns/{rr['id']}/decision", json={"approve": True})
    ).status_code == 200
    # whether the item goes back into stock is an explicit decision every time
    assert (await sc.post(f"/api/v1/admin/returns/{rr['id']}/receive", json={})).status_code == 422
    r = await sc.post(f"/api/v1/admin/returns/{rr['id']}/receive", json={"restock": True})
    assert r.status_code == 200 and r.json()["status"] == "refunded"

    assert rzp.refunds[-1]["amount"] == 150000
    assert (await stock(v.id)).on_hand == 4  # 5 - 2 sold + 1 restocked

    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["payment_status"] == "partially_refunded"
    assert cust["items"][0]["returnable_quantity"] == 1

    rr2 = (
        await c.post(
            url, json={"order_item_id": item_id, "quantity": 1, "reason": "quality", "details": "Smudged ink"}
        )
    ).json()
    await sc.post(f"/api/v1/admin/returns/{rr2['id']}/decision", json={"approve": True})
    await sc.post(f"/api/v1/admin/returns/{rr2['id']}/receive", json={"restock": False})
    cust = (await c.get(f"/api/v1/account/orders/{order['id']}")).json()
    assert cust["payment_status"] == "refunded"
    assert cust["status"] == "returned"
    assert (await stock(v.id)).on_hand == 4  # not resaleable: kept out of stock
    mine = (await c.get("/api/v1/account/returns")).json()
    assert {x["status"] for x in mine["items"]} == {"refunded"}


async def test_rejected_withdrawn_and_late_returns():
    _, v = await make_product(stock=3)
    c, _, addr = await buyer()
    await add(c, v)
    order = (await place(c, addr, "cod")).json()["order"]
    item_id = order["items"][0]["id"]
    sc = await staff_client()
    await ship_and_deliver(sc, order["id"])
    url = f"/api/v1/account/orders/{order['id']}/returns"
    rr = (await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"})).json()
    r = await sc.post(
        f"/api/v1/admin/returns/{rr['id']}/decision", json={"approve": False, "note": "Used item"}
    )
    assert r.json()["status"] == "rejected" and r.json()["staff_note"] == "Used item"
    rr2 = (await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"})).json()
    assert (await c.post(f"/api/v1/account/returns/{rr2['id']}/cancel")).json()["status"] == "cancelled"

    await backdate_delivery(order["id"], 8)
    late = await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"})
    assert late.status_code == 422 and late.json()["code"] == "return_window_closed"


async def test_non_returnable_products_accept_only_damage_claims():
    product, v = await make_product(stock=3)
    async with SessionLocal() as sess:
        from app.modules.catalog.models import Product

        (await sess.get(Product, product.id)).is_returnable = False
        await sess.commit()
    c, _, addr = await buyer()
    await add(c, v)
    order = (await place(c, addr, "cod")).json()["order"]
    item_id = order["items"][0]["id"]
    await ship_and_deliver(await staff_client(), order["id"])
    url = f"/api/v1/account/orders/{order['id']}/returns"
    r = await c.post(url, json={"order_item_id": item_id, "quantity": 1, "reason": "changed_mind"})
    assert r.status_code == 422 and r.json()["code"] == "not_returnable"
    r = await c.post(
        url, json={"order_item_id": item_id, "quantity": 1, "reason": "damaged", "details": "Arrived broken"}
    )
    assert r.status_code == 201


# ---------------------------------------------------------------- refunds & events


async def test_goodwill_partial_refund_is_idempotent(rzp):
    _, v = await make_product(price=100000, stock=2)
    c, _, addr = await buyer()
    await add(c, v)
    order = await paid_order(rzp, c, addr)
    fin = await staff_client("finance")
    body = {"amount_paise": 20000, "reason": "Delayed dispatch", "idempotency_key": uuid.uuid4().hex}
    r1 = await fin.post(f"/api/v1/admin/orders/{order['id']}/refunds", json=body)
    r2 = await fin.post(f"/api/v1/admin/orders/{order['id']}/refunds", json=body)
    assert r1.status_code in (200, 201), r1.text
    assert len(r1.json()["refunds"]) == len(r2.json()["refunds"]) == 1
    assert r2.json()["payment_status"] == "partially_refunded"
    assert len(rzp.refunds) == 1 and rzp.refunds[0]["amount"] == 20000
    too_much = {**body, "amount_paise": order["total_paise"], "idempotency_key": uuid.uuid4().hex}
    assert (await fin.post(f"/api/v1/admin/orders/{order['id']}/refunds", json=too_much)).status_code == 422


async def test_fulfilment_events_deliver_without_errors(rzp):
    from sqlalchemy import func

    from app.modules.notifications.models import NotificationDelivery
    from app.modules.platform.models import OutboxEvent
    from tests.helpers import drain_outbox

    _, v = await make_product(stock=3)
    c, user, addr = await buyer()
    await add(c, v)
    order = await paid_order(rzp, c, addr)
    sc = await staff_client()
    await ship_and_deliver(sc, order["id"])
    rr = (
        await c.post(
            f"/api/v1/account/orders/{order['id']}/returns",
            json={"order_item_id": order["items"][0]["id"], "quantity": 1, "reason": "changed_mind"},
        )
    ).json()
    await sc.post(f"/api/v1/admin/returns/{rr['id']}/decision", json={"approve": True})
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
