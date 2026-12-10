"""Coupons: platform-funded or seller-funded discounts, and their redemptions."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk, check_in

COUPON_OWNERS = ("platform", "seller")
COUPON_TYPES = ("percent", "fixed")
REDEMPTION_STATUSES = ("pending", "confirmed", "void")


class Coupon(UUIDPk, Timestamps, Base):
    __tablename__ = "coupons"
    __table_args__ = (
        CheckConstraint(check_in("owner_type", COUPON_OWNERS), name="owner_type"),
        CheckConstraint(check_in("discount_type", COUPON_TYPES), name="discount_type"),
        CheckConstraint("owner_type = 'platform' OR seller_id IS NOT NULL", name="seller_owner"),
        CheckConstraint(
            "(discount_type = 'percent' AND value > 0 AND value <= 10000) "
            "OR (discount_type = 'fixed' AND value > 0)",
            name="value_range",
        ),
    )
    code: Mapped[str] = mapped_column(CITEXT, unique=True)
    description: Mapped[str | None] = mapped_column(String(200))
    owner_type: Mapped[str] = mapped_column(String(16), default="platform")
    seller_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seller_profiles.id", ondelete="CASCADE"), index=True
    )
    discount_type: Mapped[str] = mapped_column(String(16))
    value: Mapped[int] = mapped_column(BigInteger)  # bps for percent, paise for fixed
    max_discount_paise: Mapped[int | None] = mapped_column(BigInteger)
    min_order_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    category_ids: Mapped[list | None] = mapped_column(JSONB)  # NULL = every category
    usage_limit: Mapped[int | None] = mapped_column(Integer)
    per_user_limit: Mapped[int] = mapped_column(Integer, default=1)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CouponRedemption(UUIDPk, Base):
    __tablename__ = "coupon_redemptions"
    __table_args__ = (
        CheckConstraint(check_in("status", REDEMPTION_STATUSES), name="status"),
        Index("uq_coupon_redemptions_order", "order_id", unique=True),
        Index(
            "ix_coupon_redemptions_live",
            "coupon_id",
            "user_id",
            postgresql_where=text("status <> 'void'"),
        ),
    )
    coupon_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("coupons.id", ondelete="RESTRICT"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    discount_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
