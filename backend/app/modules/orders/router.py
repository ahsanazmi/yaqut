"""Customer checkout and order endpoints."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, CurrentUser, OptionalUser, require_verified_email
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.pagination import Page, PageParams, paginate
from app.core.rate_limit import rate_limit
from app.modules.cart import service as cart_service
from app.modules.customers.models import Address
from app.modules.identity.models import User
from app.modules.orders import service
from app.modules.orders.models import Order, OrderStatusHistory
from app.modules.orders.schemas import (
    CancelIn,
    CouponIn,
    HistoryOut,
    OrderOut,
    OrderSummaryOut,
    PlaceOrderIn,
    VerifyPaymentIn,
    seller_order_out,
    summary_out,
)
from app.modules.payments import service as payments
from app.modules.payments.razorpay import RazorpayError, verify_payment_signature
from app.modules.platform.service import audit

log = get_logger(__name__)

checkout_router = APIRouter(prefix="/checkout", tags=["checkout"])
orders_router = APIRouter(prefix="/account/orders", tags=["orders"])


# ---------------------------------------------------------------- checkout


@checkout_router.get("/quote", summary="Price the current cart for checkout")
async def get_quote(request: Request, response: Response, user: OptionalUser, session: DB):
    cart = await cart_service.resolve_cart(session, request, response, user, create=False)
    priced = await cart_service.price_items(session, list(cart.items) if cart else [])
    quote = await service.build_quote(session, user, priced, cart.coupon_code if cart else None)
    await session.commit()
    return service.quote_out(quote)


@checkout_router.post("/coupon", summary="Apply a coupon code to the cart")
async def apply_coupon(data: CouponIn, request: Request, response: Response, user: OptionalUser, session: DB):
    cart = await cart_service.resolve_cart(session, request, response, user, create=False)
    priced = await cart_service.price_items(session, list(cart.items) if cart else [])
    if not priced:
        raise ValidationFailed("Add items to your cart before applying a coupon", code="cart_empty")
    quote = await service.build_quote(session, user, priced, data.code, strict_coupon=True)
    cart.coupon_code = quote.coupon.coupon.code
    await session.commit()
    return service.quote_out(quote)


@checkout_router.delete("/coupon", summary="Remove the coupon from the cart")
async def remove_coupon(request: Request, response: Response, user: OptionalUser, session: DB):
    cart = await cart_service.resolve_cart(session, request, response, user, create=False)
    priced = []
    if cart:
        cart.coupon_code = None
        priced = await cart_service.price_items(session, list(cart.items))
    quote = await service.build_quote(session, user, priced, None)
    await session.commit()
    return service.quote_out(quote)


@checkout_router.post(
    "/orders",
    status_code=201,
    summary="Place an order from the cart",
    dependencies=[Depends(rate_limit("place_order", 20, 3600))],
)
async def place_order(
    data: PlaceOrderIn,
    request: Request,
    response: Response,
    session: DB,
    user: User = Depends(require_verified_email),
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=100),
):
    """Creates one order split into seller sub-orders and reserves stock.

    Send a fresh `Idempotency-Key` per checkout attempt; retries with the same key return the
    same order instead of creating a second one. For online payment the response includes
    `payment` (Razorpay Checkout parameters); if starting payment failed, `payment_error`
    explains why and `POST /account/orders/{id}/pay` retries it.
    """
    existing = await service.find_by_idempotency_key(session, user, idempotency_key)
    if existing is None:
        address = await session.scalar(
            select(Address).where(
                Address.id == data.address_id, Address.user_id == user.id, Address.is_deleted.is_(False)
            )
        )
        if address is None:
            raise NotFound("Address not found")
        cart = await cart_service.resolve_cart(session, request, response, user, create=False)
        if cart is None:
            raise ValidationFailed("Your cart is empty", code="cart_empty")
        try:
            order = await service.place_order(
                session,
                user=user,
                cart=cart,
                address=address,
                payment_method=data.payment_method,
                note=data.note,
                idempotency_key=idempotency_key,
            )
            await session.commit()
        except IntegrityError:
            await session.rollback()
            order = await service.find_by_idempotency_key(session, user, idempotency_key)
            if order is None:
                raise
    else:
        order = existing

    body: dict = {"order": await _order_out(session, order)}
    if order.payment_method == "razorpay" and order.status == "pending_payment":
        try:
            body["payment"] = await payments.start_payment(session, order, user)
            await session.commit()
        except RazorpayError as exc:
            await session.rollback()
            body["payment_error"] = exc.detail
    return body


# ---------------------------------------------------------------- customer orders


async def _my_order(session, user, ref: str, *, lock: bool = False) -> Order:
    cond = [Order.order_number == ref]
    try:
        cond.append(Order.id == uuid.UUID(ref))
    except ValueError:
        pass
    stmt = select(Order).where(Order.customer_id == user.id, or_(*cond))
    if lock:
        stmt = stmt.with_for_update()
    order = await session.scalar(stmt)
    if order is None:
        raise NotFound("Order not found")
    return order


async def _order_out(session, order: Order, *, history: bool = False) -> OrderOut:
    await session.refresh(order, ["seller_orders", "items"])
    hist = []
    if history:
        rows = (
            await session.scalars(
                select(OrderStatusHistory)
                .where(OrderStatusHistory.order_id == order.id)
                .order_by(OrderStatusHistory.id)
            )
        ).all()
        hist = [HistoryOut.model_validate(r, from_attributes=True) for r in rows]
    window_open = order.payment_expires_at is None or order.payment_expires_at > datetime.now(UTC)
    return OrderOut(
        **{
            k: getattr(order, k)
            for k in OrderOut.model_fields
            if k not in ("seller_orders", "history", "can_pay", "can_cancel")
        },
        can_pay=order.payment_method == "razorpay" and order.status == "pending_payment" and window_open,
        can_cancel=order.status == "pending_payment",
        seller_orders=[seller_order_out(so) for so in order.seller_orders],
        history=hist,
    )


@orders_router.get("", response_model=Page[OrderSummaryOut], summary="My orders")
async def list_orders(
    user: CurrentUser,
    session: DB,
    params: PageParams = Depends(),
    status: str | None = Query(default=None, description="open | completed | cancelled"),
):
    stmt = select(Order).where(Order.customer_id == user.id)
    if status == "open":
        stmt = stmt.where(Order.status.notin_(("delivered", "completed", "cancelled")))
    elif status == "completed":
        stmt = stmt.where(Order.status.in_(("delivered", "completed")))
    elif status == "cancelled":
        stmt = stmt.where(Order.status == "cancelled")
    rows, total = await paginate(session, stmt.order_by(Order.created_at.desc()), params)
    return Page(
        items=[summary_out(o) for o in rows], total=total, page=params.page, page_size=params.page_size
    )


@orders_router.get("/{ref}", response_model=OrderOut, summary="Order detail by id or order number")
async def get_order(ref: str, user: CurrentUser, session: DB):
    order = await _my_order(session, user, ref)
    return await _order_out(session, order, history=True)


@orders_router.post("/{ref}/pay", summary="Start (or restart) online payment for a pending order")
async def pay_order(ref: str, user: CurrentUser, session: DB):
    order = await _my_order(session, user, ref)
    payment = await payments.start_payment(session, order, user)
    await session.commit()
    return payment


@orders_router.post(
    "/{ref}/payment/verify",
    response_model=OrderOut,
    summary="Confirm a Razorpay Checkout payment",
    dependencies=[Depends(rate_limit("verify_payment", 30, 600))],
)
async def verify_payment(ref: str, data: VerifyPaymentIn, request: Request, user: CurrentUser, session: DB):
    order = await _my_order(session, user, ref)
    if not verify_payment_signature(
        data.razorpay_order_id, data.razorpay_payment_id, data.razorpay_signature
    ):
        audit(
            session,
            actor=user,
            action="payment.signature_invalid",
            entity_type="order",
            entity_id=order.id,
            request=request,
        )
        await session.commit()
        raise ValidationFailed("Payment verification failed", code="signature_invalid")
    payment = await payments._payment_for_provider_order(session, data.razorpay_order_id)
    if payment.order_id != order.id:
        raise ValidationFailed("Payment does not belong to this order", code="signature_invalid")
    order = await payments.apply_captured(session, data.razorpay_payment_id, source="checkout")
    pending = [r.id for r in await payments._pending_refunds(session, order.id)]
    await session.commit()
    for rid in pending:
        await payments.execute_refund(session, rid)
        await session.commit()
    return await _order_out(session, order, history=True)


@orders_router.post(
    "/{ref}/cancel", response_model=OrderOut, summary="Cancel an order that has not been paid"
)
async def cancel_order(ref: str, user: CurrentUser, session: DB, data: CancelIn | None = None):
    order = await _my_order(session, user, ref, lock=True)
    if order.status != "pending_payment":
        raise ValidationFailed(
            "This order can no longer be cancelled here. Contact the seller from the order page.",
            code="not_cancellable",
        )
    await service.cancel_unpaid(
        session,
        order,
        reason=(data.reason if data and data.reason else "Cancelled by customer"),
        payment_status="failed",
    )
    await session.commit()
    return await _order_out(session, order, history=True)
