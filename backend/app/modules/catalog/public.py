"""Public (unauthenticated) catalog: browsing, search, filters, product pages, homepage sections."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.core.errors import NotFound
from app.core.pagination import Page, PageParams
from app.modules.catalog import service
from app.modules.catalog.models import Category, Product, ProductCustomField, ProductVariant
from app.modules.catalog.schemas import CategoryOut, ProductCard, ProductOut
from app.modules.inventory.models import Inventory

router = APIRouter(tags=["catalog"])

Sort = Literal["relevance", "newest", "price_asc", "price_desc", "popular", "rating"]


def _visible():
    """Products customers may see: published and not archived."""
    return and_(Product.status == "active", Product.deleted_at.is_(None))


def _base():
    return select(Product).where(_visible())


async def _cards(session: AsyncSession, rows) -> list[ProductCard]:
    products = [r[0] for r in rows]
    inv = await service.inventory_for(session, products)
    return [service.product_card(p, inv) for p in products]


class Facets(BaseModel):
    min_price_paise: int
    max_price_paise: int


class ListingOut(Page[ProductCard]):
    category: CategoryOut | None = None
    facets: Facets | None = None


@router.get("/products", response_model=ListingOut)
async def list_products(
    session: DB,
    params: Annotated[PageParams, Depends()],
    q: str | None = Query(default=None, max_length=100),
    category: str | None = None,
    store: str | None = None,
    min_price: int | None = Query(default=None, ge=0, description="paise"),
    max_price: int | None = Query(default=None, ge=0, description="paise"),
    script: list[str] = Query(default_factory=list),
    language: list[str] = Query(default_factory=list),
    product_type: str | None = None,
    customizable: bool | None = None,
    in_stock: bool | None = None,
    sort: Sort = "relevance",
):
    stmt = _base()
    cat = None
    if category:
        cat = await session.scalar(
            select(Category).where(Category.slug == category, Category.is_active.is_(True))
        )
        if cat is None:
            raise NotFound("Category not found")
        child_ids = (await session.scalars(select(Category.id).where(Category.parent_id == cat.id))).all()
        stmt = stmt.where(Product.category_id.in_([cat.id, *child_ids]))
    if script:
        stmt = stmt.where(Product.script_style.in_(script))
    if language:
        stmt = stmt.where(Product.language.in_(language))
    if product_type:
        stmt = stmt.where(Product.product_type == product_type)
    if customizable is not None:
        has_fields = select(ProductCustomField.id).where(ProductCustomField.product_id == Product.id).exists()
        stmt = stmt.where(has_fields if customizable else ~has_fields)
    if in_stock:
        stocked = (
            select(ProductVariant.id)
            .join(Inventory, Inventory.variant_id == ProductVariant.id)
            .where(
                ProductVariant.product_id == Product.id,
                ProductVariant.is_active.is_(True),
                or_(Inventory.tracking_mode != "tracked", Inventory.on_hand - Inventory.reserved > 0),
            )
            .exists()
        )
        stmt = stmt.where(stocked)

    # facets are computed before price filtering so the slider keeps its full range
    priced = stmt.with_only_columns(Product.min_price_paise.label("price")).subquery()
    bounds = (await session.execute(select(func.min(priced.c.price), func.max(priced.c.price)))).one()
    if min_price is not None:
        stmt = stmt.where(Product.min_price_paise >= min_price)
    if max_price is not None:
        stmt = stmt.where(Product.min_price_paise <= max_price)

    rank = None
    if q:
        tsq = func.websearch_to_tsquery("simple", q)
        rank = func.ts_rank(Product.search_vector, tsq) + func.similarity(Product.title, q)
        stmt = stmt.where(
            or_(Product.search_vector.op("@@")(tsq), Product.title.op("%")(q), Product.title.ilike(f"%{q}%"))
        )

    order = {
        "newest": [desc(Product.published_at)],
        "price_asc": [Product.min_price_paise.asc()],
        "price_desc": [Product.min_price_paise.desc()],
        "popular": [desc(Product.sales_count), desc(Product.rating_count)],
        "rating": [desc(Product.rating_avg), desc(Product.rating_count)],
        "relevance": [desc(rank)]
        if rank is not None
        else [desc(Product.is_featured), desc(Product.sales_count), desc(Product.published_at)],
    }[sort]
    stmt = stmt.order_by(*order, Product.id)

    total = await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = (await session.execute(stmt.limit(params.page_size).offset(params.offset))).all()
    return ListingOut(
        items=await _cards(session, rows),
        total=total or 0,
        page=params.page,
        page_size=params.page_size,
        category=service.category_out(cat) if cat else None,
        facets=Facets(min_price_paise=bounds[0] or 0, max_price_paise=bounds[1] or 0),
    )


@router.get("/products/by-ids", response_model=list[ProductCard])
async def products_by_ids(session: DB, ids: list[uuid.UUID] = Query(max_length=24)):
    rows = (await session.execute(_base().where(Product.id.in_(ids)))).all()
    cards = {c.id: c for c in await _cards(session, rows)}
    return [cards[i] for i in ids if i in cards]


@router.get("/products/{slug}", response_model=ProductOut)
async def product_detail(slug: str, session: DB):
    row = (await session.execute(_base().where(Product.slug == slug))).first()
    if row is None:
        raise NotFound("Product not found")
    product = row[0]
    inv = await service.inventory_for(session, [product])
    return service.product_out(product, inv, admin_view=False)


@router.get("/products/{slug}/related", response_model=list[ProductCard])
async def related_products(slug: str, session: DB, limit: int = Query(8, le=24)):
    product = await session.scalar(select(Product).where(Product.slug == slug))
    if product is None:
        raise NotFound()
    same_cat = (
        await session.execute(
            _base()
            .where(Product.category_id == product.category_id, Product.id != product.id)
            .order_by(desc(Product.sales_count), desc(Product.published_at))
            .limit(limit)
        )
    ).all()
    rows = list(same_cat)
    if len(rows) < limit:  # top up with other recent pieces
        more = (
            await session.execute(
                _base()
                .where(Product.id != product.id, Product.id.notin_([r[0].id for r in rows]))
                .order_by(desc(Product.published_at))
                .limit(limit - len(rows))
            )
        ).all()
        rows += list(more)
    return await _cards(session, rows)


class HomeReview(BaseModel):
    id: uuid.UUID
    rating: int
    title: str | None
    body: str
    author: str
    product_title: str
    product_slug: str
    created_at: datetime


class HomeOut(BaseModel):
    featured: list[ProductCard]
    best_sellers: list[ProductCard]
    new_arrivals: list[ProductCard]
    trending: list[ProductCard]
    top_rated: list[ProductCard]
    categories: list[CategoryOut]
    reviews: list[HomeReview] = []


async def _home_reviews(session: AsyncSession) -> list[HomeReview]:
    """Recent published 4-5 star reviews with text, from verified purchases only (never seeded)."""
    from app.modules.identity.models import User
    from app.modules.reviews.models import Review
    from app.modules.reviews.router import _first_name

    rows = (
        await session.execute(
            select(Review, User.full_name, Product.title, Product.slug)
            .join(User, User.id == Review.customer_id)
            .join(Product, Product.id == Review.product_id)
            .where(
                Review.status == "published",
                Review.verified_purchase.is_(True),
                Review.rating >= 4,
                func.length(Review.body) >= 20,
                Product.status == "active",
                Product.deleted_at.is_(None),
            )
            .order_by(desc(Review.created_at))
            .limit(6)
        )
    ).all()
    return [
        HomeReview(
            id=r.id,
            rating=r.rating,
            title=r.title,
            body=r.body,
            author=_first_name(name),
            product_title=title,
            product_slug=slug,
            created_at=r.created_at,
        )
        for r, name, title, slug in rows
    ]


async def _section(session: AsyncSession, *order, where=None, limit: int = 10) -> list[ProductCard]:
    stmt = _base()
    if where is not None:
        stmt = stmt.where(where)
    rows = (await session.execute(stmt.order_by(*order, Product.id).limit(limit))).all()
    return await _cards(session, rows)


@router.get("/home", response_model=HomeOut)
async def home(session: DB):
    from app.modules.catalog.router import list_categories

    return HomeOut(
        featured=await _section(
            session, desc(Product.published_at), where=Product.is_featured.is_(True), limit=8
        ),
        best_sellers=await _section(session, desc(Product.sales_count), desc(Product.rating_count), limit=10),
        new_arrivals=await _section(session, desc(Product.published_at), limit=10),
        trending=await _section(session, desc(Product.view_count + Product.sales_count * 20), limit=10),
        top_rated=await _section(
            session,
            desc(Product.rating_avg),
            desc(Product.rating_count),
            where=Product.rating_count > 0,
            limit=10,
        ),
        categories=await list_categories(session),
        reviews=await _home_reviews(session),
    )


@router.post("/products/{slug}/view", status_code=204)
async def record_view(slug: str, session: DB):
    """Lightweight popularity signal for the trending section."""
    from sqlalchemy import update

    await session.execute(
        update(Product).where(Product.slug == slug).values(view_count=Product.view_count + 1)
    )
    await session.commit()
