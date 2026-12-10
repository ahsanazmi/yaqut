import re
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import encrypt_str, last4
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.storage import public_url
from app.modules.identity.models import Role, User
from app.modules.sellers.models import SellerDocument, SellerPayoutAccount, SellerProfile, SellerStore
from app.modules.sellers.schemas import (
    DocumentOut,
    PayoutAccountIn,
    PayoutAccountOut,
    SellerApplicationIn,
    SellerOut,
    StoreOut,
)

REQUIRED_DOCS = ("pan_card", "id_proof")
EDITABLE_STATUSES = ("draft", "rejected")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:50] or "shop"


async def unique_store_slug(session: AsyncSession, base: str, exclude_store: uuid.UUID | None = None) -> str:
    slug = slugify(base)
    candidate = slug
    for _ in range(20):
        q = select(SellerStore.id).where(SellerStore.slug == candidate)
        if exclude_store:
            q = q.where(SellerStore.id != exclude_store)
        if not await session.scalar(q):
            return candidate
        candidate = f"{slug}-{secrets.token_hex(2)}"
    raise Conflict("Could not allocate a shop URL; try a different name")


def store_out(store: SellerStore | None) -> StoreOut | None:
    if store is None:
        return None
    return StoreOut(
        id=store.id,
        slug=store.slug,
        name=store.name,
        tagline=store.tagline,
        description=store.description,
        city=store.city,
        logo_url=public_url(store.logo_key),
        banner_url=public_url(store.banner_key),
        policies=store.policies or {},
        rating_avg=float(store.rating_avg or 0),
        rating_count=store.rating_count or 0,
    )


def missing_requirements(seller: SellerProfile) -> list[str]:
    missing = []
    uploaded = {d.doc_type for d in seller.documents if d.status != "rejected"}
    for doc in REQUIRED_DOCS:
        if doc not in uploaded:
            missing.append(f"document:{doc}")
    if seller.payout_account is None:
        missing.append("payout_account")
    if not seller.pan_last4:
        missing.append("pan")
    return missing


def seller_out(seller: SellerProfile) -> SellerOut:
    acct = seller.payout_account
    return SellerOut(
        id=seller.id,
        user_id=seller.user_id,
        status=seller.status,
        legal_name=seller.legal_name,
        business_type=seller.business_type,
        contact_phone=seller.contact_phone,
        pan_last4=seller.pan_last4,
        gstin=seller.gstin,
        address=seller.address or {},
        rejection_reason=seller.rejection_reason,
        commission_rate_bps=seller.commission_rate_bps,
        submitted_at=seller.submitted_at,
        approved_at=seller.approved_at,
        created_at=seller.created_at,
        store=store_out(seller.store),
        documents=[
            DocumentOut(
                id=d.id,
                doc_type=d.doc_type,
                status=d.status,
                original_name=d.original_name,
                content_type=d.content_type,
                review_note=d.review_note,
                created_at=d.created_at,
            )
            for d in sorted(seller.documents, key=lambda d: d.created_at)
        ],
        payout_account=PayoutAccountOut(
            account_holder=acct.account_holder,
            account_last4=acct.account_last4,
            ifsc=acct.ifsc,
            bank_name=acct.bank_name,
            upi_id=acct.upi_id,
            verified=acct.verified_at is not None,
        )
        if acct
        else None,
        missing_requirements=missing_requirements(seller),
    )


async def get_seller_by_user(session: AsyncSession, user_id: uuid.UUID) -> SellerProfile | None:
    return await session.scalar(select(SellerProfile).where(SellerProfile.user_id == user_id))


async def save_application(session: AsyncSession, user: User, data: SellerApplicationIn) -> SellerProfile:
    seller = await get_seller_by_user(session, user.id)
    if seller and seller.status not in EDITABLE_STATUSES:
        raise Conflict("Your application can no longer be edited", code="application_locked")
    if data.gstin:
        clash = await session.scalar(
            select(SellerProfile.id).where(
                SellerProfile.gstin == data.gstin, SellerProfile.user_id != user.id
            )
        )
        if clash:
            raise Conflict("This GSTIN is already registered with another seller", code="gstin_taken")
    if seller is None:
        seller = SellerProfile(user_id=user.id, legal_name=data.legal_name, contact_phone=data.contact_phone)
        session.add(seller)
        await session.flush()
        slug = await unique_store_slug(session, data.shop_slug or data.shop_name)
        session.add(SellerStore(seller_id=seller.id, slug=slug, name=data.shop_name))
        await session.flush()
        await session.refresh(seller, ["store", "documents", "payout_account"])
    seller.legal_name = data.legal_name
    seller.business_type = data.business_type
    seller.contact_phone = data.contact_phone
    seller.pan_encrypted = encrypt_str(data.pan)
    seller.pan_last4 = last4(data.pan)
    seller.gstin = data.gstin
    seller.address = data.address.model_dump()
    store = seller.store
    store.name = data.shop_name
    store.tagline = data.tagline
    store.description = data.description
    store.city = data.address.city
    if data.shop_slug and data.shop_slug != store.slug:
        if await session.scalar(
            select(SellerStore.id).where(SellerStore.slug == data.shop_slug, SellerStore.id != store.id)
        ):
            raise Conflict("That shop URL is taken", code="slug_taken")
        store.slug = data.shop_slug
    return seller


async def save_payout_account(session: AsyncSession, seller: SellerProfile, data: PayoutAccountIn) -> None:
    acct = seller.payout_account
    if acct is None:
        acct = SellerPayoutAccount(seller_id=seller.id)
        session.add(acct)
        seller.payout_account = acct
    acct.account_holder = data.account_holder
    acct.account_number_encrypted = encrypt_str(data.account_number)
    acct.account_last4 = last4(data.account_number)
    acct.ifsc = data.ifsc
    acct.bank_name = data.bank_name
    acct.upi_id = data.upi_id
    acct.verified_at = None  # changed details must be re-verified


async def submit_application(session: AsyncSession, seller: SellerProfile) -> None:
    if seller.status not in EDITABLE_STATUSES:
        raise Conflict("Application already submitted", code="already_submitted")
    missing = missing_requirements(seller)
    if missing:
        raise ValidationFailed(
            "Your application is incomplete", code="incomplete_application", extra={"missing": missing}
        )
    seller.status = "submitted"
    seller.rejection_reason = None
    seller.submitted_at = datetime.now(UTC)


async def approve(session: AsyncSession, seller: SellerProfile, admin: User) -> None:
    if seller.status not in ("submitted", "rejected"):
        raise Conflict(f"Cannot approve a seller in status '{seller.status}'")
    if any(
        d.status == "rejected" for d in seller.documents if d.doc_type in REQUIRED_DOCS
    ) or missing_requirements(seller):
        raise ValidationFailed("Required documents are missing or rejected", code="documents_incomplete")
    now = datetime.now(UTC)
    for d in seller.documents:
        if d.status == "pending":
            d.status, d.reviewed_by, d.reviewed_at = "verified", admin.id, now
    seller.status = "approved"
    seller.approved_at = now
    seller.approved_by = admin.id
    seller.rejection_reason = None
    user = await session.get(User, seller.user_id)
    role = await session.scalar(select(Role).where(Role.code == "seller"))
    if role not in user.roles:
        user.roles.append(role)


async def reject(seller: SellerProfile, reason: str) -> None:
    if seller.status not in ("submitted",):
        raise Conflict(f"Cannot reject a seller in status '{seller.status}'")
    seller.status = "rejected"
    seller.rejection_reason = reason


async def suspend(session: AsyncSession, seller: SellerProfile, reason: str) -> None:
    if seller.status != "approved":
        raise Conflict("Only approved sellers can be suspended")
    seller.status = "suspended"
    seller.rejection_reason = reason


async def reactivate(seller: SellerProfile) -> None:
    if seller.status != "suspended":
        raise Conflict("Seller is not suspended")
    seller.status = "approved"
    seller.rejection_reason = None


def require_active(seller: SellerProfile | None) -> SellerProfile:
    if seller is None:
        raise NotFound("You have not applied to sell yet", code="not_a_seller")
    if seller.status != "approved":
        raise Forbidden(
            "Your seller account is not active"
            if seller.status == "suspended"
            else "Your seller account is awaiting approval",
            code="seller_not_active",
        )
    return seller


async def product_counts(session: AsyncSession, seller_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    from app.modules.catalog.models import Product

    if not seller_ids:
        return {}
    rows = await session.execute(
        select(Product.seller_id, func.count())
        .where(Product.seller_id.in_(seller_ids), Product.deleted_at.is_(None))
        .group_by(Product.seller_id)
    )
    return dict(rows.all())


def add_document(seller: SellerProfile, doc_type: str, stored, original_name: str | None) -> SellerDocument:
    doc = SellerDocument(
        seller_id=seller.id,
        doc_type=doc_type,
        storage_key=stored.key,
        content_type=stored.content_type,
        size_bytes=stored.size,
        sha256=stored.sha256,
        original_name=(original_name or "")[:200] or None,
    )
    seller.documents.append(doc)
    return doc
