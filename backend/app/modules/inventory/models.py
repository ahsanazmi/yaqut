import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

TRACKING_MODES = ("tracked", "made_to_order", "unlimited")
RESERVATION_STATUSES = ("active", "committed", "released", "expired")
MOVEMENT_REASONS = (
    "initial",
    "manual_adjust",
    "reserve",
    "release",
    "expire",
    "commit_sale",
    "return_restock",
    "correction",
)


class Inventory(Base):
    """Single source of truth for stock of one variant, across every sales channel."""

    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("on_hand >= 0", name="on_hand_non_negative"),
        CheckConstraint("reserved >= 0", name="reserved_non_negative"),
        CheckConstraint("tracking_mode <> 'tracked' OR reserved <= on_hand", name="reserved_le_on_hand"),
        CheckConstraint(check_in("tracking_mode", TRACKING_MODES), name="tracking_mode"),
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), primary_key=True
    )
    tracking_mode: Mapped[str] = mapped_column(String(16), default="tracked")
    on_hand: Mapped[int] = mapped_column(Integer, default=0)
    reserved: Mapped[int] = mapped_column(Integer, default=0)
    low_stock_threshold: Mapped[int] = mapped_column(Integer, default=2)
    channel_buffer: Mapped[int] = mapped_column(Integer, default=0)  # held back from external channels
    version: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @property
    def available(self) -> int | None:
        if self.tracking_mode != "tracked":
            return None  # not stock-limited
        return self.on_hand - self.reserved


class InventoryReservation(Base):
    __tablename__ = "inventory_reservations"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(check_in("status", RESERVATION_STATUSES), name="status"),
        Index("ix_inventory_reservations_status_expires", "status", "expires_at"),
        Index("ix_inventory_reservations_source", "source_type", "source_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), index=True
    )
    quantity: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(32), default="web")
    source_type: Mapped[str] = mapped_column(String(32))  # order_item | marketplace_order_item
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String(16), default="active")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InventoryMovement(Base):
    """Append-only stock ledger."""

    __tablename__ = "inventory_movements"
    __table_args__ = (CheckConstraint(check_in("reason", MOVEMENT_REASONS), name="reason"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), index=True
    )
    delta_on_hand: Mapped[int] = mapped_column(Integer, default=0)
    delta_reserved: Mapped[int] = mapped_column(Integer, default=0)
    on_hand_after: Mapped[int] = mapped_column(Integer)
    reserved_after: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(32))
    channel: Mapped[str | None] = mapped_column(String(32))
    reference_type: Mapped[str | None] = mapped_column(String(32))
    reference_id: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(String(255))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
