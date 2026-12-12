import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, Timestamps, UUIDPk, check_in

PRODUCT_STATUSES = ("draft", "active", "inactive", "archived")
STOCK_DISPLAY = ("hidden", "in_stock_only", "low_stock", "exact")
PRODUCT_TYPES = ("physical", "made_to_order", "digital")
CUSTOM_FIELD_TYPES = ("text", "textarea", "select", "dimensions")
SCRIPT_STYLES = ("naskh", "thuluth", "diwani", "kufic", "nastaliq", "ruqah", "maghrebi", "modern", "other")
LANGUAGES = ("arabic", "urdu", "persian", "english", "other")


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )
    slug: Mapped[str] = mapped_column(CITEXT, unique=True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(Text)
    image_key: Mapped[str | None] = mapped_column(String(255))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    seo_title: Mapped[str | None] = mapped_column(String(160))
    seo_description: Mapped[str | None] = mapped_column(String(320))


product_tags = Table(
    "product_tags",
    Base.metadata,
    Column("product_id", ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True, index=True),
)


class Tag(Base):
    __tablename__ = "tags"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(CITEXT, unique=True)
    name: Mapped[str] = mapped_column(String(60))


class Product(UUIDPk, Timestamps, Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(check_in("status", PRODUCT_STATUSES), name="status"),
        CheckConstraint(check_in("product_type", PRODUCT_TYPES), name="product_type"),
        CheckConstraint("tax_rate_bps BETWEEN 0 AND 10000", name="tax_rate"),
        Index("ix_products_listing", "status", "category_id", "published_at"),
        CheckConstraint(check_in("stock_display", STOCK_DISPLAY), name="stock_display"),
        Index("ix_products_search", "search_vector", postgresql_using="gin"),
        Index(
            "ix_products_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    slug: Mapped[str] = mapped_column(CITEXT, unique=True)
    title: Mapped[str] = mapped_column(String(160))
    subtitle: Mapped[str | None] = mapped_column(String(200))  # e.g. the calligraphic text in Arabic/Urdu
    description: Mapped[str] = mapped_column(Text, default="")  # sanitized HTML
    product_type: Mapped[str] = mapped_column(String(16), default="physical")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    script_style: Mapped[str | None] = mapped_column(String(16))
    language: Mapped[str | None] = mapped_column(String(16))
    materials: Mapped[str | None] = mapped_column(String(200))
    care_instructions: Mapped[str | None] = mapped_column(Text)  # plain text with line breaks
    shipping_note: Mapped[str | None] = mapped_column(String(300))  # e.g. "Ships framed, insured"
    # How much stock information customers see on the product page.
    stock_display: Mapped[str] = mapped_column(String(16), default="low_stock")
    seo_title: Mapped[str | None] = mapped_column(String(160))
    seo_description: Mapped[str | None] = mapped_column(String(320))
    hsn_code: Mapped[str | None] = mapped_column(String(8))
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=0)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=2)
    is_returnable: Mapped[bool] = mapped_column(Boolean, default=True)
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False)
    options: Mapped[list] = mapped_column(
        JSONB, default=list
    )  # [{"name": "Size", "values": ["A3","A2"]}] (max 3)
    min_price_paise: Mapped[int] = mapped_column(BigInteger, default=0)  # denormalized for sort/filter
    rating_avg: Mapped[Decimal] = mapped_column(Numeric(3, 2), default=0)
    rating_count: Mapped[int] = mapped_column(Integer, default=0)
    sales_count: Mapped[int] = mapped_column(Integer, default=0)
    view_count: Mapped[int] = mapped_column(Integer, default=0)
    search_text: Mapped[str] = mapped_column(Text, default="")
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', coalesce(search_text, ''))", persisted=True)
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    category: Mapped[Category] = relationship(lazy="joined")
    images: Mapped[list["ProductImage"]] = relationship(
        order_by="ProductImage.sort_order", lazy="selectin", cascade="all, delete-orphan"
    )
    variants: Mapped[list["ProductVariant"]] = relationship(
        order_by="ProductVariant.position", lazy="selectin", back_populates="product"
    )
    custom_fields: Mapped[list["ProductCustomField"]] = relationship(
        order_by="ProductCustomField.position", lazy="selectin", cascade="all, delete-orphan"
    )
    tags: Mapped[list[Tag]] = relationship(secondary=product_tags, lazy="selectin")


class ProductImage(UUIDPk, Base):
    __tablename__ = "product_images"
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    storage_key: Mapped[str] = mapped_column(String(255))
    alt_text: Mapped[str | None] = mapped_column(String(200))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ProductVariant(UUIDPk, Timestamps, Base):
    """Sellable unit. Every product has at least one variant (the default)."""

    __tablename__ = "product_variants"
    __table_args__ = (
        UniqueConstraint("sku", name="uq_product_variants_sku"),
        CheckConstraint("price_paise > 0", name="price_positive"),
        CheckConstraint(
            "compare_at_price_paise IS NULL OR compare_at_price_paise >= price_paise", name="compare_at"
        ),
    )
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    sku: Mapped[str] = mapped_column(String(64))
    option1: Mapped[str | None] = mapped_column(String(60))
    option2: Mapped[str | None] = mapped_column(String(60))
    option3: Mapped[str | None] = mapped_column(String(60))
    price_paise: Mapped[int] = mapped_column(BigInteger)
    compare_at_price_paise: Mapped[int | None] = mapped_column(BigInteger)  # MRP / pre-discount price
    weight_grams: Mapped[int | None] = mapped_column(Integer)
    length_mm: Mapped[int | None] = mapped_column(Integer)
    width_mm: Mapped[int | None] = mapped_column(Integer)
    height_mm: Mapped[int | None] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    product: Mapped[Product] = relationship(back_populates="variants")

    @property
    def title(self) -> str:
        return " / ".join(o for o in (self.option1, self.option2, self.option3) if o) or "Default"


class ProductCustomField(UUIDPk, Base):
    """Buyer-provided personalisation: custom text (Arabic/Urdu), dimensions, choices."""

    __tablename__ = "product_custom_fields"
    __table_args__ = (CheckConstraint(check_in("field_type", CUSTOM_FIELD_TYPES), name="field_type"),)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(80))
    field_type: Mapped[str] = mapped_column(String(16))
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    max_length: Mapped[int | None] = mapped_column(Integer)
    choices: Mapped[list] = mapped_column(JSONB, default=list)
    price_delta_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    help_text: Mapped[str | None] = mapped_column(String(200))
    rtl: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=0)
