"""Buyer–seller conversations, optionally about a product or a specific parcel."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPk, check_in


class Conversation(UUIDPk, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(check_in("status", ("open", "closed")), name="status"),
        Index("ix_conversations_customer", "customer_id", "last_message_at"),
        Index("ix_conversations_seller", "seller_id", "last_message_at"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    seller_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("seller_profiles.id", ondelete="CASCADE"))
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))
    seller_order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="SET NULL")
    )
    subject: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(8), default="open")
    customer_unread: Mapped[int] = mapped_column(Integer, default=0)
    seller_unread: Mapped[int] = mapped_column(Integer, default=0)
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_message_preview: Mapped[str] = mapped_column(String(160), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Message(UUIDPk, Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(check_in("sender_role", ("customer", "seller", "admin")), name="sender_role"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    sender_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    sender_role: Mapped[str] = mapped_column(String(8))
    body: Mapped[str] = mapped_column(Text)
    redacted: Mapped[bool] = mapped_column(default=False)  # contact details were masked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
