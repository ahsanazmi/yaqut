"""Commission resolution and idempotent wallet postings."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ledger.models import CommissionRule, SellerWallet, WalletTransaction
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
