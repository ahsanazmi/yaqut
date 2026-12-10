"""Admin finance: commission rules, seller balances, payouts and refunds."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.api.deps import DB, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.core.pagination import PageParams, paginate
from app.modules.catalog.models import Category
from app.modules.identity.models import User
from app.modules.ledger import service as ledger
from app.modules.ledger.models import CommissionRule, Payout, SellerWallet
from app.modules.orders.models import Order
from app.modules.payments.models import Refund
from app.modules.platform.service import audit, emit
from app.modules.sellers.models import SellerProfile, SellerStore

router = APIRouter(prefix="/admin/finance", tags=["admin: finance"])
FinanceRead = Annotated[User, Depends(require_permission("finance:read"))]
PayoutsManage = Annotated[User, Depends(require_permission("payouts:manage"))]
CommissionsManage = Annotated[User, Depends(require_permission("commissions:manage"))]
RefundsIssue = Annotated[User, Depends(require_permission("refunds:issue"))]


# ---------------------------------------------------------------- commission rules


class RuleIn(BaseModel):
    scope: Literal["category", "seller"]
    category_id: int | None = None
    seller_id: uuid.UUID | None = None
    rate_bps: int = Field(ge=0, le=5000)
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def target(self):
        if self.scope == "category" and not self.category_id:
            raise ValueError("Choose a category")
        if self.scope == "seller" and not self.seller_id:
            raise ValueError("Choose a seller")
        if self.effective_from and self.effective_to and self.effective_to <= self.effective_from:
            raise ValueError("End must be after start")
        return self


async def _rule_out(session, r: CommissionRule) -> dict:
    label = None
    if r.category_id:
        label = await session.scalar(select(Category.name).where(Category.id == r.category_id))
    if r.seller_id:
        label = await session.scalar(select(SellerStore.name).where(SellerStore.seller_id == r.seller_id))
    return {
        "id": r.id,
        "scope": r.scope,
        "category_id": r.category_id,
        "seller_id": r.seller_id,
        "target_name": label,
        "rate_bps": r.rate_bps,
        "effective_from": r.effective_from,
        "effective_to": r.effective_to,
        "note": r.note,
    }


@router.get("/commission-rules")
async def list_rules(_: FinanceRead, session: DB):
    rows = (
        await session.scalars(
            select(CommissionRule).order_by(CommissionRule.scope, CommissionRule.created_at)
        )
    ).all()
    return [await _rule_out(session, r) for r in rows]


@router.post("/commission-rules", status_code=201)
async def create_rule(data: RuleIn, user: CommissionsManage, session: DB, request: Request):
    r = CommissionRule(**data.model_dump())
    if r.scope == "category":
        r.seller_id = None
    else:
        r.category_id = None
    session.add(r)
    await session.flush()
    audit(
        session,
        actor=user,
        action="commission_rule.create",
        entity_type="commission_rule",
        entity_id=r.id,
        after=data.model_dump(),
        request=request,
    )
    await session.commit()
    return await _rule_out(session, r)


@router.put("/commission-rules/{rule_id}")
async def update_rule(
    rule_id: uuid.UUID, data: RuleIn, user: CommissionsManage, session: DB, request: Request
):
    r = await session.get(CommissionRule, rule_id)
    if r is None:
        raise NotFound("Rule not found")
    before = await _rule_out(session, r)
    for k, v in data.model_dump().items():
        setattr(r, k, v)
    audit(
        session,
        actor=user,
        action="commission_rule.update",
        entity_type="commission_rule",
        entity_id=r.id,
        before=before,
        after=data.model_dump(),
        request=request,
    )
    await session.commit()
    return await _rule_out(session, r)


@router.delete("/commission-rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: uuid.UUID, user: CommissionsManage, session: DB, request: Request):
    r = await session.get(CommissionRule, rule_id)
    if r is None:
        raise NotFound("Rule not found")
    before = await _rule_out(session, r)
    await session.delete(r)
    audit(
        session,
        actor=user,
        action="commission_rule.delete",
        entity_type="commission_rule",
        entity_id=rule_id,
        before=before,
        request=request,
    )
    await session.commit()


# ---------------------------------------------------------------- balances & payouts


@router.get("/balances", summary="Seller wallet balances")
async def balances(
    _: FinanceRead,
    session: DB,
    params: PageParams = Depends(),
    eligible: bool = Query(default=False, description="Only sellers at or above the minimum payout"),
):
    minimum = int((await ledger.get_setting(session, "payouts")).get("min_payout_paise", 0))
    stmt = (
        select(SellerWallet, SellerStore.name, SellerProfile.legal_name)
        .join(SellerProfile, SellerProfile.id == SellerWallet.seller_id)
        .join(SellerStore, SellerStore.seller_id == SellerProfile.id)
    )
    if eligible:
        stmt = stmt.where(SellerWallet.available_paise >= max(minimum, 1))
    rows, total = await paginate(
        session, stmt.order_by(SellerWallet.available_paise.desc()), params, scalars=False
    )
    return {
        "items": [
            {
                "seller_id": w.seller_id,
                "store_name": store,
                "legal_name": legal,
                "pending_paise": w.pending_paise,
                "available_paise": w.available_paise,
                "lifetime_earned_paise": w.lifetime_earned_paise,
                "lifetime_paid_paise": w.lifetime_paid_paise,
            }
            for w, store, legal in rows
        ],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "min_payout_paise": minimum,
    }


class PayoutIn(BaseModel):
    seller_id: uuid.UUID
    amount_paise: int | None = Field(default=None, gt=0, description="Defaults to the full available balance")


class PaidIn(BaseModel):
    utr: str = Field(min_length=6, max_length=40, pattern=r"^[A-Za-z0-9]+$")


class CancelPayoutIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    failed: bool = False


def payout_out(p: Payout, store_name: str | None = None) -> dict:
    return {
        "id": p.id,
        "payout_number": p.payout_number,
        "seller_id": p.seller_id,
        "store_name": store_name,
        "amount_paise": p.amount_paise,
        "status": p.status,
        "method": p.method,
        "account": p.account_snapshot,
        "utr": p.utr,
        "note": p.note,
        "created_at": p.created_at,
        "paid_at": p.paid_at,
    }


@router.get("/payouts")
async def list_payouts(
    _: FinanceRead, session: DB, params: PageParams = Depends(), status: str | None = None
):
    stmt = select(Payout, SellerStore.name).join(SellerStore, SellerStore.seller_id == Payout.seller_id)
    if status:
        stmt = stmt.where(Payout.status == status)
    rows, total = await paginate(session, stmt.order_by(Payout.created_at.desc()), params, scalars=False)
    return {
        "items": [payout_out(p, n) for p, n in rows],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@router.post("/payouts", status_code=201)
async def create_payout(data: PayoutIn, user: PayoutsManage, session: DB, request: Request):
    seller = await session.get(SellerProfile, data.seller_id)
    if seller is None:
        raise NotFound("Seller not found")
    payout = await ledger.create_payout(session, seller, data.amount_paise, user)
    audit(
        session,
        actor=user,
        action="payout.create",
        entity_type="payout",
        entity_id=payout.id,
        after={"seller_id": seller.id, "amount_paise": payout.amount_paise},
        request=request,
    )
    await session.commit()
    return payout_out(payout)


async def _payout(session, payout_id) -> Payout:
    p = await session.scalar(select(Payout).where(Payout.id == payout_id).with_for_update())
    if p is None:
        raise NotFound("Payout not found")
    return p


@router.post("/payouts/{payout_id}/paid", summary="Record the bank transfer reference")
async def payout_paid(payout_id: uuid.UUID, data: PaidIn, user: PayoutsManage, session: DB, request: Request):
    p = await _payout(session, payout_id)
    await ledger.mark_payout_paid(session, p, data.utr.upper(), user)
    audit(
        session,
        actor=user,
        action="payout.paid",
        entity_type="payout",
        entity_id=p.id,
        after={"utr": p.utr},
        request=request,
    )
    emit(session, "payout.paid", "payout", p.id, payout_id=p.id, seller_id=p.seller_id)
    await session.commit()
    return payout_out(p)


@router.post("/payouts/{payout_id}/cancel")
async def payout_cancel(
    payout_id: uuid.UUID, data: CancelPayoutIn, user: PayoutsManage, session: DB, request: Request
):
    p = await _payout(session, payout_id)
    await ledger.cancel_payout(session, p, data.reason, user, failed=data.failed)
    audit(
        session,
        actor=user,
        action="payout.cancel",
        entity_type="payout",
        entity_id=p.id,
        after={"status": p.status, "reason": data.reason},
        request=request,
    )
    await session.commit()
    return payout_out(p)


# ---------------------------------------------------------------- refunds


def refund_out(r: Refund, order_number: str | None = None, method: str | None = None) -> dict:
    return {
        "id": r.id,
        "order_id": r.order_id,
        "order_number": order_number,
        "payment_method": method,
        "seller_order_id": r.seller_order_id,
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
    from datetime import UTC
    from datetime import datetime as dt

    r = await session.scalar(select(Refund).where(Refund.id == refund_id).with_for_update())
    if r is None:
        raise NotFound("Refund not found")
    if r.payment_id is not None:
        raise ValidationFailed("Online refunds are settled by Razorpay automatically", code="not_manual")
    if r.status != "pending":
        raise ValidationFailed("This refund is already settled", code="invalid_transition")
    r.status = "processed"
    r.processed_at = dt.now(UTC)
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


@router.get("/summary", summary="Headline finance figures")
async def summary(_: FinanceRead, session: DB):
    totals = (
        await session.execute(
            select(
                func.coalesce(func.sum(SellerWallet.pending_paise), 0),
                func.coalesce(func.sum(SellerWallet.available_paise), 0),
                func.coalesce(func.sum(SellerWallet.lifetime_paid_paise), 0),
            )
        )
    ).one()
    processing = await session.scalar(
        select(func.coalesce(func.sum(Payout.amount_paise), 0)).where(Payout.status == "processing")
    )
    manual_refunds = await session.scalar(
        select(func.count()).where(Refund.status == "pending", Refund.payment_id.is_(None))
    )
    return {
        "sellers_pending_paise": int(totals[0]),
        "sellers_available_paise": int(totals[1]),
        "paid_out_paise": int(totals[2]),
        "payouts_processing_paise": int(processing or 0),
        "manual_refunds_pending": manual_refunds or 0,
    }
