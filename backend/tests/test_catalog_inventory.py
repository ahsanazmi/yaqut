import asyncio
import uuid
from datetime import timedelta

import pytest

from app.core.db import SessionLocal
from app.main import app
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Inventory
from tests.factories import category_id, make_product, png_bytes
from tests.helpers import client_for


def product_payload(cid: int, **overrides) -> dict:
    sku = uuid.uuid4().hex[:6]
    data = {
        "title": "Bismillah Thuluth on Walnut Wood",
        "subtitle": "بسم الله الرحمن الرحيم",
        "description": "<p>Hand-carved walnut panel with Thuluth script.</p><script>alert(1)</script>",
        "category_id": cid,
        "product_type": "physical",
        "script_style": "thuluth",
        "language": "arabic",
        "materials": "Walnut wood, natural oil",
        "tags": ["Bismillah", "wood", "Wood"],
        "options": [{"name": "Size", "values": ["Small", "Large"]}],
        "variants": [
            {
                "sku": f"BSM-S-{sku}",
                "option1": "Small",
                "price_paise": 349900,
                "compare_at_price_paise": 399900,
                "weight_grams": 900,
                "length_mm": 450,
                "width_mm": 300,
                "height_mm": 20,
                "stock": 3,
            },
            {
                "sku": f"BSM-L-{sku}",
                "option1": "Large",
                "price_paise": 599900,
                "weight_grams": 1800,
                "length_mm": 900,
                "width_mm": 600,
                "height_mm": 25,
                "stock": 1,
            },
        ],
        "custom_fields": [{"label": "Name to add", "field_type": "text", "max_length": 40, "rtl": True}],
    }
    data.update(overrides)
    return data


async def test_product_lifecycle_create_upload_publish():
    c, _ = await client_for(app, "catalog_manager")
    cid = await category_id()
    async with c:
        payload = product_payload(
            cid,
            care_instructions="Dust with a dry cloth. Keep out of direct sunlight.",
            shipping_note="Ships in 2-3 days, wrapped in bubble wrap and a wooden crate.",
            stock_display="exact",
        )
        r = await c.post("/api/v1/admin/products", json=payload)
        assert r.status_code == 201, r.text
        p = r.json()
        assert p["status"] == "draft"
        assert "<script>" not in p["description"]
        assert p["tags"] == ["bismillah", "wood"]
        assert p["min_price_paise"] == 349900
        assert {v["stock"] for v in p["variants"]} == {3, 1}
        assert p["is_returnable"] is False  # customizable items are non-returnable
        assert p["care_instructions"].startswith("Dust")
        assert p["stock_display"] == "exact"

        # publishing without images fails with reasons
        r = await c.post(f"/api/v1/admin/products/{p['id']}/publish")
        assert r.status_code == 422 and "Add at least one image" in r.json()["problems"]

        r = await c.post(
            f"/api/v1/admin/products/{p['id']}/images", files={"file": ("a.png", png_bytes(), "image/png")}
        )
        assert r.status_code == 201 and len(r.json()["images"]) == 1
        assert r.json()["images"][0]["url"].endswith(".webp")

        r = await c.post(f"/api/v1/admin/products/{p['id']}/publish")
        assert r.status_code == 200 and r.json()["status"] == "active"
        assert r.json()["published_at"]

        r = await c.post(f"/api/v1/admin/products/{p['id']}/unpublish")
        assert r.json()["status"] == "inactive"

        # editing a product never changes stock: quantities move only through stock adjustments
        edit = {**payload, "variants": [{**v, "stock": 99} for v in payload["variants"]]}
        r = await c.put(f"/api/v1/admin/products/{p['id']}", json=edit)
        assert r.status_code == 200, r.text
        assert {v["stock"] for v in r.json()["variants"]} == {3, 1}


async def test_customers_cannot_manage_products():
    c, _ = await client_for(app, "customer")
    async with c:
        r = await c.post("/api/v1/admin/products", json=product_payload(await category_id()))
        assert r.status_code == 403
    support, _ = await client_for(app, "support")
    async with support:
        assert (await support.get("/api/v1/admin/products")).status_code == 403


async def test_non_image_upload_rejected():
    product, _ = await make_product(status="draft")
    c, _ = await client_for(app, "admin")
    async with c:
        r = await c.post(
            f"/api/v1/admin/products/{product.id}/images",
            files={"file": ("evil.png", b"<?php echo 1; ?>", "image/png")},
        )
        assert r.status_code == 422


@pytest.mark.parametrize(
    "override, message",
    [
        (
            {"options": [], "variants": [{"sku": "A0", "option1": "Small", "price_paise": 100}]},
            "undefined option",
        ),
        (
            {
                "options": [],
                "variants": [{"sku": "A1", "price_paise": 100}, {"sku": "A2", "price_paise": 200}],
            },
            "Define options",
        ),
        ({"variants": [{"sku": "X1", "option1": "Huge", "price_paise": 100}]}, "must be one of"),
        ({"stock_display": "always"}, "Invalid stock display"),
    ],
)
async def test_product_validation(override, message):
    c, _ = await client_for(app, "admin")
    async with c:
        r = await c.post("/api/v1/admin/products", json=product_payload(await category_id(), **override))
        assert r.status_code == 422
        assert message in str(r.json())


async def test_duplicate_sku_rejected():
    _, variant = await make_product()
    c, _ = await client_for(app, "admin")
    async with c:
        payload = product_payload(
            await category_id(), options=[], variants=[{"sku": variant.sku, "price_paise": 1000}]
        )
        r = await c.post("/api/v1/admin/products", json=payload)
        assert r.status_code == 409 and r.json()["code"] == "sku_taken"


async def test_concurrent_reservations_never_oversell_last_unit():
    """Ten buyers race for one unique artwork: exactly one reservation succeeds."""
    _, variant = await make_product(stock=1)

    async def attempt():
        async with SessionLocal() as s:
            try:
                await inventory.reserve(
                    s,
                    [inventory.ReserveLine(variant.id, 1, uuid.uuid4())],
                    channel="web",
                    source_type="order_item",
                    ttl=timedelta(minutes=15),
                )
                await s.commit()
                return True
            except inventory.OutOfStock:
                await s.rollback()
                return False

    results = await asyncio.gather(*[attempt() for _ in range(10)])
    assert results.count(True) == 1
    async with SessionLocal() as s:
        inv = await s.get(Inventory, variant.id)
        assert (inv.on_hand, inv.reserved) == (1, 1)


async def test_reserve_commit_release_cycle_and_ledger():
    _, variant = await make_product(stock=5)
    async with SessionLocal() as s:
        res = await inventory.reserve(
            s,
            [
                inventory.ReserveLine(variant.id, 2, uuid.uuid4()),
                inventory.ReserveLine(variant.id, 1, uuid.uuid4()),
            ],
            channel="web",
            source_type="order_item",
            ttl=timedelta(minutes=15),
        )
        await s.commit()
        inv = await s.get(Inventory, variant.id)
        await s.refresh(inv)
        assert (inv.on_hand, inv.reserved, inv.available) == (5, 3, 2)

        await inventory.commit_reservations(s, [res[0]])
        await inventory.release_reservations(s, [res[1]])
        await inventory.commit_reservations(s, [res[0]])  # idempotent: no double decrement
        await s.commit()
        await s.refresh(inv)
        assert (inv.on_hand, inv.reserved) == (3, 0)


async def test_stock_cannot_drop_below_reserved():
    _, variant = await make_product(stock=3)
    async with SessionLocal() as s:
        await inventory.reserve(
            s,
            [inventory.ReserveLine(variant.id, 2, uuid.uuid4())],
            channel="web",
            source_type="order_item",
            ttl=timedelta(minutes=15),
        )
        await s.commit()
    c, _ = await client_for(app, "catalog_manager")
    async with c:
        url = f"/api/v1/admin/variants/{variant.id}/stock"
        r = await c.patch(url, json={"on_hand": 10})
        assert r.status_code == 422  # a reason is required for every manual change
        r = await c.patch(url, json={"on_hand": 1, "note": "physical count"})
        assert r.status_code == 422 and r.json()["code"] == "below_reserved"
        r = await c.patch(url, json={"on_hand": 10, "note": "physical count"})
        assert r.status_code == 200 and r.json()["available"] == 8


async def test_made_to_order_is_not_stock_limited():
    _, variant = await make_product(stock=0, tracking_mode="made_to_order")
    async with SessionLocal() as s:
        await inventory.reserve(
            s,
            [inventory.ReserveLine(variant.id, 5, uuid.uuid4())],
            channel="web",
            source_type="order_item",
            ttl=None,
        )
        await s.commit()
        inv = await s.get(Inventory, variant.id)
        assert inv.reserved == 0 and inv.available is None


async def test_expired_reservations_are_released():
    _, variant = await make_product(stock=2)
    async with SessionLocal() as s:
        await inventory.reserve(
            s,
            [inventory.ReserveLine(variant.id, 2, uuid.uuid4())],
            channel="web",
            source_type="order_item",
            ttl=timedelta(seconds=-1),
        )
        await s.commit()
        released = await inventory.expire_stale_reservations(s)
        await s.commit()
        assert any(r.variant_id == variant.id for r in released)
        inv = await s.get(Inventory, variant.id)
        await s.refresh(inv)
        assert inv.reserved == 0


async def test_inventory_list_filters_and_movement_history():
    _, variant = await make_product(stock=1)
    c, _ = await client_for(app, "catalog_manager")
    async with c:
        r = await c.get("/api/v1/admin/inventory", params={"q": variant.sku})
        assert r.status_code == 200
        [row] = r.json()["items"]
        assert (row["sku"], row["on_hand"], row["available"]) == (variant.sku, 1, 1)
        # 1 available is at or below the default reorder threshold (2)
        r = await c.get("/api/v1/admin/inventory", params={"q": variant.sku, "level": "low"})
        assert [i["sku"] for i in r.json()["items"]] == [variant.sku]
        r = await c.get("/api/v1/admin/inventory", params={"q": variant.sku, "level": "out"})
        assert r.json()["items"] == []

        r = await c.patch(
            f"/api/v1/admin/variants/{variant.id}/stock", json={"delta": -1, "note": "frame damaged"}
        )
        assert r.status_code == 200
        r = await c.get("/api/v1/admin/inventory", params={"q": variant.sku, "level": "out"})
        assert [i["sku"] for i in r.json()["items"]] == [variant.sku]

        r = await c.get(f"/api/v1/admin/variants/{variant.id}/movements")
        assert r.status_code == 200
        latest = r.json()[0]
        assert (latest["delta_on_hand"], latest["on_hand_after"], latest["note"]) == (-1, 0, "frame damaged")
        assert latest["actor"]

    support, _ = await client_for(app, "support")
    async with support:
        assert (await support.get("/api/v1/admin/inventory")).status_code == 403
