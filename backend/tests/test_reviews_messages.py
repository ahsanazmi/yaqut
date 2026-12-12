"""Reviews (verified purchase, photos, ratings, YAQUT replies, votes, reports, moderation) and
customer support messaging (scoping, unread counts, staff replies, notifications)."""

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.modules.catalog.models import Product
from app.modules.notifications.models import Notification
from tests.checkout_helpers import add, buyer, place
from tests.factories import make_product, png_bytes
from tests.helpers import client_for, create_user, drain_outbox, login_client

API = "/api/v1"


async def delivered_purchase(product_kw=None):
    """A customer with a delivered COD order for a fresh product."""
    product, variant = await make_product(**(product_kw or {}))
    c, user, addr = await buyer()
    await add(c, variant)
    order = (await place(c, addr, "cod")).json()["order"]
    sc, _ = await client_for(app, "support")
    await sc.post(
        f"{API}/admin/orders/{order['id']}/ship", json={"carrier": "DTDC", "tracking_number": "D7654321"}
    )
    r = await sc.post(f"{API}/admin/orders/{order['id']}/deliver")
    assert r.status_code == 200, r.text
    return c, user, sc, product, order["items"][0]["id"], order


async def test_only_delivered_purchases_can_be_reviewed_and_ratings_update():
    product, variant = await make_product()
    c, _, addr = await buyer()
    await add(c, variant)
    order = (await place(c, addr, "cod")).json()["order"]
    item_id = order["items"][0]["id"]
    r = await c.post(f"{API}/account/reviews", json={"order_item_id": item_id, "rating": 5})
    assert r.status_code == 422 and r.json()["code"] == "not_delivered"
    stranger, _ = await client_for(app, "customer")
    assert (
        await stranger.post(f"{API}/account/reviews", json={"order_item_id": item_id, "rating": 5})
    ).status_code == 404

    moderator = await create_user("support")
    c, user, sc, product, item_id, _ = await delivered_purchase()
    eligible = (await c.get(f"{API}/account/reviews/eligible")).json()
    assert [e["order_item_id"] for e in eligible] == [item_id]
    r = await c.post(
        f"{API}/account/reviews",
        json={
            "order_item_id": item_id,
            "rating": 4,
            "title": "<b>Beautiful</b>",
            "body": "The gold leaf glows in the evening light.",
        },
    )
    assert r.status_code == 201, r.text
    review = r.json()
    assert review["title"] == "Beautiful" and review["verified_purchase"]
    assert (
        await c.post(f"{API}/account/reviews", json={"order_item_id": item_id, "rating": 1})
    ).status_code == 409
    assert (await c.get(f"{API}/account/reviews/eligible")).json() == []

    r = await c.post(
        f"{API}/account/reviews/{review['id']}/images", files={"file": ("p.png", png_bytes(), "image/png")}
    )
    assert r.status_code == 201 and len(r.json()["images"]) == 1

    async with SessionLocal() as s:
        p = await s.get(Product, product.id)
        assert (float(p.rating_avg), p.rating_count) == (4.0, 1)

    await c.put(f"{API}/account/reviews/{review['id']}", json={"rating": 2, "body": "Frame arrived cracked."})
    pub = (await c.get(f"{API}/products/{product.slug}/reviews")).json()
    assert pub["summary"]["average"] == 2.0 and pub["summary"]["distribution"]["2"] == 1
    assert pub["items"][0]["author"]  # first name + initial only
    assert "@" not in str(pub["items"][0])

    # Staff are notified, YAQUT replies publicly; the customer is notified of the reply.
    await drain_outbox()
    r = await sc.put(
        f"{API}/admin/reviews/{review['id']}/reply", json={"body": "So sorry! A replacement is on its way."}
    )
    assert r.status_code == 200 and r.json()["reply"]
    assert (
        await c.put(f"{API}/admin/reviews/{review['id']}/reply", json={"body": "I am the customer"})
    ).status_code == 403
    await drain_outbox()
    async with SessionLocal() as s:
        mine = set((await s.scalars(select(Notification.type).where(Notification.user_id == user.id))).all())
        assert "review.replied" in mine
        theirs = set(
            (await s.scalars(select(Notification.type).where(Notification.user_id == moderator.id))).all()
        )
        assert "review.created" in theirs
    unreplied = (await sc.get(f"{API}/admin/reviews", params={"unreplied": True})).json()["items"]
    assert review["id"] not in [i["id"] for i in unreplied]
    pub = (await c.get(f"{API}/products/{product.slug}/reviews")).json()
    assert pub["items"][0]["reply"].startswith("So sorry")


async def test_votes_reports_and_moderation():
    c, _, _, product, item_id, _ = await delivered_purchase()
    review = (
        await c.post(
            f"{API}/account/reviews",
            json={"order_item_id": item_id, "rating": 1, "body": "Call me on 98765 43210 for a cheaper deal"},
        )
    ).json()

    voter, _ = await client_for(app, "customer")
    assert (await voter.post(f"{API}/reviews/{review['id']}/helpful")).json()["helpful_count"] == 1
    # once per person
    assert (await voter.post(f"{API}/reviews/{review['id']}/helpful")).json()["helpful_count"] == 1
    assert (await c.post(f"{API}/reviews/{review['id']}/helpful")).status_code == 403  # not on your own

    r = await voter.post(f"{API}/reviews/{review['id']}/report", json={"reason": "personal_info"})
    assert r.status_code == 201
    await voter.post(f"{API}/reviews/{review['id']}/report", json={"reason": "spam"})  # ignored duplicate
    other, _ = await client_for(app, "customer")
    assert (
        await other.post(f"{API}/reviews/{review['id']}/report", json={"reason": "spam"})
    ).status_code == 201

    mod, _ = await client_for(app, "support")
    queue = (await mod.get(f"{API}/admin/reviews", params={"reported": True})).json()["items"]
    row = next(i for i in queue if i["id"] == review["id"])
    assert row["open_reports"] == 2 and len(row["reports"]) == 2
    assert (await c.get(f"{API}/admin/reviews")).status_code == 403

    r = await mod.post(f"{API}/admin/reviews/{review['id']}/hide", json={"note": "Contains contact details"})
    assert r.json()["status"] == "hidden"
    pub = (await c.get(f"{API}/products/{product.slug}/reviews")).json()
    assert pub["summary"]["count"] == 0 and pub["items"] == []
    await drain_outbox()
    r = await mod.post(f"{API}/admin/reviews/{review['id']}/publish")
    assert r.json()["status"] == "published"
    assert (await c.get(f"{API}/products/{product.slug}/reviews")).json()["summary"]["count"] == 1


async def test_support_messaging_scoping_unread_and_replies():
    staff_user = await create_user("support")
    product, _ = await make_product()
    c, user = await client_for(app, "customer")
    r = await c.post(
        f"{API}/account/messages",
        json={"product_id": str(product.id), "body": "Can you write my daughter's name on this piece?"},
    )
    assert r.status_code == 201, r.text
    thread = r.json()
    assert thread["subject"].startswith("About ")

    # Same topic reuses the open thread.
    r = await c.post(
        f"{API}/account/messages", json={"product_id": str(product.id), "body": "Also in Naskh script?"}
    )
    assert r.json()["id"] == thread["id"] and len(r.json()["messages"]) == 2

    sc = await login_client(app, staff_user.email)
    inbox = (await sc.get(f"{API}/admin/messages", params={"unread": True})).json()
    row = next(i for i in inbox["items"] if i["id"] == thread["id"])
    assert row["unread"] == 2 and row["customer"]["email"] == user.email
    r = await sc.get(f"{API}/admin/messages/{thread['id']}")
    assert len(r.json()["messages"]) == 2
    r = await sc.post(f"{API}/admin/messages/{thread['id']}", json={"body": "Yes, we can do Naskh."})
    assert r.status_code == 201 and r.json()["messages"][-1]["sender_role"] == "staff"
    assert (await c.get(f"{API}/account/messages")).json()["unread_total"] == 1
    # the customer never sees which staff member replied
    cust_view = (await c.get(f"{API}/account/messages/{thread['id']}")).json()
    assert "customer" not in cust_view and "sender_user_id" not in str(cust_view)

    # closing, then a customer reply reopens the thread
    r = await sc.post(f"{API}/admin/messages/{thread['id']}/status", params={"status": "closed"})
    assert r.json()["status"] == "closed"
    r = await c.post(f"{API}/account/messages/{thread['id']}", json={"body": "One more question"})
    assert r.json()["status"] == "open"

    # Nobody else can read it; customers cannot use the staff inbox.
    stranger, _ = await client_for(app, "customer")
    assert (await stranger.get(f"{API}/account/messages/{thread['id']}")).status_code == 404
    assert (await c.get(f"{API}/admin/messages")).status_code == 403
    fin, _ = await client_for(app, "finance")
    assert (await fin.post(f"{API}/admin/messages/{thread['id']}", json={"body": "hi"})).status_code == 403

    await drain_outbox()
    async with SessionLocal() as s:
        n = (
            await s.scalars(
                select(Notification).where(
                    Notification.user_id == staff_user.id, Notification.type == "message.received"
                )
            )
        ).all()
        assert n


async def test_messaging_about_an_order_requires_owning_it():
    c, _, _, _, _, order = await delivered_purchase()
    r = await c.post(
        f"{API}/account/messages", json={"order_id": order["id"], "body": "Thank you, it arrived!"}
    )
    assert r.status_code == 201 and r.json()["order"]["order_number"] == order["order_number"]
    stranger, _ = await client_for(app, "customer")
    r = await stranger.post(f"{API}/account/messages", json={"order_id": order["id"], "body": "hello"})
    assert r.status_code == 404
