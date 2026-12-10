"""Admin: platform settings, coupons, audit log."""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, EmailStr, Field, ValidationError, model_validator
from sqlalchemy import func, or_, select

from app.api.deps import DB, require_permission
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.pagination import PageParams, paginate
from app.modules.identity.models import User
from app.modules.platform.models import AuditLog, WebsiteSetting
from app.modules.platform.service import DEFAULT_SETTINGS, all_settings, audit
from app.modules.promotions.models import Coupon, CouponRedemption
from app.modules.sellers.models import SellerStore

router = APIRouter(prefix="/admin", tags=["admin: platform"])
SettingsManage = Annotated[User, Depends(require_permission("settings:manage"))]
CouponsManage = Annotated[User, Depends(require_permission("coupons:manage"))]
AuditRead = Annotated[User, Depends(require_permission("audit:read"))]


# ---------------------------------------------------------------- settings

Paise = Annotated[int, Field(ge=0, le=100_000_000)]
Bps = Annotated[int, Field(ge=0, le=5000)]


class CommissionSettings(BaseModel):
    default_rate_bps: Bps


class ShippingSettings(BaseModel):
    default_flat_paise: Paise
    free_shipping_above_paise: Paise | None = None


class TaxSettings(BaseModel):
    prices_include_tax: Literal[True] = True
    tcs_rate_bps: Annotated[int, Field(ge=0, le=500)]
    tds_rate_bps: Annotated[int, Field(ge=0, le=500)]


class PaymentSettings(BaseModel):
    cod_enabled: bool
    cod_max_order_paise: Paise | None = None


class OrderSettings(BaseModel):
    return_window_days: Annotated[int, Field(ge=0, le=60)]
    auto_cancel_unaccepted_hours: Annotated[int, Field(ge=12, le=240)]


class PayoutSettings(BaseModel):
    schedule: Literal["weekly", "fortnightly", "monthly", "manual"]
    min_payout_paise: Paise


class HomepageSettings(BaseModel):
    hero_title: str = Field(min_length=2, max_length=80)
    hero_subtitle: str = Field(min_length=2, max_length=300)


class ContactSettings(BaseModel):
    support_email: EmailStr
    support_phone: str = Field(default="", max_length=20)


SETTING_SCHEMAS: dict[str, type[BaseModel]] = {
    "commission": CommissionSettings,
    "shipping": ShippingSettings,
    "tax": TaxSettings,
    "payments": PaymentSettings,
    "orders": OrderSettings,
    "payouts": PayoutSettings,
    "homepage": HomepageSettings,
    "contact": ContactSettings,
}


@router.get("/settings", summary="All runtime settings (non-secret)")
async def get_settings(_: SettingsManage, session: DB):
    return await all_settings(session)


@router.put("/settings/{key}")
async def put_setting(key: str, value: dict, user: SettingsManage, session: DB, request: Request):
    schema = SETTING_SCHEMAS.get(key)
    if schema is None:
        raise NotFound("Unknown setting")
    try:
        clean = schema.model_validate({**DEFAULT_SETTINGS.get(key, {}), **value}).model_dump(mode="json")
    except ValidationError as exc:
        raise ValidationFailed(
            "; ".join(f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors())
        ) from exc
    row = await session.get(WebsiteSetting, key)
    before = dict(row.value) if row else DEFAULT_SETTINGS.get(key)
    if row is None:
        session.add(WebsiteSetting(key=key, value=clean, updated_by=user.id))
    else:
        row.value = clean
        row.updated_by = user.id
    audit(
        session,
        actor=user,
        action="settings.update",
        entity_type="setting",
        entity_id=key,
        before=before,
        after=clean,
        request=request,
    )
    await session.commit()
    return clean


# ---------------------------------------------------------------- coupons


class CouponIn(BaseModel):
    code: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    description: str | None = Field(default=None, max_length=200)
    owner_type: Literal["platform", "seller"] = "platform"
    seller_id: uuid.UUID | None = None
    discount_type: Literal["percent", "fixed"]
    value: int = Field(gt=0, description="Basis points for percent (1000 = 10%), paise for fixed")
    max_discount_paise: int | None = Field(default=None, gt=0)
    min_order_paise: int = Field(default=0, ge=0)
    category_ids: list[int] | None = None
    usage_limit: int | None = Field(default=None, gt=0)
    per_user_limit: int = Field(default=1, ge=0)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool = True

    @model_validator(mode="after")
    def check(self):
        if self.discount_type == "percent" and self.value > 10000:
            raise ValueError("A percentage cannot exceed 100%")
        if self.owner_type == "seller" and not self.seller_id:
            raise ValueError("Choose the seller who funds this coupon")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("End must be after start")
        return self


async def _coupon_out(session, c: Coupon) -> dict:
    used = await session.scalar(
        select(func.count()).where(CouponRedemption.coupon_id == c.id, CouponRedemption.status == "confirmed")
    )
    store = (
        await session.scalar(select(SellerStore.name).where(SellerStore.seller_id == c.seller_id))
        if c.seller_id
        else None
    )
    return {
        **{k: getattr(c, k) for k in CouponIn.model_fields},
        "id": c.id,
        "store_name": store,
        "times_used": used or 0,
        "created_at": c.created_at,
    }


@router.get("/coupons")
async def list_coupons(_: CouponsManage, session: DB, params: PageParams = Depends(), q: str | None = None):
    stmt = select(Coupon)
    if q:
        stmt = stmt.where(or_(Coupon.code.ilike(f"%{q}%"), Coupon.description.ilike(f"%{q}%")))
    rows, total = await paginate(session, stmt.order_by(Coupon.created_at.desc()), params)
    return {
        "items": [await _coupon_out(session, c) for c in rows],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@router.post("/coupons", status_code=201)
async def create_coupon(data: CouponIn, user: CouponsManage, session: DB, request: Request):
    if await session.scalar(select(Coupon.id).where(Coupon.code == data.code)):
        raise Conflict("This code already exists", code="code_taken")
    c = Coupon(**data.model_dump(), created_by=user.id)
    if c.owner_type == "platform":
        c.seller_id = None
    session.add(c)
    await session.flush()
    audit(
        session,
        actor=user,
        action="coupon.create",
        entity_type="coupon",
        entity_id=c.id,
        after=data.model_dump(mode="json"),
        request=request,
    )
    await session.commit()
    return await _coupon_out(session, c)


@router.put("/coupons/{coupon_id}")
async def update_coupon(
    coupon_id: uuid.UUID, data: CouponIn, user: CouponsManage, session: DB, request: Request
):
    c = await session.get(Coupon, coupon_id)
    if c is None:
        raise NotFound("Coupon not found")
    clash = await session.scalar(select(Coupon.id).where(Coupon.code == data.code, Coupon.id != coupon_id))
    if clash:
        raise Conflict("This code already exists", code="code_taken")
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    if c.owner_type == "platform":
        c.seller_id = None
    audit(
        session,
        actor=user,
        action="coupon.update",
        entity_type="coupon",
        entity_id=c.id,
        after=data.model_dump(mode="json"),
        request=request,
    )
    await session.commit()
    return await _coupon_out(session, c)


# ---------------------------------------------------------------- audit log


@router.get("/audit")
async def audit_log(
    _: AuditRead,
    session: DB,
    params: PageParams = Depends(),
    action: str | None = Query(default=None, max_length=64),
    entity_type: str | None = Query(default=None, max_length=64),
    entity_id: str | None = Query(default=None, max_length=64),
    actor: str | None = Query(default=None, max_length=120, description="Actor email"),
    date_from: date | None = None,
    date_to: date | None = None,
):
    stmt = select(AuditLog, User.email, User.full_name).outerjoin(User, User.id == AuditLog.actor_user_id)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"{action}%"))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if actor:
        stmt = stmt.where(User.email.ilike(f"%{actor}%"))
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= datetime.combine(date_from, time.min))
    if date_to:
        stmt = stmt.where(AuditLog.created_at < datetime.combine(date_to + timedelta(days=1), time.min))
    rows, total = await paginate(session, stmt.order_by(AuditLog.id.desc()), params, scalars=False)
    return {
        "items": [
            {
                "id": a.id,
                "created_at": a.created_at,
                "actor_email": email,
                "actor_name": name,
                "actor_roles": a.actor_roles,
                "action": a.action,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "before": a.before,
                "after": a.after,
                "ip": str(a.ip) if a.ip else None,
                "request_id": a.request_id,
            }
            for a, email, name in rows
        ],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }
