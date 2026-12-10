import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, Timestamps, UUIDPk, check_in

SELLER_STATUSES = ("draft", "submitted", "approved", "rejected", "suspended")
BUSINESS_TYPES = ("individual", "proprietorship", "partnership", "llp", "company")
DOC_TYPES = ("pan_card", "gst_certificate", "id_proof", "address_proof", "cancelled_cheque", "other")
DOC_STATUSES = ("pending", "verified", "rejected")


class SellerProfile(UUIDPk, Timestamps, Base):
    __tablename__ = "seller_profiles"
    __table_args__ = (
        CheckConstraint(check_in("status", SELLER_STATUSES), name="status"),
        CheckConstraint(check_in("business_type", BUSINESS_TYPES), name="business_type"),
        CheckConstraint(
            "commission_rate_bps IS NULL OR commission_rate_bps BETWEEN 0 AND 10000", name="commission"
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), unique=True)
    legal_name: Mapped[str] = mapped_column(String(160))
    business_type: Mapped[str] = mapped_column(String(20), default="individual")
    contact_phone: Mapped[str] = mapped_column(String(20))
    pan_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    pan_last4: Mapped[str | None] = mapped_column(String(4))
    gstin: Mapped[str | None] = mapped_column(String(15))
    address: Mapped[dict] = mapped_column(JSONB, default=dict)  # registered business / pickup address
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    commission_rate_bps: Mapped[int | None] = mapped_column(Integer)  # override; NULL = platform default
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    store: Mapped["SellerStore"] = relationship(back_populates="seller", uselist=False, lazy="selectin")
    documents: Mapped[list["SellerDocument"]] = relationship(back_populates="seller", lazy="selectin")
    payout_account: Mapped["SellerPayoutAccount | None"] = relationship(uselist=False, lazy="selectin")


class SellerStore(UUIDPk, Timestamps, Base):
    __tablename__ = "seller_stores"
    seller_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_profiles.id", ondelete="CASCADE"), unique=True
    )
    slug: Mapped[str] = mapped_column(CITEXT, unique=True)
    name: Mapped[str] = mapped_column(String(120))
    tagline: Mapped[str | None] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    logo_key: Mapped[str | None] = mapped_column(String(255))
    banner_key: Mapped[str | None] = mapped_column(String(255))
    policies: Mapped[dict] = mapped_column(JSONB, default=dict)  # {"returns": "...", "shipping": "..."}
    city: Mapped[str | None] = mapped_column(String(80))
    rating_avg: Mapped[Decimal] = mapped_column(Numeric(3, 2), default=0)
    rating_count: Mapped[int] = mapped_column(Integer, default=0)
    seller: Mapped[SellerProfile] = relationship(back_populates="store")


class SellerDocument(UUIDPk, Timestamps, Base):
    __tablename__ = "seller_documents"
    __table_args__ = (
        CheckConstraint(check_in("doc_type", DOC_TYPES), name="doc_type"),
        CheckConstraint(check_in("status", DOC_STATUSES), name="status"),
    )
    seller_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_profiles.id", ondelete="CASCADE"), index=True
    )
    doc_type: Mapped[str] = mapped_column(String(32))
    storage_key: Mapped[str] = mapped_column(String(255))  # private bucket
    content_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    original_name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seller: Mapped[SellerProfile] = relationship(back_populates="documents")


class SellerPayoutAccount(UUIDPk, Timestamps, Base):
    """Bank details for payouts. The account number is encrypted at rest."""

    __tablename__ = "seller_payout_accounts"
    seller_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seller_profiles.id", ondelete="CASCADE"), unique=True
    )
    account_holder: Mapped[str] = mapped_column(String(120))
    account_number_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    account_last4: Mapped[str] = mapped_column(String(4))
    ifsc: Mapped[str] = mapped_column(String(11))
    bank_name: Mapped[str | None] = mapped_column(String(120))
    upi_id: Mapped[str | None] = mapped_column(String(80))
    razorpay_linked_account_id: Mapped[str | None] = mapped_column(String(64))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
