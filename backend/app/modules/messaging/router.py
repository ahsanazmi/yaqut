"""Buyer–seller messaging.

A conversation is between one customer and one store, optionally about a product or a parcel.
Phone numbers and email addresses are masked in message text so deals stay on the platform
(where buyers are protected by payments, returns and reviews). Support staff can read
conversations to resolve disputes; they cannot post as either party.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select

from app.api.deps import DB, CurrentUser, require_permission
from app.core.errors import Forbidden, NotFound, RateLimited, ValidationFailed
from app.core.pagination import PageParams, paginate
from app.core.storage import public_url
from app.modules.catalog.models import Product
from app.modules.identity.models import User
from app.modules.messaging.models import Conversation, Message
from app.modules.orders.models import Order, SellerOrder
from app.modules.platform.service import emit
from app.modules.sellers.models import SellerProfile, SellerStore
from app.modules.sellers.router import ActiveSeller

account_router = APIRouter(prefix="/account/messages", tags=["messages"])
seller_router = APIRouter(prefix="/seller/messages", tags=["seller: messages"])
admin_router = APIRouter(prefix="/admin/messages", tags=["admin: messages"])
SupportStaff = Annotated[User, Depends(require_permission("orders:read"))]

MAX_PER_HOUR = 30
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9](?:[\s-]?\d){9}(?!\d)")
MASK = "[contact details hidden]"


def mask_contacts(text: str) -> tuple[str, bool]:
    masked = _PHONE.sub(MASK, _EMAIL.sub(MASK, text))
    return masked, masked != text


class StartIn(BaseModel):
    store_slug: str | None = None
    product_id: uuid.UUID | None = None
    seller_order_id: uuid.UUID | None = None
    subject: str | None = Field(default=None, max_length=160)
    body: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def target(self):
        if not (self.store_slug or self.product_id or self.seller_order_id):
            raise ValueError("Choose a store, product or order to message about")
        return self


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


async def _store(session, seller_id: uuid.UUID) -> SellerStore | None:
    return await session.scalar(select(SellerStore).where(SellerStore.seller_id == seller_id))


async def conversation_out(session, c: Conversation, viewer: str) -> dict:
    store = await _store(session, c.seller_id)
    customer = await session.get(User, c.customer_id)
    product = await session.get(Product, c.product_id) if c.product_id else None
    so = await session.get(SellerOrder, c.seller_order_id) if c.seller_order_id else None
    return {
        "id": c.id,
        "subject": c.subject,
        "status": c.status,
        "store": {"name": store.name, "slug": store.slug, "logo_url": public_url(store.logo_key)}
        if store
        else None,
        "customer_name": (customer.full_name or "Customer") if customer else "Customer",
        "product": {"id": product.id, "title": product.title, "slug": product.slug} if product else None,
        "sub_order_number": so.sub_order_number if so else None,
        "unread": c.customer_unread if viewer == "customer" else c.seller_unread if viewer == "seller" else 0,
        "last_message_at": c.last_message_at,
        "last_message_preview": c.last_message_preview,
        "created_at": c.created_at,
    }


def message_out(m: Message) -> dict:
    return {
        "id": m.id,
        "sender_role": m.sender_role,
        "body": m.body,
        "redacted": m.redacted,
        "created_at": m.created_at,
    }


async def _thread(session, c: Conversation, viewer: str) -> dict:
    msgs = (
        await session.scalars(
            select(Message).where(Message.conversation_id == c.id).order_by(Message.created_at, Message.id)
        )
    ).all()
    return {**(await conversation_out(session, c, viewer)), "messages": [message_out(m) for m in msgs]}


async def post_message(session, c: Conversation, user: User, role: str, body: str) -> Message:
    if c.status != "open":
        raise ValidationFailed("This conversation is closed")
    recent = await session.scalar(
        select(func.count()).where(
            Message.sender_user_id == user.id, Message.created_at > datetime.now(UTC) - timedelta(hours=1)
        )
    )
    if recent >= MAX_PER_HOUR:
        raise RateLimited("You are sending messages too quickly. Please wait a little.")
    text, redacted = mask_contacts(body.strip())
    m = Message(conversation_id=c.id, sender_user_id=user.id, sender_role=role, body=text, redacted=redacted)
    session.add(m)
    first_unread = (c.seller_unread if role == "customer" else c.customer_unread) == 0
    if role == "customer":
        c.seller_unread += 1
    else:
        c.customer_unread += 1
    c.last_message_at = datetime.now(UTC)
    c.last_message_preview = text[:160]
    await session.flush()
    emit(
        session,
        "message.sent",
        "conversation",
        c.id,
        conversation_id=c.id,
        message_id=m.id,
        sender_role=role,
        first_unread=first_unread,
    )
    return m


# ---------------------------------------------------------------- customer


@account_router.get("")
async def my_conversations(user: CurrentUser, session: DB, params: PageParams = Depends()):
    stmt = (
        select(Conversation)
        .where(Conversation.customer_id == user.id)
        .order_by(Conversation.last_message_at.desc())
    )
    rows, total = await paginate(session, stmt, params)
    unread = await session.scalar(
        select(func.coalesce(func.sum(Conversation.customer_unread), 0)).where(
            Conversation.customer_id == user.id
        )
    )
    return {
        "items": [await conversation_out(session, c, "customer") for c in rows],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "unread_total": int(unread or 0),
    }


@account_router.post(
    "", status_code=201, summary="Message a store (reuses an existing thread on the same topic)"
)
async def start_conversation(data: StartIn, user: CurrentUser, session: DB):
    product = so = None
    if data.seller_order_id:
        so = await session.get(SellerOrder, data.seller_order_id)
        owner = await session.scalar(select(Order.customer_id).where(Order.id == so.order_id)) if so else None
        if so is None or owner != user.id:
            raise NotFound("Order not found")
        seller_id = so.seller_id
    elif data.product_id:
        product = await session.get(Product, data.product_id)
        if product is None or product.status != "active":
            raise NotFound("Product not found")
        seller_id = product.seller_id
    else:
        store = await session.scalar(select(SellerStore).where(SellerStore.slug == data.store_slug))
        if store is None:
            raise NotFound("Store not found")
        seller_id = store.seller_id
    seller = await session.get(SellerProfile, seller_id)
    if seller is None or seller.status != "approved":
        raise NotFound("Store not found")
    if seller.user_id == user.id:
        raise Forbidden("You cannot message your own store")
    stmt = select(Conversation).where(
        Conversation.customer_id == user.id,
        Conversation.seller_id == seller_id,
        Conversation.status == "open",
    )
    stmt = stmt.where(
        Conversation.product_id == data.product_id if data.product_id else Conversation.product_id.is_(None)
    )
    stmt = stmt.where(
        Conversation.seller_order_id == data.seller_order_id
        if data.seller_order_id
        else Conversation.seller_order_id.is_(None)
    )
    c = await session.scalar(stmt.limit(1))
    if c is None:
        subject = data.subject or (
            f"Order {so.sub_order_number}"
            if so
            else f"About {product.title}"
            if product
            else "General enquiry"
        )
        c = Conversation(
            customer_id=user.id,
            seller_id=seller_id,
            product_id=data.product_id,
            seller_order_id=data.seller_order_id,
            subject=subject[:160],
            status="open",
            customer_unread=0,
            seller_unread=0,
        )
        session.add(c)
        await session.flush()
    await post_message(session, c, user, "customer", data.body)
    await session.commit()
    return await _thread(session, c, "customer")


async def _mine(session, user: User, conversation_id: uuid.UUID) -> Conversation:
    c = await session.get(Conversation, conversation_id)
    if c is None or c.customer_id != user.id:
        raise NotFound("Conversation not found")
    return c


@account_router.get("/{conversation_id}")
async def my_thread(conversation_id: uuid.UUID, user: CurrentUser, session: DB):
    c = await _mine(session, user, conversation_id)
    if c.customer_unread:
        c.customer_unread = 0
        await session.commit()
    return await _thread(session, c, "customer")


@account_router.post("/{conversation_id}", status_code=201)
async def reply_as_customer(conversation_id: uuid.UUID, data: MessageIn, user: CurrentUser, session: DB):
    c = await _mine(session, user, conversation_id)
    c.customer_unread = 0
    await post_message(session, c, user, "customer", data.body)
    await session.commit()
    return await _thread(session, c, "customer")


# ---------------------------------------------------------------- seller


@seller_router.get("")
async def seller_conversations(
    seller: ActiveSeller, session: DB, params: PageParams = Depends(), unread: bool = False
):
    stmt = select(Conversation).where(Conversation.seller_id == seller.id)
    if unread:
        stmt = stmt.where(Conversation.seller_unread > 0)
    rows, total = await paginate(session, stmt.order_by(Conversation.last_message_at.desc()), params)
    unread_total = await session.scalar(
        select(func.coalesce(func.sum(Conversation.seller_unread), 0)).where(
            Conversation.seller_id == seller.id
        )
    )
    return {
        "items": [await conversation_out(session, c, "seller") for c in rows],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "unread_total": int(unread_total or 0),
    }


async def _seller_conv(session, seller_id, conversation_id) -> Conversation:
    c = await session.get(Conversation, conversation_id)
    if c is None or c.seller_id != seller_id:
        raise NotFound("Conversation not found")
    return c


@seller_router.get("/{conversation_id}")
async def seller_thread(conversation_id: uuid.UUID, seller: ActiveSeller, session: DB):
    c = await _seller_conv(session, seller.id, conversation_id)
    if c.seller_unread:
        c.seller_unread = 0
        await session.commit()
    return await _thread(session, c, "seller")


@seller_router.post("/{conversation_id}", status_code=201)
async def reply_as_seller(
    conversation_id: uuid.UUID, data: MessageIn, seller: ActiveSeller, user: CurrentUser, session: DB
):
    c = await _seller_conv(session, seller.id, conversation_id)
    c.seller_unread = 0
    await post_message(session, c, user, "seller", data.body)
    await session.commit()
    return await _thread(session, c, "seller")


# ---------------------------------------------------------------- admin (support, read-only)


@admin_router.get("")
async def admin_conversations(
    _: SupportStaff,
    session: DB,
    params: PageParams = Depends(),
    q: str | None = Query(default=None, max_length=120),
):
    stmt = (
        select(Conversation)
        .join(User, User.id == Conversation.customer_id)
        .outerjoin(SellerStore, SellerStore.seller_id == Conversation.seller_id)
    )
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(User.email.ilike(like), SellerStore.name.ilike(like), Conversation.subject.ilike(like))
        )
    rows, total = await paginate(session, stmt.order_by(Conversation.last_message_at.desc()), params)
    return {
        "items": [await conversation_out(session, c, "admin") for c in rows],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@admin_router.get("/{conversation_id}")
async def admin_thread(conversation_id: uuid.UUID, _: SupportStaff, session: DB):
    c = await session.get(Conversation, conversation_id)
    if c is None:
        raise NotFound("Conversation not found")
    return await _thread(session, c, "admin")
