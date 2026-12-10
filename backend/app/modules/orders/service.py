"""Checkout quote, seller-wise order splitting, and the order payment lifecycle.

Money rules (all integer paise):
- Prices are GST-inclusive; `tax_paise` is the GST contained in each line's net amount.
- A platform coupon is platform-funded: the seller is credited the undiscounted price.
  A seller coupon is seller-funded: it reduces the seller's credit.
- Shipping is charged per seller (each seller ships separately) and credited to that seller.
- Commission = rate × (line total − seller-funded discount). TCS/TDS are computed on the
  seller's taxable value (gross − GST). Rates come from settings; flagged for CA review.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.modules.cart.models import Cart
from app.modules.cart.service import PricedLine, price_items
from app.modules.catalog.models import Product
from app.modules.customers.models import Address
from app.modules.identity.models import User
from app.modules.inventory import service as inventory
from app.modules.ledger.service import CommissionResolver, accrue_seller_order, bps, included_tax
from app.modules.orders.models import Order, OrderItem, OrderStatusHistory, SellerOrder
from app.modules.platform.service import emit, get_setting
from app.modules.promotions.models import CouponRedemption
from app.modules.promotions.service import CouponInvalid, CouponLine, CouponResult, apply_coupon
from app.modules.sellers.models import SellerProfile, SellerStore

RESERVATION_SOURCE = "order_item"


# ---------------------------------------------------------------- quote


@dataclass
class QuoteLine:
    priced: PricedLine
    discount: int = 0
    seller_discount: int = 0
    tax: int = 0
    commission_rate_bps: int = 0
    commission: int = 0

    @property
    def net(self) -> int:
        return self.priced.line_total_paise - self.discount


@dataclass
class QuoteGroup:
    seller: SellerProfile
    store: SellerStore
    lines: list[QuoteLine] = field(default_factory=list)
    shipping: int = 0
    tcs: int = 0
    tds: int = 0

    @property
    def subtotal(self) -> int:
        return sum(ql.priced.line_total_paise for ql in self.lines)

    @property
    def discount(self) -> int:
        return sum(ql.discount for ql in self.lines)

    @property
    def seller_discount(self) -> int:
        return sum(ql.seller_discount for ql in self.lines)

    @property
    def tax(self) -> int:
        return sum(ql.tax for ql in self.lines)

    @property
    def commission(self) -> int:
        return sum(ql.commission for ql in self.lines)

    @property
    def total(self) -> int:
        return self.subtotal - self.discount + self.shipping

    @property
    def commission_rate_bps(self) -> int:
        base = self.subtotal - self.seller_discount
        return round(self.commission * 10000 / base) if base > 0 else 0

    @property
    def seller_net(self) -> int:
        return self.subtotal - self.seller_discount + self.shipping - self.commission - self.tcs - self.tds


@dataclass
class Quote:
    groups: list[QuoteGroup]
    coupon: CouponResult | None = None
    coupon_code: str | None = None
    coupon_error: str | None = None
    cod_available: bool = False
    cod_reason: str | None = None
    issues: list[str] = field(default_factory=list)

    @property
    def lines(self) -> list[QuoteLine]:
        return [ql for g in self.groups for ql in g.lines]

    @property
    def subtotal(self) -> int:
        return sum(g.subtotal for g in self.groups)

    @property
    def discount(self) -> int:
        return sum(g.discount for g in self.groups)

    @property
    def shipping(self) -> int:
        return sum(g.shipping for g in self.groups)

    @property
    def tax(self) -> int:
        return sum(g.tax for g in self.groups)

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
    groups: dict[uuid.UUID, QuoteGroup] = {}
    for line in priced:
        g = groups.setdefault(line.seller.id, QuoteGroup(seller=line.seller, store=line.store))
        g.lines.append(QuoteLine(priced=line))
    quote = Quote(groups=list(groups.values()), coupon_code=coupon_code)
    quote.issues = [f"{p.product.title}: {msg}" for p in priced for msg in p.issues]
    lines = quote.lines

    if coupon_code and lines:
        try:
            result = await apply_coupon(
                session,
                coupon_code,
                user.id if user else None,
                [
                    CouponLine(ql.priced.seller.id, ql.priced.product.category_id, ql.priced.line_total_paise)
                    for ql in lines
                ],
                lock=lock_coupon,
            )
            quote.coupon = result
            quote.coupon_code = result.coupon.code
            for ql, share in zip(lines, result.per_line, strict=True):
                ql.discount = share
                ql.seller_discount = share if result.seller_funded else 0
        except CouponInvalid as exc:
            if strict_coupon:
                raise
            quote.coupon_error = exc.detail

    rates = await CommissionResolver.load(session, [g.seller for g in quote.groups])
    ship = await get_setting(session, "shipping")
    tax_cfg = await get_setting(session, "tax")
    flat = int(ship.get("default_flat_paise", 0))
    free_above = ship.get("free_shipping_above_paise")
    for g in quote.groups:
        for ql in g.lines:
            ql.tax = included_tax(ql.net, ql.priced.product.tax_rate_bps or 0)
            ql.commission_rate_bps = rates.rate(g.seller.id, ql.priced.product.category_id)
            ql.commission = bps(ql.priced.line_total_paise - ql.seller_discount, ql.commission_rate_bps)
        g.shipping = 0 if free_above is not None and g.subtotal >= int(free_above) else flat
        seller_gross = g.subtotal - g.seller_discount + g.shipping
        taxable = seller_gross - sum(
            included_tax(ql.priced.line_total_paise - ql.seller_discount, ql.priced.product.tax_rate_bps or 0)
            for ql in g.lines
        )
        g.tcs = bps(taxable, int(tax_cfg.get("tcs_rate_bps", 0)))
        g.tds = bps(taxable, int(tax_cfg.get("tds_rate_bps", 0)))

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
        "groups": [
            {
                "seller_id": g.seller.id,
                "store_name": g.store.name,
                "store_slug": g.store.slug,
                "items": [{**line_out(ql.priced), "discount_paise": ql.discount} for ql in g.lines],
                "subtotal_paise": g.subtotal,
                "discount_paise": g.discount,
                "shipping_paise": g.shipping,
                "total_paise": g.total,
            }
            for g in quote.groups
        ],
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
    seller_order: SellerOrder | None = None,
    from_status: str | None = None,
    actor: User | None = None,
    actor_role: str = "system",
    note: str | None = None,
) -> None:
    session.add(
        OrderStatusHistory(
            order_id=order.id if isinstance(order, Order) else order,
            seller_order_id=seller_order.id if seller_order else None,
            from_status=from_status,
            to_status=to_status,
            actor_user_id=actor.id if actor else None,
            actor_role=actor_role,
            note=note,
        )
    )


def set_seller_order_status(
    session: AsyncSession,
    so: SellerOrder,
    to_status: str,
    *,
    actor: User | None = None,
    actor_role: str = "system",
    note: str | None = None,
) -> None:
    if so.status == to_status:
        return
    prev = so.status
    so.status = to_status
    record_status(
        session,
        so.order_id,
        to_status,
        seller_order=so,
        from_status=prev,
        actor=actor,
        actor_role=actor_role,
        note=note,
    )


def derive_order_status(order: Order) -> str:
    """Customer-facing status, derived from the seller sub-orders."""
    statuses = [so.status for so in order.seller_orders]
    live = [s for s in statuses if s not in ("cancelled", "rejected")]
    if not live:
        return "cancelled"
    if all(s == "pending_payment" for s in live):
        return "pending_payment"
    done = ("delivered", "return_requested", "returned", "refunded")
    shipped = ("shipped", *done)
    if all(s in done for s in live):
        return "delivered"
    if any(s in done for s in live):
        return "partially_delivered"
    if all(s in shipped for s in live):
        return "shipped"
    if any(s in shipped for s in live):
        return "partially_shipped"
    if any(s in ("accepted", "processing", "ready_to_ship") for s in live):
        return "processing"
    return "placed"


def refresh_order_status(
    session: AsyncSession, order: Order, *, actor: User | None = None, actor_role="system"
) -> None:
    new = derive_order_status(order)
    if new != order.status:
        prev = order.status
        order.status = new
        record_status(session, order, new, from_status=prev, actor=actor, actor_role=actor_role)


# ---------------------------------------------------------------- placing orders


def _suffix(i: int) -> str:
    letters = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        letters = chr(65 + r) + letters
    return letters


async def _next_order_number(session: AsyncSession) -> str:
    n = await session.scalar(text("SELECT nextval('order_number_seq')"))
    return f"CAL-{datetime.now(UTC).year}-{n:06d}"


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
    """Create the order, its seller sub-orders and items, and reserve stock. Caller commits."""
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
    for idx, g in enumerate(quote.groups):
        so = SellerOrder(
            order_id=order.id,
            seller_id=g.seller.id,
            sub_order_number=f"{number}-{_suffix(idx)}",
            status="pending_payment",
            subtotal_paise=g.subtotal,
            discount_paise=g.discount,
            seller_discount_paise=g.seller_discount,
            shipping_paise=g.shipping,
            tax_paise=g.tax,
            total_paise=g.total,
            commission_rate_bps=g.commission_rate_bps,
            commission_paise=g.commission,
            tcs_paise=g.tcs,
            tds_paise=g.tds,
            seller_net_paise=g.seller_net,
            store_name=g.store.name,
            store_slug=g.store.slug,
        )
        session.add(so)
        await session.flush()
        for ql in g.lines:
            p = ql.priced
            img = p.product.images[0].storage_key if p.product.images else None
            item = OrderItem(
                order_id=order.id,
                seller_order_id=so.id,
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
                seller_discount_paise=ql.seller_discount,
                tax_paise=ql.tax,
                commission_paise=ql.commission,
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
        await _mark_placed(session, order, payment_status="cod_pending", accrue=False)
    else:
        order.payment_expires_at = datetime.now(UTC) + ttl

    # The order now owns these lines; the cart starts fresh.
    cart.items.clear()
    cart.coupon_code = None
    emit(session, "order.created", "order", order.id, order_id=order.id, payment_method=payment_method)
    return order


async def _mark_placed(session: AsyncSession, order: Order, *, payment_status: str, accrue: bool) -> None:
    await session.refresh(order, ["seller_orders", "items"])
    order.payment_status = payment_status
    order.placed_at = datetime.now(UTC)
    order.payment_expires_at = None
    prev = order.status
    order.status = "placed"
    record_status(session, order, "placed", from_status=prev)
    for so in order.seller_orders:
        set_seller_order_status(session, so, "awaiting_acceptance")
        if accrue:
            await accrue_seller_order(session, so)
        emit(
            session,
            "seller_order.placed",
            "seller_order",
            so.id,
            seller_order_id=so.id,
            seller_id=so.seller_id,
        )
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
    """Move a locked, pending order to placed after captured payment. Idempotent.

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
        for so in order.seller_orders:
            so.status = "pending_payment"
            so.cancelled_at = None
        for item in order.items:
            item.status = "active"
        await session.execute(
            update(CouponRedemption).where(CouponRedemption.order_id == order.id).values(status="pending")
        )
        order.status = "pending_payment"
    await _mark_placed(session, order, payment_status="paid", accrue=True)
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
    for so in order.seller_orders:
        set_seller_order_status(session, so, "cancelled", note=reason)
        so.cancelled_at = now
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
