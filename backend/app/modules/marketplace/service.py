"""Marketplace integration service: activation gates, listing payloads, the sync-job runner,
order import (with oversell detection) and conflict resolution.

Every external call goes through a sync job so it is retried, logged (redacted) and visible
to sellers and admins. Stock is never touched directly: imported orders reserve and commit
through app.modules.inventory.service, exactly like website checkouts.
"""

import re
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.crypto import decrypt_json, encrypt_json
from app.core.errors import Conflict, Forbidden, ValidationFailed
from app.core.logging import get_logger
from app.core.storage import public_url
from app.modules.catalog.models import Product, ProductImage, ProductVariant
from app.modules.identity.models import Permission, Role, User
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Inventory
from app.modules.marketplace.adapters import adapter_class, get_adapter
from app.modules.marketplace.adapters.base import (
    AccountContext,
    AdapterError,
    Capability,
    ErrorKind,
    ExternalOrder,
    ListingPayload,
)
from app.modules.marketplace.models import (
    Marketplace,
    MarketplaceAccount,
    MarketplaceCategoryMapping,
    MarketplaceListing,
    MarketplaceOrder,
    MarketplaceOrderItem,
    MarketplaceSyncJob,
    MarketplaceSyncLog,
)
from app.modules.notifications.service import notify
from app.modules.platform.service import emit
from app.modules.sellers.models import SellerProfile

log = get_logger(__name__)

PUBLISHABLE = ("connected_sandbox", "active")
SYNCED_LISTING = ("submitted", "pending_review", "live")
DEFAULT_ACCOUNT_SETTINGS = {"buffer_qty": 0, "price_markup_bps": 0, "untracked_qty": 5, "auto_import": True}
_SECRET_KEY = re.compile(
    r"(secret|token|password|api_?key|authorization|credential|email|phone|address)", re.I
)


def now() -> datetime:
    return datetime.now(UTC)


def redact(value):
    """Strip anything secret or personal from data before it is written to sync logs."""
    if isinstance(value, dict):
        return {k: ("[redacted]" if _SECRET_KEY.search(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value[:50]]
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "…"
    return value


def account_settings(account: MarketplaceAccount) -> dict:
    return {**DEFAULT_ACCOUNT_SETTINGS, **(account.settings or {})}


def credentials_hint(fields, creds: dict) -> str | None:
    for f in fields:
        if f.secret and creds.get(f.key):
            return f"{f.key} ••••{str(creds[f.key])[-4:]}"
    return None


def context(account: MarketplaceAccount) -> AccountContext:
    creds = decrypt_json(account.credentials_encrypted) if account.credentials_encrypted else {}
    return AccountContext(
        account_id=account.id,
        credentials=creds,
        settings=account_settings(account),
        external_account_id=account.external_account_id,
    )


async def staff_with_permission(session: AsyncSession, code: str) -> list[User]:
    return list(
        (
            await session.scalars(
                select(User).where(
                    User.status == "active",
                    User.roles.any(
                        or_(Role.code == "super_admin", Role.permissions.any(Permission.code == code))
                    ),
                )
            )
        ).all()
    )


async def seller_user_id(session: AsyncSession, seller_id: uuid.UUID) -> uuid.UUID | None:
    return await session.scalar(select(SellerProfile.user_id).where(SellerProfile.id == seller_id))


# ---------------------------------------------------------------- activation gates


def gate_errors(marketplace: Marketplace, account: MarketplaceAccount | None = None) -> list[str]:
    """The three activation layers. Empty list = the operation may talk to the marketplace."""
    errors = []
    if adapter_class(marketplace.adapter_key) is None:
        errors.append(
            f"{marketplace.name} has no integration yet: its official API access has not been set up"
        )
    if not marketplace.is_enabled:
        errors.append(f"{marketplace.name} is switched off by the marketplace admin")
    if marketplace.environment != "sandbox" and not settings.marketplace_live_publishing:
        errors.append("Live marketplace publishing is disabled on this server (MARKETPLACE_LIVE_PUBLISHING)")
    if account is not None and account.status not in PUBLISHABLE:
        errors.append(f"The {marketplace.name} account is not connected ({account.status.replace('_', ' ')})")
    return errors


def status_after_verification(marketplace: Marketplace) -> str:
    if marketplace.environment == "sandbox":
        return "connected_sandbox"
    return "active" if settings.marketplace_live_publishing else "pending_approval"


# ---------------------------------------------------------------- jobs


async def enqueue(
    session: AsyncSession,
    account_id: uuid.UUID,
    job_type: str,
    *,
    listing_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    payload: dict | None = None,
    coalesce: bool = False,
    idempotency_key: str | None = None,
) -> MarketplaceSyncJob | None:
    """Queue a sync job. `coalesce` skips it if the same job is already waiting (the job reads
    current data when it runs, so one queued push per listing is enough)."""
    if coalesce:
        exists = await session.scalar(
            select(MarketplaceSyncJob.id).where(
                MarketplaceSyncJob.account_id == account_id,
                MarketplaceSyncJob.job_type == job_type,
                MarketplaceSyncJob.listing_id == listing_id
                if listing_id
                else MarketplaceSyncJob.listing_id.is_(None),
                MarketplaceSyncJob.status == "queued",
            )
        )
        if exists:
            return None
    if idempotency_key and await session.scalar(
        select(MarketplaceSyncJob.id).where(MarketplaceSyncJob.idempotency_key == idempotency_key)
    ):
        return None
    job = MarketplaceSyncJob(
        account_id=account_id,
        listing_id=listing_id,
        marketplace_order_id=order_id,
        job_type=job_type,
        payload=payload or {},
        status="queued",
        attempts=0,
        next_attempt_at=now(),
        idempotency_key=idempotency_key,
    )
    session.add(job)
    await session.flush()
    return job


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(3600, 30 * 2 ** max(0, attempts - 1)))


async def run_due_jobs(session_factory: async_sessionmaker, limit: int = 25) -> int:
    """Worker entry point: run due jobs one at a time, each in its own transaction.
    SKIP LOCKED lets several workers share the queue without running a job twice."""
    done = 0
    for _ in range(limit):
        async with session_factory() as session:
            job = await session.scalar(
                select(MarketplaceSyncJob)
                .where(MarketplaceSyncJob.status == "queued", MarketplaceSyncJob.next_attempt_at <= now())
                .order_by(MarketplaceSyncJob.next_attempt_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if job is None:
                break
            await execute(session, job)
            await session.commit()
            done += 1
    return done


async def execute(session: AsyncSession, job: MarketplaceSyncJob) -> None:
    """Run one job in the caller's transaction (caller commits). Local changes made by the
    job are inside a savepoint, so a failed call leaves only the failure record behind."""
    job.attempts += 1
    job.status = "running"
    job.started_at = now()
    await session.flush()
    account = await session.get(MarketplaceAccount, job.account_id)
    marketplace = await session.get(Marketplace, account.marketplace_code)
    trace: dict = {"request": {"job_type": job.job_type, **redact(job.payload or {})}, "response": {}}
    started = time.monotonic()
    try:
        async with session.begin_nested():
            await _perform(session, job, account, marketplace, trace)
    except AdapterError as exc:
        await _failed(session, job, account, exc)
        _log(session, job, account, trace, started, ok=False, error=exc)
        return
    except Exception as exc:  # noqa: BLE001  unexpected bug or network failure: retry, keep the trace
        log.exception("marketplace_job_crashed", extra={"job_id": str(job.id)})
        err = AdapterError(ErrorKind.RETRYABLE, f"{type(exc).__name__}: {exc}"[:500])
        await _failed(session, job, account, err)
        _log(session, job, account, trace, started, ok=False, error=err)
        return
    job.status = "succeeded"
    job.finished_at = now()
    job.last_error = None
    job.error_kind = None
    _log(session, job, account, trace, started, ok=True)


def _log(session, job, account, trace, started, *, ok: bool, error: AdapterError | None = None) -> None:
    session.add(
        MarketplaceSyncLog(
            job_id=job.id,
            account_id=account.id,
            operation=job.job_type,
            ok=ok,
            status_code=error.status_code if error else 200,
            request_summary=redact(trace["request"]),
            response_summary=redact(trace["response"]) if ok else {"details": error.details if error else []},
            error=error.message if error else None,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
    )


async def _failed(
    session: AsyncSession, job: MarketplaceSyncJob, account: MarketplaceAccount, exc: AdapterError
) -> None:
    await session.refresh(job)
    await session.refresh(account)
    job.last_error = exc.message
    job.error_kind = exc.kind.value
    job.finished_at = now()
    if exc.kind == ErrorKind.RETRYABLE and job.attempts < job.max_attempts:
        job.status = "queued"
        job.next_attempt_at = now() + backoff(job.attempts)
        return
    job.status = "dead" if exc.kind == ErrorKind.RETRYABLE else "failed"
    if exc.kind == ErrorKind.AUTH:
        account.status = "error"
        account.last_error = exc.message
    listing = await session.get(MarketplaceListing, job.listing_id) if job.listing_id else None
    if listing is not None:
        if exc.kind == ErrorKind.VALIDATION:
            listing.status = "validation_failed"
            listing.validation_errors = exc.details or [exc.message]
        elif job.job_type == "publish":
            listing.status = "error"
        listing.last_error = exc.message
    user_id = await seller_user_id(session, account.seller_id)
    if user_id:
        notify(
            session,
            user_id,
            "marketplace.sync_failed",
            f"{account.display_name}: {job.job_type.replace('_', ' ')} failed",
            exc.message,
            "/seller/marketplaces?tab=activity",
            job_id=str(job.id),
        )


async def _perform(session, job, account, marketplace, trace: dict) -> None:
    if job.job_type != "verify":
        problems = gate_errors(marketplace, account)
        if problems:
            raise AdapterError(ErrorKind.FATAL, problems[0])
    elif adapter_class(marketplace.adapter_key) is None or not marketplace.is_enabled:
        raise AdapterError(ErrorKind.FATAL, gate_errors(marketplace)[0])
    adapter = get_adapter(marketplace.adapter_key, session)
    ctx = context(account)
    jt = job.job_type

    if jt == "verify":
        result = await adapter.verify_credentials(ctx)
        account.external_account_id = result.external_account_id
        account.status = status_after_verification(marketplace)
        account.last_verified_at = now()
        account.last_error = None
        trace["response"] = {"external_account_id": result.external_account_id, "status": account.status}
        return

    if jt in ("publish", "inventory", "price", "delist"):
        listing = await session.get(MarketplaceListing, job.listing_id)
        if listing is None:
            raise AdapterError(ErrorKind.FATAL, "Listing no longer exists")
        if jt == "delist":
            if listing.external_listing_id:
                await adapter.delist(ctx, listing.external_listing_id)
            listing.status = "delisted"
            listing.last_synced_at = now()
            trace["response"] = {"status": "delisted"}
            return
        payload = await build_payload(session, listing, account)
        trace["request"].update(payload.summary())
        if jt == "publish":
            errors = await validation_errors(session, listing, account, marketplace, payload)
            if errors:
                raise AdapterError(ErrorKind.VALIDATION, "Listing failed validation", details=errors)
            ref = await adapter.publish_listing(ctx, payload)
            listing.external_listing_id = ref.external_listing_id
            listing.status = ref.status
            listing.validation_errors = []
            listing.last_error = None
            trace["response"] = {"external_listing_id": ref.external_listing_id, "status": ref.status}
        else:
            if listing.status not in SYNCED_LISTING or not listing.external_listing_id:
                trace["response"] = {"skipped": f"listing is {listing.status}"}
                return
            if jt == "inventory":
                if payload.quantity == listing.last_synced_qty:
                    trace["response"] = {"skipped": "quantity unchanged"}
                    return
                await adapter.update_inventory(ctx, payload)
            else:
                await adapter.update_price(ctx, payload)
            trace["response"] = {"ok": True}
        listing.last_synced_qty = payload.quantity
        listing.last_synced_price_paise = payload.price_paise
        listing.last_synced_at = now()
        return

    if jt == "import_orders":
        orders = await adapter.fetch_orders(ctx, account.last_order_sync_at)
        imported = conflicts = 0
        for eo in orders:
            mo = await import_order(session, account, eo)
            if mo is None:
                continue
            imported += 1
            conflicts += mo.status == "conflict"
        account.last_order_sync_at = now()
        trace["response"] = {"fetched": len(orders), "imported": imported, "conflicts": conflicts}
        return

    order = await session.get(MarketplaceOrder, job.marketplace_order_id)
    if order is None:
        raise AdapterError(ErrorKind.FATAL, "Marketplace order no longer exists")
    if jt == "ack_order":
        await adapter.acknowledge_order(ctx, order.external_order_id)
        if order.status == "imported":
            order.status = "acknowledged"
    elif jt == "ship_order":
        await adapter.confirm_shipment(
            ctx, order.external_order_id, job.payload["carrier"], job.payload["tracking_number"]
        )
        order.status = "shipped"
        order.carrier = job.payload["carrier"]
        order.tracking_number = job.payload["tracking_number"]
    elif jt == "cancel_order":
        await adapter.cancel_order(ctx, order.external_order_id, job.payload.get("reason", ""))
        await _release_order_stock(session, order)
        order.status = "cancelled"
        order.resolved_at = now()
        order.resolution_note = job.payload.get("reason")
    trace["response"] = {"external_order_id": order.external_order_id, "status": order.status}


# ---------------------------------------------------------------- listings


def listing_price(variant: ProductVariant, listing: MarketplaceListing, acct: dict) -> int:
    if listing.price_override_paise:
        return listing.price_override_paise
    return round(variant.price_paise * (10_000 + int(acct.get("price_markup_bps", 0))) / 10_000)


def pushable_quantity(inv: Inventory | None, acct: dict) -> int:
    """What external channels may sell: available minus the larger of the variant's and the
    account's buffer. Untracked (made-to-order/digital) variants publish a fixed quantity."""
    if inv is None:
        return 0
    if inv.tracking_mode != "tracked":
        return int(acct.get("untracked_qty", 5))
    buffer = max(inv.channel_buffer or 0, int(acct.get("buffer_qty", 0)))
    return max(0, inv.on_hand - inv.reserved - buffer)


def _plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


async def build_payload(
    session: AsyncSession, listing: MarketplaceListing, account: MarketplaceAccount
) -> ListingPayload:
    variant = await session.get(ProductVariant, listing.variant_id)
    product = await session.get(Product, listing.product_id)
    images = (
        await session.scalars(
            select(ProductImage.storage_key)
            .where(ProductImage.product_id == product.id)
            .order_by(ProductImage.sort_order)
        )
    ).all()
    inv = await session.get(Inventory, variant.id)
    mapping = await session.scalar(
        select(MarketplaceCategoryMapping).where(
            MarketplaceCategoryMapping.marketplace_code == account.marketplace_code,
            MarketplaceCategoryMapping.category_id == product.category_id,
        )
    )
    acct = account_settings(account)
    options = " / ".join(o for o in (variant.option1, variant.option2, variant.option3) if o)
    return ListingPayload(
        external_sku=listing.external_sku,
        title=f"{product.title} – {options}" if options else product.title,
        description=_plain(product.description),
        price_paise=listing_price(variant, listing, acct),
        quantity=pushable_quantity(inv, acct),
        images=[u for u in (public_url(k) for k in images) if u],
        external_category_id=mapping.external_category_id if mapping else None,
        attributes={**(mapping.attribute_defaults if mapping else {}), **(listing.attributes or {})},
        external_listing_id=listing.external_listing_id,
        hsn_code=product.hsn_code,
    )


async def validation_errors(
    session: AsyncSession,
    listing: MarketplaceListing,
    account: MarketplaceAccount,
    marketplace: Marketplace,
    payload: ListingPayload | None = None,
) -> list[str]:
    errors = gate_errors(marketplace, account)
    adapter = (
        get_adapter(marketplace.adapter_key, session) if adapter_class(marketplace.adapter_key) else None
    )
    if adapter is None:
        return errors
    if Capability.LISTINGS not in adapter.capabilities:
        return [*errors, f"{marketplace.name} does not support listings"]
    product = await session.get(Product, listing.product_id)
    variant = await session.get(ProductVariant, listing.variant_id)
    if product.status != "active" or product.deleted_at:
        errors.append("Only approved, active products can be listed on marketplaces")
    if not variant.is_active:
        errors.append("This variant is inactive")
    payload = payload or await build_payload(session, listing, account)
    required: list[str] = []
    if adapter.requires_category_mapping:
        if not payload.external_category_id:
            errors.append(
                f"The admin has not mapped this product's category to a {marketplace.name} category yet"
            )
        else:
            cats = {c.id: c for c in await adapter.list_categories()}
            cat = cats.get(payload.external_category_id)
            required = cat.required_attributes if cat else []
    errors += adapter.validate_listing(payload, required)
    # Exclusive mode: a one-of-a-kind piece is live on one external channel at a time.
    inv = await session.get(Inventory, variant.id)
    if inv and inv.tracking_mode == "tracked" and inv.on_hand <= 1:
        other = await session.scalar(
            select(MarketplaceAccount.display_name)
            .join(MarketplaceListing, MarketplaceListing.account_id == MarketplaceAccount.id)
            .where(
                MarketplaceListing.variant_id == variant.id,
                MarketplaceListing.id != listing.id,
                MarketplaceListing.status.in_(("queued", *SYNCED_LISTING)),
            )
        )
        if other:
            errors.append(
                f"This one-of-a-kind piece is already listed on {other}. Unique pieces are listed on one "
                "external channel at a time to prevent overselling."
            )
    return list(dict.fromkeys(errors))


async def request_publish(session: AsyncSession, listing: MarketplaceListing) -> MarketplaceListing:
    account = await session.get(MarketplaceAccount, listing.account_id)
    marketplace = await session.get(Marketplace, account.marketplace_code)
    errors = await validation_errors(session, listing, account, marketplace)
    if errors:
        listing.status = "validation_failed"
        listing.validation_errors = errors
        return listing
    listing.status = "queued"
    listing.validation_errors = []
    listing.last_error = None
    await enqueue(session, account.id, "publish", listing_id=listing.id, coalesce=True)
    return listing


async def create_listings(
    session: AsyncSession, account: MarketplaceAccount, product: Product, attributes: dict
) -> list[MarketplaceListing]:
    if product.seller_id != account.seller_id:
        raise Forbidden("You can only list your own products")
    variants = [v for v in product.variants if v.is_active]
    if not variants:
        raise ValidationFailed("This product has no active variants")
    out = []
    for v in variants:
        listing = await session.scalar(
            select(MarketplaceListing).where(
                MarketplaceListing.account_id == account.id, MarketplaceListing.variant_id == v.id
            )
        )
        if listing is None:
            listing = MarketplaceListing(
                account_id=account.id,
                seller_id=account.seller_id,
                product_id=product.id,
                variant_id=v.id,
                external_sku=v.sku,
                status="draft",
                attributes=dict(attributes),
                validation_errors=[],
            )
            session.add(listing)
            await session.flush()
        elif attributes:
            listing.attributes = {**(listing.attributes or {}), **attributes}
        if listing.status in ("live", "submitted", "pending_review", "queued"):
            out.append(listing)
            continue
        out.append(await request_publish(session, listing))
    return out


# ---------------------------------------------------------------- orders


async def _reserve_items(
    session: AsyncSession, order: MarketplaceOrder, items: list[MarketplaceOrderItem]
) -> str | None:
    """Reserve and immediately commit stock for an external sale. Returns a conflict reason or None."""
    unmapped = [i.external_sku for i in items if i.variant_id is None]
    if unmapped:
        skus = ", ".join(unmapped)
        return f"Unknown SKU on {order.marketplace_code}: {skus}. Link it to a listing, then retry."
    try:
        async with session.begin_nested():
            res = await inventory.reserve(
                session,
                [inventory.ReserveLine(i.variant_id, i.quantity, i.id) for i in items],
                channel=order.marketplace_code,
                source_type="marketplace_order_item",
                ttl=None,
            )
            await inventory.commit_reservations(session, res)
    except inventory.OutOfStock as exc:
        return f"Oversold: {exc.detail}. The marketplace sold stock that is no longer available."
    for i in items:
        i.status = "committed"
    return None


async def import_order(
    session: AsyncSession, account: MarketplaceAccount, eo: ExternalOrder
) -> MarketplaceOrder | None:
    """Idempotent: an order already imported for this account is skipped."""
    if await session.scalar(
        select(MarketplaceOrder.id).where(
            MarketplaceOrder.account_id == account.id,
            MarketplaceOrder.external_order_id == eo.external_order_id,
        )
    ):
        return None
    order = MarketplaceOrder(
        account_id=account.id,
        seller_id=account.seller_id,
        marketplace_code=account.marketplace_code,
        external_order_id=eo.external_order_id,
        status="imported",
        buyer_name=(eo.buyer_name or "")[:120] or None,
        ship_city=eo.ship_city,
        ship_state=eo.ship_state,
        total_paise=eo.total_paise,
        currency=eo.currency,
        placed_at=eo.placed_at,
    )
    session.add(order)
    await session.flush()
    items = []
    for it in eo.items:
        listing = await session.scalar(
            select(MarketplaceListing).where(
                MarketplaceListing.account_id == account.id,
                MarketplaceListing.external_sku == it.external_sku,
            )
        )
        item = MarketplaceOrderItem(
            marketplace_order_id=order.id,
            listing_id=listing.id if listing else None,
            variant_id=listing.variant_id if listing else None,
            external_sku=it.external_sku,
            title=it.title[:200],
            quantity=it.quantity,
            unit_price_paise=it.unit_price_paise,
            status="conflict",
        )
        session.add(item)
        items.append(item)
    await session.flush()
    reason = await _reserve_items(session, order, items)
    if reason:
        order.status = "conflict"
        order.conflict_reason = reason
        emit(session, "marketplace.oversell_conflict", "marketplace_order", order.id, order_id=order.id)
    else:
        await _after_import(session, account, order)
    return order


async def _after_import(session: AsyncSession, account: MarketplaceAccount, order: MarketplaceOrder) -> None:
    marketplace = await session.get(Marketplace, account.marketplace_code)
    cls = adapter_class(marketplace.adapter_key)
    if cls and Capability.ORDER_PULL in cls.capabilities:
        await enqueue(session, account.id, "ack_order", order_id=order.id, idempotency_key=f"ack:{order.id}")
    emit(session, "marketplace.order_imported", "marketplace_order", order.id, order_id=order.id)


async def order_items(session: AsyncSession, order_id: uuid.UUID) -> list[MarketplaceOrderItem]:
    return list(
        (
            await session.scalars(
                select(MarketplaceOrderItem).where(MarketplaceOrderItem.marketplace_order_id == order_id)
            )
        ).all()
    )


async def retry_conflict(session: AsyncSession, order: MarketplaceOrder) -> MarketplaceOrder:
    if order.status != "conflict":
        raise Conflict("Only orders in conflict can be retried")
    items = await order_items(session, order.id)
    for i in items:
        if i.variant_id is None:
            listing = await session.scalar(
                select(MarketplaceListing).where(
                    MarketplaceListing.account_id == order.account_id,
                    MarketplaceListing.external_sku == i.external_sku,
                )
            )
            if listing:
                i.listing_id, i.variant_id = listing.id, listing.variant_id
    reason = await _reserve_items(session, order, items)
    if reason:
        order.conflict_reason = reason
        return order
    order.status = "imported"
    order.conflict_reason = None
    order.resolved_at = now()
    order.resolution_note = "Stock reserved on retry"
    await _after_import(session, await session.get(MarketplaceAccount, order.account_id), order)
    return order


async def _release_order_stock(session: AsyncSession, order: MarketplaceOrder) -> None:
    """A cancelled external order gives its committed units back to the shelf."""
    for i in await order_items(session, order.id):
        if i.status == "committed" and i.variant_id:
            await inventory.restock(
                session,
                i.variant_id,
                i.quantity,
                reference_type="marketplace_order_item",
                reference_id=str(i.id),
            )
            i.status = "released"


async def schedule_order_imports(session_factory: async_sessionmaker) -> int:
    """Beat task: queue an order import for every connected account that pulls orders."""
    queued = 0
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(MarketplaceAccount, Marketplace)
                .join(Marketplace, Marketplace.code == MarketplaceAccount.marketplace_code)
                .where(MarketplaceAccount.status.in_(PUBLISHABLE), Marketplace.is_enabled.is_(True))
            )
        ).all()
        for account, marketplace in rows:
            cls = adapter_class(marketplace.adapter_key)
            if not cls or Capability.ORDER_PULL not in cls.capabilities or gate_errors(marketplace, account):
                continue
            if not account_settings(account).get("auto_import", True):
                continue
            if await enqueue(session, account.id, "import_orders", coalesce=True):
                queued += 1
        await session.commit()
    return queued


def encrypt_credentials(creds: dict) -> bytes:
    return encrypt_json(creds)
