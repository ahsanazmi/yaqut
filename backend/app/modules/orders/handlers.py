"""Order event notifications (email + in-app). Handlers are idempotent per delivery attempt."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.events.bus import on
from app.modules.identity.models import User
from app.modules.notifications.service import deliver_email, notify
from app.modules.orders.models import Order, SellerOrder
from app.modules.platform.models import OutboxEvent
from app.modules.sellers.models import SellerProfile

SITE = settings.public_site_url.rstrip("/")


def _rupees(paise: int) -> str:
    return f"₹{paise / 100:,.2f}".replace(".00", "")


@on("order.placed")
async def order_placed(session: AsyncSession, event: OutboxEvent) -> None:
    order = await session.get(Order, uuid.UUID(event.payload["order_id"]))
    if order is None:
        return
    user = await session.get(User, order.customer_id)
    link = f"/account/orders/{order.order_number}"
    lines = [f"{i.quantity} × {i.product_title}" for i in order.items]
    parcels = len(order.seller_orders)
    notify(
        session,
        order.customer_id,
        "order.placed",
        f"Order {order.order_number} placed",
        f"{len(lines)} item(s) · {_rupees(order.total_paise)}",
        link,
    )
    if user:
        await deliver_email(
            session,
            user_id=user.id,
            to=order.contact_email,
            template="order_placed",
            subject=f"Order {order.order_number} confirmed",
            title="JazakAllah khair, your order is confirmed",
            paragraphs=[
                f"Order {order.order_number} · total {_rupees(order.total_paise)}"
                + (" · cash on delivery" if order.payment_method == "cod" else " · paid online"),
                *lines,
                (
                    f"Your pieces come from {parcels} artists and will arrive in separate parcels."
                    if parcels > 1
                    else "The artist will confirm your order shortly."
                ),
            ],
            cta=("View your order", f"{SITE}{link}"),
        )


@on("seller_order.placed")
async def seller_order_placed(session: AsyncSession, event: OutboxEvent) -> None:
    so = await session.get(SellerOrder, uuid.UUID(event.payload["seller_order_id"]))
    if so is None:
        return
    seller = await session.get(SellerProfile, so.seller_id)
    user = await session.get(User, seller.user_id) if seller else None
    if user is None:
        return
    link = f"/seller/orders/{so.id}"
    notify(
        session,
        user.id,
        "seller_order.placed",
        f"New order {so.sub_order_number}",
        f"{sum(i.quantity for i in so.items)} item(s) · {_rupees(so.total_paise)}",
        link,
    )
    await deliver_email(
        session,
        user_id=user.id,
        to=user.email,
        template="seller_order_placed",
        subject=f"New order {so.sub_order_number}",
        title="You have a new order",
        paragraphs=[
            *[
                f"{i.quantity} × {i.product_title}" + (f" ({i.variant_title})" if i.variant_title else "")
                for i in so.items
            ],
            "Please accept or decline it from your seller centre.",
        ],
        cta=("Open order", f"{SITE}{link}"),
    )


@on("order.cancelled")
async def order_cancelled(session: AsyncSession, event: OutboxEvent) -> None:
    order = await session.get(Order, uuid.UUID(event.payload["order_id"]))
    if order is None:
        return
    notify(
        session,
        order.customer_id,
        "order.cancelled",
        f"Order {order.order_number} cancelled",
        event.payload.get("reason") or "",
        f"/account/orders/{order.order_number}",
    )


async def _customer_of(session: AsyncSession, so: SellerOrder) -> tuple[Order | None, User | None]:
    order = await session.get(Order, so.order_id)
    user = await session.get(User, order.customer_id) if order else None
    return order, user


@on("seller_order.shipped")
async def seller_order_shipped(session: AsyncSession, event: OutboxEvent) -> None:
    from sqlalchemy import select

    from app.modules.shipping.models import Shipment

    so = await session.get(SellerOrder, uuid.UUID(event.payload["seller_order_id"]))
    if so is None:
        return
    order, user = await _customer_of(session, so)
    if not order or not user:
        return
    shipment = await session.scalar(
        select(Shipment).where(Shipment.seller_order_id == so.id).order_by(Shipment.created_at.desc())
    )
    link = f"/account/orders/{order.order_number}"
    notify(
        session,
        user.id,
        "order.shipped",
        f"Your parcel from {so.store_name} is on its way",
        f"{shipment.carrier} {shipment.tracking_number}" if shipment else "",
        link,
    )
    tracking = shipment.tracking_url if shipment and shipment.tracking_url else f"{SITE}{link}"
    await deliver_email(
        session,
        user_id=user.id,
        to=order.contact_email,
        template="order_shipped",
        subject=f"Shipped: {so.sub_order_number}",
        title="Your parcel is on its way",
        paragraphs=[
            f"{so.store_name} has shipped part of order {order.order_number}.",
            *(
                [f"Courier: {shipment.carrier} · tracking number {shipment.tracking_number}"]
                if shipment
                else []
            ),
        ],
        cta=("Track parcel", tracking),
    )


@on("seller_order.delivered")
async def seller_order_delivered(session: AsyncSession, event: OutboxEvent) -> None:
    so = await session.get(SellerOrder, uuid.UUID(event.payload["seller_order_id"]))
    if so is None:
        return
    order, user = await _customer_of(session, so)
    if order and user:
        notify(
            session,
            user.id,
            "order.delivered",
            f"Delivered: parcel from {so.store_name}",
            "We hope you love it. You can review it from your order page.",
            f"/account/orders/{order.order_number}",
        )


async def _parcel_cancelled(session: AsyncSession, event: OutboxEvent, verb: str) -> None:
    so = await session.get(SellerOrder, uuid.UUID(event.payload["seller_order_id"]))
    if so is None:
        return
    order, user = await _customer_of(session, so)
    if not order or not user:
        return
    reason = event.payload.get("reason") or ""
    refund_line = (
        f"A refund of {_rupees(so.refunded_paise)} has been issued to your original payment method; "
        "banks usually take 5–7 working days."
        if so.refunded_paise
        else "You have not been charged for this parcel."
    )
    link = f"/account/orders/{order.order_number}"
    notify(session, user.id, f"order.parcel_{verb}", f"Parcel {so.sub_order_number} {verb}", reason, link)
    await deliver_email(
        session,
        user_id=user.id,
        to=order.contact_email,
        template=f"parcel_{verb}",
        subject=f"Parcel {so.sub_order_number} {verb}",
        title=f"Part of your order was {verb}",
        paragraphs=[f"{so.store_name}: {reason}" if reason else so.store_name, refund_line],
        cta=("View order", f"{SITE}{link}"),
    )


@on("seller_order.rejected")
async def seller_order_rejected(session: AsyncSession, event: OutboxEvent) -> None:
    await _parcel_cancelled(session, event, "declined")


@on("seller_order.cancelled")
async def seller_order_cancelled(session: AsyncSession, event: OutboxEvent) -> None:
    await _parcel_cancelled(session, event, "cancelled")


@on("return.requested")
async def return_requested(session: AsyncSession, event: OutboxEvent) -> None:
    so = await session.get(SellerOrder, uuid.UUID(event.payload["seller_order_id"]))
    seller = await session.get(SellerProfile, so.seller_id) if so else None
    if seller:
        notify(
            session,
            seller.user_id,
            "return.requested",
            f"Return requested on {so.sub_order_number}",
            "Please review it within 48 hours.",
            "/seller/returns",
        )


async def _return_update(session: AsyncSession, event: OutboxEvent, title: str, body: str) -> None:
    from app.modules.orders.models import ReturnRequest

    rr = await session.get(ReturnRequest, uuid.UUID(event.payload["return_id"]))
    if rr:
        notify(session, rr.customer_id, event.event_type, title, body, "/account/returns")


@on("return.approved")
async def return_approved(session: AsyncSession, event: OutboxEvent) -> None:
    await _return_update(session, event, "Return approved", "Please send the item back to the artist.")


@on("return.rejected")
async def return_rejected(session: AsyncSession, event: OutboxEvent) -> None:
    await _return_update(session, event, "Return declined", "The artist left a note on your return request.")


@on("return.refunded")
async def return_refunded(session: AsyncSession, event: OutboxEvent) -> None:
    await _return_update(session, event, "Return refunded", "Your refund has been issued.")


@on("payout.paid")
async def payout_paid(session: AsyncSession, event: OutboxEvent) -> None:
    from app.modules.ledger.models import Payout

    payout = await session.get(Payout, uuid.UUID(event.payload["payout_id"]))
    seller = await session.get(SellerProfile, payout.seller_id) if payout else None
    user = await session.get(User, seller.user_id) if seller else None
    if not user:
        return
    notify(
        session,
        user.id,
        "payout.paid",
        f"Payout {payout.payout_number} sent",
        f"{_rupees(payout.amount_paise)} · UTR {payout.utr}",
        "/seller/finance",
    )
    await deliver_email(
        session,
        user_id=user.id,
        to=user.email,
        template="payout_paid",
        subject=f"Payout {payout.payout_number}: {_rupees(payout.amount_paise)} sent",
        title="Your payout is on its way",
        paragraphs=[
            f"We've transferred {_rupees(payout.amount_paise)} to your bank account ending "
            f"{(payout.account_snapshot or {}).get('last4', '')}.",
            f"Bank reference (UTR): {payout.utr}",
        ],
        cta=("View earnings", f"{SITE}/seller/finance"),
    )
