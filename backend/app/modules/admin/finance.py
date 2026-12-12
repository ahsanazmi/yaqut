"""Admin finance: refunds (incl. manual COD refunds) and headline sales figures.

Figures are sales and refunds only. They are not profit: costs (stock, packaging, shipping,
gateway fees) are reported separately once costing is recorded.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.core.pagination import PageParams, paginate
from app.modules.identity.models import User
from app.modules.orders.models import Order
from app.modules.payments.models import Refund
from app.modules.platform.service import audit

router = APIRouter(prefix="/admin/finance", tags=["admin: finance"])
FinanceRead = Annotated[User, Depends(require_permission("finance:read"))]
RefundsIssue = Annotated[User, Depends(require_permission("refunds:issue"))]


# ---------------------------------------------------------------- refunds


def refund_out(r: Refund, order_number: str | None = None, method: str | None = None) -> dict:
    return {
        "id": r.id,
        "order_id": r.order_id,
        "order_number": order_number,
        "payment_method": method,
        "amount_paise": r.amount_paise,
        "reason": r.reason,
        "status": r.status,
        "provider_refund_id": r.provider_refund_id,
        "failure_reason": r.failure_reason,
        "manual": r.payment_id is None,
        "created_at": r.created_at,
        "processed_at": r.processed_at,
    }


@router.get("/refunds")
async def list_refunds(
    _: FinanceRead,
    session: DB,
    params: PageParams = Depends(),
    status: str | None = None,
    manual: bool | None = None,
):
    stmt = select(Refund, Order.order_number, Order.payment_method).join(Order, Order.id == Refund.order_id)
    if status:
        stmt = stmt.where(Refund.status == status)
    if manual is not None:
        stmt = stmt.where(Refund.payment_id.is_(None) if manual else Refund.payment_id.is_not(None))
    rows, total = await paginate(session, stmt.order_by(Refund.created_at.desc()), params, scalars=False)
    return {
        "items": [refund_out(r, n, m) for r, n, m in rows],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


class ManualRefundIn(BaseModel):
    reference: str = Field(min_length=4, max_length=64, description="Bank/UPI transaction reference")


@router.post("/refunds/{refund_id}/mark-processed", summary="Record a manual (COD) refund payment")
async def mark_refund_processed(
    refund_id: uuid.UUID, data: ManualRefundIn, user: RefundsIssue, session: DB, request: Request
):
    r = await session.scalar(select(Refund).where(Refund.id == refund_id).with_for_update())
    if r is None:
        raise NotFound("Refund not found")
    if r.payment_id is not None:
        raise ValidationFailed("Online refunds are settled by Razorpay automatically", code="not_manual")
    if r.status != "pending":
        raise ValidationFailed("This refund is already settled", code="invalid_transition")
    r.status = "processed"
    r.processed_at = datetime.now(UTC)
    r.provider_refund_id = f"manual:{data.reference}"[:64]
    r.failure_reason = None
    audit(
        session,
        actor=user,
        action="refund.manual_processed",
        entity_type="refund",
        entity_id=r.id,
        after={"reference": data.reference},
        request=request,
    )
    await session.commit()
    return refund_out(r)


@router.get("/summary", summary="Headline sales figures (last 30 days and all time)")
async def summary(_: FinanceRead, session: DB):
    since = datetime.now(UTC) - timedelta(days=30)
    confirmed = Order.placed_at.is_not(None)

    async def window(cond):
        gross, refunded, orders = (
            await session.execute(
                select(
                    func.coalesce(func.sum(Order.total_paise), 0),
                    func.coalesce(func.sum(Order.refunded_paise), 0),
                    func.count(),
                ).where(confirmed, cond)
            )
        ).one()
        return {
            "gross_sales_paise": int(gross),
            "refunds_paise": int(refunded),
            "net_sales_paise": int(gross) - int(refunded),
            "orders": orders,
        }

    cod_to_collect = await session.scalar(
        select(func.coalesce(func.sum(Order.total_paise), 0)).where(
            Order.payment_method == "cod",
            Order.payment_status == "cod_pending",
            Order.status.notin_(("cancelled",)),
        )
    )
    manual_refunds = await session.scalar(
        select(func.count()).where(Refund.status == "pending", Refund.payment_id.is_(None))
    )
    failed_refunds = await session.scalar(select(func.count()).where(Refund.status == "failed"))
    return {
        "last_30_days": await window(Order.placed_at >= since),
        "all_time": await window(True),
        "cod_to_collect_paise": int(cod_to_collect or 0),
        "manual_refunds_pending": manual_refunds or 0,
        "failed_refunds": failed_refunds or 0,
    }
