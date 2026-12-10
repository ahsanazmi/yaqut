"""Seller fulfilment and returns: the seller-order state machine and its side effects.

Every transition is validated against TRANSITIONS, recorded in order_status_history, and keeps
the parent order status, stock, refunds and the seller ledger consistent in one transaction.
Refunds are recorded here as pending rows; callers execute them after commit.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import Conflict, ValidationFailed
from app.modules.identity.models import User
from app.modules.inventory import service as inventory
from app.modules.ledger import service as ledger
from app.modules.orders.models import Order, OrderItem, ReturnRequest, SellerOrder
from app.modules.orders.service import refresh_order_status, set_seller_order_status
from app.modules.payments.models import Payment, Refund
from app.modules.payments.service import create_refund
from app.modules.platform.service import emit, get_setting
from app.modules.shipping.models import Shipment
from app.modules.shipping.providers import ShipmentRequest, get_provider

# from_status -> {to_status: roles allowed}
TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "awaiting_acceptance": {
        "accepted": {"seller", "admin"},
        "rejected": {"seller", "admin"},
        "cancelled": {"customer", "admin", "system"},
    },
    "accepted": {
        "ready_to_ship": {"seller", "admin"},
        "shipped": {"seller", "admin"},
        "cancelled": {"seller", "admin"},
    },
    "processing": {
        "ready_to_ship": {"seller", "admin"},
        "shipped": {"seller", "admin"},
        "cancelled": {"seller", "admin"},
    },
    "ready_to_ship": {"shipped": {"seller", "admin"}, "cancelled": {"seller", "admin"}},
    "shipped": {"delivered": {"seller", "admin"}},
}

OPEN_RETURN_STATUSES = ("requested", "approved", "received")


def _now() -> datetime:
    return datetime.now(UTC)


def check_transition(so: SellerOrder, to_status: str, role: str) -> None:
    allowed = TRANSITIONS.get(so.status, {}).get(to_status)
    if not allowed or role not in allowed:
        raise Conflict(
            f"Cannot change this order from “{so.status.replace('_', ' ')}” "
            f"to “{to_status.replace('_', ' ')}”",
            code="invalid_transition",
        )


async def lock_seller_order(session: AsyncSession, so_id: uuid.UUID) -> SellerOrder:
    so = await session.scalar(select(SellerOrder).where(SellerOrder.id == so_id).with_for_update())
    if so is None:
        from app.core.errors import NotFound

        raise NotFound("Order not found")
    return so


async def _order(session: AsyncSession, so: SellerOrder) -> Order:
    return await session.scalar(select(Order).where(Order.id == so.order_id).with_for_update())


async def _captured_payment(session: AsyncSession, order: Order) -> Payment | None:
    return await session.scalar(
        select(Payment)
        .where(
            Payment.order_id == order.id, Payment.status.in_(("captured", "partially_refunded", "refunded"))
        )
        .with_for_update()
    )


# ---------------------------------------------------------------- forward flow


async def accept(
    session: AsyncSession, so: SellerOrder, actor: User, role: str = "seller", note: str | None = None
):
    check_transition(so, "accepted", role)
    set_seller_order_status(session, so, "accepted", actor=actor, actor_role=role, note=note)
    so.accepted_at = _now()
    if note:
        so.seller_note = note
    order = await _order(session, so)
    refresh_order_status(session, order)
    emit(session, "seller_order.accepted", "seller_order", so.id, seller_order_id=so.id, order_id=order.id)


async def mark_ready(session: AsyncSession, so: SellerOrder, actor: User, role: str = "seller"):
    check_transition(so, "ready_to_ship", role)
    set_seller_order_status(session, so, "ready_to_ship", actor=actor, actor_role=role)
    refresh_order_status(session, await _order(session, so))


async def ship(
    session: AsyncSession,
    so: SellerOrder,
    actor: User,
    *,
    carrier: str,
    tracking_number: str,
    tracking_url: str | None,
    weight_grams: int | None,
    provider: str = "manual",
    role: str = "seller",
) -> Shipment:
    check_transition(so, "shipped", role)
    booking = await get_provider(provider).book(
        ShipmentRequest(carrier.strip(), tracking_number.strip(), tracking_url, weight_grams)
    )
    now = _now()
    shipment = Shipment(
        seller_order_id=so.id,
        direction="forward",
        provider=provider,
        carrier=booking.carrier,
        tracking_number=booking.tracking_number,
        tracking_url=booking.tracking_url,
        status="in_transit",
        weight_grams=weight_grams,
        shipped_at=now,
        events=[{"at": now.isoformat(), "status": "in_transit", "note": f"Shipped via {booking.carrier}"}],
        created_by=actor.id,
    )
    session.add(shipment)
    set_seller_order_status(
        session,
        so,
        "shipped",
        actor=actor,
        actor_role=role,
        note=f"{booking.carrier} {booking.tracking_number}",
    )
    so.shipped_at = now
    order = await _order(session, so)
    refresh_order_status(session, order)
    emit(session, "seller_order.shipped", "seller_order", so.id, seller_order_id=so.id, order_id=order.id)
    return shipment


async def mark_delivered(session: AsyncSession, so: SellerOrder, actor: User | None, role: str = "seller"):
    check_transition(so, "delivered", role)
    now = _now()
    set_seller_order_status(session, so, "delivered", actor=actor, actor_role=role)
    so.delivered_at = now
    shipment = await session.scalar(
        select(Shipment)
        .where(Shipment.seller_order_id == so.id, Shipment.direction == "forward")
        .order_by(Shipment.created_at.desc())
    )
    if shipment:
        shipment.status = "delivered"
        shipment.delivered_at = now
        shipment.events = [*shipment.events, {"at": now.isoformat(), "status": "delivered", "note": None}]
    order = await _order(session, so)
    if order.payment_method == "cod":
        # Cash collected by the courier for this parcel: the seller's sale is now earned.
        await ledger.mark_accrued(session, so)
        live = [s for s in order.seller_orders if s.status not in ("cancelled", "rejected")]
        if all(s.status in ("delivered", "return_requested", "returned", "refunded") for s in live):
            order.payment_status = "cod_collected"
    refresh_order_status(session, order)
    emit(session, "seller_order.delivered", "seller_order", so.id, seller_order_id=so.id, order_id=order.id)


async def cancel(
    session: AsyncSession,
    so: SellerOrder,
    actor: User | None,
    *,
    role: str,
    reason: str,
    to_status: str = "cancelled",
) -> Refund | None:
    """Cancel/reject a seller order before shipping: restock, refund its share, reverse ledger."""
    check_transition(so, to_status, role)
    now = _now()
    set_seller_order_status(session, so, to_status, actor=actor, actor_role=role, note=reason)
    so.cancelled_at = now
    so.cancel_reason = reason[:255]
    for item in so.items:
        if item.status == "active" and item.variant_id:
            await inventory.restock(
                session,
                item.variant_id,
                item.quantity,
                reference_type="seller_order_cancel",
                reference_id=str(so.id),
            )
        item.status = "cancelled"
    await ledger.reverse_seller_order(session, so, actor_id=actor.id if actor else None)

    order = await _order(session, so)
    refund = None
    if order.payment_method == "razorpay":
        payment = await _captured_payment(session, order)
        amount = so.total_paise - so.refunded_paise
        if payment is not None and amount > 0:
            refund = await create_refund(
                session,
                order=order,
                payment=payment,
                amount=min(amount, payment.amount_paise - payment.refunded_paise),
                reason=f"{so.sub_order_number} {to_status}: {reason}"[:255],
                key=f"so-cancel-{so.id}",
                seller_order=so,
                actor=actor,
            )
    refresh_order_status(session, order)
    if order.status == "cancelled":
        order.cancelled_at = now
        order.cancel_reason = reason[:255]
    emit(
        session,
        f"seller_order.{to_status}",
        "seller_order",
        so.id,
        seller_order_id=so.id,
        order_id=order.id,
        reason=reason,
    )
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
    so = next(s for s in order.seller_orders if s.id == item.seller_order_id)
    if so.status not in ("delivered", "return_requested", "returned") or so.delivered_at is None:
        raise ValidationFailed("Returns can be requested after delivery", code="not_delivered")
    window = await return_window_days(session)
    if _now() > so.delivered_at + timedelta(days=window):
        raise ValidationFailed(
            f"The {window}-day return window for this item has closed", code="return_window_closed"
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
        raise ValidationFailed("Please describe the problem so the artist can help", code="details_required")
    rr = ReturnRequest(
        order_id=order.id,
        seller_order_id=so.id,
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
    emit(session, "return.requested", "return_request", rr.id, return_id=rr.id, seller_order_id=so.id)
    return rr


async def decide_return(
    session: AsyncSession, rr: ReturnRequest, actor: User, *, approve: bool, note: str | None
):
    if rr.status != "requested":
        raise Conflict("This return has already been handled", code="invalid_transition")
    rr.status = "approved" if approve else "rejected"
    rr.seller_note = (note or "").strip()[:500] or None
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
    """Seller confirms the parcel came back: restock (optional), refund, debit the seller."""
    if rr.status != "approved":
        raise Conflict("Approve the return before marking it received", code="invalid_transition")
    so = await lock_seller_order(session, rr.seller_order_id)
    order = await session.scalar(select(Order).where(Order.id == rr.order_id).with_for_update())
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
        seller_order=so,
        actor=actor,
    )
    rr.refund_id = refund.id
    rr.status = "refunded"
    await ledger.reverse_return(session, so, item, rr.quantity, rr.id, actor_id=actor.id)
    fully = await session.scalar(
        select(func.coalesce(func.sum(ReturnRequest.quantity), 0)).where(
            ReturnRequest.order_item_id == item.id, ReturnRequest.status == "refunded"
        )
    )
    item.status = "refunded" if int(fully or 0) >= item.quantity else "active"
    if all(i.status in ("refunded", "cancelled") for i in so.items):
        set_seller_order_status(
            session, so, "refunded", actor=actor, actor_role="seller", note="All items returned"
        )
    refresh_order_status(session, order)
    emit(session, "return.refunded", "return_request", rr.id, return_id=rr.id, refund_id=refund.id)
    return refund


# ---------------------------------------------------------------- scheduled jobs


async def auto_cancel_unaccepted(session_factory: async_sessionmaker, limit: int = 100) -> list[uuid.UUID]:
    """Cancel paid sub-orders a seller never accepted. Returns refund ids to execute."""
    async with session_factory() as session:
        hours = int((await get_setting(session, "orders")).get("auto_cancel_unaccepted_hours", 72))
        cutoff = _now() - timedelta(hours=hours)
        ids = (
            await session.scalars(
                select(SellerOrder.id)
                .join(Order, Order.id == SellerOrder.order_id)
                .where(SellerOrder.status == "awaiting_acceptance", Order.placed_at < cutoff)
                .limit(limit)
            )
        ).all()
    refunds: list[uuid.UUID] = []
    for so_id in ids:
        async with session_factory() as session:
            so = await lock_seller_order(session, so_id)
            if so.status != "awaiting_acceptance":
                continue
            refund = await cancel(
                session, so, None, role="system", reason=f"Not accepted by the seller within {hours} hours"
            )
            await session.commit()
            if refund:
                refunds.append(refund.id)
    return refunds


async def release_matured_funds(session_factory: async_sessionmaker, limit: int = 200) -> int:
    """Move earnings to `available` once the return window has passed with no open returns."""
    async with session_factory() as session:
        days = await return_window_days(session)
        cutoff = _now() - timedelta(days=days)
        open_returns = (
            select(ReturnRequest.id)
            .where(
                ReturnRequest.seller_order_id == SellerOrder.id,
                ReturnRequest.status.in_(OPEN_RETURN_STATUSES),
            )
            .exists()
        )
        ids = (
            await session.scalars(
                select(SellerOrder.id)
                .where(
                    SellerOrder.delivered_at < cutoff,
                    SellerOrder.ledger_accrued_at.is_not(None),
                    SellerOrder.funds_released_at.is_(None),
                    ~open_returns,
                )
                .limit(limit)
            )
        ).all()
    released = 0
    for so_id in ids:
        async with session_factory() as session:
            so = await lock_seller_order(session, so_id)
            await ledger.release_seller_order_funds(session, so)
            await session.commit()
            released += 1
    return released
