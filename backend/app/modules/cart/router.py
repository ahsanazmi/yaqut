import uuid

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app.api.deps import DB, CurrentUser, OptionalUser
from app.core.errors import NotFound, ValidationFailed
from app.modules.cart import service
from app.modules.cart.models import CartItem, Wishlist, WishlistItem
from app.modules.catalog import service as catalog
from app.modules.catalog.models import Product, ProductVariant
from app.modules.catalog.schemas import ProductCard
from app.modules.sellers.models import SellerProfile, SellerStore

router = APIRouter(prefix="/cart", tags=["cart"])
wishlist_router = APIRouter(prefix="/wishlist", tags=["wishlist"])


class AddItemIn(BaseModel):
    variant_id: uuid.UUID
    quantity: int = Field(default=1, ge=1, le=service.MAX_LINE_QTY)
    customization: dict[str, str] = Field(default_factory=dict)


class UpdateItemIn(BaseModel):
    quantity: int = Field(ge=1, le=service.MAX_LINE_QTY)


async def cart_view(session, cart) -> dict:
    lines = await service.price_items(session, list(cart.items) if cart else [])
    groups: dict[str, dict] = {}
    for line in lines:
        g = groups.setdefault(
            str(line.seller.id),
            {
                "seller_id": line.seller.id,
                "store_name": line.store.name,
                "store_slug": line.store.slug,
                "items": [],
                "subtotal_paise": 0,
            },
        )
        g["items"].append(service.line_out(line))
        if line.purchasable:
            g["subtotal_paise"] += line.line_total_paise
    return {
        "id": cart.id if cart else None,
        "groups": list(groups.values()),
        "item_count": sum(line.quantity for line in lines),
        "subtotal_paise": sum(line.line_total_paise for line in lines if line.purchasable),
        "has_issues": any(not line.purchasable for line in lines),
        "coupon_code": cart.coupon_code if cart else None,
    }


@router.get("")
async def get_cart(request: Request, response: Response, user: OptionalUser, session: DB):
    cart = await service.resolve_cart(session, request, response, user, create=False)
    await session.commit()
    return await cart_view(session, cart)


@router.post("/items", status_code=201)
async def add_item(data: AddItemIn, request: Request, response: Response, user: OptionalUser, session: DB):
    variant = await session.get(ProductVariant, data.variant_id)
    product = await session.get(Product, variant.product_id) if variant else None
    seller = await session.get(SellerProfile, product.seller_id) if product else None
    if not variant or not variant.is_active or product.status != "active" or seller.status != "approved":
        raise NotFound("This item is not available")
    clean, _, _ = service.validate_customization(product.custom_fields, data.customization)
    chash = service.customization_hash(clean)

    cart = await service.resolve_cart(session, request, response, user, create=True)
    existing = next(
        (i for i in cart.items if i.variant_id == variant.id and i.customization_hash == chash), None
    )
    new_qty = (existing.quantity if existing else 0) + data.quantity
    avail = (await catalog.inventory_for(session, [product])).get(variant.id)
    if avail and avail.available is not None and new_qty > avail.available:
        raise ValidationFailed(
            "This item is out of stock" if avail.available <= 0 else f"Only {avail.available} available",
            code="insufficient_stock",
        )
    if new_qty > service.MAX_LINE_QTY:
        raise ValidationFailed(f"You can add at most {service.MAX_LINE_QTY} of this item")
    if existing:
        existing.quantity = new_qty
    else:
        cart.items.append(
            CartItem(
                variant_id=variant.id, quantity=data.quantity, customization=clean, customization_hash=chash
            )
        )
    await session.commit()
    await session.refresh(cart, ["items"])
    return await cart_view(session, cart)


async def _item(session, request, response, user, item_id):
    cart = await service.resolve_cart(session, request, response, user, create=False)
    item = next((i for i in cart.items if i.id == item_id), None) if cart else None
    if item is None:
        raise NotFound("Cart item not found")
    return cart, item


@router.patch("/items/{item_id}")
async def update_item(
    item_id: uuid.UUID,
    data: UpdateItemIn,
    request: Request,
    response: Response,
    user: OptionalUser,
    session: DB,
):
    cart, item = await _item(session, request, response, user, item_id)
    lines = await service.price_items(session, [item])
    if lines and lines[0].available is not None and data.quantity > lines[0].available:
        raise ValidationFailed(f"Only {lines[0].available} available", code="insufficient_stock")
    item.quantity = data.quantity
    await session.commit()
    return await cart_view(session, cart)


@router.delete("/items/{item_id}")
async def remove_item(
    item_id: uuid.UUID, request: Request, response: Response, user: OptionalUser, session: DB
):
    cart, item = await _item(session, request, response, user, item_id)
    cart.items.remove(item)
    await session.commit()
    await session.refresh(cart, ["items"])
    return await cart_view(session, cart)


@router.delete("")
async def clear_cart(request: Request, response: Response, user: OptionalUser, session: DB):
    cart = await service.resolve_cart(session, request, response, user, create=False)
    if cart:
        cart.items.clear()
        cart.coupon_code = None
        await session.commit()
    return await cart_view(session, cart)


# ------------------------------ wishlist ------------------------------


async def _wishlist(session, user) -> Wishlist:
    wl = await session.scalar(select(Wishlist).where(Wishlist.user_id == user.id))
    if wl is None:
        wl = Wishlist(user_id=user.id)
        session.add(wl)
        await session.flush()
    return wl


@wishlist_router.get("", response_model=list[ProductCard])
async def get_wishlist(user: CurrentUser, session: DB):
    wl = await _wishlist(session, user)
    rows = (
        await session.execute(
            select(Product, SellerStore)
            .join(WishlistItem, WishlistItem.product_id == Product.id)
            .join(SellerStore, SellerStore.seller_id == Product.seller_id)
            .where(WishlistItem.wishlist_id == wl.id, Product.deleted_at.is_(None))
            .order_by(WishlistItem.created_at.desc())
        )
    ).all()
    await session.commit()
    inv = await catalog.inventory_for(session, [p for p, _ in rows])
    return [catalog.product_card(p, inv, s) for p, s in rows]


@wishlist_router.get("/ids", response_model=list[uuid.UUID])
async def wishlist_ids(user: CurrentUser, session: DB):
    wl = await session.scalar(select(Wishlist).where(Wishlist.user_id == user.id))
    if wl is None:
        return []
    return list(
        (
            await session.scalars(select(WishlistItem.product_id).where(WishlistItem.wishlist_id == wl.id))
        ).all()
    )


@wishlist_router.put("/{product_id}", status_code=204)
async def add_to_wishlist(product_id: uuid.UUID, user: CurrentUser, session: DB):
    product = await session.get(Product, product_id)
    if product is None or product.status != "active":
        raise NotFound("Product not found")
    wl = await _wishlist(session, user)
    if not await session.get(WishlistItem, (wl.id, product_id)):
        session.add(WishlistItem(wishlist_id=wl.id, product_id=product_id))
    await session.commit()


@wishlist_router.delete("/{product_id}", status_code=204)
async def remove_from_wishlist(product_id: uuid.UUID, user: CurrentUser, session: DB):
    wl = await _wishlist(session, user)
    await session.execute(
        delete(WishlistItem).where(WishlistItem.wishlist_id == wl.id, WishlistItem.product_id == product_id)
    )
    await session.commit()
