import re
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
PIN_RE = re.compile(r"^[1-9][0-9]{5}$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class AddressIn(BaseModel):
    line1: str = Field(min_length=3, max_length=200)
    line2: str | None = Field(default=None, max_length=200)
    city: str = Field(min_length=2, max_length=80)
    state: str = Field(min_length=2, max_length=80)
    postal_code: str

    @field_validator("postal_code")
    @classmethod
    def _pin(cls, v: str) -> str:
        v = v.strip()
        if not PIN_RE.match(v):
            raise ValueError("Enter a valid 6-digit PIN code")
        return v


class SellerApplicationIn(BaseModel):
    shop_name: str = Field(min_length=2, max_length=120)
    shop_slug: str | None = Field(default=None, max_length=60)
    tagline: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    legal_name: str = Field(min_length=2, max_length=160)
    business_type: str = "individual"
    contact_phone: str
    pan: str
    gstin: str | None = None
    address: AddressIn

    @field_validator("pan")
    @classmethod
    def _pan(cls, v: str) -> str:
        v = v.strip().upper()
        if not PAN_RE.match(v):
            raise ValueError("Enter a valid PAN (e.g. ABCDE1234F)")
        return v

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str | None) -> str | None:
        if not v:
            return None
        v = v.strip().upper()
        if not GSTIN_RE.match(v):
            raise ValueError("Enter a valid 15-character GSTIN")
        return v

    @field_validator("contact_phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        v = v.replace(" ", "").replace("-", "")
        if not re.match(r"^\+?[0-9]{10,15}$", v):
            raise ValueError("Enter a valid phone number")
        return v

    @field_validator("shop_slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        if not v:
            return None
        v = v.strip().lower()
        if not SLUG_RE.match(v) or len(v) < 3:
            raise ValueError("Use 3+ lowercase letters, numbers and hyphens")
        return v

    @field_validator("business_type")
    @classmethod
    def _bt(cls, v: str) -> str:
        from app.modules.sellers.models import BUSINESS_TYPES

        if v not in BUSINESS_TYPES:
            raise ValueError("Invalid business type")
        return v


class PayoutAccountIn(BaseModel):
    account_holder: str = Field(min_length=2, max_length=120)
    account_number: str
    ifsc: str
    bank_name: str | None = Field(default=None, max_length=120)
    upi_id: str | None = Field(default=None, max_length=80)

    @field_validator("account_number")
    @classmethod
    def _acct(cls, v: str) -> str:
        v = v.replace(" ", "")
        if not re.match(r"^[0-9]{9,18}$", v):
            raise ValueError("Enter a valid bank account number")
        return v

    @field_validator("ifsc")
    @classmethod
    def _ifsc(cls, v: str) -> str:
        v = v.strip().upper()
        if not IFSC_RE.match(v):
            raise ValueError("Enter a valid IFSC code")
        return v


class StoreUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    tagline: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    city: str | None = Field(default=None, max_length=80)
    return_policy: str | None = Field(default=None, max_length=2000)
    shipping_policy: str | None = Field(default=None, max_length=2000)


class DocumentOut(BaseModel):
    id: uuid.UUID
    doc_type: str
    status: str
    original_name: str | None
    content_type: str
    review_note: str | None
    created_at: datetime


class PayoutAccountOut(BaseModel):
    account_holder: str
    account_last4: str
    ifsc: str
    bank_name: str | None
    upi_id: str | None
    verified: bool


class StoreOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    tagline: str | None
    description: str | None
    city: str | None
    logo_url: str | None
    banner_url: str | None
    policies: dict
    rating_avg: float
    rating_count: int


class SellerOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    status: str
    legal_name: str
    business_type: str
    contact_phone: str
    pan_last4: str | None
    gstin: str | None
    address: dict
    rejection_reason: str | None
    commission_rate_bps: int | None
    submitted_at: datetime | None
    approved_at: datetime | None
    created_at: datetime
    store: StoreOut | None
    documents: list[DocumentOut]
    payout_account: PayoutAccountOut | None
    missing_requirements: list[str] = []


class AdminSellerRow(BaseModel):
    id: uuid.UUID
    status: str
    legal_name: str
    shop_name: str | None
    shop_slug: str | None
    email: str
    contact_phone: str
    gstin: str | None
    product_count: int = 0
    submitted_at: datetime | None
    created_at: datetime


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class CommissionIn(BaseModel):
    commission_rate_bps: int | None = Field(default=None, ge=0, le=10000)


class DocumentReviewIn(BaseModel):
    status: str = Field(pattern="^(verified|rejected)$")
    note: str | None = Field(default=None, max_length=1000)
