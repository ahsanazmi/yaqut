"""Seller money: commission rules, wallets and the append-only wallet ledger.

`wallet_transactions` is the source of truth. `seller_wallets` balances are a cache that is
updated in the same transaction as each ledger row. Unique (wallet, type, source) makes every
credit/debit idempotent: replaying a webhook can never double-pay a seller.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk, check_in

RULE_SCOPES = ("category", "seller")
WALLET_BUCKETS = ("pending", "available")
WALLET_TX_TYPES = (
    "sale_credit",
    "commission_debit",
    "tcs_debit",
    "tds_debit",
    "refund_debit",
    "commission_reversal",
    "tcs_reversal",
    "tds_reversal",
    "release",
    "payout_debit",
    "adjustment",
)


class CommissionRule(UUIDPk, Timestamps, Base):
    """Overrides of the platform default rate. Seller scope beats category scope."""

    __tablename__ = "commission_rules"
    __table_args__ = (
        CheckConstraint(check_in("scope", RULE_SCOPES), name="scope"),
        CheckConstraint("rate_bps >= 0 AND rate_bps <= 5000", name="rate_range"),
        CheckConstraint(
            "(scope = 'category' AND category_id IS NOT NULL) "
            "OR (scope = 'seller' AND seller_id IS NOT NULL)",
            name="target",
        ),
    )
    scope: Mapped[str] = mapped_column(String(16))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    seller_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("seller_profiles.id", ondelete="CASCADE"))
    rate_bps: Mapped[int] = mapped_column(Integer)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(200))


class SellerWallet(UUIDPk, Timestamps, Base):
    __tablename__ = "seller_wallets"
    seller_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_profiles.id", ondelete="RESTRICT"), unique=True
    )
    pending_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    available_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    lifetime_earned_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    lifetime_paid_paise: Mapped[int] = mapped_column(BigInteger, default=0)


class WalletTransaction(Base):
    __tablename__ = "wallet_transactions"
    __table_args__ = (
        CheckConstraint(check_in("bucket", WALLET_BUCKETS), name="bucket"),
        CheckConstraint(check_in("type", WALLET_TX_TYPES), name="type"),
        UniqueConstraint("wallet_id", "type", "source_type", "source_id", "bucket"),
        Index("ix_wallet_transactions_wallet_created", "wallet_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    wallet_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("seller_wallets.id", ondelete="RESTRICT"))
    type: Mapped[str] = mapped_column(String(24))
    bucket: Mapped[str] = mapped_column(String(16))
    amount_paise: Mapped[int] = mapped_column(BigInteger)  # signed
    balance_after_paise: Mapped[int] = mapped_column(BigInteger)  # bucket balance after this row
    source_type: Mapped[str] = mapped_column(String(24))  # seller_order | refund | payout | manual
    source_id: Mapped[str] = mapped_column(String(64))
    seller_order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="SET NULL"), index=True
    )
    description: Mapped[str | None] = mapped_column(String(255))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


PAYOUT_STATUSES = ("processing", "paid", "failed", "cancelled")


class Payout(UUIDPk, Timestamps, Base):
    """Money sent to a seller. Created from the available balance (debited immediately);
    finance records the bank UTR when the transfer completes, or cancels to re-credit."""

    __tablename__ = "payouts"
    __table_args__ = (
        CheckConstraint(check_in("status", PAYOUT_STATUSES), name="status"),
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        Index("ix_payouts_seller_created", "seller_id", "created_at"),
    )
    payout_number: Mapped[str] = mapped_column(String(32), unique=True)
    seller_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("seller_profiles.id", ondelete="RESTRICT"))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), default="processing")
    method: Mapped[str] = mapped_column(String(24), default="bank_transfer")
    # holder, last4, ifsc (never the full account number)
    account_snapshot: Mapped[dict] = mapped_column(JSONB, default=dict)
    utr: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    processed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
