"""Shared checkout test helpers: an in-memory Razorpay fake and customer shortcuts."""

import hashlib
import hmac
import json
import uuid

import httpx
import pydantic
import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.main import app
from app.modules.inventory.models import Inventory
from app.modules.payments.razorpay import RazorpayClient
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
    monkeypatch.setattr(settings, "razorpay_key_secret", pydantic.SecretStr(KEY_SECRET))
    monkeypatch.setattr(settings, "razorpay_webhook_secret", pydantic.SecretStr(WEBHOOK_SECRET))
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
