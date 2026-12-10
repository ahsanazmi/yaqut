"""Customer checkout and order endpoints."""

import uuid
from datetime import UTC, datetime, timedelta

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
from app.modules.orders import fulfilment, service
from app.modules.orders.models import Order, OrderItem, OrderStatusHistory, ReturnRequest, SellerOrder
from app.modules.orders.schemas import (
    CancelIn,
    CouponIn,
    HistoryOut,
    OrderOut,
    OrderSummaryOut,
    PlaceOrderIn,
    ReturnIn,
    ReturnOut,
    VerifyPaymentIn,
    return_out,
    seller_order_out,
    shipment_out,
    summary_out,
)
from app.modules.payments import service as payments
from app.modules.payments.razorpay import RazorpayError, verify_payment_signature
from app.modules.platform.service import audit
from app.modules.shipping.models import Shipment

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
    so_ids = [so.id for so in order.seller_orders]
    shipments = (
        (await session.scalars(select(Shipment).where(Shipment.seller_order_id.in_(so_ids)))).all()
        if so_ids
        else []
    )
    returns = (await session.scalars(select(ReturnRequest).where(ReturnRequest.order_id == order.id))).all()
    window_days = await fulfilment.return_window_days(session)
    now = datetime.now(UTC)
    parcels = []
    for so in order.seller_orders:
        out = seller_order_out(so)
        out.can_cancel = so.status == "awaiting_acceptance"
        out.shipments = [shipment_out(x) for x in shipments if x.seller_order_id == so.id]
        items_by_id = {i.id: i for i in so.items}
        out.returns = [
            return_out(r, items_by_id.get(r.order_item_id)) for r in returns if r.seller_order_id == so.id
        ]
        if so.delivered_at and so.status in ("delivered", "return_requested", "returned"):
            deadline = so.delivered_at + timedelta(days=window_days)
            out.return_deadline = deadline
            if deadline > now:
                for item_out_ in out.items:
                    item = items_by_id[item_out_.id]
                    item_out_.returnable_quantity = await fulfilment.returnable_quantity(session, item)
        parcels.append(out)
    window_open = order.payment_expires_at is None or order.payment_expires_at > now
    return OrderOut(
        **{
            k: getattr(order, k)
            for k in OrderOut.model_fields
            if k not in ("seller_orders", "history", "can_pay", "can_cancel")
        },
        can_pay=order.payment_method == "razorpay" and order.status == "pending_payment" and window_open,
        can_cancel=order.status == "pending_payment",
        seller_orders=parcels,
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


async def _execute_refunds(session, refund_ids) -> None:
    for rid in refund_ids:
        await payments.execute_refund(session, rid)
        await session.commit()


@orders_router.post(
    "/{ref}/parcels/{seller_order_id}/cancel",
    response_model=OrderOut,
    summary="Cancel one seller's part of a paid order before the seller accepts it",
)
async def cancel_parcel(
    ref: str, seller_order_id: uuid.UUID, user: CurrentUser, session: DB, data: CancelIn | None = None
):
    order = await _my_order(session, user, ref)
    if seller_order_id not in {so.id for so in order.seller_orders}:
        raise NotFound("Parcel not found")
    so = await fulfilment.lock_seller_order(session, seller_order_id)
    if so.status != "awaiting_acceptance":
        raise ValidationFailed(
            "The artist has already accepted this parcel. Message them to ask about cancelling.",
            code="not_cancellable",
        )
    reason = data.reason if data and data.reason else "Cancelled by customer"
    refund = await fulfilment.cancel(session, so, user, role="customer", reason=reason)
    await session.commit()
    await _execute_refunds(session, [refund.id] if refund else [])
    return await _order_out(session, order, history=True)


@orders_router.post("/{ref}/returns", response_model=ReturnOut, status_code=201, summary="Request a return")
async def create_return(ref: str, data: ReturnIn, user: CurrentUser, session: DB):
    order = await _my_order(session, user, ref)
    item = await session.scalar(
        select(OrderItem)
        .where(OrderItem.id == data.order_item_id, OrderItem.order_id == order.id)
        .with_for_update()
    )
    if item is None:
        raise NotFound("Item not found in this order")
    rr = await fulfilment.request_return(
        session,
        customer=user,
        order=order,
        item=item,
        quantity=data.quantity,
        reason=data.reason,
        details=data.details,
    )
    await session.commit()
    return return_out(rr, item, order.order_number)


returns_router = APIRouter(prefix="/account/returns", tags=["orders"])


@returns_router.get("", response_model=Page[ReturnOut], summary="My return requests")
async def my_returns(user: CurrentUser, session: DB, params: PageParams = Depends()):
    stmt = (
        select(ReturnRequest, OrderItem, Order.order_number, SellerOrder.sub_order_number)
        .join(OrderItem, OrderItem.id == ReturnRequest.order_item_id)
        .join(Order, Order.id == ReturnRequest.order_id)
        .join(SellerOrder, SellerOrder.id == ReturnRequest.seller_order_id)
        .where(ReturnRequest.customer_id == user.id)
        .order_by(ReturnRequest.created_at.desc())
    )
    rows, total = await paginate(session, stmt, params, scalars=False)
    return Page(
        items=[return_out(r, i, num, sub) for r, i, num, sub in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


@returns_router.post("/{return_id}/cancel", response_model=ReturnOut, summary="Withdraw a return request")
async def cancel_return(return_id: uuid.UUID, user: CurrentUser, session: DB):
    rr = await session.scalar(
        select(ReturnRequest)
        .where(ReturnRequest.id == return_id, ReturnRequest.customer_id == user.id)
        .with_for_update()
    )
    if rr is None:
        raise NotFound("Return not found")
    if rr.status != "requested":
        raise ValidationFailed("Only pending return requests can be withdrawn", code="not_cancellable")
    rr.status = "cancelled"
    item = await session.get(OrderItem, rr.order_item_id)
    if item and item.status == "return_requested":
        item.status = "active"
    await session.commit()
    return return_out(rr, item)
