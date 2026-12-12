"""Admin order management: queues, fulfilment actions, returns and refunds.

YAQUT fulfils every order itself. Reading needs `orders:read`; changing an order needs
`orders:manage`; refunds outside the normal flows need `refunds:issue`.
"""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.deps import DB, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, paginate
from app.modules.admin.finance import refund_out
from app.modules.identity.models import User
from app.modules.orders import fulfilment
from app.modules.orders.models import IN_TRANSIT_STATUSES, Order, OrderItem, ReturnRequest
from app.modules.orders.router import order_out
from app.modules.orders.schemas import (
    AdvanceIn,
    InternalNoteIn,
    ReasonIn,
    ReceiveReturnIn,
    ReturnDecisionIn,
    ReturnOut,
    ShipIn,
    return_out,
)
from app.modules.payments import service as payments
from app.modules.payments.models import Payment, Refund
from app.modules.platform.service import audit
from app.modules.shipping.providers import KNOWN_CARRIERS

router = APIRouter(prefix="/admin/orders", tags=["admin: orders"])
returns_router = APIRouter(prefix="/admin/returns", tags=["admin: returns"])
OrdersRead = Annotated[User, Depends(require_permission("orders:read"))]
OrdersManage = Annotated[User, Depends(require_permission("orders:manage"))]
RefundsIssue = Annotated[User, Depends(require_permission("refunds:issue"))]

QUEUES = {
    "to_process": ("confirmed", "processing"),
    "to_dispatch": ("packed", "ready_for_dispatch"),
    "in_transit": IN_TRANSIT_STATUSES,
    "delivered": ("delivered",),
    "cancelled": ("cancelled",),
    "returned": ("returned",),
    "unpaid": ("pending_payment",),
}


@router.get("", summary="Search and filter orders")
async def list_orders(
    _: OrdersRead,
    session: DB,
    params: PageParams = Depends(),
    q: str | None = Query(default=None, max_length=120, description="Order number, customer email or SKU"),
    queue: str | None = Query(default=None, description=" | ".join(QUEUES)),
    status: str | None = None,
    payment_status: str | None = None,
    payment_method: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
):
    open_returns = (
        select(func.count())
        .where(ReturnRequest.order_id == Order.id, ReturnRequest.status.in_(fulfilment.OPEN_RETURN_STATUSES))
        .scalar_subquery()
    )
    stmt = select(Order, User.full_name, open_returns).join(User, User.id == Order.customer_id)
    if q:
        like = f"%{q.strip()}%"
        by_sku = select(OrderItem.order_id).where(OrderItem.sku.ilike(like))
        stmt = stmt.where(
            or_(Order.order_number.ilike(like), Order.contact_email.ilike(like), Order.id.in_(by_sku))
        )
    if queue in QUEUES:
        stmt = stmt.where(Order.status.in_(QUEUES[queue]))
    elif queue == "returns":
        stmt = stmt.where(open_returns > 0)
    if status:
        stmt = stmt.where(Order.status == status)
    if payment_status:
        stmt = stmt.where(Order.payment_status == payment_status)
    if payment_method:
        stmt = stmt.where(Order.payment_method == payment_method)
    if date_from:
        stmt = stmt.where(Order.created_at >= datetime.combine(date_from, time.min))
    if date_to:
        stmt = stmt.where(Order.created_at < datetime.combine(date_to + timedelta(days=1), time.min))
    # Oldest first for work queues (first in, first out); newest first otherwise.
    order_by = Order.placed_at.asc() if queue in ("to_process", "to_dispatch") else Order.created_at.desc()
    rows, total = await paginate(session, stmt.order_by(order_by), params, scalars=False)
    return {
        "items": [
            {
                "id": o.id,
                "order_number": o.order_number,
                "customer_name": name,
                "contact_email": o.contact_email,
                "city": (o.shipping_address or {}).get("city"),
                "status": o.status,
                "payment_method": o.payment_method,
                "payment_status": o.payment_status,
                "total_paise": o.total_paise,
                "refunded_paise": o.refunded_paise,
                "item_count": sum(i.quantity for i in o.items),
                "open_returns": n_returns or 0,
                "created_at": o.created_at,
                "placed_at": o.placed_at,
            }
            for o, name, n_returns in rows
        ],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@router.get("/counts", summary="Number of orders in each work queue")
async def queue_counts(_: OrdersRead, session: DB):
    counts = dict((await session.execute(select(Order.status, func.count()).group_by(Order.status))).all())
    open_returns = await session.scalar(
        select(func.count()).where(ReturnRequest.status.in_(fulfilment.OPEN_RETURN_STATUSES))
    )
    out = {k: sum(counts.get(s, 0) for s in v) for k, v in QUEUES.items()}
    out["returns"] = open_returns or 0
    return out


@router.get("/carriers", summary="Courier suggestions for the dispatch form")
async def carriers(_: OrdersRead):
    return sorted(KNOWN_CARRIERS)


async def _detail(session, order: Order) -> dict:
    base = await order_out(session, order, history=True)
    customer = await session.get(User, order.customer_id)
    pays = (
        await session.scalars(
            select(Payment).where(Payment.order_id == order.id).order_by(Payment.created_at)
        )
    ).all()
    refunds = (
        await session.scalars(select(Refund).where(Refund.order_id == order.id).order_by(Refund.created_at))
    ).all()
    return {
        **base.model_dump(),
        "internal_note": order.internal_note,
        "allowed_actions": fulfilment.allowed_actions(order),
        "customer": {
            "id": customer.id,
            "full_name": customer.full_name,
            "email": customer.email,
            "phone": order.contact_phone,
        },
        "payments": [
            {
                "id": p.id,
                "provider_order_id": p.provider_order_id,
                "provider_payment_id": p.provider_payment_id,
                "amount_paise": p.amount_paise,
                "status": p.status,
                "method": p.method,
                "refunded_paise": p.refunded_paise,
                "failure_reason": p.failure_reason,
                "captured_at": p.captured_at,
                "created_at": p.created_at,
            }
            for p in pays
        ],
        "refunds": [refund_out(r) for r in refunds],
    }


async def _order(session, order_id: uuid.UUID, *, lock: bool = False) -> Order:
    stmt = select(Order).where(Order.id == order_id)
    if lock:
        stmt = stmt.with_for_update()
    order = await session.scalar(stmt)
    if order is None:
        raise NotFound("Order not found")
    return order


@router.get("/{order_id}", summary="Full order detail")
async def get_order(order_id: uuid.UUID, _: OrdersRead, session: DB):
    return await _detail(session, await _order(session, order_id))


def _audit(session, user, action, order, request, **after):
    audit(
        session,
        actor=user,
        action=action,
        entity_type="order",
        entity_id=order.id,
        after=after or None,
        request=request,
    )


@router.post("/{order_id}/advance", summary="Move to processing, packed or ready for dispatch")
async def advance(order_id: uuid.UUID, data: AdvanceIn, user: OrdersManage, session: DB, request: Request):
    order = await _order(session, order_id, lock=True)
    await fulfilment.advance(session, order, data.status, user, note=data.note)
    _audit(session, user, f"order.{data.status}", order, request)
    await session.commit()
    return await _detail(session, order)


@router.post("/{order_id}/ship", summary="Record dispatch with courier and tracking number")
async def ship(order_id: uuid.UUID, data: ShipIn, user: OrdersManage, session: DB, request: Request):
    order = await _order(session, order_id, lock=True)
    await fulfilment.ship(
        session,
        order,
        user,
        carrier=data.carrier,
        tracking_number=data.tracking_number,
        tracking_url=data.tracking_url,
        weight_grams=data.weight_grams,
    )
    _audit(session, user, "order.ship", order, request, carrier=data.carrier, tracking=data.tracking_number)
    await session.commit()
    return await _detail(session, order)


@router.post("/{order_id}/out-for-delivery", summary="Record that the courier is out for delivery")
async def out_for_delivery(order_id: uuid.UUID, user: OrdersManage, session: DB, request: Request):
    order = await _order(session, order_id, lock=True)
    await fulfilment.mark_out_for_delivery(session, order, user)
    _audit(session, user, "order.out_for_delivery", order, request)
    await session.commit()
    return await _detail(session, order)


@router.post("/{order_id}/deliver", summary="Confirm delivery (e.g. courier proof of delivery)")
async def deliver(order_id: uuid.UUID, user: OrdersManage, session: DB, request: Request):
    order = await _order(session, order_id, lock=True)
    await fulfilment.mark_delivered(session, order, user)
    _audit(session, user, "order.deliver", order, request)
    await session.commit()
    return await _detail(session, order)


@router.post("/{order_id}/cancel", summary="Cancel before dispatch: restock and refund")
async def cancel(order_id: uuid.UUID, data: ReasonIn, user: OrdersManage, session: DB, request: Request):
    order = await _order(session, order_id, lock=True)
    refund = await fulfilment.cancel(session, order, user, role=fulfilment.STAFF, reason=data.reason)
    _audit(session, user, "order.cancel", order, request, reason=data.reason)
    await session.commit()
    if refund:
        await payments.execute_refund(session, refund.id)
        await session.commit()
    return await _detail(session, order)


@router.put("/{order_id}/note", summary="Internal staff note (never shown to the customer)")
async def internal_note(order_id: uuid.UUID, data: InternalNoteIn, _: OrdersManage, session: DB):
    order = await _order(session, order_id, lock=True)
    order.internal_note = (data.note or "").strip() or None
    await session.commit()
    return await _detail(session, order)


class RefundIn(BaseModel):
    amount_paise: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=255)
    idempotency_key: str = Field(min_length=8, max_length=100)


@router.post("/{order_id}/refunds", summary="Issue a partial or goodwill refund")
async def issue_refund(order_id: uuid.UUID, data: RefundIn, user: RefundsIssue, session: DB):
    order = await _order(session, order_id, lock=True)
    if order.payment_status in ("pending", "failed", "expired", "cod_pending"):
        raise ValidationFailed("Nothing has been paid on this order yet", code="not_paid")
    payment = None
    if order.payment_method == "razorpay":
        payment = await session.scalar(
            select(Payment)
            .where(Payment.order_id == order.id, Payment.status.in_(("captured", "partially_refunded")))
            .with_for_update()
        )
        if payment is None:
            raise ValidationFailed("No captured payment to refund", code="not_paid")
    elif data.amount_paise > order.total_paise - order.refunded_paise:
        raise ValidationFailed("Refund exceeds the amount paid", code="refund_exceeds_payment")
    refund = await payments.create_refund(
        session,
        order=order,
        payment=payment,
        amount=data.amount_paise,
        reason=data.reason,
        key=f"admin-{data.idempotency_key}",
        actor=user,
    )
    await session.commit()
    await payments.execute_refund(session, refund.id)
    await session.commit()
    return await _detail(session, order)


# ---------------------------------------------------------------- returns


@returns_router.get("", response_model=Page[ReturnOut], summary="Return requests")
async def list_returns(
    _: OrdersRead,
    session: DB,
    params: PageParams = Depends(),
    status: str | None = Query(default=None, description="open | requested | approved | refunded | rejected"),
):
    stmt = (
        select(ReturnRequest, OrderItem, Order.order_number)
        .join(OrderItem, OrderItem.id == ReturnRequest.order_item_id)
        .join(Order, Order.id == ReturnRequest.order_id)
    )
    if status == "open":
        stmt = stmt.where(ReturnRequest.status.in_(fulfilment.OPEN_RETURN_STATUSES))
    elif status:
        stmt = stmt.where(ReturnRequest.status == status)
    rows, total = await paginate(
        session, stmt.order_by(ReturnRequest.created_at.desc()), params, scalars=False
    )
    return Page(
        items=[return_out(r, i, num) for r, i, num in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


async def _return(session, return_id: uuid.UUID) -> ReturnRequest:
    rr = await session.scalar(select(ReturnRequest).where(ReturnRequest.id == return_id).with_for_update())
    if rr is None:
        raise NotFound("Return not found")
    return rr


@returns_router.post("/{return_id}/decision", response_model=ReturnOut, summary="Approve or decline a return")
async def decide_return(
    return_id: uuid.UUID, data: ReturnDecisionIn, user: OrdersManage, session: DB, request: Request
):
    rr = await _return(session, return_id)
    await fulfilment.decide_return(session, rr, user, approve=data.approve, note=data.note)
    audit(
        session,
        actor=user,
        action="return.approve" if data.approve else "return.reject",
        entity_type="return_request",
        entity_id=rr.id,
        after={"note": data.note},
        request=request,
    )
    await session.commit()
    return return_out(rr, await session.get(OrderItem, rr.order_item_id))


@returns_router.post("/{return_id}/receive", response_model=ReturnOut, summary="Item received back: refund")
async def receive_return(
    return_id: uuid.UUID, data: ReceiveReturnIn, user: OrdersManage, session: DB, request: Request
):
    """`restock` puts the item back into sellable stock; leave it false if it is damaged."""
    rr = await _return(session, return_id)
    refund = await fulfilment.receive_return(session, rr, user, restock=data.restock)
    audit(
        session,
        actor=user,
        action="return.receive",
        entity_type="return_request",
        entity_id=rr.id,
        after={"restock": data.restock},
        request=request,
    )
    await session.commit()
    await payments.execute_refund(session, refund.id)
    await session.commit()
    return return_out(rr, await session.get(OrderItem, rr.order_item_id))
