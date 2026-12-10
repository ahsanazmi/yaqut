"""Payment lifecycle on top of orders: start, verify, webhook processing, refunds.

Two paths can confirm a payment: the browser's checkout callback (signature verified) and the
Razorpay webhook (body signature verified). Both converge on `apply_captured`, which locks the
order row, re-reads the payment from Razorpay, checks the amount, and is idempotent, so either
path may arrive first, twice, or concurrently.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.modules.identity.models import User
from app.modules.orders import service as orders
from app.modules.orders.models import Order, SellerOrder
from app.modules.payments.models import Payment, Refund, WebhookEvent
from app.modules.payments.razorpay import RazorpayClient, RazorpayError, sanitize_payment
from app.modules.platform.service import audit, emit

log = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


async def start_payment(session: AsyncSession, order: Order, user: User) -> dict[str, Any]:
    """Return what Razorpay Checkout needs; creates the provider order once per order amount."""
    if order.payment_method != "razorpay":
        raise ValidationFailed("This order is not paid online")
    if order.status != "pending_payment" or order.payment_status not in ("pending", "failed"):
        raise Conflict("This order is no longer awaiting payment", code="not_awaiting_payment")
    if order.payment_expires_at and order.payment_expires_at < _now():
        raise Conflict("The payment window for this order has closed", code="payment_window_closed")

    payment = await session.scalar(
        select(Payment)
        .where(
            Payment.order_id == order.id,
            Payment.status.in_(("created", "failed")),
            Payment.amount_paise == order.total_paise,
        )
        .order_by(Payment.created_at.desc())
    )
    if payment is None or payment.provider_order_id is None:
        rzp = await RazorpayClient().create_order(
            order.total_paise,
            order.order_number,
            {"order_id": str(order.id), "order_number": order.order_number},
        )
        payment = Payment(
            order_id=order.id,
            provider="razorpay",
            provider_order_id=rzp["id"],
            amount_paise=order.total_paise,
            status="created",
        )
        session.add(payment)
        await session.flush()
    addr = order.shipping_address or {}
    return {
        "key_id": settings.razorpay_key_id,
        "provider_order_id": payment.provider_order_id,
        "amount_paise": order.total_paise,
        "currency": "INR",
        "order_id": order.id,
        "order_number": order.order_number,
        "expires_at": order.payment_expires_at,
        "prefill": {
            "name": addr.get("full_name") or user.full_name,
            "email": order.contact_email,
            "contact": order.contact_phone,
        },
    }


async def _payment_for_provider_order(session: AsyncSession, provider_order_id: str) -> Payment:
    payment = await session.scalar(select(Payment).where(Payment.provider_order_id == provider_order_id))
    if payment is None:
        raise NotFound("Payment not found")
    return payment


async def apply_captured(session: AsyncSession, provider_payment_id: str, *, source: str) -> Order:
    """Confirm a payment with Razorpay and place the order. Caller commits.

    Returns the order. If the order cannot be fulfilled, cancels it and queues a full refund
    (a pending Refund row the caller must execute after commit).
    """
    client = RazorpayClient()
    entity = await client.fetch_payment(provider_payment_id)
    payment = await _payment_for_provider_order(session, entity.get("order_id") or "")
    order = await orders.lock_order(session, payment.order_id)
    payment = await session.scalar(select(Payment).where(Payment.id == payment.id).with_for_update())

    if int(entity.get("amount", -1)) != payment.amount_paise or payment.amount_paise != order.total_paise:
        log.error(
            "payment_amount_mismatch", extra={"payment_id": provider_payment_id, "order": order.order_number}
        )
        raise ValidationFailed("Payment amount does not match the order", code="amount_mismatch")

    if entity.get("status") == "authorized":
        entity = await client.capture(provider_payment_id, payment.amount_paise)
    if entity.get("status") != "captured":
        if entity.get("status") == "failed":
            await record_failure(session, payment, entity)
        raise Conflict("The payment has not been completed", code="payment_not_captured")

    if payment.status != "captured" and payment.status not in ("refunded", "partially_refunded"):
        payment.status = "captured"
        payment.provider_payment_id = provider_payment_id
        payment.method = entity.get("method")
        payment.captured_at = _now()
        payment.provider_data = sanitize_payment(entity)
        if source == "checkout":
            payment.signature_verified_at = _now()
        emit(
            session,
            "payment.captured",
            "payment",
            payment.id,
            order_id=order.id,
            amount_paise=payment.amount_paise,
        )
    try:
        await orders.mark_paid(session, order)
    except orders.CannotFulfilPayment as exc:
        if order.status == "pending_payment":
            await orders.cancel_unpaid(session, order, reason=exc.detail, payment_status="paid")
        order.payment_status = "paid"
        await create_refund(
            session,
            order=order,
            payment=payment,
            amount=payment.amount_paise - payment.refunded_paise,
            reason=f"Automatic refund: {exc.detail}",
            key=f"auto-{payment.id}",
        )
    return order


async def record_failure(session: AsyncSession, payment: Payment, entity: dict[str, Any]) -> None:
    if payment.status in ("captured", "refunded", "partially_refunded"):
        return
    payment.status = "failed"
    payment.provider_payment_id = payment.provider_payment_id or entity.get("id")
    payment.failure_reason = (entity.get("error_description") or "Payment failed")[:255]
    payment.provider_data = sanitize_payment(entity)
    order = await session.get(Order, payment.order_id)
    if order and order.status == "pending_payment":
        order.payment_status = "failed"  # the customer may retry until the window closes


# ---------------------------------------------------------------- refunds


async def create_refund(
    session: AsyncSession,
    *,
    order: Order,
    payment: Payment | None,
    amount: int,
    reason: str,
    key: str,
    seller_order: SellerOrder | None = None,
    actor: User | None = None,
) -> Refund:
    """Record a pending refund (idempotent by key). Execute it with `execute_refund` after commit."""
    existing = await session.scalar(select(Refund).where(Refund.idempotency_key == key))
    if existing:
        return existing
    if amount <= 0:
        raise ValidationFailed("Refund amount must be positive")
    if payment is not None and amount > payment.amount_paise - payment.refunded_paise:
        raise ValidationFailed(
            "Refund exceeds the amount left on this payment", code="refund_exceeds_payment"
        )
    refund = Refund(
        payment_id=payment.id if payment else None,
        order_id=order.id,
        seller_order_id=seller_order.id if seller_order else None,
        amount_paise=amount,
        reason=reason[:255],
        status="pending",
        idempotency_key=key,
        initiated_by=actor.id if actor else None,
    )
    session.add(refund)
    # Reserve the amount immediately so concurrent refunds cannot exceed the payment.
    if payment is not None:
        payment.refunded_paise += amount
        payment.status = (
            "refunded" if payment.refunded_paise >= payment.amount_paise else "partially_refunded"
        )
    order.refunded_paise += amount
    order.payment_status = "refunded" if order.refunded_paise >= order.total_paise else "partially_refunded"
    if seller_order is not None:
        seller_order.refunded_paise += amount
    await session.flush()
    audit(
        session,
        actor=actor,
        action="refund.create",
        entity_type="refund",
        entity_id=refund.id,
        after={"order": order.order_number, "amount_paise": amount, "reason": reason},
    )
    emit(session, "refund.created", "refund", refund.id, refund_id=refund.id, order_id=order.id)
    return refund


async def execute_refund(session: AsyncSession, refund_id: uuid.UUID) -> Refund:
    """Send a pending refund to Razorpay. Safe to retry: Razorpay dedupes by our receipt id."""
    refund = await session.scalar(select(Refund).where(Refund.id == refund_id).with_for_update())
    if refund is None:
        raise NotFound("Refund not found")
    if refund.status != "pending" or refund.provider_refund_id:
        return refund
    payment = await session.get(Payment, refund.payment_id) if refund.payment_id else None
    if payment is None or not payment.provider_payment_id:
        # Cash on delivery: there is no online payment to refund. Finance pays it out manually
        # (bank/UPI) and marks it processed from the admin panel.
        refund.failure_reason = "Manual refund required (cash on delivery)"
        return refund
    try:
        rzp = await RazorpayClient().refund(
            payment.provider_payment_id,
            refund.amount_paise,
            receipt=str(refund.id),
            notes={"refund_id": str(refund.id), "order_id": str(refund.order_id)},
        )
    except RazorpayError as exc:
        refund.failure_reason = exc.detail[:255]
        log.warning("refund_send_failed", extra={"refund_id": str(refund.id)})
        return refund  # stays pending; retried by the beat task
    refund.provider_refund_id = rzp.get("id")
    if rzp.get("status") == "processed":
        refund.status = "processed"
        refund.processed_at = _now()
    return refund


async def retry_pending_refunds(session_factory: async_sessionmaker, limit: int = 50) -> int:
    if not settings.razorpay_enabled:
        return 0
    async with session_factory() as session:
        ids = (
            await session.scalars(
                select(Refund.id)
                .where(
                    Refund.status == "pending",
                    Refund.provider_refund_id.is_(None),
                    Refund.payment_id.is_not(None),
                )
                .limit(limit)
            )
        ).all()
    sent = 0
    for rid in ids:
        async with session_factory() as session:
            r = await execute_refund(session, rid)
            await session.commit()
            sent += int(r.provider_refund_id is not None or r.status == "processed")
    return sent


# ---------------------------------------------------------------- webhooks


async def store_webhook(
    session: AsyncSession, event_id: str, event_type: str, payload: dict, valid: bool
) -> WebhookEvent:
    await session.execute(
        insert(WebhookEvent)
        .values(
            provider="razorpay",
            event_id=event_id,
            event_type=event_type,
            payload=payload,
            signature_valid=valid,
        )
        .on_conflict_do_nothing(index_elements=["event_id"])
    )
    return await session.scalar(
        select(WebhookEvent).where(WebhookEvent.event_id == event_id).with_for_update()
    )


async def process_webhook(session: AsyncSession, event: WebhookEvent) -> list[uuid.UUID]:
    """Apply one verified webhook. Returns refund ids to execute after commit."""
    body = event.payload
    etype = event.event_type
    payment_entity = (body.get("payload", {}).get("payment") or {}).get("entity") or {}
    refund_entity = (body.get("payload", {}).get("refund") or {}).get("entity") or {}

    if etype in ("payment.captured", "order.paid") and payment_entity.get("id"):
        order = await apply_captured(session, payment_entity["id"], source="webhook")
        return [r.id for r in await _pending_refunds(session, order.id)]
    if etype == "payment.failed" and payment_entity.get("order_id"):
        payment = await session.scalar(
            select(Payment).where(Payment.provider_order_id == payment_entity["order_id"]).with_for_update()
        )
        if payment:
            await record_failure(session, payment, payment_entity)
        return []
    if etype in ("refund.processed", "refund.failed") and refund_entity.get("id"):
        refund = await session.scalar(
            select(Refund).where(Refund.provider_refund_id == refund_entity["id"]).with_for_update()
        )
        if refund is None and (refund_entity.get("notes") or {}).get("refund_id"):
            refund = await session.get(Refund, uuid.UUID(refund_entity["notes"]["refund_id"]))
        if refund is not None and refund.status == "pending":
            refund.provider_refund_id = refund_entity["id"]
            refund.status = "processed" if etype == "refund.processed" else "failed"
            refund.processed_at = _now()
            if etype == "refund.failed":
                refund.failure_reason = "Provider reported the refund failed"
                log.error("refund_failed_at_provider", extra={"refund_id": str(refund.id)})
        return []
    event.status = "ignored"
    return []


async def _pending_refunds(session: AsyncSession, order_id: uuid.UUID) -> list[Refund]:
    return list(
        (
            await session.scalars(
                select(Refund).where(Refund.order_id == order_id, Refund.status == "pending")
            )
        ).all()
    )
