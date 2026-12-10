"""Sandbox adapter: a mock marketplace for end-to-end testing. Nothing leaves this server.

Behaviour mirrors a real marketplace closely enough to exercise every path:
- credentials are checked (api_key must look like ``sbx_…``; ``sbx_fail…`` is always rejected),
- configurable latency (MARKETPLACE_SANDBOX_LATENCY_MS) and a per-account rate limit (429),
- category attribute requirements, remote content rejection (titles containing "[reject]"),
- forced errors for testing via the listing attribute ``sandbox_force_error``
  (retryable | auth | validation | fatal),
- an order queue (``marketplace_sandbox_orders``) that the seller can fill with simulated
  buyer orders, so imports, reservations and oversell conflicts happen for real.
"""

import asyncio
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime

from sqlalchemy import select

from app.core.config import settings
from app.modules.marketplace.adapters.base import (
    AccountContext,
    AdapterError,
    Capability,
    CredentialField,
    ErrorKind,
    ExternalCategory,
    ExternalListingRef,
    ExternalOrder,
    ExternalOrderItem,
    ListingPayload,
    MarketplaceAdapter,
    VerificationResult,
)
from app.modules.marketplace.models import SandboxRemoteOrder

CATEGORIES = [
    ExternalCategory("SBX-WALL-ART", "Home Décor › Wall Art", ["material", "frame_type"]),
    ExternalCategory("SBX-CALLIGRAPHY", "Art › Calligraphy", ["script"]),
    ExternalCategory("SBX-RELIGIOUS-GIFTS", "Gifts › Religious Gifts", []),
    ExternalCategory("SBX-STATIONERY", "Stationery › Art Supplies", ["material"]),
]
RATE_LIMIT = 30  # calls per account per 10 seconds
_calls: dict[uuid.UUID, deque[float]] = defaultdict(deque)


class SandboxAdapter(MarketplaceAdapter):
    key = "sandbox"
    capabilities = frozenset(
        {
            Capability.LISTINGS,
            Capability.INVENTORY_PUSH,
            Capability.PRICE_PUSH,
            Capability.ORDER_PULL,
            Capability.SHIP_CONFIRM,
            Capability.CANCEL,
        }
    )
    credential_fields = [
        CredentialField(
            "api_key",
            "Sandbox API key",
            secret=True,
            help="Any value starting with sbx_ (at least 12 characters)",
        ),
        CredentialField(
            "shop_id", "Sandbox shop ID", secret=False, help="Any short identifier, e.g. my-shop"
        ),
    ]

    async def _call(self, ctx: AccountContext) -> None:
        if settings.marketplace_sandbox_latency_ms:
            await asyncio.sleep(settings.marketplace_sandbox_latency_ms / 1000)
        now = time.monotonic()
        window = _calls[ctx.account_id]
        while window and now - window[0] > 10:
            window.popleft()
        if len(window) >= RATE_LIMIT:
            raise AdapterError(ErrorKind.RETRYABLE, "Sandbox rate limit exceeded", status_code=429)
        window.append(now)
        key = str(ctx.credentials.get("api_key", ""))
        if not key.startswith("sbx_") or len(key) < 12 or key.startswith("sbx_fail"):
            raise AdapterError(ErrorKind.AUTH, "Sandbox rejected the API key", status_code=401)

    @staticmethod
    def _forced(payload: ListingPayload) -> None:
        forced = payload.attributes.get("sandbox_force_error")
        if forced:
            kind = ErrorKind(forced)
            code = {ErrorKind.RETRYABLE: 503, ErrorKind.AUTH: 401, ErrorKind.VALIDATION: 400}.get(kind, 500)
            raise AdapterError(kind, f"Sandbox forced a {forced} error", status_code=code)

    async def verify_credentials(self, ctx: AccountContext) -> VerificationResult:
        await self._call(ctx)
        shop = str(ctx.credentials.get("shop_id") or "").strip()
        if not shop:
            raise AdapterError(ErrorKind.AUTH, "Sandbox shop ID is missing", status_code=401)
        return VerificationResult(external_account_id=f"SBX-SHOP-{shop}", display_name=f"Sandbox shop {shop}")

    async def list_categories(self) -> list[ExternalCategory]:
        return CATEGORIES

    async def publish_listing(self, ctx: AccountContext, payload: ListingPayload) -> ExternalListingRef:
        await self._call(ctx)
        self._forced(payload)
        if "[reject]" in payload.title.lower():
            raise AdapterError(
                ErrorKind.VALIDATION,
                "Sandbox content policy rejected this listing",
                status_code=400,
                details=["Title contains content the marketplace does not accept"],
            )
        if payload.external_category_id not in {c.id for c in CATEGORIES}:
            raise AdapterError(ErrorKind.VALIDATION, "Unknown sandbox category", status_code=400)
        listing_id = payload.external_listing_id or f"SBX-L-{uuid.uuid4().hex[:12].upper()}"
        return ExternalListingRef(external_listing_id=listing_id, status="live")

    async def update_inventory(self, ctx: AccountContext, payload: ListingPayload) -> None:
        await self._call(ctx)
        self._forced(payload)
        if payload.quantity < 0:
            raise AdapterError(ErrorKind.VALIDATION, "Quantity cannot be negative", status_code=400)

    async def update_price(self, ctx: AccountContext, payload: ListingPayload) -> None:
        await self._call(ctx)
        self._forced(payload)

    async def delist(self, ctx: AccountContext, external_listing_id: str) -> None:
        await self._call(ctx)

    async def fetch_orders(self, ctx: AccountContext, since: datetime | None) -> list[ExternalOrder]:
        await self._call(ctx)
        rows = (
            await self.session.scalars(
                select(SandboxRemoteOrder)
                .where(SandboxRemoteOrder.account_id == ctx.account_id, SandboxRemoteOrder.status == "open")
                .order_by(SandboxRemoteOrder.created_at)
            )
        ).all()
        out = []
        for r in rows:
            p = r.payload
            out.append(
                ExternalOrder(
                    external_order_id=r.external_order_id,
                    placed_at=r.created_at,
                    items=[ExternalOrderItem(**i) for i in p["items"]],
                    total_paise=p["total_paise"],
                    buyer_name=p.get("buyer_name"),
                    ship_city=p.get("ship_city"),
                    ship_state=p.get("ship_state"),
                )
            )
        return out

    async def _set_remote(self, ctx: AccountContext, external_order_id: str, status: str) -> None:
        await self._call(ctx)
        row = await self.session.scalar(
            select(SandboxRemoteOrder).where(
                SandboxRemoteOrder.account_id == ctx.account_id,
                SandboxRemoteOrder.external_order_id == external_order_id,
            )
        )
        if row is None:
            raise AdapterError(ErrorKind.FATAL, "Order not found on the sandbox marketplace", status_code=404)
        if row.status == "cancelled" and status != "cancelled":
            raise AdapterError(
                ErrorKind.VALIDATION, "The order was cancelled on the marketplace", status_code=409
            )
        row.status = status

    async def acknowledge_order(self, ctx: AccountContext, external_order_id: str) -> None:
        await self._set_remote(ctx, external_order_id, "acknowledged")

    async def confirm_shipment(
        self, ctx: AccountContext, external_order_id: str, carrier: str, tracking: str
    ) -> None:
        await self._set_remote(ctx, external_order_id, "shipped")

    async def cancel_order(self, ctx: AccountContext, external_order_id: str, reason: str) -> None:
        await self._set_remote(ctx, external_order_id, "cancelled")
