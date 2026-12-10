import re
import secrets
import uuid
from datetime import UTC, datetime

import nh3
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.storage import public_url
from app.modules.catalog.models import (
    Category,
    Product,
    ProductCustomField,
    ProductVariant,
    Tag,
)
from app.modules.catalog.schemas import (
    CategoryOut,
    CustomFieldOut,
    ImageOut,
    ProductCard,
    ProductIn,
    ProductOut,
    StoreBrief,
    VariantOut,
)
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Inventory
from app.modules.sellers.models import SellerProfile, SellerStore

ALLOWED_TAGS = {"p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li", "h3", "h4", "blockquote", "a"}


def sanitize_html(html: str) -> str:
    return nh3.clean(
        html or "",
        tags=ALLOWED_TAGS,
        attributes={"a": {"href", "title"}},
        url_schemes={"http", "https", "mailto"},
        link_rel="nofollow noopener noreferrer",
    )


def plain_text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:80] or "item"


async def unique_product_slug(session: AsyncSession, title: str) -> str:
    base = slugify(title)
    candidate = base
    for _ in range(10):
        if not await session.scalar(select(Product.id).where(Product.slug == candidate)):
            return candidate
        candidate = f"{base}-{secrets.token_hex(3)}"
    raise Conflict("Could not allocate a product URL")


def category_out(c: Category, count: int | None = None) -> CategoryOut:
    return CategoryOut(
        id=c.id,
        parent_id=c.parent_id,
        slug=c.slug,
        name=c.name,
        description=c.description,
        image_url=public_url(c.image_key),
        sort_order=c.sort_order,
        is_active=c.is_active,
        product_count=count,
    )


async def _tags(session: AsyncSession, names: list[str]) -> list[Tag]:
    if not names:
        return []
    slugs = {slugify(n): n for n in names}
    existing = {t.slug: t for t in (await session.scalars(select(Tag).where(Tag.slug.in_(slugs)))).all()}
    out = []
    for slug, name in slugs.items():
        tag = existing.get(slug)
        if tag is None:
            tag = Tag(slug=slug, name=name[:60])
            session.add(tag)
        out.append(tag)
    return out


def _refresh_derived(product: Product) -> None:
    active = [v for v in product.variants if v.is_active]
    product.min_price_paise = min((v.price_paise for v in active), default=0)
    parts = [
        product.title,
        product.subtitle or "",
        " ".join(t.name for t in product.tags),
        product.category.name if product.category else "",
        product.script_style or "",
        product.language or "",
        product.materials or "",
        plain_text(product.description)[:2000],
    ]
    product.search_text = " ".join(p for p in parts if p)


async def _apply(
    session: AsyncSession, product: Product, data: ProductIn, seller: SellerProfile, actor_id: uuid.UUID
) -> None:
    category = await session.get(Category, data.category_id)
    if category is None or not category.is_active:
        raise ValidationFailed("Choose a valid category", code="invalid_category")

    # SKU uniqueness across this seller's other products
    skus = [v.sku for v in data.variants]
    clash = await session.scalar(
        select(ProductVariant.sku).where(
            ProductVariant.seller_id == seller.id,
            ProductVariant.sku.in_(skus),
            ProductVariant.product_id != product.id,
        )
    )
    if clash:
        raise Conflict(f"SKU '{clash}' is already used by another of your products", code="sku_taken")

    product.title = data.title.strip()
    product.subtitle = data.subtitle
    product.description = sanitize_html(data.description)
    product.category_id = category.id
    product.category = category
    product.product_type = data.product_type
    product.script_style = data.script_style
    product.language = data.language
    product.materials = data.materials
    product.hsn_code = data.hsn_code
    product.tax_rate_bps = data.tax_rate_bps
    product.lead_time_days = data.lead_time_days
    product.is_returnable = data.is_returnable and data.product_type != "digital" and not data.custom_fields
    product.options = [o.model_dump() for o in data.options]
    product.tags = await _tags(session, data.tags)

    product.custom_fields.clear()
    await session.flush()
    for i, f in enumerate(data.custom_fields):
        product.custom_fields.append(ProductCustomField(position=i, **f.model_dump()))

    existing = {v.id: v for v in product.variants}
    seen: set[uuid.UUID] = set()
    for pos, vin in enumerate(data.variants):
        mode = "unlimited" if data.product_type == "digital" else vin.tracking_mode
        fields = vin.model_dump(exclude={"id", "stock", "tracking_mode", "low_stock_threshold"})
        if vin.id and vin.id in existing:
            variant = existing[vin.id]
            for k, v in fields.items():
                setattr(variant, k, v)
            variant.position = pos
            seen.add(variant.id)
            inv = await session.get(Inventory, variant.id)
            if inv and (
                inv.on_hand != vin.stock
                or inv.tracking_mode != mode
                or inv.low_stock_threshold != vin.low_stock_threshold
            ):
                await inventory.adjust_stock(
                    session,
                    variant.id,
                    set_on_hand=vin.stock,
                    tracking_mode=mode,
                    low_stock_threshold=vin.low_stock_threshold,
                    actor_id=actor_id,
                    note="product edit",
                )
        elif vin.id:
            raise ValidationFailed("Unknown variant id", code="invalid_variant")
        else:
            variant = ProductVariant(product_id=product.id, seller_id=seller.id, position=pos, **fields)
            session.add(variant)
            product.variants.append(variant)
            await session.flush()
            await inventory.create_inventory(
                session,
                variant.id,
                tracking_mode=mode,
                on_hand=vin.stock,
                low_stock_threshold=vin.low_stock_threshold,
                actor_id=actor_id,
            )
            seen.add(variant.id)
    # Variants removed from the form are deactivated, never deleted (order history refers to them).
    for vid, variant in existing.items():
        if vid not in seen:
            variant.is_active = False
    if not any(v.is_active for v in product.variants):
        raise ValidationFailed("At least one variant must be active")
    _refresh_derived(product)


async def create_product(
    session: AsyncSession, seller: SellerProfile, data: ProductIn, actor_id: uuid.UUID
) -> Product:
    product = Product(
        seller_id=seller.id,
        category_id=data.category_id,
        slug=await unique_product_slug(session, data.title),
        title=data.title,
        status="draft",
    )
    session.add(product)
    await session.flush()
    await session.refresh(product, ["variants", "images", "custom_fields", "tags", "category"])
    await _apply(session, product, data, seller, actor_id)
    return product


async def update_product(
    session: AsyncSession, product: Product, seller: SellerProfile, data: ProductIn, actor_id: uuid.UUID
) -> Product:
    if product.status == "archived":
        raise Conflict("Archived products cannot be edited")
    await _apply(session, product, data, seller, actor_id)
    if product.status == "rejected":
        product.status = "draft"
    return product


def publish_problems(product: Product) -> list[str]:
    problems = []
    if not product.images:
        problems.append("Add at least one image")
    active = [v for v in product.variants if v.is_active]
    if not active:
        problems.append("Add at least one active variant")
    if product.product_type != "digital":
        for v in active:
            if not (v.weight_grams and v.length_mm and v.width_mm and v.height_mm):
                problems.append(f"Variant {v.sku}: weight and dimensions are required for shipping")
    if len(plain_text(product.description)) < 30:
        problems.append("Write a description of at least 30 characters")
    return problems


async def submit_for_review(product: Product) -> None:
    if product.status not in ("draft", "rejected", "inactive"):
        raise Conflict(f"Cannot submit a product in status '{product.status}'")
    problems = publish_problems(product)
    if problems:
        raise ValidationFailed(
            "This product is not ready to publish", code="not_publishable", extra={"problems": problems}
        )
    product.status = "pending_review"
    product.moderation_note = None


def set_active(product: Product, active: bool) -> None:
    if active:
        if product.status != "inactive":
            raise Conflict("Only unpublished products can be republished")
        if product.published_at is None:
            raise Conflict("This product has not been approved yet; submit it for review")
        product.status = "active"
    else:
        if product.status != "active":
            raise Conflict("Only live products can be unpublished")
        product.status = "inactive"


def approve(product: Product) -> None:
    if product.status != "pending_review":
        raise Conflict("Only products pending review can be approved")
    product.status = "active"
    product.moderation_note = None
    product.published_at = product.published_at or datetime.now(UTC)


def reject(product: Product, note: str | None) -> None:
    if product.status not in ("pending_review", "active", "inactive"):
        raise Conflict(f"Cannot reject a product in status '{product.status}'")
    product.status = "rejected"
    product.moderation_note = note


def archive(product: Product) -> None:
    product.status = "archived"
    product.deleted_at = datetime.now(UTC)


# ------------------------------ serialization ------------------------------


async def inventory_for(session: AsyncSession, products: list[Product]) -> dict[uuid.UUID, Inventory]:
    ids = [v.id for p in products for v in p.variants]
    return await inventory.available_map(session, ids)


def variant_out(v: ProductVariant, inv: Inventory | None, seller_view: bool) -> VariantOut:
    mode = inv.tracking_mode if inv else "tracked"
    available = inv.available if inv else 0
    return VariantOut(
        id=v.id,
        sku=v.sku,
        title=v.title,
        option1=v.option1,
        option2=v.option2,
        option3=v.option3,
        price_paise=v.price_paise,
        compare_at_price_paise=v.compare_at_price_paise,
        weight_grams=v.weight_grams,
        length_mm=v.length_mm,
        width_mm=v.width_mm,
        height_mm=v.height_mm,
        is_active=v.is_active,
        tracking_mode=mode,
        stock=inv.on_hand if (inv and seller_view) else None,
        reserved=inv.reserved if (inv and seller_view) else None,
        available=None if available is None else max(available, 0),
        low_stock_threshold=inv.low_stock_threshold if (inv and seller_view) else None,
    )


def product_out(
    p: Product, inv: dict[uuid.UUID, Inventory], *, seller_view: bool, store: SellerStore | None = None
) -> ProductOut:
    variants = p.variants if seller_view else [v for v in p.variants if v.is_active]
    return ProductOut(
        id=p.id,
        slug=p.slug,
        title=p.title,
        subtitle=p.subtitle,
        description=p.description,
        status=p.status,
        moderation_note=p.moderation_note if seller_view else None,
        product_type=p.product_type,
        category=category_out(p.category),
        script_style=p.script_style,
        language=p.language,
        materials=p.materials,
        hsn_code=p.hsn_code,
        tax_rate_bps=p.tax_rate_bps,
        lead_time_days=p.lead_time_days,
        is_returnable=p.is_returnable,
        is_featured=p.is_featured,
        tags=[t.name for t in p.tags],
        options=p.options or [],
        images=[
            ImageOut(
                id=i.id,
                url=public_url(i.storage_key),
                alt_text=i.alt_text,
                width=i.width,
                height=i.height,
                sort_order=i.sort_order,
            )
            for i in p.images
        ],
        variants=[variant_out(v, inv.get(v.id), seller_view) for v in variants],
        custom_fields=[
            CustomFieldOut(id=f.id, **{k: getattr(f, k) for k in CustomFieldOut.model_fields if k != "id"})
            for f in p.custom_fields
        ],
        min_price_paise=p.min_price_paise,
        rating_avg=float(p.rating_avg or 0),
        rating_count=p.rating_count,
        sales_count=p.sales_count,
        published_at=p.published_at,
        created_at=p.created_at,
        updated_at=p.updated_at,
        store=StoreBrief(
            id=store.id,
            slug=store.slug,
            name=store.name,
            city=store.city,
            logo_url=public_url(store.logo_key),
            rating_avg=float(store.rating_avg or 0),
            rating_count=store.rating_count,
        )
        if store
        else None,
    )


def product_card(
    p: Product, inv: dict[uuid.UUID, Inventory], store: SellerStore | None = None, seller_view: bool = False
) -> ProductCard:
    active = [v for v in p.variants if v.is_active]
    cheapest = min(active, key=lambda v: v.price_paise) if active else None
    in_stock = False
    stock_total = 0
    for v in active:
        i = inv.get(v.id)
        if i is None:
            continue
        if i.available is None or i.available > 0:
            in_stock = True
        stock_total += i.on_hand if i.tracking_mode == "tracked" else 0
    img = p.images[0] if p.images else None
    return ProductCard(
        id=p.id,
        slug=p.slug,
        title=p.title,
        subtitle=p.subtitle,
        image_url=public_url(img.storage_key) if img else None,
        image_alt=(img.alt_text or p.title) if img else None,
        price_paise=cheapest.price_paise if cheapest else 0,
        compare_at_price_paise=cheapest.compare_at_price_paise if cheapest else None,
        rating_avg=float(p.rating_avg or 0),
        rating_count=p.rating_count,
        status=p.status,
        store_name=store.name if store else None,
        store_slug=store.slug if store else None,
        in_stock=in_stock,
        is_customizable=bool(p.custom_fields),
        stock_total=stock_total if seller_view else None,
        created_at=p.created_at,
    )


async def get_seller_product(session: AsyncSession, seller_id: uuid.UUID, product_id: uuid.UUID) -> Product:
    product = await session.get(Product, product_id)
    # Ownership check: a seller can only ever see their own products (404, not 403, to avoid probing).
    if product is None or product.seller_id != seller_id or product.deleted_at is not None:
        raise NotFound("Product not found")
    return product


async def category_counts(session: AsyncSession) -> dict[int, int]:
    rows = await session.execute(
        select(Product.category_id, func.count())
        .join(SellerProfile, SellerProfile.id == Product.seller_id)
        .where(Product.status == "active", SellerProfile.status == "approved")
        .group_by(Product.category_id)
    )
    return dict(rows.all())
