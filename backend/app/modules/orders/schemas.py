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
    returnable_quantity: int = 0


class HistoryOut(BaseModel):
    to_status: str
    from_status: str | None
    actor_role: str | None
    note: str | None
    created_at: datetime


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
    processing_at: datetime | None
    packed_at: datetime | None
    shipped_at: datetime | None
    delivered_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    can_pay: bool
    can_cancel: bool
    return_deadline: datetime | None = None
    items: list[OrderItemOut]
    shipments: list["ShipmentOut"] = []
    returns: list["ReturnOut"] = []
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
        created_at=o.created_at,
        placed_at=o.placed_at,
    )


# ---------------------------------------------------------------- fulfilment & returns


class ShipmentOut(BaseModel):
    id: uuid.UUID
    direction: str
    provider: str
    carrier: str
    tracking_number: str
    tracking_url: str | None
    status: str
    shipped_at: datetime | None
    delivered_at: datetime | None
    events: list


class ReturnOut(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    order_item_id: uuid.UUID
    quantity: int
    reason: str
    details: str | None
    status: str
    refund_amount_paise: int
    staff_note: str | None
    restock: bool | None
    created_at: datetime
    decided_at: datetime | None
    received_at: datetime | None
    product_title: str | None = None
    image_url: str | None = None
    order_number: str | None = None


class ReturnIn(BaseModel):
    order_item_id: uuid.UUID
    quantity: int = Field(ge=1, le=100)
    reason: Literal["damaged", "wrong_item", "not_as_described", "quality", "changed_mind", "other"]
    details: str | None = Field(default=None, max_length=2000)


class ShipIn(BaseModel):
    carrier: str = Field(min_length=2, max_length=80)
    tracking_number: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9\-]+$")
    tracking_url: str | None = Field(default=None, max_length=500, pattern=r"^https://")
    weight_grams: int | None = Field(default=None, ge=1, le=100000)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


class NoteIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ReturnDecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


class ReceiveReturnIn(BaseModel):
    restock: bool  # an explicit decision every time: only resaleable items go back into stock


class AdvanceIn(BaseModel):
    status: Literal["processing", "packed", "ready_for_dispatch"]
    note: str | None = Field(default=None, max_length=500)


class InternalNoteIn(BaseModel):
    note: str | None = Field(default=None, max_length=4000)


def shipment_out(s) -> ShipmentOut:
    return ShipmentOut.model_validate(s, from_attributes=True)


def return_out(r, item=None, order_number=None) -> ReturnOut:
    out = ReturnOut.model_validate(r, from_attributes=True)
    if item is not None:
        out.product_title = item.product_title
        out.image_url = public_url(item.image_key) if item.image_key else None
    out.order_number = order_number
    return out


OrderOut.model_rebuild()
