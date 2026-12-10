"""Minimal Razorpay REST client (Orders, Payments, Refunds) and signature checks.

Only the server talks to Razorpay with the key secret. The browser receives the public key id
and the Razorpay order id, nothing else. Signatures are verified with constant-time compares.

Docs: https://razorpay.com/docs/api/orders/ · /payments/ · /refunds/ ·
https://razorpay.com/docs/payments/server-integration/python/payment-gateway/build-integration/
"""

import hashlib
import hmac
from typing import Any

import httpx

from app.core.config import settings
from app.core.errors import ServiceUnavailable
from app.core.logging import get_logger

log = get_logger(__name__)

API_BASE = "https://api.razorpay.com/v1"


class RazorpayError(ServiceUnavailable):
    code = "payment_provider_error"
    title = "Payment provider error"


def _secret() -> str:
    if not settings.razorpay_key_secret:
        raise RazorpayError("Online payments are not configured")
    return settings.razorpay_key_secret.get_secret_value()


def verify_payment_signature(provider_order_id: str, provider_payment_id: str, signature: str) -> bool:
    """Checkout handler signature: HMAC-SHA256(key_secret, "order_id|payment_id")."""
    expected = hmac.new(
        _secret().encode(), f"{provider_order_id}|{provider_payment_id}".encode(), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def verify_webhook_signature(body: bytes, signature: str | None) -> bool:
    """Webhook signature: HMAC-SHA256(webhook_secret, raw request body)."""
    if not settings.razorpay_webhook_secret or not signature:
        return False
    expected = hmac.new(
        settings.razorpay_webhook_secret.get_secret_value().encode(), body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


class RazorpayClient:
    # Tests swap this for httpx.MockTransport; production uses the network.
    transport: httpx.AsyncBaseTransport | None = None

    def __init__(self) -> None:
        if not settings.razorpay_enabled:
            raise RazorpayError("Online payments are not configured")

    async def _request(self, method: str, path: str, json: dict | None = None) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                base_url=API_BASE,
                auth=(settings.razorpay_key_id or "", _secret()),
                timeout=15,
                transport=self.transport,
            ) as client:
                resp = await client.request(method, path, json=json)
        except httpx.HTTPError as exc:
            log.warning("razorpay_unreachable", extra={"path": path, "error": str(exc)})
            raise RazorpayError("Could not reach the payment provider, please try again") from exc
        if resp.status_code >= 400:
            try:
                err = resp.json().get("error", {})
            except ValueError:
                err = {}
            log.warning(
                "razorpay_error",
                extra={
                    "path": path,
                    "status": resp.status_code,
                    "code": err.get("code"),
                    "desc": err.get("description"),
                },
            )
            raise RazorpayError(err.get("description") or "The payment provider rejected the request")
        return resp.json()

    async def create_order(self, amount_paise: int, receipt: str, notes: dict[str, str]) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/orders",
            {"amount": amount_paise, "currency": "INR", "receipt": receipt[:40], "notes": notes},
        )

    async def fetch_payment(self, payment_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/payments/{payment_id}")

    async def capture(self, payment_id: str, amount_paise: int) -> dict[str, Any]:
        return await self._request(
            "POST", f"/payments/{payment_id}/capture", {"amount": amount_paise, "currency": "INR"}
        )

    async def refund(
        self, payment_id: str, amount_paise: int, receipt: str, notes: dict[str, str]
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/payments/{payment_id}/refund",
            {"amount": amount_paise, "speed": "normal", "receipt": receipt[:40], "notes": notes},
        )


SAFE_PAYMENT_FIELDS = (
    "id",
    "order_id",
    "status",
    "method",
    "amount",
    "currency",
    "captured",
    "bank",
    "wallet",
    "error_code",
    "error_description",
    "created_at",
)


def sanitize_payment(entity: dict[str, Any]) -> dict[str, Any]:
    """Keep a non-sensitive subset for support/debugging (never card or contact details)."""
    return {k: entity.get(k) for k in SAFE_PAYMENT_FIELDS if entity.get(k) is not None}
