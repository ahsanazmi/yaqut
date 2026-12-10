"""The contract every marketplace adapter implements.

Core modules never import a concrete adapter: they go through the registry. A new marketplace
is a new adapter module plus a `marketplaces` row; nothing else changes. Real adapters must be
written against the marketplace's official API documentation and only activated once the
platform's API access is approved (see docs/ARCHITECTURE_PLAN.md §2.3, §5.4).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class Capability(StrEnum):
    LISTINGS = "listings"
    INVENTORY_PUSH = "inventory_push"
    PRICE_PUSH = "price_push"
    ORDER_PULL = "order_pull"
    ORDER_WEBHOOKS = "order_webhooks"
    SHIP_CONFIRM = "ship_confirm"
    CANCEL = "cancel"


class ErrorKind(StrEnum):
    RETRYABLE = "retryable"  # timeouts, 429, 5xx: retried with backoff
    AUTH = "auth"  # credentials rejected or expired: account needs the seller's attention
    VALIDATION = "validation"  # the marketplace rejected the content: fix the listing
    FATAL = "fatal"  # anything else that retrying will not fix


class AdapterError(Exception):
    def __init__(
        self,
        kind: ErrorKind,
        message: str,
        *,
        status_code: int | None = None,
        details: list[str] | None = None,
    ):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status_code = status_code
        self.details = details or []


@dataclass(frozen=True)
class CredentialField:
    key: str
    label: str
    secret: bool = True
    help: str = ""


@dataclass
class AccountContext:
    account_id: uuid.UUID
    credentials: dict
    settings: dict
    external_account_id: str | None = None


@dataclass
class VerificationResult:
    external_account_id: str
    display_name: str | None = None


@dataclass
class ExternalCategory:
    id: str
    name: str
    required_attributes: list[str] = field(default_factory=list)


@dataclass
class ListingPayload:
    external_sku: str
    title: str
    description: str  # plain text
    price_paise: int
    quantity: int
    images: list[str]
    external_category_id: str | None
    attributes: dict
    external_listing_id: str | None = None
    brand: str | None = None
    hsn_code: str | None = None

    def summary(self) -> dict:
        """What we log about a request: no long text, nothing secret."""
        return {
            "external_sku": self.external_sku,
            "external_listing_id": self.external_listing_id,
            "title": self.title[:80],
            "price_paise": self.price_paise,
            "quantity": self.quantity,
            "images": len(self.images),
            "category": self.external_category_id,
            "attributes": sorted(self.attributes),
        }


@dataclass
class ExternalListingRef:
    external_listing_id: str
    status: str  # live | submitted | pending_review


@dataclass
class ExternalOrderItem:
    external_sku: str
    title: str
    quantity: int
    unit_price_paise: int


@dataclass
class ExternalOrder:
    external_order_id: str
    placed_at: datetime | None
    items: list[ExternalOrderItem]
    total_paise: int
    currency: str = "INR"
    buyer_name: str | None = None
    ship_city: str | None = None
    ship_state: str | None = None


def base_listing_checks(p: ListingPayload, required_attributes: list[str]) -> list[str]:
    errors = []
    if not p.title or len(p.title) > 200:
        errors.append("Title is required and must be at most 200 characters")
    if p.price_paise <= 0:
        errors.append("Price must be greater than zero")
    if not p.images:
        errors.append("At least one product image is required")
    if not p.external_sku:
        errors.append("SKU is required")
    for attr in required_attributes:
        if not str(p.attributes.get(attr) or "").strip():
            errors.append(f"Attribute “{attr}” is required for this marketplace category")
    return errors


class MarketplaceAdapter:
    """Default implementation: every operation is unsupported. Adapters override what they can do."""

    key: ClassVar[str]
    capabilities: ClassVar[frozenset[Capability]] = frozenset()
    credential_fields: ClassVar[list[CredentialField]] = []
    requires_category_mapping: ClassVar[bool] = True

    def __init__(self, session: AsyncSession):
        # Real adapters talk HTTP; the session is for adapters that keep local state (sandbox).
        self.session = session

    def _unsupported(self, op: str):
        return AdapterError(ErrorKind.FATAL, f"{self.key} does not support {op}")

    async def verify_credentials(self, ctx: AccountContext) -> VerificationResult:
        raise self._unsupported("credential verification")

    async def list_categories(self) -> list[ExternalCategory]:
        return []

    def validate_listing(self, payload: ListingPayload, required_attributes: list[str]) -> list[str]:
        return base_listing_checks(payload, required_attributes)

    async def publish_listing(self, ctx: AccountContext, payload: ListingPayload) -> ExternalListingRef:
        raise self._unsupported("listings")

    async def update_inventory(self, ctx: AccountContext, payload: ListingPayload) -> None:
        raise self._unsupported("inventory updates")

    async def update_price(self, ctx: AccountContext, payload: ListingPayload) -> None:
        raise self._unsupported("price updates")

    async def delist(self, ctx: AccountContext, external_listing_id: str) -> None:
        raise self._unsupported("delisting")

    async def fetch_orders(self, ctx: AccountContext, since: datetime | None) -> list[ExternalOrder]:
        raise self._unsupported("order import")

    async def acknowledge_order(self, ctx: AccountContext, external_order_id: str) -> None:
        raise self._unsupported("order acknowledgement")

    async def confirm_shipment(
        self, ctx: AccountContext, external_order_id: str, carrier: str, tracking: str
    ) -> None:
        raise self._unsupported("shipment confirmation")

    async def cancel_order(self, ctx: AccountContext, external_order_id: str, reason: str) -> None:
        raise self._unsupported("order cancellation")
