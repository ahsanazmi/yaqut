"""Coupon validation and exact pro-rata discount allocation in integer paise."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailed
from app.modules.promotions.models import Coupon, CouponRedemption


class CouponInvalid(ValidationFailed):
    code = "coupon_invalid"
    title = "Coupon not applicable"


def allocate(total: int, weights: list[int]) -> list[int]:
    """Split `total` paise across `weights` proportionally; parts always sum to `total`.

    Floors each share, then gives the remainder one paisa at a time to the largest weights
    (ties by position), so the result is deterministic and refunds can reverse it exactly.
    """
    if total <= 0 or not weights or sum(weights) <= 0:
        return [0] * len(weights)
    base = sum(weights)
    shares = [total * w // base for w in weights]
    remainder = total - sum(shares)
    order = sorted(range(len(weights)), key=lambda i: (-weights[i], i))
    for i in order[:remainder]:
        shares[i] += 1
    return shares


@dataclass
class CouponLine:
    """What the coupon engine needs to know about one cart line."""

    seller_id: uuid.UUID
    category_id: int
    line_total_paise: int


@dataclass
class CouponResult:
    coupon: Coupon
    discount_paise: int
    per_line: list[int]  # aligned with the input lines
    seller_funded: bool


async def find_coupon(session: AsyncSession, code: str, *, lock: bool = False) -> Coupon | None:
    stmt = select(Coupon).where(Coupon.code == code.strip())
    if lock:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


async def apply_coupon(
    session: AsyncSession,
    code: str,
    user_id: uuid.UUID | None,
    lines: list[CouponLine],
    *,
    lock: bool = False,
) -> CouponResult:
    """Validate `code` for these lines and compute the allocation, or raise CouponInvalid."""
    coupon = await find_coupon(session, code, lock=lock)
    now = datetime.now(UTC)
    if coupon is None or not coupon.is_active:
        raise CouponInvalid("This coupon code is not valid")
    if coupon.starts_at and coupon.starts_at > now:
        raise CouponInvalid("This coupon is not active yet")
    if coupon.ends_at and coupon.ends_at < now:
        raise CouponInvalid("This coupon has expired")

    def eligible(line: CouponLine) -> bool:
        if coupon.owner_type == "seller" and line.seller_id != coupon.seller_id:
            return False
        if coupon.category_ids and line.category_id not in coupon.category_ids:
            return False
        return True

    flags = [eligible(line) for line in lines]
    base = sum(line.line_total_paise for line, ok in zip(lines, flags, strict=True) if ok)
    if base <= 0:
        raise CouponInvalid("This coupon does not apply to the items in your cart")
    if base < coupon.min_order_paise:
        raise CouponInvalid(
            f"Add items worth ₹{(coupon.min_order_paise - base) / 100:,.0f} more to use this coupon",
            extra={"min_order_paise": coupon.min_order_paise},
        )

    live = CouponRedemption.status != "void"
    if coupon.usage_limit is not None:
        used = await session.scalar(select(func.count()).where(CouponRedemption.coupon_id == coupon.id, live))
        if (used or 0) >= coupon.usage_limit:
            raise CouponInvalid("This coupon has been fully redeemed")
    if user_id is not None and coupon.per_user_limit:
        mine = await session.scalar(
            select(func.count()).where(
                CouponRedemption.coupon_id == coupon.id, CouponRedemption.user_id == user_id, live
            )
        )
        if (mine or 0) >= coupon.per_user_limit:
            raise CouponInvalid("You have already used this coupon")

    if coupon.discount_type == "percent":
        discount = base * coupon.value // 10000
    else:
        discount = coupon.value
    if coupon.max_discount_paise is not None:
        discount = min(discount, coupon.max_discount_paise)
    discount = min(discount, base)

    weights = [line.line_total_paise if ok else 0 for line, ok in zip(lines, flags, strict=True)]
    return CouponResult(
        coupon=coupon,
        discount_paise=discount,
        per_line=allocate(discount, weights),
        seller_funded=coupon.owner_type == "seller",
    )
