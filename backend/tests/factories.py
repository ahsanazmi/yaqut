"""Direct-to-DB factories for fast test setup."""

import io
import uuid
from datetime import UTC, datetime

from PIL import Image
from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.identity.models import Role, User
from app.modules.inventory.service import create_inventory
from app.modules.sellers.models import SellerProfile, SellerStore
from tests.helpers import create_user


def png_bytes(color: str = "green", size=(64, 64)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


async def make_seller(status: str = "approved") -> tuple[User, SellerProfile]:
    user = await create_user("customer", "seller") if status == "approved" else await create_user("customer")
    async with SessionLocal() as s:
        seller = SellerProfile(
            user_id=user.id,
            legal_name="Test Artist",
            contact_phone="9876543210",
            pan_last4="234F",
            status=status,
            address={"line1": "1 Street", "city": "Hyderabad", "state": "Telangana", "postal_code": "500001"},
            approved_at=datetime.now(UTC) if status == "approved" else None,
        )
        s.add(seller)
        await s.flush()
        s.add(
            SellerStore(
                seller_id=seller.id,
                slug=f"shop-{uuid.uuid4().hex[:8]}",
                name="Test Atelier",
                city="Hyderabad",
            )
        )
        await s.commit()
        return user, seller


async def category_id(slug: str = "arabic-calligraphy") -> int:
    async with SessionLocal() as s:
        return await s.scalar(select(Category.id).where(Category.slug == slug))


async def make_product(
    seller: SellerProfile,
    *,
    stock: int = 5,
    price: int = 250000,
    status: str = "active",
    tracking_mode: str = "tracked",
    title: str = "Ayat al-Kursi Gold Leaf Canvas",
    weight: int = 1500,
) -> tuple[Product, ProductVariant]:
    async with SessionLocal() as s:
        cid = await s.scalar(select(Category.id).where(Category.slug == "quranic-calligraphy"))
        p = Product(
            seller_id=seller.id,
            category_id=cid,
            slug=f"p-{uuid.uuid4().hex[:10]}",
            title=title,
            description="<p>Hand-painted with 24k gold leaf on stretched canvas.</p>",
            status=status,
            min_price_paise=price,
            search_text=title,
            published_at=datetime.now(UTC) if status == "active" else None,
        )
        s.add(p)
        await s.flush()
        v = ProductVariant(
            product_id=p.id,
            seller_id=seller.id,
            sku=f"SKU-{uuid.uuid4().hex[:6]}",
            price_paise=price,
            weight_grams=weight,
            length_mm=600,
            width_mm=400,
            height_mm=30,
        )
        s.add(v)
        s.add(ProductImage(product_id=p.id, storage_key="test/x.webp", sort_order=0))
        await s.flush()
        await create_inventory(s, v.id, tracking_mode=tracking_mode, on_hand=stock)
        await s.commit()
        return p, v


async def staff(role: str = "admin") -> User:
    return await create_user(role)


async def role_id(code: str) -> int:
    async with SessionLocal() as s:
        return await s.scalar(select(Role.id).where(Role.code == code))
