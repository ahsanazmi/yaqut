"""Review and message notifications (in-app; email only where it is not noisy)."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.events.bus import on
from app.modules.catalog.models import Product
from app.modules.identity.models import User
from app.modules.marketplace.service import seller_user_id, staff_with_permission
from app.modules.messaging.models import Conversation
from app.modules.notifications.service import deliver_email, notify
from app.modules.platform.models import OutboxEvent
from app.modules.reviews.models import Review
from app.modules.sellers.models import SellerStore

SITE = settings.public_site_url.rstrip("/")


async def _review(session: AsyncSession, event: OutboxEvent):
    r = await session.get(Review, uuid.UUID(event.payload["review_id"]))
    product = await session.get(Product, r.product_id) if r else None
    return r, product


@on("review.created")
async def review_created(session: AsyncSession, event: OutboxEvent) -> None:
    r, product = await _review(session, event)
    if r is None:
        return
    uid = await seller_user_id(session, r.seller_id)
    if uid:
        notify(
            session,
            uid,
            "review.created",
            f"New {r.rating}★ review on {product.title}",
            (r.title or r.body or "")[:140],
            "/seller/reviews",
        )


@on("review.replied")
async def review_replied(session: AsyncSession, event: OutboxEvent) -> None:
    r, product = await _review(session, event)
    if r is None or r.status != "published":
        return
    notify(
        session,
        r.customer_id,
        "review.replied",
        f"The artist replied to your review of {product.title}",
        (r.seller_reply or "")[:140],
        f"/p/{product.slug}#reviews",
    )


@on("review.hidden")
async def review_hidden(session: AsyncSession, event: OutboxEvent) -> None:
    r, product = await _review(session, event)
    if r is None or r.status != "hidden":
        return
    notify(
        session,
        r.customer_id,
        "review.hidden",
        f"Your review of {product.title} was hidden",
        r.moderation_note or "It did not meet our review guidelines.",
        "/account/reviews",
    )


@on("review.reported")
async def review_reported(session: AsyncSession, event: OutboxEvent) -> None:
    r, product = await _review(session, event)
    if r is None or r.report_count not in (1, 3, 10):  # avoid flooding moderators
        return
    for staff in await staff_with_permission(session, "reviews:moderate"):
        notify(
            session,
            staff.id,
            "review.reported",
            f"Review reported on {product.title}",
            f"{r.report_count} report(s)",
            "/admin/reviews?reported=1",
        )


@on("message.sent")
async def message_sent(session: AsyncSession, event: OutboxEvent) -> None:
    c = await session.get(Conversation, uuid.UUID(event.payload["conversation_id"]))
    if c is None:
        return
    store = await session.scalar(select(SellerStore).where(SellerStore.seller_id == c.seller_id))
    store_name = store.name if store else "the artist"
    if event.payload["sender_role"] == "customer":
        recipient_id = await seller_user_id(session, c.seller_id)
        title, link = f"New message: {c.subject}", f"/seller/messages?c={c.id}"
    else:
        recipient_id = c.customer_id
        title, link = f"{store_name} replied: {c.subject}", f"/account/messages?c={c.id}"
    if recipient_id is None:
        return
    notify(session, recipient_id, "message.received", title, c.last_message_preview, link)
    # Email only for the first unread message in a thread, not every reply.
    if event.payload.get("first_unread"):
        user = await session.get(User, recipient_id)
        if user and user.status == "active":
            await deliver_email(
                session,
                user_id=user.id,
                to=user.email,
                template="message_received",
                subject=title,
                title="You have a new message",
                paragraphs=[
                    c.last_message_preview,
                    "Reply from your account. Please keep conversations on the platform.",
                ],
                cta=("Read and reply", f"{SITE}{link}"),
            )
