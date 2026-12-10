"""Centralized inventory: the only code allowed to change stock counters.

Every sales channel (website checkout, imported marketplace orders, returns, manual edits)
goes through these functions, so stock can never be oversold by concurrent buyers:
reservations use a single conditional UPDATE (`available >= qty`) rather than
read-then-write, and multi-line reservations lock rows in variant-id order to avoid deadlocks.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.modules.inventory.models import Inventory, InventoryMovement, InventoryReservation
from app.modules.platform.service import emit


class OutOfStock(Conflict):
    code = "out_of_stock"
    title = "Out of stock"


@dataclass
class ReserveLine:
    variant_id: uuid.UUID
    quantity: int
    source_id: uuid.UUID


def _now() -> datetime:
    return datetime.now(UTC)


def _movement(inv: Inventory | dict, variant_id, d_on_hand, d_reserved, reason, **kw) -> InventoryMovement:
    on_hand = inv["on_hand"] if isinstance(inv, dict) else inv.on_hand
    reserved = inv["reserved"] if isinstance(inv, dict) else inv.reserved
    return InventoryMovement(
        variant_id=variant_id,
        delta_on_hand=d_on_hand,
        delta_reserved=d_reserved,
        on_hand_after=on_hand,
        reserved_after=reserved,
        reason=reason,
        **kw,
    )


def _changed(session: AsyncSession, variant_ids: Iterable[uuid.UUID], cause: str) -> None:
    for vid in set(variant_ids):
        emit(session, "inventory.changed", "variant", vid, variant_id=vid, cause=cause)


async def create_inventory(
    session: AsyncSession,
    variant_id: uuid.UUID,
    *,
    tracking_mode: str = "tracked",
    on_hand: int = 0,
    low_stock_threshold: int = 2,
    actor_id: uuid.UUID | None = None,
) -> Inventory:
    inv = Inventory(
        variant_id=variant_id,
        tracking_mode=tracking_mode,
        on_hand=on_hand,
        reserved=0,
        low_stock_threshold=low_stock_threshold,
    )
    session.add(inv)
    session.add(_movement(inv, variant_id, on_hand, 0, "initial", actor_user_id=actor_id))
    return inv


async def adjust_stock(
    session: AsyncSession,
    variant_id: uuid.UUID,
    *,
    set_on_hand: int | None = None,
    delta: int | None = None,
    tracking_mode: str | None = None,
    low_stock_threshold: int | None = None,
    channel_buffer: int | None = None,
    actor_id: uuid.UUID | None = None,
    note: str | None = None,
    reason: str = "manual_adjust",
) -> Inventory:
    inv = await session.scalar(select(Inventory).where(Inventory.variant_id == variant_id).with_for_update())
    if inv is None:
        raise NotFound("Inventory record not found")
    if tracking_mode:
        inv.tracking_mode = tracking_mode
    if low_stock_threshold is not None:
        inv.low_stock_threshold = max(0, low_stock_threshold)
    if channel_buffer is not None:
        inv.channel_buffer = max(0, channel_buffer)
    new_on_hand = inv.on_hand
    if set_on_hand is not None:
        new_on_hand = set_on_hand
    elif delta is not None:
        new_on_hand = inv.on_hand + delta
    if new_on_hand < 0:
        raise ValidationFailed("Stock cannot be negative")
    if inv.tracking_mode == "tracked" and new_on_hand < inv.reserved:
        raise ValidationFailed(
            f"{inv.reserved} unit(s) are reserved by open orders; stock cannot go below that",
            code="below_reserved",
        )
    d = new_on_hand - inv.on_hand
    inv.on_hand = new_on_hand
    inv.version += 1
    if d:
        session.add(_movement(inv, variant_id, d, 0, reason, actor_user_id=actor_id, note=note))
    _changed(session, [variant_id], reason)
    return inv


async def reserve(
    session: AsyncSession,
    lines: Sequence[ReserveLine],
    *,
    channel: str,
    source_type: str,
    ttl: timedelta | None,
) -> list[InventoryReservation]:
    """Atomically reserve stock for all lines, or raise OutOfStock (caller rolls back)."""
    # Aggregate per variant and lock in a stable order.
    totals: dict[uuid.UUID, int] = {}
    for line in lines:
        if line.quantity <= 0:
            raise ValidationFailed("Quantity must be positive")
        totals[line.variant_id] = totals.get(line.variant_id, 0) + line.quantity

    tbl = Inventory.__table__
    for variant_id in sorted(totals, key=str):
        qty = totals[variant_id]
        row = (
            (
                await session.execute(
                    update(tbl)
                    .where(
                        tbl.c.variant_id == variant_id,
                        (tbl.c.tracking_mode != "tracked") | (tbl.c.on_hand - tbl.c.reserved >= qty),
                    )
                    .values(
                        reserved=tbl.c.reserved + case((tbl.c.tracking_mode == "tracked", qty), else_=0),
                        version=tbl.c.version + 1,
                    )
                    .returning(tbl.c.on_hand, tbl.c.reserved, tbl.c.tracking_mode)
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            current = await session.get(Inventory, variant_id)
            available = (current.on_hand - current.reserved) if current else 0
            raise OutOfStock(
                f"Only {max(available, 0)} left in stock" if available > 0 else "This item is out of stock",
                extra={"variant_id": str(variant_id), "available": max(available, 0)},
            )
        if row["tracking_mode"] == "tracked":
            session.add(
                _movement(row, variant_id, 0, qty, "reserve", channel=channel, reference_type=source_type)
            )

    expires = _now() + ttl if ttl else None
    reservations = [
        InventoryReservation(
            variant_id=line.variant_id,
            quantity=line.quantity,
            channel=channel,
            source_type=source_type,
            source_id=line.source_id,
            status="active",
            expires_at=expires,
        )
        for line in lines
    ]
    session.add_all(reservations)
    _changed(session, totals.keys(), "reserve")
    return reservations


async def _resolve(
    session: AsyncSession, reservations: Sequence[InventoryReservation], new_status: str, reason: str
) -> int:
    tbl = Inventory.__table__
    touched: list[uuid.UUID] = []
    for res in sorted(reservations, key=lambda r: str(r.variant_id)):
        if res.status != "active":
            continue  # idempotent
        if new_status == "committed":
            values = {
                "on_hand": case(
                    (tbl.c.tracking_mode == "tracked", tbl.c.on_hand - res.quantity), else_=tbl.c.on_hand
                ),
                "reserved": case(
                    (tbl.c.tracking_mode == "tracked", tbl.c.reserved - res.quantity), else_=tbl.c.reserved
                ),
            }
            d_on_hand, d_reserved = -res.quantity, -res.quantity
        else:
            values = {
                "reserved": case(
                    (tbl.c.tracking_mode == "tracked", tbl.c.reserved - res.quantity), else_=tbl.c.reserved
                )
            }
            d_on_hand, d_reserved = 0, -res.quantity
        row = (
            (
                await session.execute(
                    update(tbl)
                    .where(tbl.c.variant_id == res.variant_id)
                    .values(**values, version=tbl.c.version + 1)
                    .returning(tbl.c.on_hand, tbl.c.reserved, tbl.c.tracking_mode)
                )
            )
            .mappings()
            .first()
        )
        res.status = new_status
        res.resolved_at = _now()
        if row and row["tracking_mode"] == "tracked":
            session.add(
                _movement(
                    row,
                    res.variant_id,
                    d_on_hand,
                    d_reserved,
                    reason,
                    channel=res.channel,
                    reference_type=res.source_type,
                    reference_id=str(res.source_id),
                )
            )
        touched.append(res.variant_id)
    if touched:
        _changed(session, touched, reason)
    return len(touched)


async def lock_reservations(
    session: AsyncSession, source_type: str, source_ids: Sequence[uuid.UUID]
) -> list[InventoryReservation]:
    if not source_ids:
        return []
    return list(
        (
            await session.scalars(
                select(InventoryReservation)
                .where(
                    InventoryReservation.source_type == source_type,
                    InventoryReservation.source_id.in_(source_ids),
                )
                .with_for_update()
            )
        ).all()
    )


async def commit_reservations(session: AsyncSession, reservations: Sequence[InventoryReservation]) -> int:
    """Convert reserved units into a sale (on_hand and reserved both decrease)."""
    return await _resolve(session, reservations, "committed", "commit_sale")


async def release_reservations(
    session: AsyncSession, reservations: Sequence[InventoryReservation], *, expired: bool = False
) -> int:
    return await _resolve(
        session, reservations, "expired" if expired else "released", "expire" if expired else "release"
    )


async def restock(
    session: AsyncSession, variant_id: uuid.UUID, quantity: int, *, reference_type: str, reference_id: str
) -> None:
    """Put returned units back on the shelf."""
    tbl = Inventory.__table__
    row = (
        (
            await session.execute(
                update(tbl)
                .where(tbl.c.variant_id == variant_id, tbl.c.tracking_mode == "tracked")
                .values(on_hand=tbl.c.on_hand + quantity, version=tbl.c.version + 1)
                .returning(tbl.c.on_hand, tbl.c.reserved, tbl.c.tracking_mode)
            )
        )
        .mappings()
        .first()
    )
    if row:
        session.add(
            _movement(
                row,
                variant_id,
                quantity,
                0,
                "return_restock",
                reference_type=reference_type,
                reference_id=reference_id,
            )
        )
        _changed(session, [variant_id], "return_restock")


async def expire_stale_reservations(session: AsyncSession, limit: int = 500) -> list[InventoryReservation]:
    stale = list(
        (
            await session.scalars(
                select(InventoryReservation)
                .where(InventoryReservation.status == "active", InventoryReservation.expires_at < _now())
                .order_by(InventoryReservation.expires_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
    )
    await release_reservations(session, stale, expired=True)
    return stale


async def available_map(
    session: AsyncSession, variant_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, Inventory]:
    if not variant_ids:
        return {}
    rows = (await session.scalars(select(Inventory).where(Inventory.variant_id.in_(variant_ids)))).all()
    return {r.variant_id: r for r in rows}
