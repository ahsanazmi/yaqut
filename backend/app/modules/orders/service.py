"""Checkout quote, order placement and the order payment lifecycle.

Money rules (all integer paise):
- Prices are GST-inclusive; `tax_paise` is the GST contained in each line's net amount.
- Coupons are YAQUT-funded and allocated pro rata across eligible lines (exact to the paisa).
- Shipping is charged once per order from the configured rules (flat rate, free above a threshold)
  until a courier provider supplies live rates.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.money import included_tax
from app.modules.cart.models import Cart
from app.modules.cart.service import PricedLine, price_items
from app.modules.catalog.models import Product
from app.modules.customers.models import Address
from app.modules.identity.models import User
from app.modules.inventory import service as inventory
from app.modules.orders.models import Order, OrderItem, OrderStatusHistory
from app.modules.platform.service import emit, get_setting
from app.modules.promotions.models import CouponRedemption
from app.modules.promotions.service import CouponInvalid, CouponLine, CouponResult, apply_coupon

RESERVATION_SOURCE = "order_item"


# ---------------------------------------------------------------- quote


@dataclass
class QuoteLine:
    priced: PricedLine
    discount: int = 0
    tax: int = 0

    @property
    def net(self) -> int:
        return self.priced.line_total_paise - self.discount


@dataclass
class Quote:
    lines: list[QuoteLine]
    shipping: int = 0
    coupon: CouponResult | None = None
    coupon_code: str | None = None
    coupon_error: str | None = None
    cod_available: bool = False
    cod_reason: str | None = None
    issues: list[str] = field(default_factory=list)

    @property
    def subtotal(self) -> int:
        return sum(ql.priced.line_total_paise for ql in self.lines)

    @property
    def discount(self) -> int:
        return sum(ql.discount for ql in self.lines)

    @property
    def tax(self) -> int:
        return sum(ql.tax for ql in self.lines)

    @property
    def total(self) -> int:
        return self.subtotal - self.discount + self.shipping


async def build_quote(
    session: AsyncSession,
    user: User | None,
    priced: list[PricedLine],
    coupon_code: str | None,
    *,
    lock_coupon: bool = False,
    strict_coupon: bool = False,
) -> Quote:
    quote = Quote(lines=[QuoteLine(priced=p) for p in priced], coupon_code=coupon_code)
    quote.issues = [f"{p.product.title}: {msg}" for p in priced for msg in p.issues]

    if coupon_code and quote.lines:
        try:
            result = await apply_coupon(
                session,
                coupon_code,
                user.id if user else None,
                [CouponLine(ql.priced.product.category_id, ql.priced.line_total_paise) for ql in quote.lines],
                lock=lock_coupon,
            )
            quote.coupon = result
            quote.coupon_code = result.coupon.code
            for ql, share in zip(quote.lines, result.per_line, strict=True):
                ql.discount = share
        except CouponInvalid as exc:
            if strict_coupon:
                raise
            quote.coupon_error = exc.detail

    for ql in quote.lines:
        ql.tax = included_tax(ql.net, ql.priced.product.tax_rate_bps or 0)

    ship = await get_setting(session, "shipping")
    free_above = ship.get("free_shipping_above_paise")
    if quote.lines:
        flat = int(ship.get("default_flat_paise", 0))
        quote.shipping = 0 if free_above is not None and quote.subtotal >= int(free_above) else flat

    pay_cfg = await get_setting(session, "payments")
    cod_max = pay_cfg.get("cod_max_order_paise")
    if not (settings.cod_enabled and pay_cfg.get("cod_enabled", True)):
        quote.cod_reason = "Cash on delivery is not offered right now"
    elif cod_max is not None and quote.total > int(cod_max):
        quote.cod_reason = f"Cash on delivery is available on orders up to ₹{int(cod_max) / 100:,.0f}"
    else:
        quote.cod_available = True
    return quote


def quote_out(quote: Quote) -> dict:
    from app.modules.cart.service import line_out

    return {
        "items": [{**line_out(ql.priced), "discount_paise": ql.discount} for ql in quote.lines],
        "subtotal_paise": quote.subtotal,
        "discount_paise": quote.discount,
        "shipping_paise": quote.shipping,
        "tax_paise": quote.tax,
        "total_paise": quote.total,
        "coupon_code": quote.coupon_code if quote.coupon else None,
        "coupon_error": quote.coupon_error,
        "cod_available": quote.cod_available,
        "cod_reason": quote.cod_reason,
        "online_payment_available": settings.razorpay_enabled,
        "issues": quote.issues,
    }


# ---------------------------------------------------------------- history & status


def record_status(
    session: AsyncSession,
    order: Order | uuid.UUID,
    to_status: str,
    *,
    from_status: str | None = None,
    actor: User | None = None,
    actor_role: str = "system",
    note: str | None = None,
) -> None:
    session.add(
        OrderStatusHistory(
            order_id=order.id if isinstance(order, Order) else order,
            from_status=from_status,
            to_status=to_status,
            actor_user_id=actor.id if actor else None,
            actor_role=actor_role,
            note=note,
        )
    )


def set_status(
    session: AsyncSession,
    order: Order,
    to_status: str,
    *,
    actor: User | None = None,
    actor_role: str = "system",
    note: str | None = None,
) -> None:
    if order.status == to_status:
        return
    prev = order.status
    order.status = to_status
    record_status(session, order, to_status, from_status=prev, actor=actor, actor_role=actor_role, note=note)


# ---------------------------------------------------------------- placing orders


async def _next_order_number(session: AsyncSession) -> str:
    n = await session.scalar(text("SELECT nextval('order_number_seq')"))
    return f"YQ-{datetime.now(UTC).year}-{n:06d}"


async def find_by_idempotency_key(session: AsyncSession, user: User, key: str) -> Order | None:
    return await session.scalar(
        select(Order).where(Order.customer_id == user.id, Order.idempotency_key == key)
    )


async def place_order(
    session: AsyncSession,
    *,
    user: User,
    cart: Cart,
    address: Address,
    payment_method: str,
    note: str | None,
    idempotency_key: str,
) -> Order:
    """Create the order and its items and reserve stock. Caller commits."""
    priced = await price_items(session, list(cart.items))
    if not priced:
        raise ValidationFailed("Your cart is empty", code="cart_empty")
    quote = await build_quote(session, user, priced, cart.coupon_code, lock_coupon=True, strict_coupon=True)
    if quote.issues:
        raise Conflict(
            "Some items in your cart need attention before checkout",
            code="cart_has_issues",
            extra={"issues": quote.issues},
        )
    if payment_method == "cod" and not quote.cod_available:
        raise ValidationFailed(
            quote.cod_reason or "Cash on delivery is not available", code="cod_unavailable"
        )
    if payment_method == "razorpay" and not settings.razorpay_enabled:
        raise ValidationFailed("Online payment is not available right now", code="online_payment_unavailable")

    number = await _next_order_number(session)
    snapshot = address.snapshot()
    order = Order(
        order_number=number,
        customer_id=user.id,
        payment_method=payment_method,
        payment_status="pending",
        status="pending_payment",
        subtotal_paise=quote.subtotal,
        discount_paise=quote.discount,
        shipping_paise=quote.shipping,
        tax_paise=quote.tax,
        total_paise=quote.total,
        coupon_id=quote.coupon.coupon.id if quote.coupon else None,
        coupon_code=quote.coupon.coupon.code if quote.coupon else None,
        shipping_address=snapshot,
        billing_address=snapshot,
        contact_email=user.email,
        contact_phone=address.phone,
        customer_note=(note or "").strip()[:1000] or None,
        idempotency_key=idempotency_key,
    )
    session.add(order)
    await session.flush()

    reserve_lines: list[inventory.ReserveLine] = []
    for ql in quote.lines:
        p = ql.priced
        img = p.product.images[0].storage_key if p.product.images else None
        item = OrderItem(
            order_id=order.id,
            product_id=p.product.id,
            variant_id=p.variant.id,
            product_title=p.product.title,
            product_slug=p.product.slug,
            variant_title=p.variant.title,
            sku=p.variant.sku,
            image_key=img,
            hsn_code=p.product.hsn_code,
            tax_rate_bps=p.product.tax_rate_bps or 0,
            unit_price_paise=p.unit_price_paise,
            quantity=p.quantity,
            line_total_paise=p.line_total_paise,
            discount_paise=ql.discount,
            tax_paise=ql.tax,
            customization=p.customization_display,
        )
        session.add(item)
        await session.flush()
        reserve_lines.append(inventory.ReserveLine(p.variant.id, p.quantity, item.id))

    ttl = timedelta(minutes=settings.checkout_reservation_minutes) if payment_method == "razorpay" else None
    reservations = await inventory.reserve(
        session, reserve_lines, channel="web", source_type=RESERVATION_SOURCE, ttl=ttl
    )
    if quote.coupon:
        session.add(
            CouponRedemption(
                coupon_id=quote.coupon.coupon.id,
                user_id=user.id,
                order_id=order.id,
                discount_paise=quote.discount,
                status="pending",
            )
        )
    record_status(session, order, "pending_payment", actor=user, actor_role="customer", note="Order created")

    if payment_method == "cod":
        await inventory.commit_reservations(session, reservations)
        await _mark_placed(session, order, payment_status="cod_pending")
    else:
        order.payment_expires_at = datetime.now(UTC) + ttl

    # The order now owns these lines; the cart starts fresh.
    cart.items.clear()
    cart.coupon_code = None
    emit(session, "order.created", "order", order.id, order_id=order.id, payment_method=payment_method)
    return order


async def _mark_placed(session: AsyncSession, order: Order, *, payment_status: str) -> None:
    await session.refresh(order, ["items"])
    order.payment_status = payment_status
    order.placed_at = datetime.now(UTC)
    order.payment_expires_at = None
    set_status(session, order, "confirmed")
    await session.execute(
        update(CouponRedemption).where(CouponRedemption.order_id == order.id).values(status="confirmed")
    )
    for item in order.items:
        if item.product_id:
            await session.execute(
                update(Product)
                .where(Product.id == item.product_id)
                .values(sales_count=Product.sales_count + item.quantity)
            )
    emit(session, "order.placed", "order", order.id, order_id=order.id, customer_id=order.customer_id)


async def lock_order(session: AsyncSession, order_id: uuid.UUID) -> Order:
    order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise NotFound("Order not found")
    return order


class CannotFulfilPayment(Conflict):
    """A captured payment that cannot become an order; the caller must refund it."""

    code = "payment_not_fulfillable"


async def mark_paid(session: AsyncSession, order: Order) -> bool:
    """Move a locked, pending order to confirmed after captured payment. Idempotent.

    If the reservation already expired (payment arrived late), stock is reserved again; if that
    fails, raises LateStockFailure so the caller refunds the payment.
    """
    if order.payment_status == "paid":
        return False
    if order.status == "cancelled" and order.payment_status != "expired":
        raise CannotFulfilPayment("The order was cancelled before the payment completed")
    if order.status not in ("pending_payment", "cancelled"):
        return False
    item_ids = [i.id for i in order.items]
    reservations = await inventory.lock_reservations(session, RESERVATION_SOURCE, item_ids)
    active = [r for r in reservations if r.status == "active"]
    active_ids = {r.source_id for r in active}
    missing = [i for i in order.items if i.id not in active_ids and i.variant_id]
    if missing:
        try:
            async with session.begin_nested():
                active += await inventory.reserve(
                    session,
                    [inventory.ReserveLine(i.variant_id, i.quantity, i.id) for i in missing],
                    channel="web",
                    source_type=RESERVATION_SOURCE,
                    ttl=None,
                )
        except inventory.OutOfStock as exc:
            raise CannotFulfilPayment("Stock ran out before the payment completed") from exc
    await inventory.commit_reservations(session, active)
    if order.status == "cancelled":
        # Expired order revived by a late payment.
        order.cancelled_at = None
        order.cancel_reason = None
        for item in order.items:
            item.status = "active"
        await session.execute(
            update(CouponRedemption).where(CouponRedemption.order_id == order.id).values(status="pending")
        )
        order.status = "pending_payment"
    await _mark_placed(session, order, payment_status="paid")
    return True


async def cancel_unpaid(session: AsyncSession, order: Order, *, reason: str, payment_status: str) -> bool:
    """Cancel a locked order that was never paid and give its stock back. Idempotent."""
    if order.status != "pending_payment":
        return False
    reservations = await inventory.lock_reservations(session, RESERVATION_SOURCE, [i.id for i in order.items])
    await inventory.release_reservations(session, reservations, expired=payment_status == "expired")
    now = datetime.now(UTC)
    order.status = "cancelled"
    order.payment_status = payment_status
    order.cancelled_at = now
    order.cancel_reason = reason
    order.payment_expires_at = None
    for item in order.items:
        item.status = "cancelled"
    await session.execute(
        update(CouponRedemption).where(CouponRedemption.order_id == order.id).values(status="void")
    )
    record_status(session, order, "cancelled", from_status="pending_payment", note=reason)
    emit(session, "order.cancelled", "order", order.id, order_id=order.id, reason=reason)
    return True


async def expire_unpaid_orders(session_factory, limit: int = 100) -> int:
    """Cancel online-payment orders whose payment window passed (beat task)."""
    async with session_factory() as session:
        ids = (
            await session.scalars(
                select(Order.id)
                .where(Order.status == "pending_payment", Order.payment_expires_at < datetime.now(UTC))
                .order_by(Order.payment_expires_at)
                .limit(limit)
            )
        ).all()
    done = 0
    for oid in ids:
        async with session_factory() as session:
            order = await session.scalar(
                select(Order).where(Order.id == oid).with_for_update(skip_locked=True)
            )
            if order and order.payment_expires_at and order.payment_expires_at < datetime.now(UTC):
                if await cancel_unpaid(
                    session, order, reason="Payment not completed in time", payment_status="expired"
                ):
                    done += 1
                await session.commit()
    return done
