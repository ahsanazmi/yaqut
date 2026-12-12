import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.catalog.models import (
    CUSTOM_FIELD_TYPES,
    LANGUAGES,
    PRODUCT_TYPES,
    SCRIPT_STYLES,
    STOCK_DISPLAY,
)
from app.modules.inventory.models import TRACKING_MODES


class OptionIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    values: list[str] = Field(min_length=1, max_length=30)

    @field_validator("values")
    @classmethod
    def _vals(cls, v: list[str]) -> list[str]:
        cleaned = [x.strip() for x in v if x.strip()]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Option values must be unique")
        if any(len(x) > 60 for x in cleaned):
            raise ValueError("Option values must be at most 60 characters")
        return cleaned


class VariantIn(BaseModel):
    id: uuid.UUID | None = None
    sku: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._\-/]+$")
    option1: str | None = None
    option2: str | None = None
    option3: str | None = None
    price_paise: int = Field(gt=0, le=1_000_000_000)
    compare_at_price_paise: int | None = Field(default=None, gt=0)
    weight_grams: int | None = Field(default=None, gt=0, le=200_000)
    length_mm: int | None = Field(default=None, gt=0, le=10_000)
    width_mm: int | None = Field(default=None, gt=0, le=10_000)
    height_mm: int | None = Field(default=None, gt=0, le=10_000)
    stock: int = Field(default=0, ge=0, le=1_000_000)  # opening stock for new variants only
    tracking_mode: str = "tracked"
    low_stock_threshold: int = Field(default=2, ge=0, le=10_000)
    is_active: bool = True

    @model_validator(mode="after")
    def _check(self):
        if self.compare_at_price_paise is not None and self.compare_at_price_paise < self.price_paise:
            raise ValueError("Compare-at price must be greater than or equal to the price")
        if self.tracking_mode not in TRACKING_MODES:
            raise ValueError("Invalid tracking mode")
        return self


class CustomFieldIn(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    field_type: str
    required: bool = False
    max_length: int | None = Field(default=None, ge=1, le=500)
    choices: list[str] = Field(default_factory=list, max_length=30)
    price_delta_paise: int = Field(default=0, ge=0, le=100_000_000)
    help_text: str | None = Field(default=None, max_length=200)
    rtl: bool = False

    @model_validator(mode="after")
    def _check(self):
        if self.field_type not in CUSTOM_FIELD_TYPES:
            raise ValueError("Invalid custom field type")
        if self.field_type == "select" and not self.choices:
            raise ValueError("Select fields need at least one choice")
        return self


class ProductIn(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    subtitle: str | None = Field(default=None, max_length=200)
    description: str = Field(default="", max_length=20_000)
    category_id: int
    product_type: str = "physical"
    script_style: str | None = None
    language: str | None = None
    materials: str | None = Field(default=None, max_length=200)
    care_instructions: str | None = Field(default=None, max_length=2000)
    shipping_note: str | None = Field(default=None, max_length=300)
    stock_display: str = "low_stock"
    seo_title: str | None = Field(default=None, max_length=160)
    seo_description: str | None = Field(default=None, max_length=320)
    hsn_code: str | None = Field(default=None, pattern=r"^[0-9]{4,8}$")
    tax_rate_bps: int = Field(default=0, ge=0, le=2800)
    lead_time_days: int = Field(default=2, ge=0, le=90)
    is_returnable: bool = True
    is_featured: bool = False
    tags: list[str] = Field(default_factory=list, max_length=15)
    options: list[OptionIn] = Field(default_factory=list, max_length=3)
    variants: list[VariantIn] = Field(min_length=1, max_length=100)
    custom_fields: list[CustomFieldIn] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _check(self):
        if self.product_type not in PRODUCT_TYPES:
            raise ValueError("Invalid product type")
        if self.script_style and self.script_style not in SCRIPT_STYLES:
            raise ValueError("Invalid script style")
        if self.language and self.language not in LANGUAGES:
            raise ValueError("Invalid language")
        if self.stock_display not in STOCK_DISPLAY:
            raise ValueError("Invalid stock display")
        names = [o.name.lower() for o in self.options]
        if len(set(names)) != len(names):
            raise ValueError("Option names must be unique")
        skus = [v.sku.lower() for v in self.variants]
        if len(set(skus)) != len(skus):
            raise ValueError("SKUs must be unique within the product")
        if not self.options and len(self.variants) > 1:
            raise ValueError("Define options (e.g. Size) to offer more than one variant")
        combos = set()
        for v in self.variants:
            values = (v.option1, v.option2, v.option3)
            for i, opt in enumerate(self.options):
                if values[i] not in opt.values:
                    raise ValueError(f"Variant {v.sku}: '{opt.name}' must be one of {opt.values}")
            for i in range(len(self.options), 3):
                if values[i]:
                    raise ValueError(f"Variant {v.sku} has a value for an undefined option")
            key = values[: len(self.options)]
            if key in combos:
                raise ValueError("Each variant must have a unique combination of options")
            combos.add(key)
        self.tags = list(dict.fromkeys(t.strip().lower() for t in self.tags if t.strip()))[:15]
        return self


class ImageOut(BaseModel):
    id: uuid.UUID
    url: str
    alt_text: str | None
    width: int | None
    height: int | None
    sort_order: int


class VariantOut(BaseModel):
    id: uuid.UUID
    sku: str
    title: str
    option1: str | None
    option2: str | None
    option3: str | None
    price_paise: int
    compare_at_price_paise: int | None
    weight_grams: int | None
    length_mm: int | None
    width_mm: int | None
    height_mm: int | None
    is_active: bool
    tracking_mode: str
    stock: int | None  # on hand (admin view)
    reserved: int | None = None
    available: int | None  # admin: exact (None = not stock-limited); public: per stock_display
    in_stock: bool = True
    low_stock_threshold: int | None = None


class CustomFieldOut(CustomFieldIn):
    id: uuid.UUID


class CategoryOut(BaseModel):
    id: int
    parent_id: int | None
    slug: str
    name: str
    description: str | None
    image_url: str | None
    sort_order: int
    is_active: bool
    product_count: int | None = None


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    parent_id: int | None = None
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int = 0
    is_active: bool = True
    seo_title: str | None = Field(default=None, max_length=160)
    seo_description: str | None = Field(default=None, max_length=320)


class ProductOut(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    subtitle: str | None
    description: str
    status: str
    product_type: str
    category: CategoryOut
    script_style: str | None
    language: str | None
    materials: str | None
    care_instructions: str | None
    shipping_note: str | None
    stock_display: str
    seo_title: str | None
    seo_description: str | None
    hsn_code: str | None
    tax_rate_bps: int
    lead_time_days: int
    is_returnable: bool
    is_featured: bool
    tags: list[str]
    options: list[dict]
    images: list[ImageOut]
    variants: list[VariantOut]
    custom_fields: list[CustomFieldOut]
    min_price_paise: int
    rating_avg: float
    rating_count: int
    sales_count: int
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ProductCard(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    subtitle: str | None
    image_url: str | None
    image_alt: str | None
    price_paise: int
    compare_at_price_paise: int | None
    rating_avg: float
    rating_count: int
    status: str
    in_stock: bool = True
    is_customizable: bool = False
    stock_total: int | None = None  # admin list view
    created_at: datetime


class StockAdjustIn(BaseModel):
    on_hand: int | None = Field(default=None, ge=0, le=1_000_000)
    delta: int | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    tracking_mode: str | None = None
    low_stock_threshold: int | None = Field(default=None, ge=0, le=10_000)
    note: str = Field(min_length=3, max_length=255)  # every manual change needs a reason


class ImageOrderIn(BaseModel):
    image_ids: list[uuid.UUID]


class ImageAltIn(BaseModel):
    alt_text: str | None = Field(default=None, max_length=200)
