"""Website content: public reads and admin management (requires cms:manage)."""

import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select

from app.api.deps import DB, require_permission
from app.core.errors import Conflict, NotFound
from app.core.storage import public_url, upload_public_image
from app.modules.catalog.service import sanitize_html
from app.modules.cms.models import Banner, CmsPage, Faq
from app.modules.identity.models import User
from app.modules.platform.service import audit, get_setting

public_router = APIRouter(prefix="/cms", tags=["content"])
admin_router = APIRouter(prefix="/admin/cms", tags=["admin: content"])
Staff = Annotated[User, Depends(require_permission("cms:manage"))]

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class BannerIn(BaseModel):
    placement: Literal["home_hero", "home_strip"] = "home_strip"
    title: str = Field(min_length=2, max_length=120)
    subtitle: str | None = Field(default=None, max_length=240)
    link_url: str | None = Field(default=None, max_length=300)
    cta_label: str | None = Field(default=None, max_length=40)
    sort_order: int = 0
    is_active: bool = True
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    @field_validator("link_url")
    @classmethod
    def safe_link(cls, v: str | None) -> str | None:
        if v and not (v.startswith("/") and not v.startswith("//") or v.startswith("https://")):
            raise ValueError("Use a site path like /c/arabic-calligraphy or an https:// link")
        return v or None


class PageIn(BaseModel):
    slug: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=2, max_length=160)
    body_html: str = Field(default="", max_length=100_000)
    seo_description: str | None = Field(default=None, max_length=300)
    is_published: bool = False

    @field_validator("slug")
    @classmethod
    def slug_ok(cls, v: str) -> str:
        if not SLUG_RE.match(v):
            raise ValueError("Use lowercase letters, numbers and hyphens")
        return v


class FaqIn(BaseModel):
    category: str = Field(default="General", min_length=2, max_length=60)
    question: str = Field(min_length=5, max_length=300)
    answer: str = Field(min_length=2, max_length=5000)
    sort_order: int = 0
    is_published: bool = True


def banner_out(b: Banner) -> dict:
    return {
        "id": b.id,
        "placement": b.placement,
        "title": b.title,
        "subtitle": b.subtitle,
        "image_url": public_url(b.image_key) if b.image_key else None,
        "link_url": b.link_url,
        "cta_label": b.cta_label,
        "sort_order": b.sort_order,
        "is_active": b.is_active,
        "starts_at": b.starts_at,
        "ends_at": b.ends_at,
    }


def page_out(p: CmsPage, *, body: bool = True) -> dict:
    out = {
        "id": p.id,
        "slug": p.slug,
        "title": p.title,
        "seo_description": p.seo_description,
        "is_published": p.is_published,
        "updated_at": p.updated_at,
    }
    if body:
        out["body_html"] = p.body_html
    return out


def faq_out(f: Faq) -> dict:
    return {k: getattr(f, k) for k in ("id", "category", "question", "answer", "sort_order", "is_published")}


# ---------------------------------------------------------------- public


@public_router.get("/home", summary="Homepage hero copy and live banners")
async def home(session: DB):
    now = datetime.now(UTC)
    rows = (
        await session.scalars(
            select(Banner)
            .where(
                Banner.is_active.is_(True),
                or_(Banner.starts_at.is_(None), Banner.starts_at <= now),
                or_(Banner.ends_at.is_(None), Banner.ends_at > now),
            )
            .order_by(Banner.placement, Banner.sort_order, Banner.created_at)
        )
    ).all()
    hp = await get_setting(session, "homepage")
    return {
        "hero_title": hp.get("hero_title"),
        "hero_subtitle": hp.get("hero_subtitle"),
        "banners": [banner_out(b) for b in rows],
    }


@public_router.get("/pages", summary="Published pages (for navigation)")
async def list_pages(session: DB):
    rows = (
        await session.scalars(select(CmsPage).where(CmsPage.is_published.is_(True)).order_by(CmsPage.title))
    ).all()
    return [page_out(p, body=False) for p in rows]


@public_router.get("/pages/{slug}")
async def get_page(slug: str, session: DB):
    page = await session.scalar(select(CmsPage).where(CmsPage.slug == slug, CmsPage.is_published.is_(True)))
    if page is None:
        raise NotFound("Page not found")
    return page_out(page)


@public_router.get("/faqs")
async def faqs(session: DB):
    rows = (
        await session.scalars(
            select(Faq)
            .where(Faq.is_published.is_(True))
            .order_by(Faq.category, Faq.sort_order, Faq.created_at)
        )
    ).all()
    return [faq_out(f) for f in rows]


# ---------------------------------------------------------------- admin: banners


@admin_router.get("/banners")
async def admin_banners(_: Staff, session: DB):
    rows = (await session.scalars(select(Banner).order_by(Banner.placement, Banner.sort_order))).all()
    return [banner_out(b) for b in rows]


@admin_router.post("/banners", status_code=201)
async def create_banner(data: BannerIn, user: Staff, session: DB, request: Request):
    b = Banner(**data.model_dump())
    session.add(b)
    await session.flush()
    audit(
        session, actor=user, action="cms.banner_create", entity_type="banner", entity_id=b.id, request=request
    )
    await session.commit()
    return banner_out(b)


async def _banner(session, banner_id) -> Banner:
    b = await session.get(Banner, banner_id)
    if b is None:
        raise NotFound("Banner not found")
    return b


@admin_router.put("/banners/{banner_id}")
async def update_banner(banner_id: uuid.UUID, data: BannerIn, user: Staff, session: DB, request: Request):
    b = await _banner(session, banner_id)
    for k, v in data.model_dump().items():
        setattr(b, k, v)
    audit(
        session, actor=user, action="cms.banner_update", entity_type="banner", entity_id=b.id, request=request
    )
    await session.commit()
    return banner_out(b)


@admin_router.post("/banners/{banner_id}/image")
async def banner_image(banner_id: uuid.UUID, user: Staff, session: DB, file: Annotated[UploadFile, File()]):
    b = await _banner(session, banner_id)
    stored = await run_in_threadpool(upload_public_image, await file.read(), "banners")
    b.image_key = stored.key
    await session.commit()
    return banner_out(b)


@admin_router.delete("/banners/{banner_id}", status_code=204)
async def delete_banner(banner_id: uuid.UUID, user: Staff, session: DB, request: Request):
    b = await _banner(session, banner_id)
    await session.delete(b)
    audit(
        session,
        actor=user,
        action="cms.banner_delete",
        entity_type="banner",
        entity_id=banner_id,
        request=request,
    )
    await session.commit()


# ---------------------------------------------------------------- admin: pages


@admin_router.get("/pages")
async def admin_pages(_: Staff, session: DB):
    rows = (await session.scalars(select(CmsPage).order_by(CmsPage.title))).all()
    return [page_out(p, body=False) for p in rows]


@admin_router.get("/pages/{page_id}")
async def admin_page(page_id: uuid.UUID, _: Staff, session: DB):
    p = await session.get(CmsPage, page_id)
    if p is None:
        raise NotFound("Page not found")
    return page_out(p)


async def _slug_free(session, slug: str, exclude: uuid.UUID | None = None) -> None:
    stmt = select(CmsPage.id).where(CmsPage.slug == slug)
    if exclude:
        stmt = stmt.where(CmsPage.id != exclude)
    if await session.scalar(stmt):
        raise Conflict("Another page already uses this address", code="slug_taken")


@admin_router.post("/pages", status_code=201)
async def create_page(data: PageIn, user: Staff, session: DB, request: Request):
    await _slug_free(session, data.slug)
    p = CmsPage(**{**data.model_dump(), "body_html": sanitize_html(data.body_html)}, updated_by=user.id)
    session.add(p)
    await session.flush()
    audit(
        session, actor=user, action="cms.page_create", entity_type="cms_page", entity_id=p.id, request=request
    )
    await session.commit()
    return page_out(p)


@admin_router.put("/pages/{page_id}")
async def update_page(page_id: uuid.UUID, data: PageIn, user: Staff, session: DB, request: Request):
    p = await session.get(CmsPage, page_id)
    if p is None:
        raise NotFound("Page not found")
    await _slug_free(session, data.slug, page_id)
    for k, v in data.model_dump().items():
        setattr(p, k, sanitize_html(v) if k == "body_html" else v)
    p.updated_by = user.id
    audit(
        session, actor=user, action="cms.page_update", entity_type="cms_page", entity_id=p.id, request=request
    )
    await session.commit()
    await session.refresh(p)
    return page_out(p)


@admin_router.delete("/pages/{page_id}", status_code=204)
async def delete_page(page_id: uuid.UUID, user: Staff, session: DB, request: Request):
    p = await session.get(CmsPage, page_id)
    if p is None:
        raise NotFound("Page not found")
    await session.delete(p)
    audit(
        session,
        actor=user,
        action="cms.page_delete",
        entity_type="cms_page",
        entity_id=page_id,
        request=request,
    )
    await session.commit()


# ---------------------------------------------------------------- admin: FAQs


@admin_router.get("/faqs")
async def admin_faqs(_: Staff, session: DB):
    rows = (await session.scalars(select(Faq).order_by(Faq.category, Faq.sort_order))).all()
    return [faq_out(f) for f in rows]


@admin_router.post("/faqs", status_code=201)
async def create_faq(data: FaqIn, user: Staff, session: DB):
    f = Faq(**data.model_dump())
    session.add(f)
    await session.commit()
    return faq_out(f)


@admin_router.put("/faqs/{faq_id}")
async def update_faq(faq_id: uuid.UUID, data: FaqIn, user: Staff, session: DB):
    f = await session.get(Faq, faq_id)
    if f is None:
        raise NotFound("FAQ not found")
    for k, v in data.model_dump().items():
        setattr(f, k, v)
    await session.commit()
    return faq_out(f)


@admin_router.delete("/faqs/{faq_id}", status_code=204)
async def delete_faq(faq_id: uuid.UUID, user: Staff, session: DB):
    f = await session.get(Faq, faq_id)
    if f is None:
        raise NotFound("FAQ not found")
    await session.delete(f)
    await session.commit()
