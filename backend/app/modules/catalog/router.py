"""Admin catalogue management (products, images, stock settings, categories) and public categories."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from app.api.deps import DB, require_permission
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, paginate
from app.core.storage import upload_public_image
from app.modules.catalog import service
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.catalog.schemas import (
    CategoryIn,
    CategoryOut,
    ImageAltIn,
    ImageOrderIn,
    ProductCard,
    ProductIn,
    ProductOut,
    StockAdjustIn,
    VariantOut,
)
from app.modules.identity.models import User
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Inventory, InventoryMovement
from app.modules.platform.service import audit, emit

admin_router = APIRouter(prefix="/admin", tags=["admin: catalogue"])
public_router = APIRouter(tags=["catalog"])

ProductManager = Annotated[User, Depends(require_permission("products:manage"))]
StockManager = Annotated[User, Depends(require_permission("inventory:manage"))]

MAX_IMAGES = 10


async def _out(session, product: Product) -> ProductOut:
    await session.refresh(product)  # reload server-side defaults (updated_at) and eager relationships
    inv = await service.inventory_for(session, [product])
    return service.product_out(product, inv, admin_view=True)


# ------------------------------ products ------------------------------


@admin_router.get("/products", response_model=Page[ProductCard], summary="List products")
async def list_products(
    session: DB,
    _: ProductManager,
    params: Annotated[PageParams, Depends()],
    status: str | None = Query(default=None, description="draft | active | inactive"),
    q: str | None = Query(default=None, max_length=100),
    category_id: int | None = None,
    featured: bool | None = None,
):
    stmt = select(Product).where(Product.deleted_at.is_(None)).order_by(Product.updated_at.desc())
    if status:
        stmt = stmt.where(Product.status == status)
    if category_id:
        stmt = stmt.where(Product.category_id == category_id)
    if featured is not None:
        stmt = stmt.where(Product.is_featured.is_(featured))
    if q:
        like = f"%{q.strip()}%"
        sku_match = select(ProductVariant.product_id).where(ProductVariant.sku.ilike(like))
        stmt = stmt.where(Product.title.ilike(like) | Product.id.in_(sku_match))
    rows, total = await paginate(session, stmt, params)
    inv = await service.inventory_for(session, list(rows))
    return Page(
        items=[service.product_card(p, inv, admin_view=True) for p in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


@admin_router.post("/products", response_model=ProductOut, status_code=201, summary="Create a product")
async def create_product(data: ProductIn, user: ProductManager, session: DB, request: Request):
    """Creates a **draft**. Opening stock given per variant is recorded as an inventory movement."""
    product = await service.create_product(session, data, user.id)
    audit(
        session,
        actor=user,
        action="product.create",
        entity_type="product",
        entity_id=product.id,
        request=request,
    )
    await session.commit()
    return await _out(session, product)


@admin_router.get("/products/{product_id}", response_model=ProductOut)
async def get_product(product_id: uuid.UUID, _: ProductManager, session: DB):
    return await _out(session, await service.get_product(session, product_id))


@admin_router.put("/products/{product_id}", response_model=ProductOut, summary="Update a product")
async def update_product(
    product_id: uuid.UUID, data: ProductIn, user: ProductManager, session: DB, request: Request
):
    """Stock quantities are not changed here; use the stock adjustment endpoint (with a reason)."""
    product = await service.get_product(session, product_id)
    await service.update_product(session, product, data, user.id)
    emit(session, "product.updated", "product", product.id, product_id=product.id)
    audit(
        session,
        actor=user,
        action="product.update",
        entity_type="product",
        entity_id=product.id,
        request=request,
    )
    await session.commit()
    return await _out(session, product)


@admin_router.delete("/products/{product_id}", status_code=204, summary="Archive a product")
async def archive_product(product_id: uuid.UUID, user: ProductManager, session: DB, request: Request):
    product = await service.get_product(session, product_id)
    service.archive(product)
    emit(session, "product.archived", "product", product.id, product_id=product.id)
    audit(
        session,
        actor=user,
        action="product.archive",
        entity_type="product",
        entity_id=product.id,
        request=request,
    )
    await session.commit()


@admin_router.post("/products/{product_id}/publish", response_model=ProductOut)
async def publish_product(product_id: uuid.UUID, user: ProductManager, session: DB, request: Request):
    product = await service.get_product(session, product_id)
    service.publish(product)
    emit(session, "product.updated", "product", product.id, product_id=product.id)
    audit(
        session,
        actor=user,
        action="product.publish",
        entity_type="product",
        entity_id=product.id,
        request=request,
    )
    await session.commit()
    return await _out(session, product)


@admin_router.post("/products/{product_id}/unpublish", response_model=ProductOut)
async def unpublish_product(product_id: uuid.UUID, user: ProductManager, session: DB, request: Request):
    product = await service.get_product(session, product_id)
    service.unpublish(product)
    emit(session, "product.updated", "product", product.id, product_id=product.id)
    audit(
        session,
        actor=user,
        action="product.unpublish",
        entity_type="product",
        entity_id=product.id,
        request=request,
    )
    await session.commit()
    return await _out(session, product)


# ------------------------------ images ------------------------------


@admin_router.post("/products/{product_id}/images", response_model=ProductOut, status_code=201)
async def upload_image(
    product_id: uuid.UUID,
    _: ProductManager,
    session: DB,
    file: Annotated[UploadFile, File()],
    alt_text: str | None = None,
):
    """JPEG/PNG/WebP, decoded and re-encoded to WebP (metadata stripped)."""
    product = await service.get_product(session, product_id)
    if len(product.images) >= MAX_IMAGES:
        raise ValidationFailed(f"A product can have at most {MAX_IMAGES} images")
    stored = await run_in_threadpool(upload_public_image, await file.read(), f"products/{product.id}")
    product.images.append(
        ProductImage(
            storage_key=stored.key,
            width=stored.width,
            height=stored.height,
            alt_text=(alt_text or product.title)[:200],
            sort_order=max((i.sort_order for i in product.images), default=-1) + 1,
        )
    )
    await session.commit()
    return await _out(session, product)


@admin_router.delete("/products/{product_id}/images/{image_id}", response_model=ProductOut)
async def delete_image(product_id: uuid.UUID, image_id: uuid.UUID, _: ProductManager, session: DB):
    product = await service.get_product(session, product_id)
    img = next((i for i in product.images if i.id == image_id), None)
    if img is None:
        raise NotFound()
    if product.status == "active" and len(product.images) == 1:
        raise Conflict("A live product needs at least one image")
    product.images.remove(img)
    await session.commit()
    return await _out(session, product)


@admin_router.put("/products/{product_id}/images/order", response_model=ProductOut)
async def reorder_images(product_id: uuid.UUID, data: ImageOrderIn, _: ProductManager, session: DB):
    product = await service.get_product(session, product_id)
    by_id = {i.id: i for i in product.images}
    if set(data.image_ids) != set(by_id):
        raise ValidationFailed("Provide every image id exactly once")
    for pos, iid in enumerate(data.image_ids):
        by_id[iid].sort_order = pos
    await session.commit()
    return await _out(session, product)


@admin_router.patch("/products/{product_id}/images/{image_id}", response_model=ProductOut)
async def update_image(
    product_id: uuid.UUID, image_id: uuid.UUID, data: ImageAltIn, _: ProductManager, session: DB
):
    product = await service.get_product(session, product_id)
    img = next((i for i in product.images if i.id == image_id), None)
    if img is None:
        raise NotFound()
    img.alt_text = data.alt_text
    await session.commit()
    return await _out(session, product)


# ------------------------------ stock ------------------------------


@admin_router.patch(
    "/variants/{variant_id}/stock", response_model=VariantOut, summary="Adjust stock (with reason)"
)
async def adjust_stock(
    variant_id: uuid.UUID, data: StockAdjustIn, user: StockManager, session: DB, request: Request
):
    """Set the counted quantity (`on_hand`) or apply a `delta`. Every change is written to the
    inventory ledger with the reason and the person who made it; stock can never go negative or
    below what open orders have reserved."""
    variant = await session.get(ProductVariant, variant_id)
    if variant is None:
        raise NotFound("Variant not found")
    if (
        data.on_hand is None
        and data.delta is None
        and data.tracking_mode is None
        and data.low_stock_threshold is None
    ):
        raise ValidationFailed("Nothing to change")
    before = await session.get(Inventory, variant_id)
    before_qty = before.on_hand if before else None
    inv = await inventory.adjust_stock(
        session,
        variant_id,
        set_on_hand=data.on_hand,
        delta=data.delta,
        tracking_mode=data.tracking_mode,
        low_stock_threshold=data.low_stock_threshold,
        actor_id=user.id,
        note=data.note,
        reason="stock_count" if data.on_hand is not None else "manual_adjust",
    )
    audit(
        session,
        actor=user,
        action="inventory.adjust",
        entity_type="variant",
        entity_id=variant_id,
        before={"on_hand": before_qty},
        after={"on_hand": inv.on_hand, "note": data.note},
        request=request,
    )
    await session.commit()
    return service.variant_out(variant, inv, admin_view=True)


def _stock_row(v, title, pid, inv) -> dict:
    return {
        "variant_id": v.id,
        "product_id": pid,
        "product_title": title,
        "variant_title": v.title,
        "sku": v.sku,
        "tracking_mode": inv.tracking_mode,
        "on_hand": inv.on_hand,
        "reserved": inv.reserved,
        "available": inv.on_hand - inv.reserved,
        "low_stock_threshold": inv.low_stock_threshold,
    }


@admin_router.get("/inventory", summary="Stock levels for every variant")
async def list_inventory(
    _: StockManager,
    session: DB,
    params: Annotated[PageParams, Depends()],
    q: str | None = Query(default=None, max_length=100),
    level: str = Query(default="all", pattern="^(all|low|out)$"),
):
    """`level=low` is at or below the reorder threshold; `level=out` is nothing available."""
    available = Inventory.on_hand - Inventory.reserved
    stmt = (
        select(ProductVariant, Product.title, Product.id, Inventory)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Inventory, Inventory.variant_id == ProductVariant.id)
        .where(ProductVariant.is_active.is_(True), Product.deleted_at.is_(None))
    )
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(Product.title.ilike(like) | ProductVariant.sku.ilike(like))
    if level == "low":
        stmt = stmt.where(Inventory.tracking_mode == "tracked", available <= Inventory.low_stock_threshold)
    elif level == "out":
        stmt = stmt.where(Inventory.tracking_mode == "tracked", available <= 0)
    stmt = stmt.order_by(Product.title, ProductVariant.position, ProductVariant.sku)
    rows, total = await paginate(session, stmt, params, scalars=False)
    return {
        "items": [_stock_row(*r) for r in rows],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@admin_router.get("/variants/{variant_id}/movements", summary="Stock ledger for one variant")
async def variant_movements(
    variant_id: uuid.UUID,
    _: StockManager,
    session: DB,
    limit: int = Query(default=50, ge=1, le=200),
):
    if await session.get(ProductVariant, variant_id) is None:
        raise NotFound("Variant not found")
    rows = await session.execute(
        select(InventoryMovement, User.full_name)
        .outerjoin(User, User.id == InventoryMovement.actor_user_id)
        .where(InventoryMovement.variant_id == variant_id)
        .order_by(InventoryMovement.id.desc())
        .limit(limit)
    )
    return [
        {
            "id": m.id,
            "created_at": m.created_at,
            "reason": m.reason,
            "delta_on_hand": m.delta_on_hand,
            "delta_reserved": m.delta_reserved,
            "on_hand_after": m.on_hand_after,
            "reserved_after": m.reserved_after,
            "reference_type": m.reference_type,
            "reference_id": m.reference_id,
            "note": m.note,
            "actor": name,
        }
        for m, name in rows.all()
    ]


@admin_router.get("/inventory/low-stock", summary="Variants at or below their reorder threshold")
async def low_stock(_: StockManager, session: DB):
    rows = await session.execute(
        select(ProductVariant, Product.title, Product.id, Inventory)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Inventory, Inventory.variant_id == ProductVariant.id)
        .where(
            ProductVariant.is_active.is_(True),
            Product.deleted_at.is_(None),
            Inventory.tracking_mode == "tracked",
            (Inventory.on_hand - Inventory.reserved) <= Inventory.low_stock_threshold,
        )
        .order_by((Inventory.on_hand - Inventory.reserved).asc())
        .limit(100)
    )
    return [
        {
            "variant_id": v.id,
            "product_id": pid,
            "product_title": title,
            "variant_title": v.title,
            "sku": v.sku,
            "on_hand": inv.on_hand,
            "reserved": inv.reserved,
            "available": inv.on_hand - inv.reserved,
            "low_stock_threshold": inv.low_stock_threshold,
        }
        for v, title, pid, inv in rows.all()
    ]


# ------------------------------ categories ------------------------------


@public_router.get("/categories", response_model=list[CategoryOut])
async def list_categories(session: DB):
    cats = (
        await session.scalars(
            select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order, Category.name)
        )
    ).all()
    counts = await service.category_counts(session)
    return [service.category_out(c, counts.get(c.id, 0)) for c in cats]


@admin_router.get("/categories", response_model=list[CategoryOut])
async def admin_categories(session: DB, _: Annotated[User, Depends(require_permission("categories:manage"))]):
    cats = (await session.scalars(select(Category).order_by(Category.sort_order, Category.name))).all()
    counts = dict(
        (
            await session.execute(
                select(Product.category_id, func.count())
                .where(Product.deleted_at.is_(None))
                .group_by(Product.category_id)
            )
        ).all()
    )
    return [service.category_out(c, counts.get(c.id, 0)) for c in cats]


@admin_router.post("/categories", response_model=CategoryOut, status_code=201)
async def admin_create_category(
    data: CategoryIn,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("categories:manage"))],
):
    if await session.scalar(select(Category.id).where(Category.slug == data.slug)):
        raise Conflict("Slug already exists", code="slug_taken")
    if data.parent_id and not await session.get(Category, data.parent_id):
        raise ValidationFailed("Parent category not found")
    cat = Category(**data.model_dump())
    session.add(cat)
    await session.flush()
    audit(
        session,
        actor=admin,
        action="category.create",
        entity_type="category",
        entity_id=cat.id,
        after=data.model_dump(),
        request=request,
    )
    await session.commit()
    return service.category_out(cat)


@admin_router.put("/categories/{category_id}", response_model=CategoryOut)
async def admin_update_category(
    category_id: int,
    data: CategoryIn,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("categories:manage"))],
):
    cat = await session.get(Category, category_id)
    if cat is None:
        raise NotFound()
    if await session.scalar(
        select(Category.id).where(Category.slug == data.slug, Category.id != category_id)
    ):
        raise Conflict("Slug already exists", code="slug_taken")
    if data.parent_id == category_id:
        raise ValidationFailed("A category cannot be its own parent")
    for k, v in data.model_dump().items():
        setattr(cat, k, v)
    audit(
        session,
        actor=admin,
        action="category.update",
        entity_type="category",
        entity_id=cat.id,
        after=data.model_dump(),
        request=request,
    )
    await session.commit()
    return service.category_out(cat)


@admin_router.post("/categories/{category_id}/image", response_model=CategoryOut)
async def admin_category_image(
    category_id: int,
    session: DB,
    file: Annotated[UploadFile, File()],
    _: Annotated[User, Depends(require_permission("categories:manage"))],
):
    cat = await session.get(Category, category_id)
    if cat is None:
        raise NotFound()
    stored = await run_in_threadpool(upload_public_image, await file.read(), "categories")
    cat.image_key = stored.key
    await session.commit()
    return service.category_out(cat)


@admin_router.delete("/categories/{category_id}", status_code=204)
async def admin_delete_category(
    category_id: int,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("categories:manage"))],
):
    cat = await session.get(Category, category_id)
    if cat is None:
        raise NotFound()
    in_use = await session.scalar(
        select(func.count()).select_from(Product).where(Product.category_id == category_id)
    )
    children = await session.scalar(
        select(func.count()).select_from(Category).where(Category.parent_id == category_id)
    )
    if in_use or children:
        raise Conflict(
            "Category has products or sub-categories; deactivate it instead", code="category_in_use"
        )
    await session.delete(cat)
    audit(
        session,
        actor=admin,
        action="category.delete",
        entity_type="category",
        entity_id=category_id,
        request=request,
    )
    await session.commit()
