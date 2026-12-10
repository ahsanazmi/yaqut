"""Marketplace framework (sandbox adapter only): activation gates, credential verification,
listing validation/publishing, inventory push, order import with oversell conflicts, job
retries and redacted logs, and seller scoping."""

import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.modules.inventory.service import restock
from app.modules.marketplace.models import (
    Marketplace,
    MarketplaceAccount,
    MarketplaceListing,
    MarketplaceSyncJob,
    MarketplaceSyncLog,
)
from app.modules.marketplace.service import run_due_jobs
from app.modules.notifications.models import Notification
from tests.checkout_helpers import add, buyer, place, stock
from tests.factories import make_product, make_seller
from tests.helpers import client_for, drain_outbox, login_client

API = "/api/v1"
GOOD_CREDS = {"api_key": "sbx_live_test_123456", "shop_id": "noor-studio"}


async def admin():
    return (await client_for(app, "admin"))[0]


async def map_category(category_slug="quranic-calligraphy"):
    from tests.factories import category_id

    a = await admin()
    r = await a.put(
        f"{API}/admin/marketplaces/sandbox/mappings",
        json={
            "category_id": await category_id(category_slug),
            "external_category_id": "SBX-CALLIGRAPHY",
            "attribute_defaults": {"script": "thuluth"},
        },
    )
    assert r.status_code == 200, r.text


async def connected_seller(**settings):
    user, seller = await make_seller()
    sc = await login_client(app, user.email)
    r = await sc.post(
        f"{API}/seller/marketplaces/accounts",
        json={
            "marketplace_code": "sandbox",
            "display_name": "Sandbox shop",
            "credentials": GOOD_CREDS,
            "settings": settings or {},
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "connected_sandbox"
    return user, seller, sc, r.json()


async def run_jobs():
    return await run_due_jobs(SessionLocal, limit=200)


async def live_listing(sc, account_id, product):
    r = await sc.post(
        f"{API}/seller/marketplaces/listings", json={"account_id": account_id, "product_id": str(product.id)}
    )
    assert r.status_code == 201, r.text
    assert r.json()[0]["status"] == "queued", r.json()
    await run_jobs()
    listing = (
        await sc.get(f"{API}/seller/marketplaces/listings", params={"product_id": str(product.id)})
    ).json()["items"][0]
    assert listing["status"] == "live", listing
    return listing


async def simulate_and_import(sc, account_id, listing_id, qty=1):
    r = await sc.post(
        f"{API}/seller/marketplaces/accounts/{account_id}/sandbox-orders",
        json={"listing_id": listing_id, "quantity": qty},
    )
    assert r.status_code == 201, r.text
    ext = r.json()["external_order_id"]
    r = await sc.post(f"{API}/seller/marketplaces/accounts/{account_id}/import")
    assert r.status_code == 200 and r.json()["status"] == "succeeded", r.text
    orders = (await sc.get(f"{API}/seller/marketplaces/orders")).json()["items"]
    return next(o for o in orders if o["external_order_id"] == ext)


async def test_catalogue_gates_and_rbac():
    user, seller = await make_seller()
    sc = await login_client(app, user.email)
    body = (await sc.get(f"{API}/seller/marketplaces")).json()
    codes = {m["code"]: m for m in body["marketplaces"]}
    assert {"sandbox", "amazon_in", "flipkart", "etsy", "meesho", "shopify", "ebay"} <= set(codes)
    assert codes["sandbox"]["has_adapter"] and codes["sandbox"]["blockers"] == []
    amazon = codes["amazon_in"]
    assert not amazon["has_adapter"] and not amazon["is_enabled"] and amazon["blockers"]

    r = await sc.post(
        f"{API}/seller/marketplaces/accounts",
        json={"marketplace_code": "amazon_in", "display_name": "Amazon", "credentials": {}},
    )
    assert r.status_code == 422 and r.json()["code"] == "marketplace_unavailable"

    a = await admin()
    r = await a.put(f"{API}/admin/marketplaces/amazon_in", json={"is_enabled": True})
    assert r.status_code == 422 and r.json()["code"] == "no_adapter"

    customer, _ = await client_for(app, "customer")
    assert (await customer.get(f"{API}/seller/marketplaces")).status_code == 403
    assert (await sc.get(f"{API}/admin/marketplaces")).status_code == 403
    assert (await a.get(f"{API}/admin/marketplaces")).status_code == 200


async def test_credentials_are_verified_encrypted_and_never_returned():
    user, seller = await make_seller()
    sc = await login_client(app, user.email)
    r = await sc.post(
        f"{API}/seller/marketplaces/accounts",
        json={
            "marketplace_code": "sandbox",
            "display_name": "Bad",
            "credentials": {"api_key": "sbx_fail_000000", "shop_id": "x"},
        },
    )
    assert r.status_code == 201
    acct = r.json()
    assert acct["status"] == "error" and "rejected" in acct["last_error"]
    assert "sbx_fail_000000" not in r.text and acct["credentials_hint"].endswith("0000")

    async with SessionLocal() as s:
        row = await s.get(MarketplaceAccount, uuid.UUID(acct["id"]))
        assert b"sbx_fail" not in row.credentials_encrypted

    r = await sc.put(f"{API}/seller/marketplaces/accounts/{acct['id']}", json={"credentials": GOOD_CREDS})
    assert (
        r.json()["status"] == "connected_sandbox"
        and r.json()["external_account_id"] == "SBX-SHOP-noor-studio"
    )

    r = await sc.post(
        f"{API}/seller/marketplaces/accounts",
        json={"marketplace_code": "sandbox", "display_name": "Again", "credentials": GOOD_CREDS},
    )
    assert r.status_code == 409

    # Logs never contain the secret.
    async with SessionLocal() as s:
        logs = (
            await s.scalars(
                select(MarketplaceSyncLog).where(MarketplaceSyncLog.account_id == uuid.UUID(acct["id"]))
            )
        ).all()
        assert logs and all("sbx_" not in str(entry.request_summary) for entry in logs)


async def test_publish_push_stock_and_import_orders():
    await map_category()
    user, seller, sc, acct = await connected_seller(buffer_qty=1)
    product, variant = await make_product(seller, stock=6)
    listing = await live_listing(sc, acct["id"], product)
    assert listing["last_synced_qty"] == 5  # 6 on hand minus a buffer of 1
    assert listing["external_listing_id"].startswith("SBX-L-")

    # A website sale changes stock -> outbox -> inventory job -> new quantity on the marketplace.
    c, _, addr = await buyer()
    await add(c, variant, 2)
    assert (await place(c, addr, "cod")).status_code == 201
    await drain_outbox()
    await run_jobs()
    listing = (
        await sc.get(f"{API}/seller/marketplaces/listings", params={"product_id": str(product.id)})
    ).json()["items"][0]
    assert listing["last_synced_qty"] == 3

    # A marketplace sale reserves and commits stock through the same inventory service.
    order = await simulate_and_import(sc, acct["id"], listing["id"], qty=2)
    assert order["status"] == "imported" and order["items"][0]["status"] == "committed"
    assert (await stock(variant.id)).on_hand == 2
    await run_jobs()  # acknowledges the order on the marketplace
    orders = (await sc.get(f"{API}/seller/marketplaces/orders")).json()["items"]
    assert next(o for o in orders if o["id"] == order["id"])["status"] == "acknowledged"

    # Importing again is idempotent.
    r = await sc.post(f"{API}/seller/marketplaces/accounts/{acct['id']}/import")
    assert r.json()["status"] == "succeeded"
    assert len((await sc.get(f"{API}/seller/marketplaces/orders")).json()["items"]) == 1

    r = await sc.post(
        f"{API}/seller/marketplaces/orders/{order['id']}/ship",
        json={"carrier": "DTDC", "tracking_number": "DT12345"},
    )
    assert r.status_code == 200 and r.json()["status"] == "shipped"


async def test_oversell_conflict_alerts_and_resolution():
    await map_category()
    user, seller, sc, acct = await connected_seller()
    product, variant = await make_product(seller, stock=1)
    listing = await live_listing(sc, acct["id"], product)

    # The website sells the only piece before the marketplace import arrives.
    c, _, addr = await buyer()
    await add(c, variant, 1)
    assert (await place(c, addr, "cod")).status_code == 201
    order = await simulate_and_import(sc, acct["id"], listing["id"])
    assert order["status"] == "conflict" and "Oversold" in order["conflict_reason"]
    assert (await stock(variant.id)).on_hand == 0  # nothing was taken twice

    await drain_outbox()
    async with SessionLocal() as s:
        notes = (
            await s.scalars(
                select(Notification).where(
                    Notification.user_id == user.id, Notification.type == "marketplace.conflict"
                )
            )
        ).all()
        assert notes
    a = await admin()
    conflicts = (await a.get(f"{API}/admin/marketplaces/data/orders", params={"status": "conflict"})).json()[
        "items"
    ]
    assert any(o["id"] == order["id"] for o in conflicts)

    r = await sc.post(f"{API}/seller/marketplaces/orders/{order['id']}/retry")
    assert r.json()["status"] == "conflict"
    async with SessionLocal() as s:
        await restock(s, variant.id, 1, reference_type="manual", reference_id="test")
        await s.commit()
    r = await sc.post(f"{API}/seller/marketplaces/orders/{order['id']}/retry")
    assert r.json()["status"] == "imported"
    assert (await stock(variant.id)).on_hand == 0

    # Cancelling an imported order on the marketplace puts the stock back.
    r = await sc.post(
        f"{API}/seller/marketplaces/orders/{order['id']}/cancel", json={"reason": "Buyer asked to cancel"}
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (await stock(variant.id)).on_hand == 1


async def test_validation_failures_retries_and_dead_jobs():
    user, seller, sc, acct = await connected_seller()
    product, _ = await make_product(seller, title="Bismillah [reject] panel")
    async with SessionLocal() as s:
        from app.modules.catalog.models import Category, Product

        cat = Category(slug=f"unmapped-{uuid.uuid4().hex[:6]}", name="Unmapped")
        s.add(cat)
        await s.flush()
        p2 = await s.get(Product, product.id)
        p2.category_id = cat.id
        await s.commit()
    r = await sc.post(
        f"{API}/seller/marketplaces/listings", json={"account_id": acct["id"], "product_id": str(product.id)}
    )
    lst = r.json()[0]
    assert lst["status"] == "validation_failed" and any("mapped" in e for e in lst["validation_errors"])

    # Mapped category, but the remote marketplace rejects the content.
    await map_category("quranic-calligraphy")
    async with SessionLocal() as s:
        from app.modules.catalog.models import Category, Product

        p2 = await s.get(Product, product.id)
        p2.category_id = await s.scalar(select(Category.id).where(Category.slug == "quranic-calligraphy"))
        await s.commit()
    r = await sc.post(f"{API}/seller/marketplaces/listings/{lst['id']}/publish")
    assert r.json()["status"] == "queued"
    await run_jobs()
    lst = (
        await sc.get(f"{API}/seller/marketplaces/listings", params={"product_id": str(product.id)})
    ).json()["items"][0]
    assert lst["status"] == "validation_failed" and lst["validation_errors"]

    # A retryable failure is re-queued with backoff, then goes dead after max attempts.
    r = await sc.put(
        f"{API}/seller/marketplaces/listings/{lst['id']}",
        json={"attributes": {"sandbox_force_error": "retryable"}},
    )
    assert r.json()["status"] == "queued"
    await run_jobs()
    async with SessionLocal() as s:
        job = await s.scalar(
            select(MarketplaceSyncJob).where(
                MarketplaceSyncJob.listing_id == uuid.UUID(lst["id"]), MarketplaceSyncJob.status == "queued"
            )
        )
        assert job.attempts == 1 and job.error_kind == "retryable"
        job.attempts = job.max_attempts - 1
        job.next_attempt_at = job.created_at
        await s.commit()
        job_id = job.id
    await run_jobs()
    jobs = (await sc.get(f"{API}/seller/marketplaces/jobs", params={"status": "dead"})).json()["items"]
    assert any(j["id"] == str(job_id) for j in jobs)
    logs = (await sc.get(f"{API}/seller/marketplaces/jobs/{job_id}/logs")).json()
    assert logs and not logs[-1]["ok"] and logs[-1]["status_code"] == 503

    # Fix the listing and retry the dead job manually.
    await sc.put(f"{API}/seller/marketplaces/listings/{lst['id']}", json={"attributes": {}})
    async with SessionLocal() as s:  # the edit queued a fresh publish job; drop it to test retry
        for j in (
            await s.scalars(
                select(MarketplaceSyncJob).where(
                    MarketplaceSyncJob.listing_id == uuid.UUID(lst["id"]),
                    MarketplaceSyncJob.status == "queued",
                )
            )
        ).all():
            await s.delete(j)
        await s.commit()
    async with SessionLocal() as s:
        from app.modules.catalog.models import Product

        (await s.get(Product, product.id)).title = "Bismillah panel"
        await s.commit()
    r = await sc.post(f"{API}/seller/marketplaces/jobs/{job_id}/retry")
    assert r.status_code == 200 and r.json()["status"] == "queued"
    await run_jobs()
    lst = (
        await sc.get(f"{API}/seller/marketplaces/listings", params={"product_id": str(product.id)})
    ).json()["items"][0]
    assert lst["status"] == "live"


async def test_unique_piece_is_exclusive_to_one_channel():
    await map_category()
    user, seller, sc, acct = await connected_seller()
    product, variant = await make_product(seller, stock=1)
    await live_listing(sc, acct["id"], product)
    code = f"sbx-{uuid.uuid4().hex[:6]}"
    async with SessionLocal() as s:
        s.add(
            Marketplace(
                code=code,
                name="Second sandbox",
                adapter_key="sandbox",
                environment="sandbox",
                is_enabled=True,
            )
        )
        await s.flush()
        from app.modules.marketplace.models import MarketplaceCategoryMapping
        from tests.factories import category_id

        s.add(
            MarketplaceCategoryMapping(
                marketplace_code=code,
                category_id=await category_id("quranic-calligraphy"),
                external_category_id="SBX-CALLIGRAPHY",
                external_category_name="x",
                attribute_defaults={"script": "naskh"},
            )
        )
        await s.commit()
    r = await sc.post(
        f"{API}/seller/marketplaces/accounts",
        json={"marketplace_code": code, "display_name": "Second", "credentials": GOOD_CREDS},
    )
    second = r.json()
    r = await sc.post(
        f"{API}/seller/marketplaces/listings",
        json={"account_id": second["id"], "product_id": str(product.id)},
    )
    lst = r.json()[0]
    assert lst["status"] == "validation_failed"
    assert any("one-of-a-kind" in e for e in lst["validation_errors"])


async def test_seller_scoping_and_disconnect_rules():
    await map_category()
    user, seller, sc, acct = await connected_seller()
    product, _ = await make_product(seller)
    listing = await live_listing(sc, acct["id"], product)

    other_user, other = await make_seller()
    oc = await login_client(app, other_user.email)
    assert (await oc.post(f"{API}/seller/marketplaces/listings/{listing['id']}/delist")).status_code == 404
    r = await oc.post(
        f"{API}/seller/marketplaces/listings", json={"account_id": acct["id"], "product_id": str(product.id)}
    )
    assert r.status_code == 404
    assert (await oc.get(f"{API}/seller/marketplaces/listings")).json()["items"] == []

    r = await sc.delete(f"{API}/seller/marketplaces/accounts/{acct['id']}")
    assert r.status_code == 409 and r.json()["code"] == "has_live_listings"
    r = await sc.post(f"{API}/seller/marketplaces/listings/{listing['id']}/delist")
    assert r.json()["status"] == "inactive"
    await run_jobs()
    async with SessionLocal() as s:
        assert (await s.get(MarketplaceListing, uuid.UUID(listing["id"]))).status == "delisted"
    assert (await sc.delete(f"{API}/seller/marketplaces/accounts/{acct['id']}")).status_code == 204
