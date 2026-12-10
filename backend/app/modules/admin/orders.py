"""Admin order management: search, full detail and support overrides."""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.api.deps import DB, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.core.pagination import PageParams, paginate
from app.modules.admin.finance import refund_out
from app.modules.identity.models import User
from app.modules.ledger import service as ledger
from app.modules.orders import fulfilment
from app.modules.orders.models import Order, OrderStatusHistory, ReturnRequest, SellerOrder
from app.modules.orders.schemas import item_out, return_out, shipment_out
from app.modules.payments import service as payments
from app.modules.payments.models import Payment, Refund
from app.modules.platform.service import audit
from app.modules.shipping.models import Shipment

router = APIRouter(prefix="/admin/orders", tags=["admin: orders"])
OrdersRead = Annotated[User, Depends(require_permission("orders:read"))]
OrdersManage = Annotated[User, Depends(require_permission("orders:manage"))]
RefundsIssue = Annotated[User, Depends(require_permission("refunds:issue"))]


@router.get("")
async def list_orders(
    _: OrdersRead,
    session: DB,
    params: PageParams = Depends(),
    q: str | None = Query(default=None, max_length=120, description="Order number or customer email"),
    status: str | None = None,
    payment_status: str | None = None,
    payment_method: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
):
    stmt = select(Order, User.full_name).join(User, User.id == Order.customer_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Order.order_number.ilike(like), Order.contact_email.ilike(like)))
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
    rows, total = await paginate(session, stmt.order_by(Order.created_at.desc()), params, scalars=False)
    return {
        "items": [
            {
                "id": o.id,
                "order_number": o.order_number,
                "customer_name": name,
                "contact_email": o.contact_email,
                "status": o.status,
                "payment_method": o.payment_method,
                "payment_status": o.payment_status,
                "total_paise": o.total_paise,
                "refunded_paise": o.refunded_paise,
                "store_count": len(o.seller_orders),
                "item_count": sum(i.quantity for i in o.items),
                "created_at": o.created_at,
            }
            for o, name in rows
        ],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


async def _detail(session, order: Order) -> dict:
    await session.refresh(order, ["seller_orders", "items"])
    customer = await session.get(User, order.customer_id)
    so_ids = [so.id for so in order.seller_orders]
    shipments = (await session.scalars(select(Shipment).where(Shipment.seller_order_id.in_(so_ids)))).all()
    returns = (await session.scalars(select(ReturnRequest).where(ReturnRequest.order_id == order.id))).all()
    pays = (
        await session.scalars(
            select(Payment).where(Payment.order_id == order.id).order_by(Payment.created_at)
        )
    ).all()
    refunds = (
        await session.scalars(select(Refund).where(Refund.order_id == order.id).order_by(Refund.created_at))
    ).all()
    hist = (
        await session.scalars(
            select(OrderStatusHistory)
            .where(OrderStatusHistory.order_id == order.id)
            .order_by(OrderStatusHistory.id)
        )
    ).all()
    return {
        "id": order.id,
        "order_number": order.order_number,
        "status": order.status,
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "subtotal_paise": order.subtotal_paise,
        "discount_paise": order.discount_paise,
        "shipping_paise": order.shipping_paise,
        "tax_paise": order.tax_paise,
        "total_paise": order.total_paise,
        "refunded_paise": order.refunded_paise,
        "coupon_code": order.coupon_code,
        "shipping_address": order.shipping_address,
        "customer_note": order.customer_note,
        "created_at": order.created_at,
        "placed_at": order.placed_at,
        "cancel_reason": order.cancel_reason,
        "customer": {
            "id": customer.id,
            "full_name": customer.full_name,
            "email": customer.email,
            "phone": order.contact_phone,
        },
        "seller_orders": [
            {
                "id": so.id,
                "seller_id": so.seller_id,
                "sub_order_number": so.sub_order_number,
                "status": so.status,
                "store_name": so.store_name,
                "store_slug": so.store_slug,
                "subtotal_paise": so.subtotal_paise,
                "discount_paise": so.discount_paise,
                "shipping_paise": so.shipping_paise,
                "total_paise": so.total_paise,
                "commission_paise": so.commission_paise,
                "tcs_paise": so.tcs_paise,
                "tds_paise": so.tds_paise,
                "seller_net_paise": so.seller_net_paise,
                "refunded_paise": so.refunded_paise,
                "cancel_reason": so.cancel_reason,
                "can_cancel": "cancelled" in fulfilment.TRANSITIONS.get(so.status, {}),
                "can_deliver": so.status == "shipped",
                "items": [item_out(i) for i in so.items],
                "shipments": [shipment_out(s) for s in shipments if s.seller_order_id == so.id],
                "returns": [
                    return_out(r, next((i for i in so.items if i.id == r.order_item_id), None))
                    for r in returns
                    if r.seller_order_id == so.id
                ],
            }
            for so in order.seller_orders
        ],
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
        "history": [
            {
                "to_status": h.to_status,
                "from_status": h.from_status,
                "seller_order_id": h.seller_order_id,
                "actor_role": h.actor_role,
                "note": h.note,
                "created_at": h.created_at,
            }
            for h in hist
        ],
    }


async def _order(session, order_id: uuid.UUID, *, lock: bool = False) -> Order:
    stmt = select(Order).where(Order.id == order_id)
    if lock:
        stmt = stmt.with_for_update()
    order = await session.scalar(stmt)
    if order is None:
        raise NotFound("Order not found")
    return order


@router.get("/{order_id}")
async def get_order(order_id: uuid.UUID, _: OrdersRead, session: DB):
    return await _detail(session, await _order(session, order_id))


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


async def _seller_order(session, order: Order, so_id: uuid.UUID) -> SellerOrder:
    if so_id not in {so.id for so in order.seller_orders}:
        raise NotFound("Parcel not found")
    return await fulfilment.lock_seller_order(session, so_id)


@router.post("/{order_id}/parcels/{so_id}/cancel", summary="Cancel a parcel on the customer's behalf")
async def cancel_parcel(
    order_id: uuid.UUID, so_id: uuid.UUID, data: ReasonIn, user: OrdersManage, session: DB, request: Request
):
    order = await _order(session, order_id)
    so = await _seller_order(session, order, so_id)
    refund = await fulfilment.cancel(session, so, user, role="admin", reason=data.reason)
    audit(
        session,
        actor=user,
        action="order.parcel_cancel",
        entity_type="seller_order",
        entity_id=so.id,
        after={"reason": data.reason},
        request=request,
    )
    await session.commit()
    if refund:
        await payments.execute_refund(session, refund.id)
        await session.commit()
    return await _detail(session, order)


@router.post("/{order_id}/parcels/{so_id}/deliver", summary="Confirm delivery (e.g. courier proof received)")
async def deliver_parcel(
    order_id: uuid.UUID, so_id: uuid.UUID, user: OrdersManage, session: DB, request: Request
):
    order = await _order(session, order_id)
    so = await _seller_order(session, order, so_id)
    await fulfilment.mark_delivered(session, so, user, role="admin")
    audit(
        session,
        actor=user,
        action="order.parcel_deliver",
        entity_type="seller_order",
        entity_id=so.id,
        request=request,
    )
    await session.commit()
    return await _detail(session, order)


class RefundIn(BaseModel):
    amount_paise: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=255)
    seller_order_id: uuid.UUID | None = None
    charge_seller: bool = Field(
        default=False,
        description="Debit the seller's balance (otherwise the platform absorbs it as goodwill)",
    )
    idempotency_key: str = Field(min_length=8, max_length=100)


@router.post("/{order_id}/refunds", summary="Issue a partial or goodwill refund")
async def issue_refund(
    order_id: uuid.UUID, data: RefundIn, user: RefundsIssue, session: DB, request: Request
):
    order = await _order(session, order_id, lock=True)
    if order.payment_status in ("pending", "failed", "expired"):
        raise ValidationFailed("This order has not been paid", code="not_paid")
    so = await _seller_order(session, order, data.seller_order_id) if data.seller_order_id else None
    if data.charge_seller and so is None:
        raise ValidationFailed("Choose the parcel whose seller should be charged")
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
        seller_order=so,
        actor=user,
    )
    if data.charge_seller and so is not None and so.ledger_accrued_at:
        wallet = await ledger.wallet_for(session, so.seller_id, lock=True)
        await ledger.post(
            session,
            wallet,
            type="refund_debit",
            bucket="available" if so.funds_released_at else "pending",
            amount=-data.amount_paise,
            source_type="refund",
            source_id=refund.id,
            seller_order_id=so.id,
            description=f"Refund charged to seller: {data.reason}"[:255],
            actor_id=user.id,
        )
    await session.commit()
    await payments.execute_refund(session, refund.id)
    await session.commit()
    return await _detail(session, order)
