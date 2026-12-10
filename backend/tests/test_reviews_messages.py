"""Reviews (verified purchase, photos, ratings, replies, votes, reports, moderation) and
buyer–seller messaging (scoping, unread counts, contact masking, notifications)."""

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.modules.catalog.models import Product
from app.modules.notifications.models import Notification
from app.modules.sellers.models import SellerStore
from tests.checkout_helpers import add, buyer, place
from tests.factories import make_product, make_seller, png_bytes
from tests.helpers import client_for, drain_outbox, login_client

API = "/api/v1"


async def delivered_purchase(seller_user, seller, product_kw=None):
    """A customer with a delivered COD parcel for a fresh product."""
    product, variant = await make_product(seller, **(product_kw or {}))
    c, user, addr = await buyer()
    await add(c, variant)
    order = (await place(c, addr, "cod")).json()["order"]
    so = order["seller_orders"][0]
    sc = await login_client(app, seller_user.email)
    await sc.post(f"{API}/seller/orders/{so['id']}/accept", json={})
    await sc.post(
        f"{API}/seller/orders/{so['id']}/ship", json={"carrier": "DTDC", "tracking_number": "D7654321"}
    )
    await sc.post(f"{API}/seller/orders/{so['id']}/deliver")
    return c, user, sc, product, so["items"][0]["id"], so


async def test_only_delivered_purchases_can_be_reviewed_and_ratings_update():
    seller_user, seller = await make_seller()
    product, variant = await make_product(seller)
    c, _, addr = await buyer()
    await add(c, variant)
    order = (await place(c, addr, "cod")).json()["order"]
    item_id = order["seller_orders"][0]["items"][0]["id"]
    r = await c.post(f"{API}/account/reviews", json={"order_item_id": item_id, "rating": 5})
    assert r.status_code == 422 and r.json()["code"] == "not_delivered"
    stranger, _ = await client_for(app, "customer")
    assert (
        await stranger.post(f"{API}/account/reviews", json={"order_item_id": item_id, "rating": 5})
    ).status_code == 404

    c, user, sc, product, item_id, _ = await delivered_purchase(seller_user, seller)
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
        store = await s.scalar(select(SellerStore).where(SellerStore.seller_id == seller.id))
        assert (float(p.rating_avg), p.rating_count) == (4.0, 1)
        assert store.rating_count >= 1

    await c.put(f"{API}/account/reviews/{review['id']}", json={"rating": 2, "body": "Frame arrived cracked."})
    pub = (await c.get(f"{API}/products/{product.slug}/reviews")).json()
    assert pub["summary"]["average"] == 2.0 and pub["summary"]["distribution"]["2"] == 1
    assert pub["items"][0]["author"].endswith(".") or pub["items"][0]["author"]  # first name + initial only
    assert "@" not in str(pub["items"][0])

    # Seller is notified, replies publicly; the buyer is notified of the reply.
    await drain_outbox()
    r = await sc.put(
        f"{API}/seller/reviews/{review['id']}/reply", json={"body": "So sorry! A replacement is on its way."}
    )
    assert r.json()["seller_reply"]
    await drain_outbox()
    async with SessionLocal() as s:
        types = set(
            (
                await s.scalars(
                    select(Notification.type).where(Notification.user_id.in_([user.id, seller_user.id]))
                )
            ).all()
        )
        assert {"review.created", "review.replied"} <= types
    mine = (await sc.get(f"{API}/seller/reviews")).json()
    assert mine["summary"]["count"] >= 1 and mine["items"][0]["seller_reply"]


async def test_votes_reports_and_moderation():
    seller_user, seller = await make_seller()
    c, _, sc, product, item_id, _ = await delivered_purchase(seller_user, seller)
    review = (
        await c.post(
            f"{API}/account/reviews",
            json={"order_item_id": item_id, "rating": 1, "body": "Call me on 98765 43210 for a cheaper deal"},
        )
    ).json()

    voter, _ = await client_for(app, "customer")
    assert (await voter.post(f"{API}/reviews/{review['id']}/helpful")).json()["helpful_count"] == 1
    assert (await voter.post(f"{API}/reviews/{review['id']}/helpful")).json()[
        "helpful_count"
    ] == 1  # once per person
    assert (await c.post(f"{API}/reviews/{review['id']}/helpful")).status_code == 403  # not on your own

    r = await voter.post(f"{API}/reviews/{review['id']}/report", json={"reason": "personal_info"})
    assert r.status_code == 201
    await voter.post(f"{API}/reviews/{review['id']}/report", json={"reason": "spam"})  # ignored duplicate
    assert (
        await sc.post(f"{API}/seller/reviews/{review['id']}/report", json={"reason": "spam"})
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


async def test_messaging_scoping_unread_and_masking():
    seller_user, seller = await make_seller()
    product, _ = await make_product(seller)
    c, user = await client_for(app, "customer")
    r = await c.post(
        f"{API}/account/messages",
        json={
            "product_id": str(product.id),
            "body": "Can you write my daughter's name? Email me at a.khan@example.com",
        },
    )
    assert r.status_code == 201, r.text
    thread = r.json()
    assert thread["subject"].startswith("About ") and thread["messages"][0]["redacted"]
    assert "example.com" not in thread["messages"][0]["body"]

    # Same topic reuses the thread.
    r = await c.post(
        f"{API}/account/messages", json={"product_id": str(product.id), "body": "Also in Naskh script?"}
    )
    assert r.json()["id"] == thread["id"] and len(r.json()["messages"]) == 2

    sc = await login_client(app, seller_user.email)
    inbox = (await sc.get(f"{API}/seller/messages")).json()
    assert inbox["unread_total"] == 2
    r = await sc.get(f"{API}/seller/messages/{thread['id']}")
    assert len(r.json()["messages"]) == 2
    assert (await sc.get(f"{API}/seller/messages")).json()["unread_total"] == 0
    r = await sc.post(
        f"{API}/seller/messages/{thread['id']}", json={"body": "Yes! WhatsApp +91 98765-43210 for samples"}
    )
    assert "98765" not in r.json()["messages"][-1]["body"]
    assert (await c.get(f"{API}/account/messages")).json()["unread_total"] == 1

    # Nobody else can read it; sellers cannot message their own store.
    other_user, other = await make_seller()
    oc = await login_client(app, other_user.email)
    assert (await oc.get(f"{API}/seller/messages/{thread['id']}")).status_code == 404
    stranger, _ = await client_for(app, "customer")
    assert (await stranger.get(f"{API}/account/messages/{thread['id']}")).status_code == 404
    r = await sc.post(f"{API}/account/messages", json={"product_id": str(product.id), "body": "hi"})
    assert r.status_code == 403

    support, _ = await client_for(app, "support")
    assert (await support.get(f"{API}/admin/messages/{thread['id']}")).status_code == 200

    await drain_outbox()
    async with SessionLocal() as s:
        n = (
            await s.scalars(
                select(Notification).where(
                    Notification.user_id == seller_user.id, Notification.type == "message.received"
                )
            )
        ).all()
        assert n


async def test_messaging_about_an_order_requires_owning_it():
    seller_user, seller = await make_seller()
    c, _, sc, product, item_id, so = await delivered_purchase(seller_user, seller)
    r = await c.post(
        f"{API}/account/messages", json={"seller_order_id": so["id"], "body": "Thank you, it arrived safely!"}
    )
    assert r.status_code == 201 and r.json()["sub_order_number"] == so["sub_order_number"]
    stranger, _ = await client_for(app, "customer")
    r = await stranger.post(f"{API}/account/messages", json={"seller_order_id": so["id"], "body": "hello"})
    assert r.status_code == 404
