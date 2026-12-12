"""Admin-managed website content: homepage banners, static pages and FAQs."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk, check_in

BANNER_PLACEMENTS = ("home_hero", "home_strip")


class Banner(UUIDPk, Timestamps, Base):
    __tablename__ = "banners"
    __table_args__ = (CheckConstraint(check_in("placement", BANNER_PLACEMENTS), name="placement"),)
    placement: Mapped[str] = mapped_column(String(16), default="home_strip")
    title: Mapped[str] = mapped_column(String(120))
    subtitle: Mapped[str | None] = mapped_column(String(240))
    image_key: Mapped[str | None] = mapped_column(String(255))
    link_url: Mapped[str | None] = mapped_column(String(300))
    cta_label: Mapped[str | None] = mapped_column(String(40))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CmsPage(UUIDPk, Timestamps, Base):
    __tablename__ = "cms_pages"
    slug: Mapped[str] = mapped_column(CITEXT, unique=True)
    title: Mapped[str] = mapped_column(String(160))
    body_html: Mapped[str] = mapped_column(Text, default="")  # sanitized on write
    seo_description: Mapped[str | None] = mapped_column(String(300))
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Faq(UUIDPk, Timestamps, Base):
    __tablename__ = "faqs"
    category: Mapped[str] = mapped_column(String(60), default="General")
    question: Mapped[str] = mapped_column(String(300))
    answer: Mapped[str] = mapped_column(Text)  # plain text with line breaks
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True)


NEWSLETTER_STATUSES = ("pending", "confirmed", "unsubscribed")


class NewsletterSubscriber(UUIDPk, Timestamps, Base):
    """Double opt-in: an address receives nothing until its owner confirms it."""

    __tablename__ = "newsletter_subscribers"
    __table_args__ = (CheckConstraint(check_in("status", NEWSLETTER_STATUSES), name="status"),)

    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    confirm_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    confirm_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unsubscribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_ip: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32), default="website")
