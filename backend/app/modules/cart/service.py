"""Cart resolution (guest + user), customization validation and live re-pricing.

Prices in the cart are never trusted: every read re-prices lines from the catalog and
re-checks availability, so checkout always works from current data.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass, field

from fastapi import Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import ValidationFailed
from app.core.security import hash_token, new_opaque_token
from app.core.storage import public_url
from app.modules.cart.models import Cart, CartItem
from app.modules.catalog.models import Product, ProductCustomField, ProductVariant
from app.modules.identity.models import User
from app.modules.inventory.models import Inventory
from app.modules.sellers.models import SellerProfile, SellerStore

CART_COOKIE = "cart_token"
MAX_LINE_QTY = 20


def customization_hash(values: dict) -> str:
    if not values:
        return ""
    return hashlib.sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_customization(
    fields: list[ProductCustomField], values: dict | None
) -> tuple[dict, int, list[dict]]:
    """Return (clean values keyed by field id, extra price per unit, display list)."""
    values = values or {}
    known = {str(f.id): f for f in fields}
    unknown = set(values) - set(known)
    if unknown:
        raise ValidationFailed("Unknown personalisation field", code="invalid_customization")
    clean: dict[str, str] = {}
    extra = 0
    display = []
    for f in fields:
        raw = values.get(str(f.id))
        value = str(raw).strip() if raw is not None else ""
        if not value:
            if f.required:
                raise ValidationFailed(f"“{f.label}” is required", code="invalid_customization")
            continue
        limit = f.max_length or (40 if f.field_type == "dimensions" else 500)
        if len(value) > limit:
            raise ValidationFailed(
                f"“{f.label}” must be at most {limit} characters", code="invalid_customization"
            )
        if f.field_type == "select" and value not in (f.choices or []):
            raise ValidationFailed(f"Choose a valid option for “{f.label}”", code="invalid_customization")
        clean[str(f.id)] = value
        extra += f.price_delta_paise or 0
        display.append({"field_id": str(f.id), "label": f.label, "value": value, "rtl": f.rtl})
    return clean, extra, display


@dataclass
class PricedLine:
    item_id: uuid.UUID | None
    product: Product
    variant: ProductVariant
    store: SellerStore
    seller: SellerProfile
    quantity: int
    unit_price_paise: int
    customization: dict
    customization_display: list[dict]
    available: int | None
    issues: list[str] = field(default_factory=list)

    @property
    def line_total_paise(self) -> int:
        return self.unit_price_paise * self.quantity

    @property
    def purchasable(self) -> bool:
        return not self.issues


async def price_items(session: AsyncSession, items: list[CartItem]) -> list[PricedLine]:
    if not items:
        return []
    variant_ids = [i.variant_id for i in items]
    rows = (
        await session.execute(
            select(ProductVariant, Product, SellerStore, SellerProfile, Inventory)
            .join(Product, Product.id == ProductVariant.product_id)
            .join(SellerProfile, SellerProfile.id == Product.seller_id)
            .join(SellerStore, SellerStore.seller_id == SellerProfile.id)
            .outerjoin(Inventory, Inventory.variant_id == ProductVariant.id)
            .where(ProductVariant.id.in_(variant_ids))
        )
    ).all()
    by_variant = {r[0].id: r for r in rows}
    lines = []
    for item in items:
        row = by_variant.get(item.variant_id)
        if row is None:
            continue
        variant, product, store, seller, inv = row
        issues = []
        if (
            product.status != "active"
            or product.deleted_at
            or seller.status != "approved"
            or not variant.is_active
        ):
            issues.append("This item is no longer available")
        available = inv.available if inv else 0
        if available is not None and available < item.quantity:
            issues.append("Out of stock" if available <= 0 else f"Only {available} left")
        try:
            clean, extra, display = validate_customization(product.custom_fields, item.customization)
        except ValidationFailed as exc:
            clean, extra, display = item.customization, 0, []
            issues.append(exc.detail)
        lines.append(
            PricedLine(
                item_id=item.id,
                product=product,
                variant=variant,
                store=store,
                seller=seller,
                quantity=item.quantity,
                unit_price_paise=variant.price_paise + extra,
                customization=clean,
                customization_display=display,
                available=None if available is None else max(available, 0),
                issues=issues,
            )
        )
    return lines


def _set_guest_cookie(response: Response, raw: str) -> None:
    response.set_cookie(
        CART_COOKIE,
        raw,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=60 * 60 * 24 * 30,
        path="/",
    )


async def resolve_cart(
    session: AsyncSession, request: Request, response: Response, user: User | None, *, create: bool
) -> Cart | None:
    guest_raw = request.cookies.get(CART_COOKIE)
    guest = None
    if guest_raw:
        guest = await session.scalar(select(Cart).where(Cart.guest_token_hash == hash_token(guest_raw)))

    if user is None:
        if guest or not create:
            return guest
        raw = new_opaque_token()
        guest = Cart(guest_token_hash=hash_token(raw))
        session.add(guest)
        await session.flush()
        await session.refresh(guest, ["items"])
        _set_guest_cookie(response, raw)
        return guest

    cart = await session.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None and (create or guest):
        cart = Cart(user_id=user.id)
        session.add(cart)
        await session.flush()
        await session.refresh(cart, ["items"])
    if guest and cart and guest.id != cart.id:
        # Merge the anonymous cart into the account cart after sign-in.
        existing = {(i.variant_id, i.customization_hash): i for i in cart.items}
        for gi in list(guest.items):
            key = (gi.variant_id, gi.customization_hash)
            if key in existing:
                existing[key].quantity = min(MAX_LINE_QTY, existing[key].quantity + gi.quantity)
            else:
                cart.items.append(
                    CartItem(
                        variant_id=gi.variant_id,
                        quantity=gi.quantity,
                        customization=gi.customization,
                        customization_hash=gi.customization_hash,
                    )
                )
        cart.coupon_code = cart.coupon_code or guest.coupon_code
        await session.delete(guest)
        response.delete_cookie(CART_COOKIE, path="/")
    return cart


def line_out(line: PricedLine) -> dict:
    img = line.product.images[0] if line.product.images else None
    return {
        "id": line.item_id,
        "product_id": line.product.id,
        "product_slug": line.product.slug,
        "product_title": line.product.title,
        "variant_id": line.variant.id,
        "variant_title": line.variant.title,
        "sku": line.variant.sku,
        "image_url": public_url(img.storage_key) if img else None,
        "store_name": line.store.name,
        "store_slug": line.store.slug,
        "seller_id": line.seller.id,
        "quantity": line.quantity,
        "unit_price_paise": line.unit_price_paise,
        "compare_at_price_paise": line.variant.compare_at_price_paise,
        "line_total_paise": line.line_total_paise,
        "customization": line.customization_display,
        "available": line.available,
        "max_quantity": min(MAX_LINE_QTY, line.available) if line.available is not None else MAX_LINE_QTY,
        "issues": line.issues,
    }
