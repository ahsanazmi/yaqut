"""Orders, split per seller.

One `Order` per checkout is what the customer sees and pays for. It is split into one
`SellerOrder` per seller (the fulfilment unit, with its own status, shipping and commission).
`OrderItem` rows belong to both. Every price, title and address is a snapshot taken at
checkout so later catalog edits never rewrite history.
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
    Sequence,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, Timestamps, UUIDPk, check_in

ORDER_STATUSES = (
    "pending_payment",
    "placed",
    "processing",
    "partially_shipped",
    "shipped",
    "partially_delivered",
    "delivered",
    "completed",
    "cancelled",
)
PAYMENT_METHODS = ("razorpay", "cod")
PAYMENT_STATUSES = (
    "pending",
    "paid",
    "failed",
    "expired",
    "cod_pending",
    "cod_collected",
    "partially_refunded",
    "refunded",
)
SELLER_ORDER_STATUSES = (
    "pending_payment",
    "awaiting_acceptance",
    "accepted",
    "processing",
    "ready_to_ship",
    "shipped",
    "delivered",
    "rejected",
    "cancelled",
    "return_requested",
    "returned",
    "refunded",
)
ITEM_STATUSES = ("active", "cancelled", "return_requested", "returned", "refunded")

order_number_seq = Sequence("order_number_seq", start=1001)


class Order(UUIDPk, Timestamps, Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(check_in("status", ORDER_STATUSES), name="status"),
        CheckConstraint(check_in("payment_method", PAYMENT_METHODS), name="payment_method"),
        CheckConstraint(check_in("payment_status", PAYMENT_STATUSES), name="payment_status"),
        CheckConstraint("total_paise >= 0", name="total_non_negative"),
        UniqueConstraint("customer_id", "idempotency_key"),
        Index("ix_orders_customer_created", "customer_id", "created_at"),
        Index("ix_orders_status_expires", "status", "payment_expires_at"),
    )
    order_number: Mapped[str] = mapped_column(String(32), unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(24), default="pending_payment")
    payment_method: Mapped[str] = mapped_column(String(16))
    payment_status: Mapped[str] = mapped_column(String(24), default="pending")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    subtotal_paise: Mapped[int] = mapped_column(BigInteger)  # sum of line totals before discount
    discount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0)  # included in prices (GST)
    total_paise: Mapped[int] = mapped_column(BigInteger)
    refunded_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    coupon_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("coupons.id", ondelete="SET NULL"))
    coupon_code: Mapped[str | None] = mapped_column(String(40))
    shipping_address: Mapped[dict] = mapped_column(JSONB)
    billing_address: Mapped[dict | None] = mapped_column(JSONB)
    contact_email: Mapped[str] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    customer_note: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    payment_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(255))

    seller_orders: Mapped[list["SellerOrder"]] = relationship(
        back_populates="order", lazy="selectin", order_by="SellerOrder.sub_order_number"
    )
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", lazy="selectin", order_by="OrderItem.created_at"
    )


class SellerOrder(UUIDPk, Timestamps, Base):
    __tablename__ = "seller_orders"
    __table_args__ = (
        CheckConstraint(check_in("status", SELLER_ORDER_STATUSES), name="status"),
        UniqueConstraint("order_id", "seller_id"),
        Index("ix_seller_orders_seller_status", "seller_id", "status", "created_at"),
    )
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    seller_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("seller_profiles.id", ondelete="RESTRICT"))
    sub_order_number: Mapped[str] = mapped_column(String(40), unique=True)
    status: Mapped[str] = mapped_column(String(24), default="pending_payment")
    subtotal_paise: Mapped[int] = mapped_column(BigInteger)
    discount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    seller_discount_paise: Mapped[int] = mapped_column(BigInteger, default=0)  # seller-funded share
    shipping_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger)  # what the customer pays for this part
    commission_rate_bps: Mapped[int] = mapped_column(Integer)
    commission_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    tcs_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    tds_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    seller_net_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    refunded_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    store_name: Mapped[str] = mapped_column(String(120))
    store_slug: Mapped[str] = mapped_column(String(80))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(255))
    seller_note: Mapped[str | None] = mapped_column(Text)
    ledger_accrued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    funds_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    order: Mapped[Order] = relationship(back_populates="seller_orders", lazy="raise_on_sql")
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="seller_order", lazy="selectin", order_by="OrderItem.created_at"
    )


class OrderItem(UUIDPk, Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint(check_in("status", ITEM_STATUSES), name="status"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index("ix_order_items_variant", "variant_id"),
    )
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    product_title: Mapped[str] = mapped_column(String(160))
    product_slug: Mapped[str] = mapped_column(String(180))
    variant_title: Mapped[str | None] = mapped_column(String(120))
    sku: Mapped[str] = mapped_column(String(64))
    image_key: Mapped[str | None] = mapped_column(String(255))
    hsn_code: Mapped[str | None] = mapped_column(String(8))
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=0)
    unit_price_paise: Mapped[int] = mapped_column(BigInteger)
    quantity: Mapped[int] = mapped_column(Integer)
    line_total_paise: Mapped[int] = mapped_column(BigInteger)  # unit × qty, before discount
    discount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    seller_discount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    commission_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    customization: Mapped[list] = mapped_column(JSONB, default=list)  # display snapshot
    status: Mapped[str] = mapped_column(String(24), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    order: Mapped[Order] = relationship(back_populates="items")
    seller_order: Mapped[SellerOrder] = relationship(back_populates="items")

    @property
    def net_paise(self) -> int:
        return self.line_total_paise - self.discount_paise


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    __table_args__ = (Index("ix_order_status_history_order", "order_id", "created_at"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    seller_order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seller_orders.id", ondelete="CASCADE")
    )
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str] = mapped_column(String(24))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_role: Mapped[str | None] = mapped_column(String(24))  # customer | seller | admin | system
    note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


RETURN_STATUSES = ("requested", "approved", "rejected", "received", "refunded", "cancelled")
RETURN_REASONS = ("damaged", "wrong_item", "not_as_described", "quality", "changed_mind", "other")


class ReturnRequest(UUIDPk, Timestamps, Base):
    __tablename__ = "return_requests"
    __table_args__ = (
        CheckConstraint(check_in("status", RETURN_STATUSES), name="status"),
        CheckConstraint(check_in("reason", RETURN_REASONS), name="reason"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index("ix_return_requests_seller_status", "seller_order_id", "status"),
    )
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    seller_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("seller_orders.id", ondelete="CASCADE"))
    order_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("order_items.id", ondelete="CASCADE"))
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(24))
    details: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="requested")
    refund_amount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    seller_note: Mapped[str | None] = mapped_column(String(500))
    restock: Mapped[bool | None] = mapped_column()
    refund_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("refunds.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
