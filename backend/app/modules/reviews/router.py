"""Reviews API.

Only buyers whose parcel was delivered can review, one review per product (verified purchase).
Reviews publish immediately; reports and staff moderation can hide them. Product and store
rating aggregates are recomputed from published reviews whenever that set changes.
"""

import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import DB, CurrentUser, require_permission
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.pagination import PageParams, paginate
from app.core.storage import delete_public, public_url, upload_public_image
from app.modules.catalog.models import Product
from app.modules.identity.models import User
from app.modules.orders.models import Order, OrderItem, SellerOrder
from app.modules.platform.service import audit, emit
from app.modules.reviews.models import REPORT_REASONS, Review, ReviewImage, ReviewReport, ReviewVote
from app.modules.sellers.models import SellerStore
from app.modules.sellers.router import ActiveSeller

public_router = APIRouter(tags=["reviews"])
account_router = APIRouter(prefix="/account/reviews", tags=["reviews"])
seller_router = APIRouter(prefix="/seller/reviews", tags=["seller: reviews"])
admin_router = APIRouter(prefix="/admin/reviews", tags=["admin: reviews"])
Moderator = Annotated[User, Depends(require_permission("reviews:moderate"))]

REVIEWABLE_PARCEL = ("delivered", "completed")
MAX_IMAGES = 4


def _plain(text: str | None) -> str:
    return re.sub(r"<[^>]*>", "", text or "").strip()


def _first_name(name: str | None) -> str:
    """Public reviews show the first name and last initial only."""
    parts = (name or "").split()
    if not parts:
        return "Verified buyer"
    return parts[0] + (f" {parts[-1][0]}." if len(parts) > 1 else "")


async def _images(session, review_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict]]:
    if not review_ids:
        return {}
    rows = (
        await session.scalars(
            select(ReviewImage).where(ReviewImage.review_id.in_(review_ids)).order_by(ReviewImage.sort_order)
        )
    ).all()
    out: dict[uuid.UUID, list[dict]] = {}
    for r in rows:
        out.setdefault(r.review_id, []).append({"id": r.id, "url": public_url(r.storage_key)})
    return out


def review_out(
    r: Review, images: list[dict], author: str | None = None, product: Product | None = None, **extra
) -> dict:
    return {
        "id": r.id,
        "product_id": r.product_id,
        "product_title": product.title if product else None,
        "product_slug": product.slug if product else None,
        "rating": r.rating,
        "title": r.title,
        "body": r.body,
        "author": author,
        "verified_purchase": r.verified_purchase,
        "status": r.status,
        "moderation_note": r.moderation_note,
        "seller_reply": r.seller_reply,
        "seller_replied_at": r.seller_replied_at,
        "helpful_count": r.helpful_count,
        "report_count": r.report_count,
        "images": images,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
        **extra,
    }


async def _render(session, rows: list[tuple[Review, str | None, Product | None]], **extra) -> list[dict]:
    imgs = await _images(session, [r.id for r, _, _ in rows])
    return [review_out(r, imgs.get(r.id, []), _first_name(name), p, **extra) for r, name, p in rows]


async def recompute_ratings(session, product_id: uuid.UUID, seller_id: uuid.UUID) -> None:
    """Rebuild denormalized averages from published reviews (cheap at marketplace scale)."""
    pub = (Review.status == "published",)
    avg, n = (
        await session.execute(
            select(func.coalesce(func.avg(Review.rating), 0), func.count()).where(
                Review.product_id == product_id, *pub
            )
        )
    ).one()
    await session.execute(
        update(Product)
        .where(Product.id == product_id)
        .values(rating_avg=round(float(avg), 2), rating_count=n)
    )
    savg, sn = (
        await session.execute(
            select(func.coalesce(func.avg(Review.rating), 0), func.count()).where(
                Review.seller_id == seller_id, *pub
            )
        )
    ).one()
    await session.execute(
        update(SellerStore)
        .where(SellerStore.seller_id == seller_id)
        .values(rating_avg=round(float(savg), 2), rating_count=sn)
    )


class ReviewIn(BaseModel):
    order_item_id: uuid.UUID
    rating: int = Field(ge=1, le=5)
    title: str | None = Field(default=None, max_length=120)
    body: str = Field(default="", max_length=3000)

    @field_validator("title", "body")
    @classmethod
    def strip_html(cls, v):
        return _plain(v) if v is not None else v


class ReviewUpdateIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    title: str | None = Field(default=None, max_length=120)
    body: str = Field(default="", max_length=3000)

    @field_validator("title", "body")
    @classmethod
    def strip_html(cls, v):
        return _plain(v) if v is not None else v


class ReplyIn(BaseModel):
    body: str = Field(min_length=2, max_length=1500)

    @field_validator("body")
    @classmethod
    def strip_html(cls, v):
        return _plain(v)


class ReportIn(BaseModel):
    reason: Literal["spam", "offensive", "not_about_product", "personal_info", "fake", "other"]
    details: str | None = Field(default=None, max_length=500)


class ModerateIn(BaseModel):
    note: str = Field(min_length=3, max_length=500)


class ResolveIn(BaseModel):
    action: Literal["dismiss", "hide"]
    note: str | None = Field(default=None, max_length=500)


# ---------------------------------------------------------------- public


@public_router.get("/products/{slug}/reviews", summary="Published reviews and the rating breakdown")
async def product_reviews(
    slug: str,
    session: DB,
    params: PageParams = Depends(),
    sort: Literal["recent", "helpful", "highest", "lowest"] = "recent",
    rating: int | None = Query(default=None, ge=1, le=5),
    with_photos: bool = False,
):
    product = await session.scalar(select(Product).where(Product.slug == slug, Product.deleted_at.is_(None)))
    if product is None:
        raise NotFound("Product not found")
    base = (Review.product_id == product.id, Review.status == "published")
    dist = dict(
        (
            await session.execute(select(Review.rating, func.count()).where(*base).group_by(Review.rating))
        ).all()
    )
    stmt = (
        select(Review, User.full_name, Product)
        .join(User, User.id == Review.customer_id)
        .join(Product, Product.id == Review.product_id)
        .where(*base)
    )
    if rating:
        stmt = stmt.where(Review.rating == rating)
    if with_photos:
        stmt = stmt.where(select(ReviewImage.id).where(ReviewImage.review_id == Review.id).exists())
    order = {
        "recent": [Review.created_at.desc()],
        "helpful": [Review.helpful_count.desc(), Review.created_at.desc()],
        "highest": [Review.rating.desc(), Review.created_at.desc()],
        "lowest": [Review.rating.asc(), Review.created_at.desc()],
    }[sort]
    rows, total = await paginate(session, stmt.order_by(*order), params, scalars=False)
    return {
        "summary": {
            "average": float(product.rating_avg or 0),
            "count": product.rating_count,
            "distribution": {str(i): dist.get(i, 0) for i in range(5, 0, -1)},
        },
        "items": await _render(session, list(rows)),
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@public_router.post("/reviews/{review_id}/helpful", summary="Mark a review helpful (once per person)")
async def vote_helpful(review_id: uuid.UUID, user: CurrentUser, session: DB):
    review = await session.get(Review, review_id)
    if review is None or review.status != "published":
        raise NotFound("Review not found")
    if review.customer_id == user.id:
        raise Forbidden("You cannot vote on your own review")
    res = await session.execute(
        insert(ReviewVote).values(review_id=review_id, user_id=user.id).on_conflict_do_nothing()
    )
    if res.rowcount:
        review.helpful_count += 1
    await session.commit()
    return {"helpful_count": review.helpful_count, "voted": True}


@public_router.post("/reviews/{review_id}/report", status_code=201, summary="Report a review to moderators")
async def report_review(review_id: uuid.UUID, data: ReportIn, user: CurrentUser, session: DB):
    review = await session.get(Review, review_id)
    if review is None:
        raise NotFound("Review not found")
    res = await session.execute(
        insert(ReviewReport)
        .values(
            id=uuid.uuid4(),
            review_id=review_id,
            reporter_id=user.id,
            reason=data.reason,
            details=data.details,
            status="open",
        )
        .on_conflict_do_nothing(index_elements=["review_id", "reporter_id"])
    )
    if res.rowcount:
        review.report_count += 1
        emit(session, "review.reported", "review", review.id, review_id=review.id)
    await session.commit()
    return {"reported": True}


# ---------------------------------------------------------------- customer


@account_router.get("/eligible", summary="Delivered purchases I have not reviewed yet")
async def eligible(user: CurrentUser, session: DB):
    reviewed = select(Review.product_id).where(Review.customer_id == user.id)
    rows = (
        await session.execute(
            select(OrderItem, Order.order_number, SellerOrder.delivered_at)
            .join(Order, Order.id == OrderItem.order_id)
            .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
            .where(
                Order.customer_id == user.id,
                SellerOrder.status.in_(REVIEWABLE_PARCEL),
                OrderItem.product_id.is_not(None),
                OrderItem.product_id.not_in(reviewed),
                OrderItem.status != "cancelled",
            )
            .order_by(SellerOrder.delivered_at.desc().nulls_last())
        )
    ).all()
    seen: set[uuid.UUID] = set()
    out = []
    for item, number, delivered in rows:
        if item.product_id in seen:
            continue
        seen.add(item.product_id)
        out.append(
            {
                "order_item_id": item.id,
                "product_id": item.product_id,
                "product_title": item.product_title,
                "product_slug": item.product_slug,
                "variant_title": item.variant_title,
                "image_url": public_url(item.image_key),
                "order_number": number,
                "delivered_at": delivered,
            }
        )
    return out


@account_router.get("")
async def my_reviews(user: CurrentUser, session: DB, params: PageParams = Depends()):
    stmt = (
        select(Review, User.full_name, Product)
        .join(User, User.id == Review.customer_id)
        .join(Product, Product.id == Review.product_id)
        .where(Review.customer_id == user.id)
        .order_by(Review.created_at.desc())
    )
    rows, total = await paginate(session, stmt, params, scalars=False)
    return {
        "items": await _render(session, list(rows)),
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


async def _mine(session, user: User, review_id: uuid.UUID) -> Review:
    r = await session.get(Review, review_id)
    if r is None or r.customer_id != user.id:
        raise NotFound("Review not found")
    return r


async def _one(session, r: Review) -> dict:
    await session.refresh(r)
    author = await session.scalar(select(User.full_name).where(User.id == r.customer_id))
    product = await session.get(Product, r.product_id)
    return (await _render(session, [(r, author, product)]))[0]


@account_router.post("", status_code=201, summary="Review a delivered purchase")
async def create_review(data: ReviewIn, user: CurrentUser, session: DB):
    row = (
        await session.execute(
            select(OrderItem, Order.customer_id, SellerOrder.status, SellerOrder.seller_id)
            .join(Order, Order.id == OrderItem.order_id)
            .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
            .where(OrderItem.id == data.order_item_id)
        )
    ).first()
    if row is None or row[1] != user.id:
        raise NotFound("Purchase not found")
    item, _, parcel_status, seller_id = row
    if parcel_status not in REVIEWABLE_PARCEL:
        raise ValidationFailed("You can review this piece once it has been delivered", code="not_delivered")
    if item.product_id is None:
        raise ValidationFailed("This product is no longer available")
    if await session.scalar(
        select(Review.id).where(Review.customer_id == user.id, Review.product_id == item.product_id)
    ):
        raise Conflict(
            "You have already reviewed this product. Edit your review instead.", code="already_reviewed"
        )
    review = Review(
        product_id=item.product_id,
        seller_id=seller_id,
        customer_id=user.id,
        order_item_id=item.id,
        rating=data.rating,
        title=data.title or None,
        body=data.body,
        verified_purchase=True,
        status="published",
        helpful_count=0,
        report_count=0,
    )
    session.add(review)
    await session.flush()
    await recompute_ratings(session, review.product_id, seller_id)
    emit(session, "review.created", "review", review.id, review_id=review.id)
    await session.commit()
    return await _one(session, review)


@account_router.put("/{review_id}")
async def update_review(review_id: uuid.UUID, data: ReviewUpdateIn, user: CurrentUser, session: DB):
    r = await _mine(session, user, review_id)
    r.rating, r.title, r.body = data.rating, data.title or None, data.body
    await session.flush()
    await recompute_ratings(session, r.product_id, r.seller_id)
    await session.commit()
    return await _one(session, r)


@account_router.delete("/{review_id}", status_code=204)
async def delete_review(review_id: uuid.UUID, user: CurrentUser, session: DB):
    r = await _mine(session, user, review_id)
    keys = (await session.scalars(select(ReviewImage.storage_key).where(ReviewImage.review_id == r.id))).all()
    product_id, seller_id = r.product_id, r.seller_id
    await session.delete(r)
    await session.flush()
    await recompute_ratings(session, product_id, seller_id)
    await session.commit()
    for k in keys:
        await run_in_threadpool(delete_public, k)


@account_router.post(
    "/{review_id}/images", status_code=201, summary="Add a photo (JPEG/PNG/WebP, re-encoded)"
)
async def add_image(
    review_id: uuid.UUID, user: CurrentUser, session: DB, file: Annotated[UploadFile, File()]
):
    r = await _mine(session, user, review_id)
    count = await session.scalar(select(func.count()).where(ReviewImage.review_id == r.id))
    if count >= MAX_IMAGES:
        raise ValidationFailed(f"Up to {MAX_IMAGES} photos per review")
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
        raise ValidationFailed("Photos must be under 8 MB")
    stored = await run_in_threadpool(upload_public_image, data, "reviews")
    session.add(ReviewImage(review_id=r.id, storage_key=stored.key, sort_order=count))
    await session.commit()
    return await _one(session, r)


@account_router.delete("/{review_id}/images/{image_id}", status_code=204)
async def delete_image(review_id: uuid.UUID, image_id: uuid.UUID, user: CurrentUser, session: DB):
    r = await _mine(session, user, review_id)
    img = await session.get(ReviewImage, image_id)
    if img is None or img.review_id != r.id:
        raise NotFound("Photo not found")
    key = img.storage_key
    await session.delete(img)
    await session.commit()
    await run_in_threadpool(delete_public, key)


# ---------------------------------------------------------------- seller


@seller_router.get("", summary="Reviews of my products")
async def seller_reviews(
    seller: ActiveSeller,
    session: DB,
    params: PageParams = Depends(),
    rating: int | None = Query(default=None, ge=1, le=5),
    unreplied: bool = False,
):
    stmt = (
        select(Review, User.full_name, Product)
        .join(User, User.id == Review.customer_id)
        .join(Product, Product.id == Review.product_id)
        .where(Review.seller_id == seller.id)
    )
    if rating:
        stmt = stmt.where(Review.rating == rating)
    if unreplied:
        stmt = stmt.where(Review.seller_reply.is_(None), Review.status == "published")
    rows, total = await paginate(session, stmt.order_by(Review.created_at.desc()), params, scalars=False)
    store = await session.scalar(select(SellerStore).where(SellerStore.seller_id == seller.id))
    dist = dict(
        (
            await session.execute(
                select(Review.rating, func.count())
                .where(Review.seller_id == seller.id, Review.status == "published")
                .group_by(Review.rating)
            )
        ).all()
    )
    awaiting = await session.scalar(
        select(func.count()).where(
            Review.seller_id == seller.id, Review.status == "published", Review.seller_reply.is_(None)
        )
    )
    return {
        "summary": {
            "average": float(store.rating_avg or 0) if store else 0,
            "count": store.rating_count if store else 0,
            "distribution": {str(i): dist.get(i, 0) for i in range(5, 0, -1)},
            "awaiting_reply": awaiting or 0,
        },
        "items": await _render(session, list(rows)),
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@seller_router.put("/{review_id}/reply", summary="Reply publicly (or edit the reply)")
async def reply(review_id: uuid.UUID, data: ReplyIn, seller: ActiveSeller, session: DB):
    r = await session.get(Review, review_id)
    if r is None or r.seller_id != seller.id:
        raise NotFound("Review not found")
    first = r.seller_reply is None
    r.seller_reply = data.body
    r.seller_replied_at = datetime.now(UTC)
    if first:
        emit(session, "review.replied", "review", r.id, review_id=r.id)
    await session.commit()
    return await _one(session, r)


@seller_router.delete("/{review_id}/reply", status_code=204)
async def delete_reply(review_id: uuid.UUID, seller: ActiveSeller, session: DB):
    r = await session.get(Review, review_id)
    if r is None or r.seller_id != seller.id:
        raise NotFound("Review not found")
    r.seller_reply = None
    r.seller_replied_at = None
    await session.commit()


@seller_router.post("/{review_id}/report", status_code=201, summary="Ask moderators to look at a review")
async def seller_report(
    review_id: uuid.UUID, data: ReportIn, seller: ActiveSeller, user: CurrentUser, session: DB
):
    r = await session.get(Review, review_id)
    if r is None or r.seller_id != seller.id:
        raise NotFound("Review not found")
    return await report_review(review_id, data, user, session)


# ---------------------------------------------------------------- admin


@admin_router.get("")
async def admin_reviews(
    _: Moderator,
    session: DB,
    params: PageParams = Depends(),
    status: str | None = None,
    reported: bool = False,
    q: str | None = Query(default=None, max_length=100),
    rating: int | None = Query(default=None, ge=1, le=5),
):
    open_reports = (
        select(func.count())
        .where(ReviewReport.review_id == Review.id, ReviewReport.status == "open")
        .scalar_subquery()
    )
    stmt = (
        select(Review, User.full_name, Product, open_reports.label("open_reports"), SellerStore.name)
        .join(User, User.id == Review.customer_id)
        .join(Product, Product.id == Review.product_id)
        .outerjoin(SellerStore, SellerStore.seller_id == Review.seller_id)
    )
    if status:
        stmt = stmt.where(Review.status == status)
    if reported:
        stmt = stmt.where(open_reports > 0)
    if rating:
        stmt = stmt.where(Review.rating == rating)
    if q:
        stmt = stmt.where(Review.body.ilike(f"%{q}%") | Product.title.ilike(f"%{q}%"))
    stmt = stmt.order_by(case((open_reports > 0, 0), else_=1), Review.created_at.desc())
    rows, total = await paginate(session, stmt, params, scalars=False)
    imgs = await _images(session, [r.id for r, *_ in rows])
    reports = {}
    ids = [r.id for r, *_ in rows]
    if ids:
        for rep, email in (
            await session.execute(
                select(ReviewReport, User.email)
                .join(User, User.id == ReviewReport.reporter_id)
                .where(ReviewReport.review_id.in_(ids))
                .order_by(ReviewReport.created_at)
            )
        ).all():
            reports.setdefault(rep.review_id, []).append(
                {
                    "id": rep.id,
                    "reason": rep.reason,
                    "details": rep.details,
                    "status": rep.status,
                    "reporter_email": email,
                    "created_at": rep.created_at,
                }
            )
    items = [
        review_out(
            r, imgs.get(r.id, []), name, p, open_reports=n, store_name=store, reports=reports.get(r.id, [])
        )
        for r, name, p, n, store in rows
    ]
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


async def _set_status(
    session, r: Review, status: str, note: str | None, user: User, request: Request
) -> None:
    before = r.status
    r.status = status
    r.moderation_note = note
    await session.flush()
    await recompute_ratings(session, r.product_id, r.seller_id)
    audit(
        session,
        actor=user,
        action=f"review.{'hide' if status == 'hidden' else 'publish'}",
        entity_type="review",
        entity_id=r.id,
        before={"status": before},
        after={"status": status, "note": note},
        request=request,
    )


@admin_router.post("/{review_id}/hide")
async def hide_review(review_id: uuid.UUID, data: ModerateIn, user: Moderator, session: DB, request: Request):
    r = await session.get(Review, review_id)
    if r is None:
        raise NotFound("Review not found")
    await _set_status(session, r, "hidden", data.note, user, request)
    await session.execute(
        update(ReviewReport)
        .where(ReviewReport.review_id == r.id, ReviewReport.status == "open")
        .values(status="actioned", resolved_by=user.id, resolved_at=datetime.now(UTC))
    )
    emit(session, "review.hidden", "review", r.id, review_id=r.id)
    await session.commit()
    return await _one(session, r)


@admin_router.post("/{review_id}/publish", summary="Restore a hidden review")
async def publish_review(review_id: uuid.UUID, user: Moderator, session: DB, request: Request):
    r = await session.get(Review, review_id)
    if r is None:
        raise NotFound("Review not found")
    await _set_status(session, r, "published", None, user, request)
    await session.commit()
    return await _one(session, r)


@admin_router.post("/{review_id}/dismiss-reports", summary="Keep the review; close its open reports")
async def dismiss_reports(review_id: uuid.UUID, user: Moderator, session: DB, request: Request):
    r = await session.get(Review, review_id)
    if r is None:
        raise NotFound("Review not found")
    res = await session.execute(
        update(ReviewReport)
        .where(ReviewReport.review_id == r.id, ReviewReport.status == "open")
        .values(status="dismissed", resolved_by=user.id, resolved_at=datetime.now(UTC))
    )
    audit(
        session,
        actor=user,
        action="review.reports_dismissed",
        entity_type="review",
        entity_id=r.id,
        after={"dismissed": res.rowcount},
        request=request,
    )
    await session.commit()
    return {"dismissed": res.rowcount}


@admin_router.delete(
    "/{review_id}/images/{image_id}", status_code=204, summary="Remove an inappropriate photo"
)
async def admin_delete_image(
    review_id: uuid.UUID, image_id: uuid.UUID, user: Moderator, session: DB, request: Request
):
    img = await session.get(ReviewImage, image_id)
    if img is None or img.review_id != review_id:
        raise NotFound("Photo not found")
    key = img.storage_key
    await session.execute(delete(ReviewImage).where(ReviewImage.id == image_id))
    audit(
        session,
        actor=user,
        action="review.image_removed",
        entity_type="review",
        entity_id=review_id,
        request=request,
    )
    await session.commit()
    await run_in_threadpool(delete_public, key)


__all__ = ["REPORT_REASONS"]
