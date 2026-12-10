import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.storage import public_url


class PlaceOrderIn(BaseModel):
    address_id: uuid.UUID
    payment_method: Literal["razorpay", "cod"]
    note: str | None = Field(default=None, max_length=1000)


class CouponIn(BaseModel):
    code: str = Field(min_length=2, max_length=40)


class VerifyPaymentIn(BaseModel):
    razorpay_order_id: str = Field(max_length=64)
    razorpay_payment_id: str = Field(max_length=64)
    razorpay_signature: str = Field(max_length=256)


class CancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class OrderItemOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID | None
    product_slug: str
    product_title: str
    variant_title: str | None
    sku: str
    image_url: str | None
    unit_price_paise: int
    quantity: int
    line_total_paise: int
    discount_paise: int
    tax_paise: int
    customization: list
    status: str


class HistoryOut(BaseModel):
    to_status: str
    from_status: str | None
    seller_order_id: uuid.UUID | None
    actor_role: str | None
    note: str | None
    created_at: datetime


class SellerOrderOut(BaseModel):
    id: uuid.UUID
    sub_order_number: str
    status: str
    store_name: str
    store_slug: str
    subtotal_paise: int
    discount_paise: int
    shipping_paise: int
    total_paise: int
    refunded_paise: int
    accepted_at: datetime | None
    shipped_at: datetime | None
    delivered_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    items: list[OrderItemOut]


class OrderSummaryOut(BaseModel):
    id: uuid.UUID
    order_number: str
    status: str
    payment_method: str
    payment_status: str
    total_paise: int
    item_count: int
    first_item_title: str | None
    first_item_image: str | None
    store_count: int
    created_at: datetime
    placed_at: datetime | None


class OrderOut(BaseModel):
    id: uuid.UUID
    order_number: str
    status: str
    payment_method: str
    payment_status: str
    subtotal_paise: int
    discount_paise: int
    shipping_paise: int
    tax_paise: int
    total_paise: int
    refunded_paise: int
    coupon_code: str | None
    shipping_address: dict
    contact_email: str
    contact_phone: str | None
    customer_note: str | None
    payment_expires_at: datetime | None
    created_at: datetime
    placed_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    can_pay: bool
    can_cancel: bool
    seller_orders: list[SellerOrderOut]
    history: list[HistoryOut] = []


def item_out(i) -> OrderItemOut:
    return OrderItemOut(
        id=i.id,
        product_id=i.product_id,
        product_slug=i.product_slug,
        product_title=i.product_title,
        variant_title=i.variant_title,
        sku=i.sku,
        image_url=public_url(i.image_key) if i.image_key else None,
        unit_price_paise=i.unit_price_paise,
        quantity=i.quantity,
        line_total_paise=i.line_total_paise,
        discount_paise=i.discount_paise,
        tax_paise=i.tax_paise,
        customization=i.customization or [],
        status=i.status,
    )


def seller_order_out(so) -> SellerOrderOut:
    return SellerOrderOut(
        id=so.id,
        sub_order_number=so.sub_order_number,
        status=so.status,
        store_name=so.store_name,
        store_slug=so.store_slug,
        subtotal_paise=so.subtotal_paise,
        discount_paise=so.discount_paise,
        shipping_paise=so.shipping_paise,
        total_paise=so.total_paise,
        refunded_paise=so.refunded_paise,
        accepted_at=so.accepted_at,
        shipped_at=so.shipped_at,
        delivered_at=so.delivered_at,
        cancelled_at=so.cancelled_at,
        cancel_reason=so.cancel_reason,
        items=[item_out(i) for i in so.items],
    )


def summary_out(o) -> OrderSummaryOut:
    first = o.items[0] if o.items else None
    return OrderSummaryOut(
        id=o.id,
        order_number=o.order_number,
        status=o.status,
        payment_method=o.payment_method,
        payment_status=o.payment_status,
        total_paise=o.total_paise,
        item_count=sum(i.quantity for i in o.items),
        first_item_title=first.product_title if first else None,
        first_item_image=public_url(first.image_key) if first and first.image_key else None,
        store_count=len(o.seller_orders),
        created_at=o.created_at,
        placed_at=o.placed_at,
    )
