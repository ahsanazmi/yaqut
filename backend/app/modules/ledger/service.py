"""Commission resolution and idempotent wallet postings."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ledger.models import CommissionRule, Payout, SellerWallet, WalletTransaction
from app.modules.platform.service import get_setting
from app.modules.sellers.models import SellerProfile


def bps(amount: int, rate_bps: int) -> int:
    """amount × rate, rounded half-up to whole paise."""
    return (amount * rate_bps + 5000) // 10000


def included_tax(gross: int, rate_bps: int) -> int:
    """GST contained in a tax-inclusive amount."""
    if rate_bps <= 0 or gross <= 0:
        return 0
    return (gross * rate_bps + (10000 + rate_bps) // 2) // (10000 + rate_bps)


class CommissionResolver:
    """Resolves the rate for (seller, category): seller rule > seller override > category rule > default.

    Loads the active rules once per checkout so per-line lookups are free.
    """

    def __init__(self, default_bps: int, rules: list[CommissionRule], overrides: dict[uuid.UUID, int | None]):
        self.default_bps = default_bps
        self.seller_rules = {r.seller_id: r.rate_bps for r in rules if r.scope == "seller"}
        self.category_rules = {r.category_id: r.rate_bps for r in rules if r.scope == "category"}
        self.overrides = overrides

    @classmethod
    async def load(cls, session: AsyncSession, sellers: list[SellerProfile]) -> "CommissionResolver":
        now = datetime.now(UTC)
        rules = (
            await session.scalars(
                select(CommissionRule).where(
                    or_(CommissionRule.effective_from.is_(None), CommissionRule.effective_from <= now),
                    or_(CommissionRule.effective_to.is_(None), CommissionRule.effective_to > now),
                )
            )
        ).all()
        default = (await get_setting(session, "commission")).get("default_rate_bps", 1500)
        return cls(int(default), list(rules), {s.id: s.commission_rate_bps for s in sellers})

    def rate(self, seller_id: uuid.UUID, category_id: int) -> int:
        if seller_id in self.seller_rules:
            return self.seller_rules[seller_id]
        if self.overrides.get(seller_id) is not None:
            return int(self.overrides[seller_id])
        if category_id in self.category_rules:
            return self.category_rules[category_id]
        return self.default_bps


async def wallet_for(session: AsyncSession, seller_id: uuid.UUID, *, lock: bool = False) -> SellerWallet:
    await session.execute(
        insert(SellerWallet).values(id=uuid.uuid4(), seller_id=seller_id).on_conflict_do_nothing()
    )
    stmt = select(SellerWallet).where(SellerWallet.seller_id == seller_id)
    if lock:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


async def post(
    session: AsyncSession,
    wallet: SellerWallet,
    *,
    type: str,
    bucket: str,
    amount: int,
    source_type: str,
    source_id: str | uuid.UUID,
    seller_order_id: uuid.UUID | None = None,
    description: str | None = None,
    actor_id: uuid.UUID | None = None,
) -> bool:
    """Append one ledger row and update the cached balance. Returns False if it already existed.

    The caller must hold the wallet row lock (`wallet_for(..., lock=True)`).
    """
    if amount == 0:
        return False
    current = wallet.pending_paise if bucket == "pending" else wallet.available_paise
    inserted = await session.scalar(
        insert(WalletTransaction)
        .values(
            wallet_id=wallet.id,
            type=type,
            bucket=bucket,
            amount_paise=amount,
            balance_after_paise=current + amount,
            source_type=source_type,
            source_id=str(source_id),
            seller_order_id=seller_order_id,
            description=description,
            actor_user_id=actor_id,
        )
        .on_conflict_do_nothing(index_elements=["wallet_id", "type", "source_type", "source_id", "bucket"])
        .returning(WalletTransaction.id)
    )
    if inserted is None:
        return False
    if bucket == "pending":
        wallet.pending_paise = current + amount
    else:
        wallet.available_paise = current + amount
    if type == "sale_credit":
        wallet.lifetime_earned_paise += amount
    return True


async def accrue_seller_order(session: AsyncSession, seller_order) -> None:
    """Credit a paid seller order into the seller's pending balance (idempotent)."""
    wallet = await wallet_for(session, seller_order.seller_id, lock=True)
    so = seller_order
    gross = so.subtotal_paise - so.seller_discount_paise + so.shipping_paise
    common = {
        "bucket": "pending",
        "source_type": "seller_order",
        "source_id": so.id,
        "seller_order_id": so.id,
    }
    await post(
        session, wallet, type="sale_credit", amount=gross, description=f"Sale {so.sub_order_number}", **common
    )
    await post(
        session,
        wallet,
        type="commission_debit",
        amount=-so.commission_paise,
        description="Marketplace commission",
        **common,
    )
    await post(
        session, wallet, type="tcs_debit", amount=-so.tcs_paise, description="TCS (GST s.52)", **common
    )
    await post(session, wallet, type="tds_debit", amount=-so.tds_paise, description="TDS (s.194-O)", **common)


async def mark_accrued(session: AsyncSession, seller_order) -> None:
    if seller_order.ledger_accrued_at is None:
        await accrue_seller_order(session, seller_order)
        seller_order.ledger_accrued_at = datetime.now(UTC)


def _bucket(seller_order) -> str:
    return "available" if seller_order.funds_released_at else "pending"


async def reverse_seller_order(
    session: AsyncSession, seller_order, *, actor_id: uuid.UUID | None = None
) -> None:
    """Undo whatever is still credited for a cancelled/rejected seller order (idempotent)."""
    so = seller_order
    if so.ledger_accrued_at is None:
        return
    wallet = await wallet_for(session, so.seller_id, lock=True)
    common = {
        "bucket": _bucket(so),
        "source_type": "seller_order_cancel",
        "source_id": so.id,
        "seller_order_id": so.id,
        "actor_id": actor_id,
    }
    gross = so.subtotal_paise - so.seller_discount_paise + so.shipping_paise
    await post(session, wallet, type="refund_debit", amount=-gross, description="Order cancelled", **common)
    await post(
        session,
        wallet,
        type="commission_reversal",
        amount=so.commission_paise,
        description="Commission reversed",
        **common,
    )
    await post(
        session, wallet, type="tcs_reversal", amount=so.tcs_paise, description="TCS reversed", **common
    )
    await post(
        session, wallet, type="tds_reversal", amount=so.tds_paise, description="TDS reversed", **common
    )


async def reverse_return(
    session: AsyncSession, seller_order, item, quantity: int, return_id: uuid.UUID, *, actor_id=None
) -> None:
    """Debit the seller for returned units: their share of sale, commission, TCS and TDS."""
    so = seller_order
    if so.ledger_accrued_at is None:
        return
    wallet = await wallet_for(session, so.seller_id, lock=True)
    item_gross = (item.line_total_paise - item.seller_discount_paise) * quantity // item.quantity
    item_commission = item.commission_paise * quantity // item.quantity
    so_items_gross = so.subtotal_paise - so.seller_discount_paise
    share = (lambda v: v * item_gross // so_items_gross) if so_items_gross > 0 else (lambda v: 0)
    common = {
        "bucket": _bucket(so),
        "source_type": "return",
        "source_id": return_id,
        "seller_order_id": so.id,
        "actor_id": actor_id,
    }
    await post(
        session, wallet, type="refund_debit", amount=-item_gross, description="Customer return", **common
    )
    await post(
        session,
        wallet,
        type="commission_reversal",
        amount=item_commission,
        description="Commission reversed (return)",
        **common,
    )
    await post(
        session,
        wallet,
        type="tcs_reversal",
        amount=share(so.tcs_paise),
        description="TCS reversed (return)",
        **common,
    )
    await post(
        session,
        wallet,
        type="tds_reversal",
        amount=share(so.tds_paise),
        description="TDS reversed (return)",
        **common,
    )


async def release_seller_order_funds(session: AsyncSession, seller_order) -> int:
    """Move a seller order's net pending balance to available (after the return window)."""
    from sqlalchemy import func

    so = seller_order
    if so.funds_released_at or so.ledger_accrued_at is None:
        return 0
    wallet = await wallet_for(session, so.seller_id, lock=True)
    net = await session.scalar(
        select(func.coalesce(func.sum(WalletTransaction.amount_paise), 0)).where(
            WalletTransaction.wallet_id == wallet.id,
            WalletTransaction.seller_order_id == so.id,
            WalletTransaction.bucket == "pending",
        )
    )
    net = int(net or 0)
    common = {
        "type": "release",
        "source_type": "seller_order_release",
        "source_id": so.id,
        "seller_order_id": so.id,
    }
    await post(session, wallet, bucket="pending", amount=-net, description="Released to available", **common)
    await post(
        session,
        wallet,
        bucket="available",
        amount=net,
        description=f"Released {so.sub_order_number}",
        **common,
    )
    so.funds_released_at = datetime.now(UTC)
    return net


# ---------------------------------------------------------------- payouts


async def create_payout(session: AsyncSession, seller: SellerProfile, amount: int | None, actor) -> Payout:
    """Debit the seller's available balance into a new processing payout."""
    from sqlalchemy import text

    from app.core.errors import ValidationFailed

    account = seller.payout_account
    if account is None:
        raise ValidationFailed("This seller has not added a bank account", code="no_payout_account")
    wallet = await wallet_for(session, seller.id, lock=True)
    amount = wallet.available_paise if amount is None else amount
    minimum = int((await get_setting(session, "payouts")).get("min_payout_paise", 0))
    if amount <= 0 or amount > wallet.available_paise:
        raise ValidationFailed("Amount exceeds the seller's available balance", code="insufficient_balance")
    if amount < minimum:
        raise ValidationFailed(f"Minimum payout is ₹{minimum / 100:,.0f}", code="below_minimum")
    n = await session.scalar(text("SELECT nextval('payout_number_seq')"))
    payout = Payout(
        payout_number=f"PO-{datetime.now(UTC).year}-{n:06d}",
        seller_id=seller.id,
        amount_paise=amount,
        status="processing",
        method="bank_transfer",
        account_snapshot={
            "holder": account.account_holder,
            "last4": account.account_last4,
            "ifsc": account.ifsc,
            "bank": account.bank_name,
        },
        created_by=actor.id,
    )
    session.add(payout)
    await session.flush()
    await post(
        session,
        wallet,
        type="payout_debit",
        bucket="available",
        amount=-amount,
        source_type="payout",
        source_id=payout.id,
        description=f"Payout {payout.payout_number}",
        actor_id=actor.id,
    )
    return payout


async def mark_payout_paid(session: AsyncSession, payout, utr: str, actor) -> None:
    from app.core.errors import Conflict

    if payout.status != "processing":
        raise Conflict("Only processing payouts can be marked paid", code="invalid_transition")
    wallet = await wallet_for(session, payout.seller_id, lock=True)
    payout.status = "paid"
    payout.utr = utr
    payout.paid_at = datetime.now(UTC)
    payout.processed_by = actor.id
    wallet.lifetime_paid_paise += payout.amount_paise


async def cancel_payout(session: AsyncSession, payout, reason: str, actor, *, failed: bool = False) -> None:
    from app.core.errors import Conflict

    if payout.status != "processing":
        raise Conflict("Only processing payouts can be cancelled", code="invalid_transition")
    wallet = await wallet_for(session, payout.seller_id, lock=True)
    payout.status = "failed" if failed else "cancelled"
    payout.note = reason[:300]
    payout.processed_by = actor.id
    await post(
        session,
        wallet,
        type="adjustment",
        bucket="available",
        amount=payout.amount_paise,
        source_type="payout_cancel",
        source_id=payout.id,
        description=f"Payout {payout.payout_number} {payout.status}: re-credited",
        actor_id=actor.id,
    )
