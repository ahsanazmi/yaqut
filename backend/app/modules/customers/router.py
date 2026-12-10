import re
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, update

from app.api.deps import DB, CurrentUser
from app.core.errors import NotFound, ValidationFailed
from app.modules.customers.models import Address

router = APIRouter(prefix="/account/addresses", tags=["account"])
MAX_ADDRESSES = 20


class AddressIn(BaseModel):
    label: str | None = Field(default=None, max_length=40)
    full_name: str = Field(min_length=2, max_length=120)
    phone: str
    line1: str = Field(min_length=3, max_length=200)
    line2: str | None = Field(default=None, max_length=200)
    landmark: str | None = Field(default=None, max_length=120)
    city: str = Field(min_length=2, max_length=80)
    state: str = Field(min_length=2, max_length=80)
    postal_code: str
    is_default_shipping: bool = False

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        v = v.replace(" ", "").replace("-", "")
        if not re.match(r"^\+?[0-9]{10,15}$", v):
            raise ValueError("Enter a valid phone number")
        return v

    @field_validator("postal_code")
    @classmethod
    def _pin(cls, v: str) -> str:
        v = v.strip()
        if not re.match(r"^[1-9][0-9]{5}$", v):
            raise ValueError("Enter a valid 6-digit PIN code")
        return v


class AddressOut(AddressIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    country: str


async def _get(session, user, address_id) -> Address:
    a = await session.get(Address, address_id)
    if a is None or a.user_id != user.id or a.is_deleted:
        raise NotFound("Address not found")
    return a


async def _clear_default(session, user_id):
    await session.execute(
        update(Address)
        .where(Address.user_id == user_id, Address.is_default_shipping.is_(True))
        .values(is_default_shipping=False)
    )


@router.get("", response_model=list[AddressOut])
async def list_addresses(user: CurrentUser, session: DB):
    rows = await session.scalars(
        select(Address)
        .where(Address.user_id == user.id, Address.is_deleted.is_(False))
        .order_by(Address.is_default_shipping.desc(), Address.created_at.desc())
    )
    return list(rows.all())


@router.post("", response_model=AddressOut, status_code=201)
async def create_address(data: AddressIn, user: CurrentUser, session: DB):
    existing = (
        await session.scalars(
            select(Address.id).where(Address.user_id == user.id, Address.is_deleted.is_(False))
        )
    ).all()
    if len(existing) >= MAX_ADDRESSES:
        raise ValidationFailed(f"You can save at most {MAX_ADDRESSES} addresses")
    if data.is_default_shipping or not existing:
        await _clear_default(session, user.id)
    a = Address(user_id=user.id, **data.model_dump())
    a.is_default_shipping = data.is_default_shipping or not existing
    session.add(a)
    await session.commit()
    return a


@router.put("/{address_id}", response_model=AddressOut)
async def update_address(address_id: uuid.UUID, data: AddressIn, user: CurrentUser, session: DB):
    a = await _get(session, user, address_id)
    if data.is_default_shipping and not a.is_default_shipping:
        await _clear_default(session, user.id)
    for k, v in data.model_dump().items():
        if k == "is_default_shipping" and not v and a.is_default_shipping:
            continue  # keep one default; change it by selecting another address
        setattr(a, k, v)
    await session.commit()
    return a


@router.delete("/{address_id}", status_code=204)
async def delete_address(address_id: uuid.UUID, user: CurrentUser, session: DB):
    a = await _get(session, user, address_id)
    a.is_deleted = True  # soft delete: past orders keep their snapshot regardless
    was_default = a.is_default_shipping
    a.is_default_shipping = False
    await session.flush()
    if was_default:
        nxt = await session.scalar(
            select(Address)
            .where(Address.user_id == user.id, Address.is_deleted.is_(False))
            .order_by(Address.created_at.desc())
        )
        if nxt:
            nxt.is_default_shipping = True
    await session.commit()
