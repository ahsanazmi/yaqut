"""External marketplace integration: catalogue of marketplaces, seller accounts, listings,
imported orders, and a durable sync-job queue with redacted request logs.

Imported marketplace orders are deliberately kept apart from website `orders`: they reserve
and commit stock through the same inventory service, but never touch payments or the ledger.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk, check_in

ACCOUNT_STATUSES = (
    "pending_credentials",
    "pending_approval",
    "connected_sandbox",
    "active",
    "error",
    "disconnected",
)
LISTING_STATUSES = (
    "draft",
    "validation_failed",
    "queued",
    "submitted",
    "pending_review",
    "live",
    "inactive",
    "error",
    "delisted",
)
MKT_ORDER_STATUSES = ("imported", "conflict", "acknowledged", "shipped", "cancelled")
MKT_ITEM_STATUSES = ("committed", "conflict", "released")
JOB_TYPES = (
    "verify",
    "publish",
    "inventory",
    "price",
    "delist",
    "import_orders",
    "ack_order",
    "ship_order",
    "cancel_order",
)
JOB_STATUSES = ("queued", "running", "succeeded", "failed", "dead")


class Marketplace(Base):
    __tablename__ = "marketplaces"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    adapter_key: Mapped[str | None] = mapped_column(String(32))  # None = no adapter written yet
    environment: Mapped[str] = mapped_column(String(16), default="live")  # sandbox | live
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    description: Mapped[str] = mapped_column(Text, default="")
    requirements: Mapped[str] = mapped_column(Text, default="")
    docs_url: Mapped[str | None] = mapped_column(String(300))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MarketplaceAccount(UUIDPk, Timestamps, Base):
    __tablename__ = "marketplace_accounts"
    __table_args__ = (
        UniqueConstraint("seller_id", "marketplace_code", name="uq_mkt_account_seller"),
        CheckConstraint(check_in("status", ACCOUNT_STATUSES), name="status"),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_profiles.id", ondelete="CASCADE"), index=True
    )
    marketplace_code: Mapped[str] = mapped_column(ForeignKey("marketplaces.code", ondelete="RESTRICT"))
    display_name: Mapped[str] = mapped_column(String(120))
    external_account_id: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), default="pending_credentials")
    credentials_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    credentials_hint: Mapped[str | None] = mapped_column(String(40))  # e.g. "api_key ••••4f2a"
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_order_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class MarketplaceCategoryMapping(UUIDPk, Timestamps, Base):
    __tablename__ = "marketplace_category_mappings"
    __table_args__ = (UniqueConstraint("marketplace_code", "category_id", name="uq_mkt_category"),)

    marketplace_code: Mapped[str] = mapped_column(ForeignKey("marketplaces.code", ondelete="CASCADE"))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    external_category_id: Mapped[str] = mapped_column(String(120))
    external_category_name: Mapped[str] = mapped_column(String(200))
    attribute_defaults: Mapped[dict] = mapped_column(JSONB, default=dict)


class MarketplaceListing(UUIDPk, Timestamps, Base):
    __tablename__ = "marketplace_listings"
    __table_args__ = (
        UniqueConstraint("account_id", "variant_id", name="uq_mkt_listing_variant"),
        UniqueConstraint("account_id", "external_sku", name="uq_mkt_listing_sku"),
        CheckConstraint(check_in("status", LISTING_STATUSES), name="status"),
        Index("ix_mkt_listings_variant", "variant_id"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("marketplace_accounts.id", ondelete="CASCADE"))
    seller_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_profiles.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    variant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("product_variants.id", ondelete="CASCADE"))
    external_sku: Mapped[str] = mapped_column(String(80))
    external_listing_id: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), default="draft")
    price_override_paise: Mapped[int | None] = mapped_column(BigInteger)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    validation_errors: Mapped[list] = mapped_column(JSONB, default=list)
    last_synced_qty: Mapped[int | None] = mapped_column(Integer)
    last_synced_price_paise: Mapped[int | None] = mapped_column(BigInteger)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class MarketplaceOrder(UUIDPk, Timestamps, Base):
    __tablename__ = "marketplace_orders"
    __table_args__ = (
        UniqueConstraint("account_id", "external_order_id", name="uq_mkt_order_external"),
        CheckConstraint(check_in("status", MKT_ORDER_STATUSES), name="status"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("marketplace_accounts.id", ondelete="CASCADE"))
    seller_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_profiles.id", ondelete="CASCADE"), index=True
    )
    marketplace_code: Mapped[str] = mapped_column(String(32))
    external_order_id: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="imported")
    # Minimal buyer data only: marketplaces restrict PII storage (e.g. Amazon's DPP).
    buyer_name: Mapped[str | None] = mapped_column(String(120))
    ship_city: Mapped[str | None] = mapped_column(String(80))
    ship_state: Mapped[str | None] = mapped_column(String(80))
    total_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    conflict_reason: Mapped[str | None] = mapped_column(Text)
    resolution_note: Mapped[str | None] = mapped_column(Text)
    carrier: Mapped[str | None] = mapped_column(String(60))
    tracking_number: Mapped[str | None] = mapped_column(String(80))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MarketplaceOrderItem(UUIDPk, Base):
    __tablename__ = "marketplace_order_items"
    __table_args__ = (CheckConstraint(check_in("status", MKT_ITEM_STATUSES), name="status"),)

    marketplace_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("marketplace_orders.id", ondelete="CASCADE"), index=True
    )
    listing_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("marketplace_listings.id", ondelete="SET NULL")
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    external_sku: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(16), default="conflict")


class MarketplaceSyncJob(UUIDPk, Base):
    __tablename__ = "marketplace_sync_jobs"
    __table_args__ = (
        CheckConstraint(check_in("job_type", JOB_TYPES), name="job_type"),
        CheckConstraint(check_in("status", JOB_STATUSES), name="status"),
        Index("ix_mkt_jobs_due", "status", "next_attempt_at"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("marketplace_accounts.id", ondelete="CASCADE"), index=True
    )
    listing_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("marketplace_listings.id", ondelete="CASCADE"), index=True
    )
    marketplace_order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("marketplace_orders.id", ondelete="CASCADE")
    )
    job_type: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=6)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    idempotency_key: Mapped[str | None] = mapped_column(String(160), unique=True)
    last_error: Mapped[str | None] = mapped_column(Text)
    error_kind: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MarketplaceSyncLog(Base):
    __tablename__ = "marketplace_sync_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("marketplace_sync_jobs.id", ondelete="CASCADE"), index=True
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("marketplace_accounts.id", ondelete="CASCADE"), index=True
    )
    operation: Mapped[str] = mapped_column(String(32))
    ok: Mapped[bool] = mapped_column(Boolean)
    status_code: Mapped[int | None] = mapped_column(Integer)
    request_summary: Mapped[dict] = mapped_column(JSONB, default=dict)  # redacted
    response_summary: Mapped[dict] = mapped_column(JSONB, default=dict)  # redacted
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SandboxRemoteOrder(UUIDPk, Base):
    """The sandbox adapter's simulated 'remote' order queue (stands in for a marketplace's
    orders API so the import, reservation and oversell paths can be exercised end to end)."""

    __tablename__ = "marketplace_sandbox_orders"

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("marketplace_accounts.id", ondelete="CASCADE"), index=True
    )
    external_order_id: Mapped[str] = mapped_column(String(120), unique=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|acknowledged|shipped|cancelled
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
