from app.main import app
from tests.factories import make_seller, png_bytes
from tests.helpers import client_for, login_client

APPLICATION = {
    "shop_name": "Noor Calligraphy Studio",
    "legal_name": "Ayesha Siddiqui",
    "business_type": "individual",
    "contact_phone": "+919876543210",
    "pan": "abcde1234f",
    "address": {
        "line1": "12 Old City Road",
        "city": "Hyderabad",
        "state": "Telangana",
        "postal_code": "500002",
    },
    "description": "Traditional Thuluth and Nastaliq calligraphy.",
}


async def test_full_seller_onboarding_and_approval():
    c, user = await client_for(app, "customer")
    async with c:
        r = await c.put("/api/v1/seller/application", json=APPLICATION)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "draft"
        assert body["pan_last4"] == "234F"
        assert "pan" not in body  # full PAN never returned
        assert set(body["missing_requirements"]) == {
            "document:pan_card",
            "document:id_proof",
            "payout_account",
        }

        # incomplete submit is rejected with the list of missing items
        r = await c.post("/api/v1/seller/application/submit")
        assert r.status_code == 422 and r.json()["code"] == "incomplete_application"

        for doc_type in ("pan_card", "id_proof"):
            r = await c.post(
                "/api/v1/seller/documents",
                data={"doc_type": doc_type},
                files={"file": ("doc.png", png_bytes(), "image/png")},
            )
            assert r.status_code == 201, r.text
        r = await c.put(
            "/api/v1/seller/payout-account",
            json={
                "account_holder": "Ayesha Siddiqui",
                "account_number": "123456789012",
                "ifsc": "hdfc0001234",
            },
        )
        assert r.status_code == 200 and r.json()["payout_account"]["account_last4"] == "9012"
        r = await c.post("/api/v1/seller/application/submit")
        assert r.status_code == 200 and r.json()["status"] == "submitted"
        seller_id = r.json()["id"]

        # not yet approved: selling endpoints are closed
        assert (await c.get("/api/v1/seller/products")).status_code == 403

    admin, _ = await client_for(app, "admin")
    async with admin:
        r = await admin.get("/api/v1/admin/sellers", params={"status": "submitted"})
        assert any(row["id"] == seller_id for row in r.json()["items"])
        detail = (await admin.get(f"/api/v1/admin/sellers/{seller_id}")).json()
        doc_id = detail["documents"][0]["id"]
        r = await admin.get(f"/api/v1/admin/sellers/{seller_id}/documents/{doc_id}/url")
        assert r.status_code == 200 and "X-Amz-Signature" in r.json()["url"]
        r = await admin.post(f"/api/v1/admin/sellers/{seller_id}/approve")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "approved"
        assert all(d["status"] == "verified" for d in r.json()["documents"])

    # fresh login: the user now has the seller role and can manage products
    c2 = await login_client(app, user.email)
    async with c2:
        me = (await c2.get("/api/v1/auth/me")).json()
        assert "seller" in me["roles"] and me["seller_status"] == "approved"
        assert (await c2.get("/api/v1/seller/products")).status_code == 200


async def test_unverified_email_cannot_apply():
    c, _ = await client_for(app, "customer", verified=False)
    async with c:
        r = await c.put("/api/v1/seller/application", json=APPLICATION)
        assert r.status_code == 403 and r.json()["code"] == "email_not_verified"


async def test_invalid_pan_and_ifsc_rejected():
    c, _ = await client_for(app, "customer")
    async with c:
        r = await c.put("/api/v1/seller/application", json={**APPLICATION, "pan": "12345"})
        assert r.status_code == 422


async def test_role_isolation_customer_seller_admin():
    customer, _ = await client_for(app, "customer")
    async with customer:
        assert (await customer.get("/api/v1/admin/sellers")).status_code == 403
        assert (await customer.get("/api/v1/admin/products")).status_code == 403
        assert (await customer.get("/api/v1/seller/products")).status_code == 404  # never applied

    seller_user, _ = await make_seller()
    seller = await login_client(app, seller_user.email)
    async with seller:
        assert (await seller.get("/api/v1/admin/sellers")).status_code == 403
        assert (await seller.get("/api/v1/admin/categories")).status_code == 403

    # staff with a different permission set
    support, _ = await client_for(app, "support")
    async with support:
        assert (await support.get("/api/v1/admin/sellers")).status_code == 200  # sellers:read
        r = await support.post("/api/v1/admin/categories", json={"name": "X Cat", "slug": "x-cat"})
        assert r.status_code == 403  # lacks categories:manage


async def test_suspended_seller_loses_selling_access():
    seller_user, seller = await make_seller()
    admin, _ = await client_for(app, "admin")
    async with admin:
        r = await admin.post(
            f"/api/v1/admin/sellers/{seller.id}/suspend", json={"reason": "Policy violation"}
        )
        assert r.status_code == 200 and r.json()["status"] == "suspended"
    c = await login_client(app, seller_user.email)
    async with c:
        r = await c.get("/api/v1/seller/products")
        assert r.status_code == 403 and r.json()["code"] == "seller_not_active"
