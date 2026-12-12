"""Customer support messaging.

A customer opens a thread with YAQUT, optionally about a product or one of their orders.
Staff with order permissions read and reply as "YAQUT"; the customer never sees which staff
member answered. Staff can close a thread; a customer reply reopens it.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.deps import DB, CurrentUser, require_permission
from app.core.errors import NotFound, RateLimited
from app.core.pagination import PageParams, paginate
from app.modules.catalog.models import Product
from app.modules.identity.models import User
from app.modules.messaging.models import Conversation, Message
from app.modules.orders.models import Order
from app.modules.platform.service import emit

account_router = APIRouter(prefix="/account/messages", tags=["messages"])
admin_router = APIRouter(prefix="/admin/messages", tags=["admin: messages"])
SupportRead = Annotated[User, Depends(require_permission("orders:read"))]
SupportReply = Annotated[User, Depends(require_permission("orders:manage"))]

MAX_PER_HOUR = 30


class StartIn(BaseModel):
    product_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    subject: str | None = Field(default=None, max_length=160)
    body: str = Field(min_length=1, max_length=2000)


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


async def conversation_out(session, c: Conversation, viewer: str) -> dict:
    customer = await session.get(User, c.customer_id)
    product = await session.get(Product, c.product_id) if c.product_id else None
    order = await session.get(Order, c.order_id) if c.order_id else None
    out = {
        "id": c.id,
        "subject": c.subject,
        "status": c.status,
        "product": {"id": product.id, "title": product.title, "slug": product.slug} if product else None,
        "order": {"id": order.id, "order_number": order.order_number} if order else None,
        "unread": c.customer_unread if viewer == "customer" else c.staff_unread,
        "last_message_at": c.last_message_at,
        "last_message_preview": c.last_message_preview,
        "created_at": c.created_at,
    }
    if viewer == "staff":
        out["customer"] = (
            {"id": customer.id, "name": customer.full_name, "email": customer.email} if customer else None
        )
    return out


def message_out(m: Message) -> dict:
    return {"id": m.id, "sender_role": m.sender_role, "body": m.body, "created_at": m.created_at}


async def _thread(session, c: Conversation, viewer: str) -> dict:
    msgs = (
        await session.scalars(
            select(Message).where(Message.conversation_id == c.id).order_by(Message.created_at, Message.id)
        )
    ).all()
    return {**(await conversation_out(session, c, viewer)), "messages": [message_out(m) for m in msgs]}


async def post_message(session, c: Conversation, user: User, role: str, body: str) -> Message:
    recent = await session.scalar(
        select(func.count()).where(
            Message.sender_user_id == user.id, Message.created_at > datetime.now(UTC) - timedelta(hours=1)
        )
    )
    if role == "customer" and recent >= MAX_PER_HOUR:
        raise RateLimited("You are sending messages too quickly. Please wait a little.")
    text = body.strip()
    m = Message(conversation_id=c.id, sender_user_id=user.id, sender_role=role, body=text)
    session.add(m)
    first_unread = (c.staff_unread if role == "customer" else c.customer_unread) == 0
    if role == "customer":
        c.staff_unread += 1
        c.status = "open"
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


@account_router.post("", status_code=201, summary="Write to YAQUT (reuses an open thread on the same topic)")
async def start_conversation(data: StartIn, user: CurrentUser, session: DB):
    product = order = None
    if data.order_id:
        order = await session.get(Order, data.order_id)
        if order is None or order.customer_id != user.id:
            raise NotFound("Order not found")
    if data.product_id:
        product = await session.get(Product, data.product_id)
        if product is None or product.deleted_at is not None:
            raise NotFound("Product not found")
    stmt = select(Conversation).where(Conversation.customer_id == user.id, Conversation.status == "open")
    stmt = stmt.where(
        Conversation.product_id == data.product_id if data.product_id else Conversation.product_id.is_(None)
    )
    stmt = stmt.where(
        Conversation.order_id == data.order_id if data.order_id else Conversation.order_id.is_(None)
    )
    c = await session.scalar(stmt.order_by(Conversation.last_message_at.desc()).limit(1))
    if c is None:
        subject = data.subject or (
            f"Order {order.order_number}" if order else f"About {product.title}" if product else "Question"
        )
        c = Conversation(
            customer_id=user.id,
            product_id=data.product_id,
            order_id=data.order_id,
            subject=subject[:160],
            status="open",
            customer_unread=0,
            staff_unread=0,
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


# ---------------------------------------------------------------- staff


@admin_router.get("")
async def admin_conversations(
    _: SupportRead,
    session: DB,
    params: PageParams = Depends(),
    status: Literal["open", "closed"] | None = None,
    unread: bool = False,
    q: str | None = Query(default=None, max_length=120),
):
    stmt = select(Conversation).join(User, User.id == Conversation.customer_id)
    if status:
        stmt = stmt.where(Conversation.status == status)
    if unread:
        stmt = stmt.where(Conversation.staff_unread > 0)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(User.email.ilike(like), User.full_name.ilike(like), Conversation.subject.ilike(like))
        )
    rows, total = await paginate(session, stmt.order_by(Conversation.last_message_at.desc()), params)
    unread_total = await session.scalar(select(func.coalesce(func.sum(Conversation.staff_unread), 0)))
    return {
        "items": [await conversation_out(session, c, "staff") for c in rows],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "unread_total": int(unread_total or 0),
    }


async def _conv(session, conversation_id: uuid.UUID) -> Conversation:
    c = await session.get(Conversation, conversation_id)
    if c is None:
        raise NotFound("Conversation not found")
    return c


@admin_router.get("/{conversation_id}")
async def admin_thread(conversation_id: uuid.UUID, _: SupportRead, session: DB):
    c = await _conv(session, conversation_id)
    if c.staff_unread:
        c.staff_unread = 0
        await session.commit()
    return await _thread(session, c, "staff")


@admin_router.post("/{conversation_id}", status_code=201, summary="Reply as YAQUT")
async def reply_as_staff(conversation_id: uuid.UUID, data: MessageIn, user: SupportReply, session: DB):
    c = await _conv(session, conversation_id)
    c.staff_unread = 0
    await post_message(session, c, user, "staff", data.body)
    await session.commit()
    return await _thread(session, c, "staff")


@admin_router.post("/{conversation_id}/status")
async def set_status(
    conversation_id: uuid.UUID, status: Literal["open", "closed"], _: SupportReply, session: DB
):
    c = await _conv(session, conversation_id)
    c.status = status
    if status == "closed":
        c.staff_unread = 0
    await session.commit()
    return await _thread(session, c, "staff")
