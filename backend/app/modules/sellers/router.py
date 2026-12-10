import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import or_, select
from starlette.concurrency import run_in_threadpool

from app.api.deps import DB, CurrentUser, require_permission, require_verified_email
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, paginate
from app.core.storage import presigned_private_url, upload_private_document, upload_public_image
from app.modules.identity.models import User
from app.modules.notifications.service import notify
from app.modules.platform.service import audit, emit
from app.modules.sellers import service
from app.modules.sellers.models import DOC_TYPES, SellerDocument, SellerProfile, SellerStore
from app.modules.sellers.schemas import (
    AdminSellerRow,
    CommissionIn,
    DocumentReviewIn,
    PayoutAccountIn,
    ReasonIn,
    SellerApplicationIn,
    SellerOut,
    StoreOut,
    StoreUpdateIn,
)

router = APIRouter(prefix="/seller", tags=["seller"])
admin_router = APIRouter(prefix="/admin/sellers", tags=["admin: sellers"])
public_router = APIRouter(prefix="/stores", tags=["stores"])


async def my_seller(user: CurrentUser, session: DB) -> SellerProfile:
    seller = await service.get_seller_by_user(session, user.id)
    if seller is None:
        raise NotFound("You have not applied to sell yet", code="not_a_seller")
    return seller


async def active_seller(user: CurrentUser, session: DB) -> SellerProfile:
    return service.require_active(await service.get_seller_by_user(session, user.id))


MySeller = Annotated[SellerProfile, Depends(my_seller)]
ActiveSeller = Annotated[SellerProfile, Depends(active_seller)]


# ------------------------------ seller onboarding ------------------------------


@router.get("/application", response_model=SellerOut)
async def get_application(seller: MySeller):
    return service.seller_out(seller)


@router.put("/application", response_model=SellerOut, dependencies=[Depends(require_verified_email)])
async def save_application(data: SellerApplicationIn, user: CurrentUser, session: DB, request: Request):
    seller = await service.save_application(session, user, data)
    audit(
        session,
        actor=user,
        action="seller.application_saved",
        entity_type="seller",
        entity_id=seller.id,
        request=request,
    )
    await session.commit()
    await session.refresh(seller)
    return service.seller_out(seller)


@router.put("/payout-account", response_model=SellerOut)
async def save_payout_account(
    data: PayoutAccountIn, seller: MySeller, user: CurrentUser, session: DB, request: Request
):
    await service.save_payout_account(session, seller, data)
    audit(
        session,
        actor=user,
        action="seller.payout_account_saved",
        entity_type="seller",
        entity_id=seller.id,
        after={"ifsc": data.ifsc, "last4": data.account_number[-4:]},
        request=request,
    )
    await session.commit()
    await session.refresh(seller)
    return service.seller_out(seller)


@router.post("/documents", response_model=SellerOut, status_code=201)
async def upload_document(
    seller: MySeller,
    session: DB,
    doc_type: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
):
    if doc_type not in DOC_TYPES:
        raise ValidationFailed("Unknown document type")
    if seller.status not in ("draft", "rejected", "submitted"):
        raise Conflict("Documents cannot be changed after approval; contact support")
    data = await file.read()
    stored = await run_in_threadpool(upload_private_document, data, f"kyc/{seller.id}")
    service.add_document(seller, doc_type, stored, file.filename)
    await session.commit()
    await session.refresh(seller)
    return service.seller_out(seller)


@router.delete("/documents/{doc_id}", response_model=SellerOut)
async def delete_document(doc_id: uuid.UUID, seller: MySeller, session: DB):
    doc = next((d for d in seller.documents if d.id == doc_id), None)
    if doc is None:
        raise NotFound()
    if doc.status == "verified":
        raise Conflict("Verified documents cannot be deleted")
    await session.delete(doc)
    await session.commit()
    await session.refresh(seller)
    return service.seller_out(seller)


@router.post("/application/submit", response_model=SellerOut)
async def submit_application(seller: MySeller, user: CurrentUser, session: DB, request: Request):
    await service.submit_application(session, seller)
    emit(session, "seller.submitted", "seller", seller.id, seller_id=seller.id)
    audit(
        session,
        actor=user,
        action="seller.submitted",
        entity_type="seller",
        entity_id=seller.id,
        request=request,
    )
    await session.commit()
    await session.refresh(seller)
    return service.seller_out(seller)


# ------------------------------ store management ------------------------------


@router.get("/store", response_model=StoreOut)
async def get_store(seller: MySeller):
    return service.store_out(seller.store)


@router.patch("/store", response_model=StoreOut)
async def update_store(data: StoreUpdateIn, seller: MySeller, session: DB):
    store = seller.store
    for field in ("name", "tagline", "description", "city"):
        value = getattr(data, field)
        if value is not None:
            setattr(store, field, value)
    policies = dict(store.policies or {})
    if data.return_policy is not None:
        policies["returns"] = data.return_policy
    if data.shipping_policy is not None:
        policies["shipping"] = data.shipping_policy
    store.policies = policies
    await session.commit()
    return service.store_out(store)


@router.post("/store/{kind}", response_model=StoreOut)
async def upload_store_image(kind: str, seller: MySeller, session: DB, file: Annotated[UploadFile, File()]):
    if kind not in ("logo", "banner"):
        raise NotFound()
    stored = await run_in_threadpool(upload_public_image, await file.read(), f"stores/{seller.id}")
    setattr(seller.store, f"{kind}_key", stored.key)
    await session.commit()
    return service.store_out(seller.store)


# ------------------------------ public storefront ------------------------------


@public_router.get("/{slug}", response_model=StoreOut)
async def public_store(slug: str, session: DB):
    store = await session.scalar(
        select(SellerStore)
        .join(SellerProfile, SellerProfile.id == SellerStore.seller_id)
        .where(SellerStore.slug == slug, SellerProfile.status == "approved")
    )
    if store is None:
        raise NotFound("Shop not found")
    return service.store_out(store)


# ------------------------------ admin ------------------------------


@admin_router.get("", response_model=Page[AdminSellerRow])
async def admin_list_sellers(
    session: DB,
    _: Annotated[User, Depends(require_permission("sellers:read"))],
    params: Annotated[PageParams, Depends()],
    status: str | None = None,
    q: str | None = Query(default=None, max_length=100),
):
    stmt = (
        select(SellerProfile, SellerStore, User.email)
        .join(SellerStore, SellerStore.seller_id == SellerProfile.id)
        .join(User, User.id == SellerProfile.user_id)
        .order_by(SellerProfile.submitted_at.desc().nulls_last(), SellerProfile.created_at.desc())
    )
    if status:
        stmt = stmt.where(SellerProfile.status == status)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(SellerStore.name.ilike(like), SellerProfile.legal_name.ilike(like), User.email.ilike(like))
        )
    rows, total = await paginate(session, stmt, params, scalars=False)
    counts = await service.product_counts(session, [r[0].id for r in rows])
    items = [
        AdminSellerRow(
            id=s.id,
            status=s.status,
            legal_name=s.legal_name,
            shop_name=st.name,
            shop_slug=st.slug,
            email=email,
            contact_phone=s.contact_phone,
            gstin=s.gstin,
            product_count=counts.get(s.id, 0),
            submitted_at=s.submitted_at,
            created_at=s.created_at,
        )
        for s, st, email in rows
    ]
    return Page(items=items, total=total, page=params.page, page_size=params.page_size)


async def _get_seller(session, seller_id: uuid.UUID) -> SellerProfile:
    seller = await session.get(SellerProfile, seller_id)
    if seller is None:
        raise NotFound("Seller not found")
    return seller


@admin_router.get("/{seller_id}", response_model=SellerOut)
async def admin_get_seller(
    seller_id: uuid.UUID, session: DB, _: Annotated[User, Depends(require_permission("sellers:read"))]
):
    return service.seller_out(await _get_seller(session, seller_id))


@admin_router.get("/{seller_id}/documents/{doc_id}/url")
async def admin_document_url(
    seller_id: uuid.UUID,
    doc_id: uuid.UUID,
    session: DB,
    admin: Annotated[User, Depends(require_permission("sellers:approve"))],
    request: Request,
):
    doc = await session.get(SellerDocument, doc_id)
    if doc is None or doc.seller_id != seller_id:
        raise NotFound()
    audit(
        session,
        actor=admin,
        action="seller.document_viewed",
        entity_type="seller_document",
        entity_id=doc.id,
        request=request,
    )
    await session.commit()
    url = await run_in_threadpool(presigned_private_url, doc.storage_key, 300)
    return {"url": url, "expires_in": 300}


@admin_router.post("/{seller_id}/documents/{doc_id}/review", response_model=SellerOut)
async def admin_review_document(
    seller_id: uuid.UUID,
    doc_id: uuid.UUID,
    data: DocumentReviewIn,
    session: DB,
    admin: Annotated[User, Depends(require_permission("sellers:approve"))],
    request: Request,
):
    from datetime import UTC, datetime

    seller = await _get_seller(session, seller_id)
    doc = next((d for d in seller.documents if d.id == doc_id), None)
    if doc is None:
        raise NotFound()
    doc.status, doc.review_note = data.status, data.note
    doc.reviewed_by, doc.reviewed_at = admin.id, datetime.now(UTC)
    audit(
        session,
        actor=admin,
        action=f"seller.document_{data.status}",
        entity_type="seller_document",
        entity_id=doc.id,
        after={"note": data.note},
        request=request,
    )
    await session.commit()
    await session.refresh(seller)
    return service.seller_out(seller)


async def _transition(session, seller, admin, action: str, request: Request, reason: str | None = None):
    before = {"status": seller.status}
    if action == "approve":
        await service.approve(session, seller, admin)
        notify(
            session,
            seller.user_id,
            "seller.approved",
            "Your shop is approved",
            "You can now list products and start selling.",
            link="/seller",
        )
    elif action == "reject":
        await service.reject(seller, reason)
        notify(
            session,
            seller.user_id,
            "seller.rejected",
            "Your seller application needs changes",
            reason or "",
            link="/seller/onboarding",
        )
    elif action == "suspend":
        await service.suspend(session, seller, reason)
        notify(
            session,
            seller.user_id,
            "seller.suspended",
            "Your shop has been suspended",
            reason or "",
            link="/seller",
        )
    elif action == "reactivate":
        await service.reactivate(seller)
        notify(session, seller.user_id, "seller.reactivated", "Your shop is active again", "", link="/seller")
    past = {"approve": "approved", "reject": "rejected", "suspend": "suspended", "reactivate": "reactivated"}
    emit(session, f"seller.{past[action]}", "seller", seller.id, seller_id=seller.id, reason=reason)
    audit(
        session,
        actor=admin,
        action=f"seller.{action}",
        entity_type="seller",
        entity_id=seller.id,
        before=before,
        after={"status": seller.status, "reason": reason},
        request=request,
    )
    await session.commit()
    await session.refresh(seller)
    return service.seller_out(seller)


@admin_router.post("/{seller_id}/approve", response_model=SellerOut)
async def admin_approve(
    seller_id: uuid.UUID,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("sellers:approve"))],
):
    return await _transition(session, await _get_seller(session, seller_id), admin, "approve", request)


@admin_router.post("/{seller_id}/reject", response_model=SellerOut)
async def admin_reject(
    seller_id: uuid.UUID,
    data: ReasonIn,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("sellers:approve"))],
):
    return await _transition(
        session, await _get_seller(session, seller_id), admin, "reject", request, data.reason
    )


@admin_router.post("/{seller_id}/suspend", response_model=SellerOut)
async def admin_suspend(
    seller_id: uuid.UUID,
    data: ReasonIn,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("sellers:manage"))],
):
    return await _transition(
        session, await _get_seller(session, seller_id), admin, "suspend", request, data.reason
    )


@admin_router.post("/{seller_id}/reactivate", response_model=SellerOut)
async def admin_reactivate(
    seller_id: uuid.UUID,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("sellers:manage"))],
):
    return await _transition(session, await _get_seller(session, seller_id), admin, "reactivate", request)


@admin_router.patch("/{seller_id}/commission", response_model=SellerOut)
async def admin_set_commission(
    seller_id: uuid.UUID,
    data: CommissionIn,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("commissions:manage"))],
):
    seller = await _get_seller(session, seller_id)
    before = {"commission_rate_bps": seller.commission_rate_bps}
    seller.commission_rate_bps = data.commission_rate_bps
    audit(
        session,
        actor=admin,
        action="seller.commission_changed",
        entity_type="seller",
        entity_id=seller.id,
        before=before,
        after={"commission_rate_bps": data.commission_rate_bps},
        request=request,
    )
    await session.commit()
    return service.seller_out(seller)
