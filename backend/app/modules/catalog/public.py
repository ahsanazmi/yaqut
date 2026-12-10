"""Public (unauthenticated) catalog: browsing, search, filters, product pages, homepage sections."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.core.errors import NotFound
from app.core.pagination import Page, PageParams
from app.core.storage import public_url
from app.modules.catalog import service
from app.modules.catalog.models import Category, Product, ProductCustomField, ProductVariant
from app.modules.catalog.schemas import CategoryOut, ProductCard, ProductOut, StoreBrief
from app.modules.inventory.models import Inventory
from app.modules.sellers.models import SellerProfile, SellerStore

router = APIRouter(tags=["catalog"])

Sort = Literal["relevance", "newest", "price_asc", "price_desc", "popular", "rating"]


def _visible():
    """Products customers may see: live, not deleted, from an approved seller."""
    return and_(Product.status == "active", Product.deleted_at.is_(None), SellerProfile.status == "approved")


def _base():
    return (
        select(Product, SellerStore)
        .join(SellerProfile, SellerProfile.id == Product.seller_id)
        .join(SellerStore, SellerStore.seller_id == SellerProfile.id)
        .where(_visible())
    )


async def _cards(session: AsyncSession, rows) -> list[ProductCard]:
    products = [p for p, _ in rows]
    inv = await service.inventory_for(session, products)
    return [service.product_card(p, inv, store) for p, store in rows]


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
    if store:
        stmt = stmt.where(SellerStore.slug == store)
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
    product, store = row
    inv = await service.inventory_for(session, [product])
    return service.product_out(product, inv, seller_view=False, store=store)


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
    if len(rows) < limit:  # top up with the same seller's other work
        more = (
            await session.execute(
                _base()
                .where(
                    Product.seller_id == product.seller_id,
                    Product.id != product.id,
                    Product.id.notin_([p.id for p, _ in rows]),
                )
                .order_by(desc(Product.published_at))
                .limit(limit - len(rows))
            )
        ).all()
        rows += list(more)
    return await _cards(session, rows)


class ArtistCard(StoreBrief):
    tagline: str | None
    banner_url: str | None
    product_count: int


class HomeOut(BaseModel):
    featured: list[ProductCard]
    best_sellers: list[ProductCard]
    new_arrivals: list[ProductCard]
    trending: list[ProductCard]
    top_rated: list[ProductCard]
    categories: list[CategoryOut]
    featured_artists: list[ArtistCard]


async def _section(session: AsyncSession, *order, where=None, limit: int = 10) -> list[ProductCard]:
    stmt = _base()
    if where is not None:
        stmt = stmt.where(where)
    rows = (await session.execute(stmt.order_by(*order, Product.id).limit(limit))).all()
    return await _cards(session, rows)


async def featured_artists(session: AsyncSession, limit: int = 8) -> list[ArtistCard]:
    counts = (
        select(Product.seller_id, func.count().label("n"), func.sum(Product.sales_count).label("sales"))
        .where(Product.status == "active", Product.deleted_at.is_(None))
        .group_by(Product.seller_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(SellerStore, counts.c.n)
            .join(SellerProfile, SellerProfile.id == SellerStore.seller_id)
            .join(counts, counts.c.seller_id == SellerProfile.id)
            .where(SellerProfile.status == "approved")
            .order_by(desc(counts.c.sales), desc(SellerStore.rating_avg), desc(counts.c.n))
            .limit(limit)
        )
    ).all()
    return [
        ArtistCard(
            id=s.id,
            slug=s.slug,
            name=s.name,
            city=s.city,
            logo_url=public_url(s.logo_key),
            rating_avg=float(s.rating_avg or 0),
            rating_count=s.rating_count,
            tagline=s.tagline,
            banner_url=public_url(s.banner_key),
            product_count=n,
        )
        for s, n in rows
    ]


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
        featured_artists=await featured_artists(session),
    )


@router.get("/artists", response_model=list[ArtistCard])
async def artists(session: DB, limit: int = Query(24, le=100)):
    return await featured_artists(session, limit)


@router.post("/products/{slug}/view", status_code=204)
async def record_view(slug: str, session: DB):
    """Lightweight popularity signal for the trending section."""
    from sqlalchemy import update

    await session.execute(
        update(Product).where(Product.slug == slug).values(view_count=Product.view_count + 1)
    )
    await session.commit()
