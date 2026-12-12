"""Newsletter sign-up with double opt-in.

Subscribing never reveals whether an address is already on the list. The confirmation link
carries a random token whose hash is stored; unsubscribe links are signed with the server
secret, so every future email can carry one without storing raw tokens. Nothing promotional is
sent from here: this module only manages consent.
"""

import hashlib
import hmac
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, require_permission
from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str
from app.core.errors import ValidationFailed
from app.core.pagination import PageParams, paginate
from app.core.rate_limit import client_ip, rate_limit
from app.core.security import hash_token, new_opaque_token
from app.events.bus import on
from app.modules.cms.models import NewsletterSubscriber
from app.modules.identity.models import User
from app.modules.notifications.service import deliver_email
from app.modules.platform.models import OutboxEvent
from app.modules.platform.service import emit

public_router = APIRouter(prefix="/newsletter", tags=["newsletter"])
admin_router = APIRouter(prefix="/admin/newsletter", tags=["admin: content"])
CmsManage = Annotated[User, Depends(require_permission("cms:manage"))]

CONFIRM_TTL = timedelta(days=7)
RESEND_AFTER = timedelta(minutes=10)
SITE = settings.public_site_url.rstrip("/")
GENERIC = {"detail": "If this address can receive email, a confirmation link is on its way."}


def unsubscribe_token(subscriber_id: uuid.UUID) -> str:
    key = settings.jwt_secret.get_secret_value().encode()
    return hmac.new(key, f"newsletter-unsubscribe:{subscriber_id}".encode(), hashlib.sha256).hexdigest()


def unsubscribe_url(subscriber_id: uuid.UUID) -> str:
    return f"{SITE}/newsletter/unsubscribe?id={subscriber_id}&token={unsubscribe_token(subscriber_id)}"


class SubscribeIn(BaseModel):
    email: EmailStr


class ConfirmIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class UnsubscribeIn(BaseModel):
    id: uuid.UUID
    token: str = Field(min_length=64, max_length=64)


@public_router.post(
    "/subscribe",
    status_code=202,
    summary="Ask to join the newsletter (sends a confirmation email)",
    dependencies=[Depends(rate_limit("newsletter", 10, 3600))],
)
async def subscribe(data: SubscribeIn, request: Request, session: DB):
    now = datetime.now(UTC)
    sub = await session.scalar(select(NewsletterSubscriber).where(NewsletterSubscriber.email == data.email))
    if sub is None:
        sub = NewsletterSubscriber(email=data.email, status="pending")
        session.add(sub)
    elif sub.status == "confirmed":
        return GENERIC
    elif sub.confirm_sent_at and now - sub.confirm_sent_at < RESEND_AFTER:
        return GENERIC  # don't let the form be used to flood someone's inbox
    raw = new_opaque_token()
    sub.status = "pending"
    sub.confirm_token_hash = hash_token(raw)
    sub.confirm_sent_at = now
    sub.consent_ip = client_ip(request)
    await session.flush()
    emit(
        session,
        "newsletter.confirmation_requested",
        "newsletter_subscriber",
        sub.id,
        token_enc=encrypt_str(raw).hex(),
    )
    await session.commit()
    return GENERIC


@public_router.post("/confirm", summary="Confirm a subscription from the emailed link")
async def confirm(data: ConfirmIn, session: DB):
    sub = await session.scalar(
        select(NewsletterSubscriber).where(NewsletterSubscriber.confirm_token_hash == hash_token(data.token))
    )
    if sub is None or sub.confirm_sent_at is None or datetime.now(UTC) - sub.confirm_sent_at > CONFIRM_TTL:
        raise ValidationFailed(
            "This link is invalid or has expired. Please subscribe again.", code="invalid_token"
        )
    sub.status = "confirmed"
    sub.confirmed_at = datetime.now(UTC)
    sub.unsubscribed_at = None
    sub.confirm_token_hash = None
    await session.commit()
    return {"status": "confirmed"}


@public_router.post("/unsubscribe", summary="Unsubscribe with the link from any newsletter email")
async def unsubscribe(data: UnsubscribeIn, session: DB):
    if not hmac.compare_digest(data.token, unsubscribe_token(data.id)):
        raise ValidationFailed("This unsubscribe link is invalid.", code="invalid_token")
    sub = await session.get(NewsletterSubscriber, data.id)
    if sub is not None and sub.status != "unsubscribed":
        sub.status = "unsubscribed"
        sub.unsubscribed_at = datetime.now(UTC)
        sub.confirm_token_hash = None
        await session.commit()
    return {"status": "unsubscribed"}


@admin_router.get("", summary="Subscribers and their consent status")
async def list_subscribers(
    _: CmsManage,
    session: DB,
    params: PageParams = Depends(),
    status: str | None = Query(default=None, description="pending | confirmed | unsubscribed"),
    q: str | None = Query(default=None, max_length=120),
):
    stmt = select(NewsletterSubscriber)
    if status:
        stmt = stmt.where(NewsletterSubscriber.status == status)
    if q:
        stmt = stmt.where(NewsletterSubscriber.email.ilike(f"%{q}%"))
    rows, total = await paginate(session, stmt.order_by(NewsletterSubscriber.created_at.desc()), params)
    counts = dict(
        (
            await session.execute(
                select(NewsletterSubscriber.status, func.count()).group_by(NewsletterSubscriber.status)
            )
        ).all()
    )
    return {
        "items": [
            {
                "id": s.id,
                "email": s.email,
                "status": s.status,
                "source": s.source,
                "created_at": s.created_at,
                "confirmed_at": s.confirmed_at,
                "unsubscribed_at": s.unsubscribed_at,
            }
            for s in rows
        ],
        "counts": {k: counts.get(k, 0) for k in ("pending", "confirmed", "unsubscribed")},
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@on("newsletter.confirmation_requested")
async def send_confirmation(session: AsyncSession, event: OutboxEvent) -> None:
    sub = await session.get(NewsletterSubscriber, uuid.UUID(str(event.aggregate_id)))
    if sub is None or sub.status != "pending":
        return
    token = decrypt_str(bytes.fromhex(event.payload["token_enc"]))
    await deliver_email(
        session,
        user_id=None,
        to=sub.email,
        template="newsletter_confirm",
        subject="Please confirm your YAQUT newsletter subscription",
        title="Confirm your subscription",
        paragraphs=[
            "Someone, hopefully you, asked to receive occasional emails from YAQUT about new calligraphy.",
            "Confirm below to start receiving them. If this wasn't you, ignore this email: "
            "nothing will be sent.",
        ],
        cta=("Confirm subscription", f"{SITE}/newsletter/confirm?token={token}"),
    )
