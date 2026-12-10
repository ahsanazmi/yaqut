import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy import func, or_, select
from starlette.concurrency import run_in_threadpool

from app.api.deps import DB, CurrentUser, require_permission
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, paginate
from app.core.storage import upload_public_image
from app.modules.catalog import service
from app.modules.catalog.models import Category, Product, ProductImage
from app.modules.catalog.schemas import (
    CategoryIn,
    CategoryOut,
    ImageAltIn,
    ImageOrderIn,
    ModerationIn,
    ProductCard,
    ProductIn,
    ProductOut,
    StockAdjustIn,
    VariantOut,
)
from app.modules.identity.models import User
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Inventory
from app.modules.notifications.service import notify
from app.modules.platform.service import audit, emit
from app.modules.sellers.models import SellerProfile, SellerStore
from app.modules.sellers.router import ActiveSeller

seller_router = APIRouter(prefix="/seller", tags=["seller: catalog"])
admin_router = APIRouter(prefix="/admin", tags=["admin: catalog"])
public_router = APIRouter(tags=["catalog"])

MAX_IMAGES = 10


async def _out(session, product: Product, seller_view: bool = True) -> ProductOut:
    await session.refresh(product)  # reload server-side defaults (updated_at) and eager relationships
    inv = await service.inventory_for(session, [product])
    return service.product_out(product, inv, seller_view=seller_view)


# ------------------------------ seller: products ------------------------------


@seller_router.get("/products", response_model=Page[ProductCard])
async def list_my_products(
    seller: ActiveSeller,
    session: DB,
    params: Annotated[PageParams, Depends()],
    status: str | None = None,
    q: str | None = Query(default=None, max_length=100),
):
    stmt = (
        select(Product)
        .where(Product.seller_id == seller.id, Product.deleted_at.is_(None))
        .order_by(Product.updated_at.desc())
    )
    if status:
        stmt = stmt.where(Product.status == status)
    if q:
        stmt = stmt.where(Product.title.ilike(f"%{q}%"))
    rows, total = await paginate(session, stmt, params)
    inv = await service.inventory_for(session, list(rows))
    return Page(
        items=[service.product_card(p, inv, seller_view=True) for p in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


@seller_router.post("/products", response_model=ProductOut, status_code=201)
async def create_product(
    data: ProductIn, seller: ActiveSeller, user: CurrentUser, session: DB, request: Request
):
    product = await service.create_product(session, seller, data, user.id)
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


@seller_router.get("/products/{product_id}", response_model=ProductOut)
async def get_my_product(product_id: uuid.UUID, seller: ActiveSeller, session: DB):
    return await _out(session, await service.get_seller_product(session, seller.id, product_id))


@seller_router.put("/products/{product_id}", response_model=ProductOut)
async def update_my_product(
    product_id: uuid.UUID,
    data: ProductIn,
    seller: ActiveSeller,
    user: CurrentUser,
    session: DB,
    request: Request,
):
    product = await service.get_seller_product(session, seller.id, product_id)
    await service.update_product(session, product, seller, data, user.id)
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


@seller_router.delete("/products/{product_id}", status_code=204)
async def delete_my_product(
    product_id: uuid.UUID, seller: ActiveSeller, user: CurrentUser, session: DB, request: Request
):
    product = await service.get_seller_product(session, seller.id, product_id)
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


@seller_router.post("/products/{product_id}/submit", response_model=ProductOut)
async def submit_product(product_id: uuid.UUID, seller: ActiveSeller, session: DB):
    product = await service.get_seller_product(session, seller.id, product_id)
    await service.submit_for_review(product)
    emit(session, "product.submitted", "product", product.id, product_id=product.id)
    await session.commit()
    return await _out(session, product)


async def _toggle(product_id: uuid.UUID, active: bool, seller, session) -> ProductOut:
    product = await service.get_seller_product(session, seller.id, product_id)
    service.set_active(product, active)
    emit(session, "product.updated", "product", product.id, product_id=product.id)
    await session.commit()
    return await _out(session, product)


@seller_router.post("/products/{product_id}/publish", response_model=ProductOut)
async def publish_product(product_id: uuid.UUID, seller: ActiveSeller, session: DB):
    return await _toggle(product_id, True, seller, session)


@seller_router.post("/products/{product_id}/unpublish", response_model=ProductOut)
async def unpublish_product(product_id: uuid.UUID, seller: ActiveSeller, session: DB):
    return await _toggle(product_id, False, seller, session)


# ------------------------------ seller: images ------------------------------


@seller_router.post("/products/{product_id}/images", response_model=ProductOut, status_code=201)
async def upload_image(
    product_id: uuid.UUID,
    seller: ActiveSeller,
    session: DB,
    file: Annotated[UploadFile, File()],
    alt_text: str | None = None,
):
    product = await service.get_seller_product(session, seller.id, product_id)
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


@seller_router.delete("/products/{product_id}/images/{image_id}", response_model=ProductOut)
async def delete_image(product_id: uuid.UUID, image_id: uuid.UUID, seller: ActiveSeller, session: DB):
    product = await service.get_seller_product(session, seller.id, product_id)
    img = next((i for i in product.images if i.id == image_id), None)
    if img is None:
        raise NotFound()
    if product.status == "active" and len(product.images) == 1:
        raise Conflict("A live product needs at least one image")
    product.images.remove(img)
    await session.commit()
    return await _out(session, product)


@seller_router.put("/products/{product_id}/images/order", response_model=ProductOut)
async def reorder_images(product_id: uuid.UUID, data: ImageOrderIn, seller: ActiveSeller, session: DB):
    product = await service.get_seller_product(session, seller.id, product_id)
    by_id = {i.id: i for i in product.images}
    if set(data.image_ids) != set(by_id):
        raise ValidationFailed("Provide every image id exactly once")
    for pos, iid in enumerate(data.image_ids):
        by_id[iid].sort_order = pos
    await session.commit()
    return await _out(session, product)


@seller_router.patch("/products/{product_id}/images/{image_id}", response_model=ProductOut)
async def update_image(
    product_id: uuid.UUID, image_id: uuid.UUID, data: ImageAltIn, seller: ActiveSeller, session: DB
):
    product = await service.get_seller_product(session, seller.id, product_id)
    img = next((i for i in product.images if i.id == image_id), None)
    if img is None:
        raise NotFound()
    img.alt_text = data.alt_text
    await session.commit()
    return await _out(session, product)


# ------------------------------ seller: inventory ------------------------------


@seller_router.patch("/variants/{variant_id}/stock", response_model=VariantOut)
async def adjust_stock(
    variant_id: uuid.UUID, data: StockAdjustIn, seller: ActiveSeller, user: CurrentUser, session: DB
):
    from app.modules.catalog.models import ProductVariant

    variant = await session.get(ProductVariant, variant_id)
    if variant is None or variant.seller_id != seller.id:
        raise NotFound("Variant not found")
    if (
        data.on_hand is None
        and data.delta is None
        and data.tracking_mode is None
        and data.low_stock_threshold is None
        and data.channel_buffer is None
    ):
        raise ValidationFailed("Nothing to change")
    inv = await inventory.adjust_stock(
        session,
        variant_id,
        set_on_hand=data.on_hand,
        delta=data.delta,
        tracking_mode=data.tracking_mode,
        low_stock_threshold=data.low_stock_threshold,
        channel_buffer=data.channel_buffer,
        actor_id=user.id,
        note=data.note,
    )
    await session.commit()
    return service.variant_out(variant, inv, seller_view=True)


@seller_router.get("/inventory/low-stock")
async def low_stock(seller: ActiveSeller, session: DB):
    from app.modules.catalog.models import ProductVariant

    rows = await session.execute(
        select(ProductVariant, Product.title, Product.id, Inventory)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Inventory, Inventory.variant_id == ProductVariant.id)
        .where(
            ProductVariant.seller_id == seller.id,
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


# ------------------------------ admin: moderation ------------------------------


@admin_router.get("/products", response_model=Page[ProductCard])
async def admin_list_products(
    session: DB,
    _: Annotated[User, Depends(require_permission("products:moderate"))],
    params: Annotated[PageParams, Depends()],
    status: str | None = None,
    q: str | None = Query(default=None, max_length=100),
    seller_id: uuid.UUID | None = None,
    featured: bool | None = None,
):
    stmt = (
        select(Product, SellerStore)
        .join(SellerStore, SellerStore.seller_id == Product.seller_id)
        .where(Product.deleted_at.is_(None))
        .order_by(Product.updated_at.desc())
    )
    if status:
        stmt = stmt.where(Product.status == status)
    if seller_id:
        stmt = stmt.where(Product.seller_id == seller_id)
    if featured is not None:
        stmt = stmt.where(Product.is_featured.is_(featured))
    if q:
        stmt = stmt.where(or_(Product.title.ilike(f"%{q}%"), SellerStore.name.ilike(f"%{q}%")))
    rows, total = await paginate(session, stmt, params, scalars=False)
    inv = await service.inventory_for(session, [p for p, _ in rows])
    return Page(
        items=[service.product_card(p, inv, store) for p, store in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


@admin_router.get("/products/{product_id}", response_model=ProductOut)
async def admin_get_product(
    product_id: uuid.UUID, session: DB, _: Annotated[User, Depends(require_permission("products:moderate"))]
):
    product = await session.get(Product, product_id)
    if product is None:
        raise NotFound()
    store = await session.scalar(select(SellerStore).where(SellerStore.seller_id == product.seller_id))
    inv = await service.inventory_for(session, [product])
    return service.product_out(product, inv, seller_view=True, store=store)


@admin_router.post("/products/{product_id}/{action}", response_model=ProductOut)
async def admin_moderate(
    product_id: uuid.UUID,
    action: str,
    data: ModerationIn,
    session: DB,
    request: Request,
    admin: Annotated[User, Depends(require_permission("products:moderate"))],
):
    product = await session.get(Product, product_id)
    if product is None:
        raise NotFound()
    seller = await session.get(SellerProfile, product.seller_id)
    before = {"status": product.status, "is_featured": product.is_featured}
    if action == "approve":
        service.approve(product)
        notify(
            session,
            seller.user_id,
            "product.approved",
            f"“{product.title}” is live",
            link=f"/seller/products/{product.id}",
        )
    elif action == "reject":
        if not data.note:
            raise ValidationFailed("Give the seller a reason")
        service.reject(product, data.note)
        notify(
            session,
            seller.user_id,
            "product.rejected",
            f"“{product.title}” needs changes",
            data.note,
            link=f"/seller/products/{product.id}",
        )
    elif action in ("feature", "unfeature"):
        product.is_featured = action == "feature"
    elif action == "remove":
        service.archive(product)
        notify(
            session,
            seller.user_id,
            "product.removed",
            f"“{product.title}” was removed",
            data.note or "",
            link="/seller/products",
        )
    else:
        raise NotFound()
    emit(session, "product.updated", "product", product.id, product_id=product.id)
    audit(
        session,
        actor=admin,
        action=f"product.{action}",
        entity_type="product",
        entity_id=product.id,
        before=before,
        after={"status": product.status, "is_featured": product.is_featured, "note": data.note},
        request=request,
    )
    await session.commit()
    store = await session.scalar(select(SellerStore).where(SellerStore.seller_id == product.seller_id))
    await session.refresh(product)
    inv = await service.inventory_for(session, [product])
    return service.product_out(product, inv, seller_view=True, store=store)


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
