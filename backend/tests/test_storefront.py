import uuid

from app.core.db import SessionLocal
from app.main import app
from app.modules.catalog.models import ProductCustomField
from tests.factories import make_product, make_seller
from tests.helpers import SessionClient, client_for, create_user, login_client


def anon():
    from httpx import ASGITransport

    return SessionClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_listing_only_shows_live_products_from_approved_sellers(client):
    marker = uuid.uuid4().hex[:8]
    _, good = await make_seller()
    _, suspended = await make_seller()
    live, _ = await make_product(good, title=f"Kufic Panel {marker}")
    await make_product(good, title=f"Kufic Draft {marker}", status="draft")
    await make_product(suspended, title=f"Kufic Hidden {marker}")
    async with SessionLocal() as s:
        from app.modules.sellers.models import SellerProfile

        (await s.get(SellerProfile, suspended.id)).status = "suspended"
        await s.commit()
    r = await client.get("/api/v1/products", params={"q": marker})
    assert r.status_code == 200
    assert [p["id"] for p in r.json()["items"]] == [str(live.id)]


async def test_search_filters_and_sorting(client):
    marker = uuid.uuid4().hex[:8]
    _, seller = await make_seller()
    cheap, _ = await make_product(seller, title=f"Nastaliq Verse {marker}", price=100000)
    pricey, _ = await make_product(seller, title=f"Nastaliq Couplet {marker}", price=900000)
    out, _ = await make_product(seller, title=f"Nastaliq Sold {marker}", price=500000, stock=0)

    r = await client.get("/api/v1/products", params={"q": marker, "sort": "price_asc"})
    assert [p["id"] for p in r.json()["items"]] == [str(cheap.id), str(out.id), str(pricey.id)]
    r = await client.get("/api/v1/products", params={"q": marker, "max_price": 600000, "in_stock": True})
    assert [p["id"] for p in r.json()["items"]] == [str(cheap.id)]
    r = await client.get("/api/v1/products", params={"q": marker, "category": "quranic-calligraphy"})
    assert r.json()["total"] == 3 and r.json()["category"]["slug"] == "quranic-calligraphy"
    assert (await client.get("/api/v1/products", params={"category": "nope"})).status_code == 404


async def test_product_detail_hides_seller_only_fields(client):
    _, seller = await make_seller()
    product, _ = await make_product(seller, stock=3)
    r = await client.get(f"/api/v1/products/{product.slug}")
    assert r.status_code == 200
    v = r.json()["variants"][0]
    assert v["available"] == 3 and v["stock"] is None and v["reserved"] is None
    assert r.json()["store"]["name"] == "Test Atelier"
    draft, _ = await make_product(seller, status="draft")
    assert (await client.get(f"/api/v1/products/{draft.slug}")).status_code == 404


async def test_home_sections(client):
    _, seller = await make_seller()
    await make_product(seller)
    r = await client.get("/api/v1/home")
    assert r.status_code == 200
    body = r.json()
    assert len(body["categories"]) >= 12
    assert body["new_arrivals"]


async def test_guest_cart_then_merge_on_login():
    _, seller = await make_seller()
    _, variant = await make_product(seller, stock=4)
    c = anon()
    r = await c.post("/api/v1/cart/items", json={"variant_id": str(variant.id), "quantity": 2})
    assert r.status_code == 201, r.text
    assert r.json()["item_count"] == 2
    assert c.cookies.get("cart_token")

    # exceeding stock is refused
    r = await c.post("/api/v1/cart/items", json={"variant_id": str(variant.id), "quantity": 3})
    assert r.status_code == 422 and r.json()["code"] == "insufficient_stock"

    user = await create_user()
    r = await c.post("/api/v1/auth/login", json={"email": user.email, "password": "Sup3rSecret!pw"})
    assert r.status_code == 200
    r = await c.get("/api/v1/cart")
    body = r.json()
    assert body["item_count"] == 2
    assert body["groups"][0]["subtotal_paise"] == 2 * variant.price_paise
    # guest cart is consumed
    assert not c.cookies.get("cart_token")


async def test_customization_validation_and_pricing():
    _, seller = await make_seller()
    product, variant = await make_product(seller, price=100000)
    async with SessionLocal() as s:
        f = ProductCustomField(
            product_id=product.id,
            label="Name",
            field_type="text",
            required=True,
            max_length=10,
            price_delta_paise=25000,
            rtl=True,
        )
        s.add(f)
        await s.commit()
        field_id = str(f.id)
    c, _ = await client_for(app, "customer")
    async with c:
        r = await c.post("/api/v1/cart/items", json={"variant_id": str(variant.id)})
        assert r.status_code == 422 and "required" in r.json()["detail"]
        r = await c.post(
            "/api/v1/cart/items", json={"variant_id": str(variant.id), "customization": {field_id: "x" * 11}}
        )
        assert r.status_code == 422
        r = await c.post(
            "/api/v1/cart/items", json={"variant_id": str(variant.id), "customization": {field_id: "فاطمة"}}
        )
        assert r.status_code == 201
        line = r.json()["groups"][0]["items"][0]
        assert line["unit_price_paise"] == 125000
        assert line["customization"][0]["value"] == "فاطمة"


async def test_cart_reflects_stock_changes_as_issues():
    seller_user, seller = await make_seller()
    _, variant = await make_product(seller, stock=3)
    c, _ = await client_for(app, "customer")
    async with c:
        await c.post("/api/v1/cart/items", json={"variant_id": str(variant.id), "quantity": 3})
    sc = await login_client(app, seller_user.email)
    async with sc:
        await sc.patch(f"/api/v1/seller/variants/{variant.id}/stock", json={"on_hand": 1})
    async with c:
        body = (await c.get("/api/v1/cart")).json()
        assert body["has_issues"] is True
        assert body["groups"][0]["items"][0]["issues"] == ["Only 1 left"]
        assert body["subtotal_paise"] == 0


async def test_wishlist_and_addresses():
    _, seller = await make_seller()
    product, _ = await make_product(seller)
    c, _ = await client_for(app, "customer")
    async with c:
        assert (await c.put(f"/api/v1/wishlist/{product.id}")).status_code == 204
        assert (await c.put(f"/api/v1/wishlist/{product.id}")).status_code == 204  # idempotent
        assert [p["id"] for p in (await c.get("/api/v1/wishlist")).json()] == [str(product.id)]
        assert (await c.delete(f"/api/v1/wishlist/{product.id}")).status_code == 204
        assert (await c.get("/api/v1/wishlist/ids")).json() == []

        addr = {
            "full_name": "Zainab Ali",
            "phone": "9876543210",
            "line1": "4 Charminar Rd",
            "city": "Hyderabad",
            "state": "Telangana",
            "postal_code": "500002",
        }
        a1 = (await c.post("/api/v1/account/addresses", json=addr)).json()
        assert a1["is_default_shipping"] is True  # first address becomes default
        a2 = (
            await c.post(
                "/api/v1/account/addresses",
                json={**addr, "line1": "9 Banjara Hills", "is_default_shipping": True},
            )
        ).json()
        rows = (await c.get("/api/v1/account/addresses")).json()
        assert rows[0]["id"] == a2["id"] and [r["is_default_shipping"] for r in rows] == [True, False]
        assert (
            await c.post("/api/v1/account/addresses", json={**addr, "postal_code": "012345"})
        ).status_code == 422

    other, _ = await client_for(app, "customer")
    async with other:
        assert (await other.put(f"/api/v1/account/addresses/{a1['id']}", json=addr)).status_code == 404
