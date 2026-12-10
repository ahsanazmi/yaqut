"""Shipments for seller orders (forward deliveries and customer returns)."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk, check_in

DIRECTIONS = ("forward", "return")
SHIPMENT_STATUSES = (
    "created",
    "in_transit",
    "out_for_delivery",
    "delivered",
    "failed",
    "returned",
    "cancelled",
)


class Shipment(UUIDPk, Timestamps, Base):
    __tablename__ = "shipments"
    __table_args__ = (
        CheckConstraint(check_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(check_in("status", SHIPMENT_STATUSES), name="status"),
    )
    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="CASCADE"), index=True
    )
    return_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("return_requests.id", ondelete="SET NULL")
    )
    direction: Mapped[str] = mapped_column(String(16), default="forward")
    provider: Mapped[str] = mapped_column(String(32), default="manual")
    carrier: Mapped[str] = mapped_column(String(80))
    tracking_number: Mapped[str] = mapped_column(String(80))
    tracking_url: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(24), default="in_transit")
    weight_grams: Mapped[int | None] = mapped_column(Integer)
    events: Mapped[list] = mapped_column(JSONB, default=list)  # [{at, status, note}]
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
