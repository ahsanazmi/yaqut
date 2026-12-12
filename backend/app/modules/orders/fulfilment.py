"""Order fulfilment and returns: the order state machine and its side effects.

YAQUT's own team fulfils every order. Each transition is validated against TRANSITIONS,
recorded in order_status_history, and keeps stock, refunds and payment status consistent in
one transaction. Refunds are recorded here as pending rows; callers execute them after commit.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.modules.catalog.models import Product
from app.modules.identity.models import User
from app.modules.inventory import service as inventory
from app.modules.orders.models import Order, OrderItem, ReturnRequest
from app.modules.orders.service import set_status
from app.modules.payments.models import Payment, Refund
from app.modules.payments.service import create_refund
from app.modules.platform.service import emit, get_setting
from app.modules.shipping.models import Shipment
from app.modules.shipping.providers import ShipmentRequest, get_provider

STAFF = "staff"
# from_status -> {to_status: roles allowed}
TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "confirmed": {
        "processing": {STAFF},
        "packed": {STAFF},
        "ready_for_dispatch": {STAFF},
        "shipped": {STAFF},
        "cancelled": {STAFF, "customer", "system"},
    },
    "processing": {
        "packed": {STAFF},
        "ready_for_dispatch": {STAFF},
        "shipped": {STAFF},
        "cancelled": {STAFF},
    },
    "packed": {"ready_for_dispatch": {STAFF}, "shipped": {STAFF}, "cancelled": {STAFF}},
    "ready_for_dispatch": {"shipped": {STAFF}, "cancelled": {STAFF}},
    "shipped": {"out_for_delivery": {STAFF, "system"}, "delivered": {STAFF, "system"}},
    "out_for_delivery": {"delivered": {STAFF, "system"}},
}
# Actions the admin UI offers, by target status.
ACTION_FOR_STATUS = {
    "processing": "start",
    "packed": "pack",
    "ready_for_dispatch": "ready",
    "shipped": "ship",
    "out_for_delivery": "out_for_delivery",
    "delivered": "deliver",
    "cancelled": "cancel",
}
DELIVERED_LIKE = ("delivered", "returned")
OPEN_RETURN_STATUSES = ("requested", "approved", "received")


def _now() -> datetime:
    return datetime.now(UTC)


def check_transition(order: Order, to_status: str, role: str) -> None:
    allowed = TRANSITIONS.get(order.status, {}).get(to_status)
    if not allowed or role not in allowed:
        raise Conflict(
            f"Cannot change this order from “{order.status.replace('_', ' ')}” "
            f"to “{to_status.replace('_', ' ')}”",
            code="invalid_transition",
        )


def allowed_actions(order: Order) -> list[str]:
    return [
        ACTION_FOR_STATUS[to]
        for to, roles in TRANSITIONS.get(order.status, {}).items()
        if STAFF in roles and to in ACTION_FOR_STATUS
    ]


async def lock_order(session: AsyncSession, order_id: uuid.UUID) -> Order:
    order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise NotFound("Order not found")
    return order


async def _captured_payment(session: AsyncSession, order: Order) -> Payment | None:
    return await session.scalar(
        select(Payment)
        .where(
            Payment.order_id == order.id, Payment.status.in_(("captured", "partially_refunded", "refunded"))
        )
        .with_for_update()
    )


# ---------------------------------------------------------------- forward flow


async def advance(
    session: AsyncSession, order: Order, to_status: str, actor: User, *, note: str | None = None
) -> None:
    """Move to processing / packed / ready_for_dispatch."""
    if to_status not in ("processing", "packed", "ready_for_dispatch"):
        raise ValidationFailed("Use the ship, deliver or cancel actions for that change")
    check_transition(order, to_status, STAFF)
    set_status(session, order, to_status, actor=actor, actor_role=STAFF, note=note)
    now = _now()
    if to_status == "processing":
        order.processing_at = now
    elif to_status == "packed":
        order.packed_at = now
    emit(session, f"order.{to_status}", "order", order.id, order_id=order.id)


async def ship(
    session: AsyncSession,
    order: Order,
    actor: User,
    *,
    carrier: str,
    tracking_number: str,
    tracking_url: str | None,
    weight_grams: int | None,
    provider: str = "manual",
) -> Shipment:
    check_transition(order, "shipped", STAFF)
    booking = await get_provider(provider).book(
        ShipmentRequest(carrier.strip(), tracking_number.strip(), tracking_url, weight_grams)
    )
    now = _now()
    shipment = Shipment(
        order_id=order.id,
        direction="forward",
        provider=provider,
        carrier=booking.carrier,
        tracking_number=booking.tracking_number,
        tracking_url=booking.tracking_url,
        status="in_transit",
        weight_grams=weight_grams,
        shipped_at=now,
        events=[{"at": now.isoformat(), "status": "in_transit", "note": f"Dispatched via {booking.carrier}"}],
        created_by=actor.id,
    )
    session.add(shipment)
    set_status(
        session,
        order,
        "shipped",
        actor=actor,
        actor_role=STAFF,
        note=f"{booking.carrier} {booking.tracking_number}",
    )
    order.shipped_at = now
    if order.packed_at is None:
        order.packed_at = now
    emit(session, "order.shipped", "order", order.id, order_id=order.id)
    return shipment


async def _forward_shipment(session: AsyncSession, order: Order) -> Shipment | None:
    return await session.scalar(
        select(Shipment)
        .where(Shipment.order_id == order.id, Shipment.direction == "forward")
        .order_by(Shipment.created_at.desc())
    )


async def mark_out_for_delivery(session: AsyncSession, order: Order, actor: User | None, role: str = STAFF):
    check_transition(order, "out_for_delivery", role)
    set_status(session, order, "out_for_delivery", actor=actor, actor_role=role)
    shipment = await _forward_shipment(session, order)
    if shipment:
        shipment.status = "out_for_delivery"
        shipment.events = [
            *shipment.events,
            {
                "at": _now().isoformat(),
                "status": "out_for_delivery",
                "note": "Recorded by YAQUT" if actor else None,
            },
        ]


async def mark_delivered(session: AsyncSession, order: Order, actor: User | None, role: str = STAFF):
    check_transition(order, "delivered", role)
    now = _now()
    set_status(session, order, "delivered", actor=actor, actor_role=role)
    order.delivered_at = now
    shipment = await _forward_shipment(session, order)
    if shipment:
        shipment.status = "delivered"
        shipment.delivered_at = now
        shipment.events = [
            *shipment.events,
            {"at": now.isoformat(), "status": "delivered", "note": "Recorded by YAQUT" if actor else None},
        ]
    if order.payment_method == "cod" and order.payment_status == "cod_pending":
        order.payment_status = "cod_collected"
    emit(session, "order.delivered", "order", order.id, order_id=order.id)


async def cancel(
    session: AsyncSession, order: Order, actor: User | None, *, role: str, reason: str
) -> Refund | None:
    """Cancel a paid/COD order before dispatch: restock and refund what was paid."""
    check_transition(order, "cancelled", role)
    now = _now()
    set_status(session, order, "cancelled", actor=actor, actor_role=role, note=reason)
    order.cancelled_at = now
    order.cancel_reason = reason[:255]
    for item in order.items:
        if item.status == "active" and item.variant_id:
            await inventory.restock(
                session,
                item.variant_id,
                item.quantity,
                reference_type="order_cancel",
                reference_id=str(order.id),
            )
        item.status = "cancelled"

    refund = None
    if order.payment_method == "razorpay":
        payment = await _captured_payment(session, order)
        amount = order.total_paise - order.refunded_paise
        if payment is not None and amount > 0:
            refund = await create_refund(
                session,
                order=order,
                payment=payment,
                amount=min(amount, payment.amount_paise - payment.refunded_paise),
                reason=f"{order.order_number} cancelled: {reason}"[:255],
                key=f"order-cancel-{order.id}",
                actor=actor,
            )
    emit(session, "order.cancelled", "order", order.id, order_id=order.id, reason=reason)
    return refund


# ---------------------------------------------------------------- returns


async def return_window_days(session: AsyncSession) -> int:
    return int((await get_setting(session, "orders")).get("return_window_days", 7))


async def returnable_quantity(session: AsyncSession, item: OrderItem) -> int:
    taken = await session.scalar(
        select(func.coalesce(func.sum(ReturnRequest.quantity), 0)).where(
            ReturnRequest.order_item_id == item.id, ReturnRequest.status.notin_(("rejected", "cancelled"))
        )
    )
    return item.quantity - int(taken or 0)


async def request_return(
    session: AsyncSession,
    *,
    customer: User,
    order: Order,
    item: OrderItem,
    quantity: int,
    reason: str,
    details: str | None,
) -> ReturnRequest:
    if order.status not in DELIVERED_LIKE or order.delivered_at is None:
        raise ValidationFailed("Returns can be requested after delivery", code="not_delivered")
    window = await return_window_days(session)
    if _now() > order.delivered_at + timedelta(days=window):
        raise ValidationFailed(
            f"The {window}-day return window for this order has closed", code="return_window_closed"
        )
    if item.product_id and reason not in ("damaged", "wrong_item"):
        returnable = await session.scalar(select(Product.is_returnable).where(Product.id == item.product_id))
        if returnable is False:
            raise ValidationFailed(
                "This piece can only be returned if it arrived damaged or was the wrong item",
                code="not_returnable",
            )
    available = await returnable_quantity(session, item)
    if quantity > available:
        raise ValidationFailed(
            "You've already requested a return for this item"
            if available <= 0
            else f"You can return up to {available}",
            code="return_quantity",
        )
    if reason in ("damaged", "wrong_item", "not_as_described") and not (details or "").strip():
        raise ValidationFailed("Please describe the problem so we can help", code="details_required")
    rr = ReturnRequest(
        order_id=order.id,
        order_item_id=item.id,
        customer_id=customer.id,
        quantity=quantity,
        reason=reason,
        details=(details or "").strip()[:2000] or None,
        status="requested",
        refund_amount_paise=item.net_paise * quantity // item.quantity,
    )
    session.add(rr)
    item.status = "return_requested"
    await session.flush()
    emit(session, "return.requested", "return_request", rr.id, return_id=rr.id, order_id=order.id)
    return rr


async def decide_return(
    session: AsyncSession, rr: ReturnRequest, actor: User, *, approve: bool, note: str | None
):
    if rr.status != "requested":
        raise Conflict("This return has already been handled", code="invalid_transition")
    rr.status = "approved" if approve else "rejected"
    rr.staff_note = (note or "").strip()[:500] or None
    rr.decided_at = _now()
    if not approve:
        item = await session.get(OrderItem, rr.order_item_id)
        if item and item.status == "return_requested":
            others = await session.scalar(
                select(func.count()).where(
                    ReturnRequest.order_item_id == item.id,
                    ReturnRequest.id != rr.id,
                    ReturnRequest.status.in_(OPEN_RETURN_STATUSES),
                )
            )
            item.status = "return_requested" if others else "active"
    emit(session, f"return.{rr.status}", "return_request", rr.id, return_id=rr.id)


async def receive_return(session: AsyncSession, rr: ReturnRequest, actor: User, *, restock: bool) -> Refund:
    """The parcel came back: restock only if it can be resold, then refund the customer."""
    if rr.status != "approved":
        raise Conflict("Approve the return before marking it received", code="invalid_transition")
    order = await lock_order(session, rr.order_id)
    item = await session.get(OrderItem, rr.order_item_id)
    rr.status = "received"
    rr.received_at = _now()
    rr.restock = restock
    if restock and item.variant_id:
        await inventory.restock(
            session, item.variant_id, rr.quantity, reference_type="return", reference_id=str(rr.id)
        )
    payment = await _captured_payment(session, order) if order.payment_method == "razorpay" else None
    amount = rr.refund_amount_paise
    if payment is not None:
        amount = min(amount, payment.amount_paise - payment.refunded_paise)
    refund = await create_refund(
        session,
        order=order,
        payment=payment,
        amount=amount,
        reason=f"Return of {rr.quantity} × {item.product_title}"[:255],
        key=f"return-{rr.id}",
        actor=actor,
    )
    rr.refund_id = refund.id
    rr.status = "refunded"
    fully = await session.scalar(
        select(func.coalesce(func.sum(ReturnRequest.quantity), 0)).where(
            ReturnRequest.order_item_id == item.id, ReturnRequest.status == "refunded"
        )
    )
    item.status = "refunded" if int(fully or 0) >= item.quantity else "active"
    await session.refresh(order, ["items"])
    if all(i.status in ("refunded", "cancelled") for i in order.items):
        set_status(session, order, "returned", actor=actor, actor_role=STAFF, note="All items returned")
    emit(session, "return.refunded", "return_request", rr.id, return_id=rr.id, refund_id=refund.id)
    return refund
