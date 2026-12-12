"""Order event notifications (email + in-app) for customers and the YAQUT team.

Handlers are idempotent per delivery attempt.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.money import rupees
from app.events.bus import on
from app.modules.identity.models import User
from app.modules.identity.service import staff_with_permission
from app.modules.notifications.service import deliver_email, notify
from app.modules.orders.models import Order, ReturnRequest
from app.modules.platform.models import OutboxEvent
from app.modules.shipping.models import Shipment

SITE = settings.public_site_url.rstrip("/")


def _link(order: Order) -> str:
    return f"/account/orders/{order.order_number}"


async def _order(session: AsyncSession, event: OutboxEvent) -> Order | None:
    return await session.get(Order, uuid.UUID(event.payload["order_id"]))


@on("order.placed")
async def order_placed(session: AsyncSession, event: OutboxEvent) -> None:
    """Fires once the order is confirmed (paid online, or COD accepted)."""
    order = await _order(session, event)
    if order is None:
        return
    user = await session.get(User, order.customer_id)
    lines = [
        f"{i.quantity} × {i.product_title}"
        + (f" ({i.variant_title})" if i.variant_title != "Default" else "")
        for i in order.items
    ]
    notify(
        session,
        order.customer_id,
        "order.placed",
        f"Order {order.order_number} confirmed",
        f"{sum(i.quantity for i in order.items)} item(s) · {rupees(order.total_paise)}",
        _link(order),
    )
    if user:
        await deliver_email(
            session,
            user_id=user.id,
            to=order.contact_email,
            template="order_placed",
            subject=f"Order {order.order_number} confirmed",
            title="Thank you, your order is confirmed",
            paragraphs=[
                f"Order {order.order_number} · total {rupees(order.total_paise)}"
                + (" · cash on delivery" if order.payment_method == "cod" else " · paid online"),
                *lines,
                "We'll email you as soon as it is packed and on its way.",
            ],
            cta=("View your order", f"{SITE}{_link(order)}"),
        )
    for staff in await staff_with_permission(session, "orders:manage"):
        notify(
            session,
            staff.id,
            "admin.order_placed",
            f"New order {order.order_number}",
            f"{len(order.items)} line(s) · {rupees(order.total_paise)} · {order.payment_method.upper()}",
            f"/admin/orders/{order.id}",
        )


@on("order.cancelled")
async def order_cancelled(session: AsyncSession, event: OutboxEvent) -> None:
    order = await _order(session, event)
    if order is None:
        return
    reason = event.payload.get("reason") or ""
    notify(
        session,
        order.customer_id,
        "order.cancelled",
        f"Order {order.order_number} cancelled",
        reason,
        _link(order),
    )
    if order.placed_at is None:
        return  # never confirmed (unpaid): no email needed
    refund_line = (
        f"A refund of {rupees(order.refunded_paise)} has been issued to your original payment method; "
        "banks usually take 5–7 working days."
        if order.refunded_paise
        else "You have not been charged for this order."
    )
    await deliver_email(
        session,
        user_id=order.customer_id,
        to=order.contact_email,
        template="order_cancelled",
        subject=f"Order {order.order_number} cancelled",
        title="Your order was cancelled",
        paragraphs=[p for p in (reason, refund_line) if p],
        cta=("View order", f"{SITE}{_link(order)}"),
    )


@on("order.shipped")
async def order_shipped(session: AsyncSession, event: OutboxEvent) -> None:
    order = await _order(session, event)
    if order is None:
        return
    shipment = await session.scalar(
        select(Shipment).where(Shipment.order_id == order.id).order_by(Shipment.created_at.desc())
    )
    notify(
        session,
        order.customer_id,
        "order.shipped",
        f"Order {order.order_number} is on its way",
        f"{shipment.carrier} {shipment.tracking_number}" if shipment else "",
        _link(order),
    )
    tracking = shipment.tracking_url if shipment and shipment.tracking_url else f"{SITE}{_link(order)}"
    await deliver_email(
        session,
        user_id=order.customer_id,
        to=order.contact_email,
        template="order_shipped",
        subject=f"Shipped: order {order.order_number}",
        title="Your order is on its way",
        paragraphs=[
            f"We've dispatched order {order.order_number}.",
            *(
                [f"Courier: {shipment.carrier} · tracking number {shipment.tracking_number}"]
                if shipment
                else []
            ),
        ],
        cta=("Track your parcel", tracking),
    )


@on("order.delivered")
async def order_delivered(session: AsyncSession, event: OutboxEvent) -> None:
    order = await _order(session, event)
    if order:
        notify(
            session,
            order.customer_id,
            "order.delivered",
            f"Delivered: order {order.order_number}",
            "We hope you love it. You can review your pieces from your order page.",
            _link(order),
        )


@on("return.requested")
async def return_requested(session: AsyncSession, event: OutboxEvent) -> None:
    rr = await session.get(ReturnRequest, uuid.UUID(event.payload["return_id"]))
    order = await session.get(Order, rr.order_id) if rr else None
    if not order:
        return
    for staff in await staff_with_permission(session, "orders:manage"):
        notify(
            session,
            staff.id,
            "admin.return_requested",
            f"Return requested on {order.order_number}",
            f"{rr.quantity} item(s) · {rr.reason.replace('_', ' ')}",
            "/admin/returns",
        )


async def _return_update(session: AsyncSession, event: OutboxEvent, title: str, body: str) -> None:
    rr = await session.get(ReturnRequest, uuid.UUID(event.payload["return_id"]))
    if rr:
        notify(session, rr.customer_id, event.event_type, title, rr.staff_note or body, "/account/returns")


@on("return.approved")
async def return_approved(session: AsyncSession, event: OutboxEvent) -> None:
    await _return_update(session, event, "Return approved", "We'll share how to send the item back.")


@on("return.rejected")
async def return_rejected(session: AsyncSession, event: OutboxEvent) -> None:
    await _return_update(session, event, "Return declined", "We left a note on your return request.")


@on("return.refunded")
async def return_refunded(session: AsyncSession, event: OutboxEvent) -> None:
    await _return_update(session, event, "Return refunded", "Your refund has been issued.")
