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
