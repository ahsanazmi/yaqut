"""Marketplace integration API.

Sellers (`/seller/marketplaces`) connect their own accounts, list their own products and work
their imported orders; every query is scoped to the caller's seller id. Admins
(`/admin/marketplaces`, permission `marketplace:manage`) switch marketplaces on, map categories
and watch the sync queue. Nothing here simulates a real marketplace: only registered adapters
can be connected, and the first release registers only the sandbox.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CurrentUser, require_permission
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.pagination import PageParams, paginate
from app.modules.catalog.models import Category, Product, ProductVariant
from app.modules.identity.models import User
from app.modules.marketplace import service
from app.modules.marketplace.adapters import adapter_class, get_adapter
from app.modules.marketplace.models import (
    Marketplace,
    MarketplaceAccount,
    MarketplaceCategoryMapping,
    MarketplaceListing,
    MarketplaceOrder,
    MarketplaceSyncJob,
    MarketplaceSyncLog,
    SandboxRemoteOrder,
)
from app.modules.platform.service import audit
from app.modules.sellers.models import SellerStore
from app.modules.sellers.router import ActiveSeller

seller_router = APIRouter(prefix="/seller/marketplaces", tags=["seller: marketplaces"])
admin_router = APIRouter(prefix="/admin/marketplaces", tags=["admin: marketplaces"])
MarketplaceAdmin = Annotated[User, Depends(require_permission("marketplace:manage"))]


# ---------------------------------------------------------------- serializers


def marketplace_out(m: Marketplace, **extra) -> dict:
    cls = adapter_class(m.adapter_key)
    return {
        "code": m.code,
        "name": m.name,
        "environment": m.environment,
        "is_enabled": m.is_enabled,
        "has_adapter": cls is not None,
        "capabilities": sorted(c.value for c in cls.capabilities) if cls else [],
        "credential_fields": [
            {"key": f.key, "label": f.label, "secret": f.secret, "help": f.help}
            for f in cls.credential_fields
        ]
        if cls
        else [],
        "description": m.description,
        "requirements": m.requirements,
        "docs_url": m.docs_url,
        "blockers": service.gate_errors(m),
        **extra,
    }


def account_out(a: MarketplaceAccount, m: Marketplace | None = None, store_name: str | None = None) -> dict:
    return {
        "id": a.id,
        "seller_id": a.seller_id,
        "store_name": store_name,
        "marketplace_code": a.marketplace_code,
        "marketplace_name": m.name if m else a.marketplace_code,
        "environment": m.environment if m else None,
        "display_name": a.display_name,
        "external_account_id": a.external_account_id,
        "status": a.status,
        "credentials_hint": a.credentials_hint,
        "settings": service.account_settings(a),
        "last_verified_at": a.last_verified_at,
        "last_order_sync_at": a.last_order_sync_at,
        "last_error": a.last_error,
        "created_at": a.created_at,
    }


def listing_out(
    listing: MarketplaceListing, product: Product | None = None, variant: ProductVariant | None = None
) -> dict:
    return {
        "id": listing.id,
        "account_id": listing.account_id,
        "product_id": listing.product_id,
        "variant_id": listing.variant_id,
        "product_title": product.title if product else None,
        "variant_title": " / ".join(o for o in (variant.option1, variant.option2, variant.option3) if o)
        if variant
        else None,
        "external_sku": listing.external_sku,
        "external_listing_id": listing.external_listing_id,
        "status": listing.status,
        "price_override_paise": listing.price_override_paise,
        "attributes": listing.attributes,
        "validation_errors": listing.validation_errors,
        "last_synced_qty": listing.last_synced_qty,
        "last_synced_price_paise": listing.last_synced_price_paise,
        "last_synced_at": listing.last_synced_at,
        "last_error": listing.last_error,
        "updated_at": listing.updated_at,
    }


def order_out(o: MarketplaceOrder, items=None, account_name: str | None = None) -> dict:
    out = {
        "id": o.id,
        "account_id": o.account_id,
        "account_name": account_name,
        "marketplace_code": o.marketplace_code,
        "external_order_id": o.external_order_id,
        "status": o.status,
        "buyer_name": o.buyer_name,
        "ship_city": o.ship_city,
        "ship_state": o.ship_state,
        "total_paise": o.total_paise,
        "currency": o.currency,
        "placed_at": o.placed_at,
        "conflict_reason": o.conflict_reason,
        "resolution_note": o.resolution_note,
        "carrier": o.carrier,
        "tracking_number": o.tracking_number,
        "created_at": o.created_at,
    }
    if items is not None:
        out["items"] = [
            {
                "id": i.id,
                "external_sku": i.external_sku,
                "title": i.title,
                "quantity": i.quantity,
                "unit_price_paise": i.unit_price_paise,
                "status": i.status,
                "variant_id": i.variant_id,
            }
            for i in items
        ]
    return out


def job_out(j: MarketplaceSyncJob, account_name: str | None = None) -> dict:
    return {
        "id": j.id,
        "account_id": j.account_id,
        "account_name": account_name,
        "listing_id": j.listing_id,
        "marketplace_order_id": j.marketplace_order_id,
        "job_type": j.job_type,
        "status": j.status,
        "attempts": j.attempts,
        "max_attempts": j.max_attempts,
        "next_attempt_at": j.next_attempt_at,
        "last_error": j.last_error,
        "error_kind": j.error_kind,
        "created_at": j.created_at,
        "finished_at": j.finished_at,
    }


def log_out(entry: MarketplaceSyncLog) -> dict:
    return {
        "id": entry.id,
        "job_id": entry.job_id,
        "operation": entry.operation,
        "ok": entry.ok,
        "status_code": entry.status_code,
        "request": entry.request_summary,
        "response": entry.response_summary,
        "error": entry.error,
        "duration_ms": entry.duration_ms,
        "created_at": entry.created_at,
    }


def paged(items, total, params: PageParams) -> dict:
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


# ---------------------------------------------------------------- inputs


class AccountSettingsIn(BaseModel):
    buffer_qty: int = Field(default=0, ge=0, le=100, description="Units held back from this marketplace")
    price_markup_bps: int = Field(
        default=0, ge=0, le=10_000, description="Added to the website price (100 = 1%)"
    )
    untracked_qty: int = Field(
        default=5, ge=1, le=999, description="Quantity published for made-to-order items"
    )
    auto_import: bool = True


class ConnectIn(BaseModel):
    marketplace_code: str
    display_name: str = Field(min_length=2, max_length=120)
    credentials: dict[str, str]
    settings: AccountSettingsIn = AccountSettingsIn()


class AccountUpdateIn(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=120)
    credentials: dict[str, str] | None = None
    settings: AccountSettingsIn | None = None


class ListIn(BaseModel):
    account_id: uuid.UUID
    product_id: uuid.UUID
    attributes: dict[str, str] = Field(default_factory=dict)


class ListingUpdateIn(BaseModel):
    price_override_paise: int | None = Field(default=None, gt=0)
    attributes: dict[str, str] = Field(default_factory=dict)


class ShipIn(BaseModel):
    carrier: str = Field(min_length=2, max_length=60)
    tracking_number: str = Field(min_length=4, max_length=80, pattern=r"^[A-Za-z0-9-]+$")


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


class SimulateIn(BaseModel):
    listing_id: uuid.UUID
    quantity: int = Field(default=1, ge=1, le=20)
    buyer_name: str = Field(default="Sandbox Buyer", max_length=120)


class MappingIn(BaseModel):
    category_id: int
    external_category_id: str = Field(min_length=1, max_length=120)
    attribute_defaults: dict[str, str] = Field(default_factory=dict)


class EnableIn(BaseModel):
    is_enabled: bool


# ---------------------------------------------------------------- shared helpers


async def _marketplace(session, code: str) -> Marketplace:
    m = await session.get(Marketplace, code)
    if m is None:
        raise NotFound("Unknown marketplace")
    return m


async def _my_account(session, seller_id, account_id) -> MarketplaceAccount:
    a = await session.get(MarketplaceAccount, account_id)
    if a is None or a.seller_id != seller_id:
        raise NotFound("Marketplace account not found")
    return a


async def _my_listing(session, seller_id, listing_id) -> MarketplaceListing:
    listing = await session.get(MarketplaceListing, listing_id)
    if listing is None or listing.seller_id != seller_id:
        raise NotFound("Listing not found")
    return listing


async def _my_order(session, seller_id, order_id) -> MarketplaceOrder:
    o = await session.get(MarketplaceOrder, order_id)
    if o is None or o.seller_id != seller_id:
        raise NotFound("Marketplace order not found")
    return o


def _clean_credentials(m: Marketplace, creds: dict[str, str]) -> dict[str, str]:
    cls = adapter_class(m.adapter_key)
    allowed = {f.key for f in cls.credential_fields} if cls else set()
    clean = {k: v.strip() for k, v in creds.items() if k in allowed and v and v.strip()}
    missing = [f.label for f in cls.credential_fields if f.key not in clean] if cls else []
    if missing:
        raise ValidationFailed(f"Missing: {', '.join(missing)}")
    return clean


async def _verify_now(session, account: MarketplaceAccount) -> MarketplaceSyncJob:
    job = await service.enqueue(session, account.id, "verify")
    await service.execute(session, job)
    return job


async def _listing_rows(session, stmt, params):
    rows, total = await paginate(session, stmt, params, scalars=False)
    return paged([listing_out(listing, p, v) for listing, p, v in rows], total, params)


def _listings_stmt():
    return (
        select(MarketplaceListing, Product, ProductVariant)
        .join(Product, Product.id == MarketplaceListing.product_id)
        .join(ProductVariant, ProductVariant.id == MarketplaceListing.variant_id)
        .order_by(MarketplaceListing.updated_at.desc())
    )


async def _listing_resp(session, listing: MarketplaceListing) -> dict:
    await session.refresh(listing)
    return listing_out(
        listing,
        await session.get(Product, listing.product_id),
        await session.get(ProductVariant, listing.variant_id),
    )


async def _with_items(session, order: MarketplaceOrder) -> dict:
    account = await session.get(MarketplaceAccount, order.account_id)
    return order_out(
        order, await service.order_items(session, order.id), account.display_name if account else None
    )


# ---------------------------------------------------------------- seller: accounts


@seller_router.get("", summary="Marketplaces I can connect, and my accounts")
async def seller_overview(seller: ActiveSeller, session: DB):
    markets = (await session.scalars(select(Marketplace).order_by(Marketplace.sort_order))).all()
    accounts = (
        await session.scalars(select(MarketplaceAccount).where(MarketplaceAccount.seller_id == seller.id))
    ).all()
    by_code = {m.code: m for m in markets}
    conflicts = await session.scalar(
        select(func.count()).where(
            MarketplaceOrder.seller_id == seller.id, MarketplaceOrder.status == "conflict"
        )
    )
    return {
        "marketplaces": [marketplace_out(m) for m in markets],
        "accounts": [account_out(a, by_code.get(a.marketplace_code)) for a in accounts],
        "open_conflicts": conflicts or 0,
        "live_publishing": service.settings.marketplace_live_publishing,
    }


@seller_router.post(
    "/accounts", status_code=201, summary="Connect a marketplace account (credentials are verified)"
)
async def connect_account(
    data: ConnectIn, seller: ActiveSeller, user: CurrentUser, session: DB, request: Request
):
    m = await _marketplace(session, data.marketplace_code)
    if adapter_class(m.adapter_key) is None or not m.is_enabled:
        raise ValidationFailed(service.gate_errors(m)[0], code="marketplace_unavailable")
    if await session.scalar(
        select(MarketplaceAccount.id).where(
            MarketplaceAccount.seller_id == seller.id, MarketplaceAccount.marketplace_code == m.code
        )
    ):
        raise Conflict(f"You already have a {m.name} account connected", code="already_connected")
    creds = _clean_credentials(m, data.credentials)
    cls = adapter_class(m.adapter_key)
    account = MarketplaceAccount(
        seller_id=seller.id,
        marketplace_code=m.code,
        display_name=data.display_name,
        status="pending_credentials",
        credentials_encrypted=service.encrypt_credentials(creds),
        credentials_hint=service.credentials_hint(cls.credential_fields, creds),
        settings=data.settings.model_dump(),
    )
    session.add(account)
    await session.flush()
    await _verify_now(session, account)
    audit(
        session,
        actor=user,
        action="marketplace.connect",
        entity_type="marketplace_account",
        entity_id=account.id,
        after={"marketplace": m.code, "status": account.status},
        request=request,
    )
    await session.commit()
    await session.refresh(account)
    return account_out(account, m)


@seller_router.put("/accounts/{account_id}")
async def update_account(account_id: uuid.UUID, data: AccountUpdateIn, seller: ActiveSeller, session: DB):
    account = await _my_account(session, seller.id, account_id)
    m = await _marketplace(session, account.marketplace_code)
    if data.display_name:
        account.display_name = data.display_name
    if data.settings:
        account.settings = data.settings.model_dump()
    if data.credentials:
        creds = _clean_credentials(m, data.credentials)
        account.credentials_encrypted = service.encrypt_credentials(creds)
        account.credentials_hint = service.credentials_hint(
            adapter_class(m.adapter_key).credential_fields, creds
        )
        account.status = "pending_credentials"
        await session.flush()
        await _verify_now(session, account)
    await session.commit()
    await session.refresh(account)
    return account_out(account, m)


@seller_router.post("/accounts/{account_id}/verify", summary="Re-check the stored credentials")
async def verify_account(account_id: uuid.UUID, seller: ActiveSeller, session: DB):
    account = await _my_account(session, seller.id, account_id)
    await _verify_now(session, account)
    await session.commit()
    await session.refresh(account)
    return account_out(account, await session.get(Marketplace, account.marketplace_code))


@seller_router.delete(
    "/accounts/{account_id}", status_code=204, summary="Disconnect (credentials are erased)"
)
async def disconnect_account(
    account_id: uuid.UUID, seller: ActiveSeller, user: CurrentUser, session: DB, request: Request
):
    account = await _my_account(session, seller.id, account_id)
    live = await session.scalar(
        select(func.count()).where(
            MarketplaceListing.account_id == account.id,
            MarketplaceListing.status.in_(("queued", *service.SYNCED_LISTING)),
        )
    )
    if live:
        raise Conflict(
            f"Delist your {live} active listing(s) first so buyers cannot order them",
            code="has_live_listings",
        )
    open_orders = await session.scalar(
        select(func.count()).where(
            MarketplaceOrder.account_id == account.id,
            MarketplaceOrder.status.in_(("imported", "acknowledged", "conflict")),
        )
    )
    if open_orders:
        raise Conflict("Ship, cancel or resolve this account's open orders first", code="has_open_orders")
    audit(
        session,
        actor=user,
        action="marketplace.disconnect",
        entity_type="marketplace_account",
        entity_id=account.id,
        request=request,
    )
    await session.delete(account)
    await session.commit()


@seller_router.post("/accounts/{account_id}/import", summary="Fetch new orders now")
async def import_now(account_id: uuid.UUID, seller: ActiveSeller, session: DB):
    account = await _my_account(session, seller.id, account_id)
    job = await service.enqueue(session, account.id, "import_orders", coalesce=True)
    if job is None:
        job = await session.scalar(
            select(MarketplaceSyncJob).where(
                MarketplaceSyncJob.account_id == account.id,
                MarketplaceSyncJob.job_type == "import_orders",
                MarketplaceSyncJob.status == "queued",
            )
        )
    await service.execute(session, job)
    await session.commit()
    return job_out(job, account.display_name)


@seller_router.post(
    "/accounts/{account_id}/sandbox-orders",
    status_code=201,
    summary="Sandbox only: place a simulated buyer order on the mock marketplace",
)
async def simulate_order(account_id: uuid.UUID, data: SimulateIn, seller: ActiveSeller, session: DB):
    account = await _my_account(session, seller.id, account_id)
    m = await _marketplace(session, account.marketplace_code)
    if m.environment != "sandbox":
        raise ValidationFailed("Simulated orders exist only on the sandbox marketplace")
    listing = await _my_listing(session, seller.id, data.listing_id)
    if listing.account_id != account.id or listing.status != "live":
        raise ValidationFailed("Choose a live listing on this account")
    price = listing.last_synced_price_paise or 0
    row = SandboxRemoteOrder(
        account_id=account.id,
        external_order_id=f"SBX-O-{uuid.uuid4().hex[:10].upper()}",
        payload={
            "items": [
                {
                    "external_sku": listing.external_sku,
                    "title": (await session.get(Product, listing.product_id)).title,
                    "quantity": data.quantity,
                    "unit_price_paise": price,
                }
            ],
            "total_paise": price * data.quantity,
            "buyer_name": data.buyer_name,
            "ship_city": "Hyderabad",
            "ship_state": "Telangana",
        },
    )
    session.add(row)
    await session.commit()
    return {"external_order_id": row.external_order_id, "status": row.status}


# ---------------------------------------------------------------- seller: listings


@seller_router.get("/listings")
async def my_listings(
    seller: ActiveSeller,
    session: DB,
    params: PageParams = Depends(),
    account_id: uuid.UUID | None = None,
    status: str | None = None,
    product_id: uuid.UUID | None = None,
):
    stmt = _listings_stmt().where(MarketplaceListing.seller_id == seller.id)
    if account_id:
        stmt = stmt.where(MarketplaceListing.account_id == account_id)
    if status:
        stmt = stmt.where(MarketplaceListing.status == status)
    if product_id:
        stmt = stmt.where(MarketplaceListing.product_id == product_id)
    return await _listing_rows(session, stmt, params)


@seller_router.get("/listable-products", summary="My products that can be listed (approved, active)")
async def listable_products(
    seller: ActiveSeller, session: DB, q: str | None = Query(default=None, max_length=100)
):
    stmt = select(Product).where(
        Product.seller_id == seller.id, Product.status == "active", Product.deleted_at.is_(None)
    )
    if q:
        stmt = stmt.where(Product.title.ilike(f"%{q}%"))
    rows = (await session.scalars(stmt.order_by(Product.title).limit(100))).all()
    return [
        {"id": p.id, "title": p.title, "category": p.category.name, "variant_count": len(p.variants)}
        for p in rows
    ]


@seller_router.post("/listings", status_code=201, summary="List a product (one listing per active variant)")
async def create_listing(data: ListIn, seller: ActiveSeller, session: DB):
    account = await _my_account(session, seller.id, data.account_id)
    product = await session.scalar(
        select(Product).where(Product.id == data.product_id).options(selectinload(Product.variants))
    )
    if product is None or product.seller_id != seller.id:
        raise NotFound("Product not found")
    listings = await service.create_listings(session, account, product, data.attributes)
    await session.commit()
    return [await _listing_resp(session, listing) for listing in listings]


@seller_router.put("/listings/{listing_id}", summary="Change price override or attributes, then republish")
async def update_listing(listing_id: uuid.UUID, data: ListingUpdateIn, seller: ActiveSeller, session: DB):
    listing = await _my_listing(session, seller.id, listing_id)
    listing.price_override_paise = data.price_override_paise
    listing.attributes = data.attributes
    if listing.status != "delisted":
        await service.request_publish(session, listing)
    await session.commit()
    return await _listing_resp(session, listing)


@seller_router.post("/listings/{listing_id}/publish", summary="Validate and (re)publish")
async def publish_listing(listing_id: uuid.UUID, seller: ActiveSeller, session: DB):
    listing = await _my_listing(session, seller.id, listing_id)
    await service.request_publish(session, listing)
    await session.commit()
    return await _listing_resp(session, listing)


@seller_router.post("/listings/{listing_id}/delist")
async def delist_listing(listing_id: uuid.UUID, seller: ActiveSeller, session: DB):
    listing = await _my_listing(session, seller.id, listing_id)
    if listing.external_listing_id and listing.status in service.SYNCED_LISTING:
        await service.enqueue(session, listing.account_id, "delist", listing_id=listing.id, coalesce=True)
        listing.status = "inactive"  # stops inventory pushes; the job marks it delisted
    else:
        listing.status = "delisted"
    await session.commit()
    return await _listing_resp(session, listing)


@seller_router.delete("/listings/{listing_id}", status_code=204, summary="Remove a draft or delisted listing")
async def delete_listing(listing_id: uuid.UUID, seller: ActiveSeller, session: DB):
    listing = await _my_listing(session, seller.id, listing_id)
    if listing.status not in ("draft", "validation_failed", "delisted", "error"):
        raise Conflict("Delist it first")
    await session.delete(listing)
    await session.commit()


# ---------------------------------------------------------------- seller: orders


@seller_router.get("/orders")
async def my_orders(
    seller: ActiveSeller,
    session: DB,
    params: PageParams = Depends(),
    status: str | None = None,
    account_id: uuid.UUID | None = None,
):
    stmt = (
        select(MarketplaceOrder, MarketplaceAccount.display_name)
        .join(MarketplaceAccount, MarketplaceAccount.id == MarketplaceOrder.account_id)
        .where(MarketplaceOrder.seller_id == seller.id)
    )
    if status:
        stmt = stmt.where(MarketplaceOrder.status == status)
    if account_id:
        stmt = stmt.where(MarketplaceOrder.account_id == account_id)
    rows, total = await paginate(
        session, stmt.order_by(MarketplaceOrder.created_at.desc()), params, scalars=False
    )
    items = [order_out(o, await service.order_items(session, o.id), name) for o, name in rows]
    return paged(items, total, params)


@seller_router.post("/orders/{order_id}/ship", summary="Confirm shipment on the marketplace")
async def ship_order(order_id: uuid.UUID, data: ShipIn, seller: ActiveSeller, session: DB):
    order = await _my_order(session, seller.id, order_id)
    if order.status not in ("imported", "acknowledged"):
        raise Conflict(f"An order that is {order.status} cannot be shipped")
    job = await service.enqueue(
        session, order.account_id, "ship_order", order_id=order.id, payload=data.model_dump()
    )
    await service.execute(session, job)
    await session.commit()
    if job.status != "succeeded":
        raise ValidationFailed(
            job.last_error or "The marketplace did not accept the shipment", code="marketplace_error"
        )
    await session.refresh(order)
    return await _with_items(session, order)


@seller_router.post(
    "/orders/{order_id}/cancel", summary="Cancel on the marketplace (buyer is refunded there)"
)
async def cancel_order(order_id: uuid.UUID, data: ReasonIn, seller: ActiveSeller, session: DB):
    order = await _my_order(session, seller.id, order_id)
    if order.status in ("shipped", "cancelled"):
        raise Conflict(f"An order that is {order.status} cannot be cancelled")
    job = await service.enqueue(
        session, order.account_id, "cancel_order", order_id=order.id, payload=data.model_dump()
    )
    await service.execute(session, job)
    await session.commit()
    if job.status != "succeeded":
        raise ValidationFailed(
            job.last_error or "The marketplace did not accept the cancellation", code="marketplace_error"
        )
    await session.refresh(order)
    return await _with_items(session, order)


@seller_router.post("/orders/{order_id}/retry", summary="Retry reserving stock for an order in conflict")
async def retry_order(order_id: uuid.UUID, seller: ActiveSeller, session: DB):
    order = await _my_order(session, seller.id, order_id)
    await service.retry_conflict(session, order)
    await session.commit()
    await session.refresh(order)
    return await _with_items(session, order)


# ---------------------------------------------------------------- seller: activity


@seller_router.get("/jobs")
async def my_jobs(
    seller: ActiveSeller, session: DB, params: PageParams = Depends(), status: str | None = None
):
    stmt = (
        select(MarketplaceSyncJob, MarketplaceAccount.display_name)
        .join(MarketplaceAccount, MarketplaceAccount.id == MarketplaceSyncJob.account_id)
        .where(MarketplaceAccount.seller_id == seller.id)
    )
    if status:
        stmt = stmt.where(MarketplaceSyncJob.status == status)
    rows, total = await paginate(
        session, stmt.order_by(MarketplaceSyncJob.created_at.desc()), params, scalars=False
    )
    return paged([job_out(j, n) for j, n in rows], total, params)


async def _retry(session, job: MarketplaceSyncJob) -> MarketplaceSyncJob:
    if job.status not in ("failed", "dead"):
        raise Conflict("Only failed jobs can be retried")
    job.status = "queued"
    job.attempts = 0
    job.next_attempt_at = datetime.now(UTC)
    job.last_error = None
    job.error_kind = None
    if job.listing_id and job.job_type == "publish":
        listing = await session.get(MarketplaceListing, job.listing_id)
        if listing:
            listing.status = "queued"
    return job


@seller_router.post("/jobs/{job_id}/retry")
async def retry_my_job(job_id: uuid.UUID, seller: ActiveSeller, session: DB):
    job = await session.get(MarketplaceSyncJob, job_id)
    account = await session.get(MarketplaceAccount, job.account_id) if job else None
    if job is None or account.seller_id != seller.id:
        raise NotFound("Job not found")
    await _retry(session, job)
    await session.commit()
    return job_out(job, account.display_name)


@seller_router.get("/jobs/{job_id}/logs")
async def my_job_logs(job_id: uuid.UUID, seller: ActiveSeller, session: DB):
    job = await session.get(MarketplaceSyncJob, job_id)
    account = await session.get(MarketplaceAccount, job.account_id) if job else None
    if job is None or account.seller_id != seller.id:
        raise NotFound("Job not found")
    rows = (
        await session.scalars(
            select(MarketplaceSyncLog)
            .where(MarketplaceSyncLog.job_id == job_id)
            .order_by(MarketplaceSyncLog.id)
        )
    ).all()
    return [log_out(r) for r in rows]


# ---------------------------------------------------------------- admin


@admin_router.get("", summary="Marketplaces, their adapters and usage")
async def admin_overview(_: MarketplaceAdmin, session: DB):
    markets = (await session.scalars(select(Marketplace).order_by(Marketplace.sort_order))).all()
    counts = dict(
        (
            await session.execute(
                select(MarketplaceAccount.marketplace_code, func.count()).group_by(
                    MarketplaceAccount.marketplace_code
                )
            )
        ).all()
    )
    live = dict(
        (
            await session.execute(
                select(MarketplaceAccount.marketplace_code, func.count())
                .join(MarketplaceListing, MarketplaceListing.account_id == MarketplaceAccount.id)
                .where(MarketplaceListing.status == "live")
                .group_by(MarketplaceAccount.marketplace_code)
            )
        ).all()
    )
    queue = dict(
        (
            await session.execute(
                select(MarketplaceSyncJob.status, func.count()).group_by(MarketplaceSyncJob.status)
            )
        ).all()
    )
    conflicts = await session.scalar(select(func.count()).where(MarketplaceOrder.status == "conflict"))
    return {
        "marketplaces": [
            marketplace_out(m, account_count=counts.get(m.code, 0), live_listings=live.get(m.code, 0))
            for m in markets
        ],
        "queue": {s: queue.get(s, 0) for s in ("queued", "running", "succeeded", "failed", "dead")},
        "open_conflicts": conflicts or 0,
        "live_publishing": service.settings.marketplace_live_publishing,
    }


@admin_router.put("/{code}", summary="Switch a marketplace on or off")
async def set_enabled(code: str, data: EnableIn, user: MarketplaceAdmin, session: DB, request: Request):
    m = await _marketplace(session, code)
    if data.is_enabled and adapter_class(m.adapter_key) is None:
        raise ValidationFailed(
            f"{m.name} has no integration yet. It can be enabled once its official API access is approved "
            "and an adapter has been built and tested against it.",
            code="no_adapter",
        )
    before = m.is_enabled
    m.is_enabled = data.is_enabled
    audit(
        session,
        actor=user,
        action="marketplace.toggle",
        entity_type="marketplace",
        entity_id=code,
        before={"is_enabled": before},
        after={"is_enabled": m.is_enabled},
        request=request,
    )
    await session.commit()
    return marketplace_out(m)


@admin_router.get("/{code}/categories", summary="The marketplace's own category taxonomy")
async def external_categories(code: str, _: MarketplaceAdmin, session: DB):
    m = await _marketplace(session, code)
    if adapter_class(m.adapter_key) is None:
        return []
    cats = await get_adapter(m.adapter_key, session).list_categories()
    return [{"id": c.id, "name": c.name, "required_attributes": c.required_attributes} for c in cats]


@admin_router.get("/{code}/mappings")
async def list_mappings(code: str, _: MarketplaceAdmin, session: DB):
    rows = (
        await session.execute(
            select(MarketplaceCategoryMapping, Category.name)
            .join(Category, Category.id == MarketplaceCategoryMapping.category_id)
            .where(MarketplaceCategoryMapping.marketplace_code == code)
            .order_by(Category.name)
        )
    ).all()
    return [
        {
            "id": mp.id,
            "category_id": mp.category_id,
            "category_name": name,
            "external_category_id": mp.external_category_id,
            "external_category_name": mp.external_category_name,
            "attribute_defaults": mp.attribute_defaults,
        }
        for mp, name in rows
    ]


@admin_router.put("/{code}/mappings", summary="Map one of our categories to a marketplace category")
async def upsert_mapping(code: str, data: MappingIn, user: MarketplaceAdmin, session: DB, request: Request):
    m = await _marketplace(session, code)
    if adapter_class(m.adapter_key) is None:
        raise ValidationFailed("This marketplace has no integration yet")
    if await session.get(Category, data.category_id) is None:
        raise NotFound("Category not found")
    cats = {c.id: c for c in await get_adapter(m.adapter_key, session).list_categories()}
    ext = cats.get(data.external_category_id)
    if ext is None:
        raise ValidationFailed("Unknown marketplace category")
    mp = await session.scalar(
        select(MarketplaceCategoryMapping).where(
            MarketplaceCategoryMapping.marketplace_code == code,
            MarketplaceCategoryMapping.category_id == data.category_id,
        )
    )
    if mp is None:
        mp = MarketplaceCategoryMapping(marketplace_code=code, category_id=data.category_id)
        session.add(mp)
    mp.external_category_id = ext.id
    mp.external_category_name = ext.name
    mp.attribute_defaults = {k: v for k, v in data.attribute_defaults.items() if v}
    audit(
        session,
        actor=user,
        action="marketplace.mapping",
        entity_type="marketplace",
        entity_id=code,
        after=data.model_dump(),
        request=request,
    )
    await session.commit()
    return {"ok": True}


@admin_router.delete("/{code}/mappings/{mapping_id}", status_code=204)
async def delete_mapping(code: str, mapping_id: uuid.UUID, _: MarketplaceAdmin, session: DB):
    mp = await session.get(MarketplaceCategoryMapping, mapping_id)
    if mp is None or mp.marketplace_code != code:
        raise NotFound("Mapping not found")
    await session.delete(mp)
    await session.commit()


@admin_router.get("/data/accounts", summary="Every seller's connected accounts")
async def admin_accounts(
    _: MarketplaceAdmin, session: DB, params: PageParams = Depends(), status: str | None = None
):
    stmt = (
        select(MarketplaceAccount, Marketplace, SellerStore.name)
        .join(Marketplace, Marketplace.code == MarketplaceAccount.marketplace_code)
        .outerjoin(SellerStore, SellerStore.seller_id == MarketplaceAccount.seller_id)
    )
    if status:
        stmt = stmt.where(MarketplaceAccount.status == status)
    rows, total = await paginate(
        session, stmt.order_by(MarketplaceAccount.created_at.desc()), params, scalars=False
    )
    return paged([account_out(a, m, s) for a, m, s in rows], total, params)


@admin_router.get("/data/jobs", summary="The sync queue")
async def admin_jobs(
    _: MarketplaceAdmin,
    session: DB,
    params: PageParams = Depends(),
    status: str | None = None,
    job_type: str | None = None,
):
    stmt = select(MarketplaceSyncJob, MarketplaceAccount.display_name).join(
        MarketplaceAccount, MarketplaceAccount.id == MarketplaceSyncJob.account_id
    )
    if status:
        stmt = stmt.where(MarketplaceSyncJob.status == status)
    if job_type:
        stmt = stmt.where(MarketplaceSyncJob.job_type == job_type)
    rows, total = await paginate(
        session, stmt.order_by(MarketplaceSyncJob.created_at.desc()), params, scalars=False
    )
    return paged([job_out(j, n) for j, n in rows], total, params)


@admin_router.post("/data/jobs/{job_id}/retry")
async def admin_retry_job(job_id: uuid.UUID, user: MarketplaceAdmin, session: DB, request: Request):
    job = await session.get(MarketplaceSyncJob, job_id)
    if job is None:
        raise NotFound("Job not found")
    await _retry(session, job)
    audit(
        session,
        actor=user,
        action="marketplace.job_retry",
        entity_type="marketplace_job",
        entity_id=job.id,
        request=request,
    )
    await session.commit()
    return job_out(job)


@admin_router.get("/data/jobs/{job_id}/logs")
async def admin_job_logs(job_id: uuid.UUID, _: MarketplaceAdmin, session: DB):
    rows = (
        await session.scalars(
            select(MarketplaceSyncLog)
            .where(MarketplaceSyncLog.job_id == job_id)
            .order_by(MarketplaceSyncLog.id)
        )
    ).all()
    return [log_out(r) for r in rows]


@admin_router.get("/data/orders", summary="Imported marketplace orders (conflicts first)")
async def admin_orders(
    _: MarketplaceAdmin, session: DB, params: PageParams = Depends(), status: str | None = None
):
    stmt = select(MarketplaceOrder, MarketplaceAccount.display_name).join(
        MarketplaceAccount, MarketplaceAccount.id == MarketplaceOrder.account_id
    )
    if status:
        stmt = stmt.where(MarketplaceOrder.status == status)
    rows, total = await paginate(
        session, stmt.order_by(MarketplaceOrder.created_at.desc()), params, scalars=False
    )
    return paged([order_out(o, await service.order_items(session, o.id), n) for o, n in rows], total, params)
