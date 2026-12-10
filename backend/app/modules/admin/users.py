"""Admin: customers (view, suspend) and staff (invite, roles)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select

from app.api.deps import DB, require_permission
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.pagination import PageParams, paginate
from app.modules.identity import service as identity
from app.modules.identity.models import Role, User
from app.modules.orders.models import Order
from app.modules.platform.service import audit

router = APIRouter(prefix="/admin", tags=["admin: users"])
UsersRead = Annotated[User, Depends(require_permission("users:read"))]
UsersManage = Annotated[User, Depends(require_permission("users:manage"))]

STAFF_ROLES = ("super_admin", "admin", "finance", "catalog_moderator", "support")
PAID = ("paid", "cod_collected", "partially_refunded")


def user_brief(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "full_name": u.full_name,
        "phone": u.phone,
        "status": u.status,
        "suspended_reason": u.suspended_reason,
        "roles": u.role_codes,
        "email_verified": u.email_verified_at is not None,
        "created_at": u.created_at,
        "last_login_at": u.last_login_at,
    }


# ---------------------------------------------------------------- customers


@router.get("/customers")
async def list_customers(
    _: UsersRead,
    session: DB,
    params: PageParams = Depends(),
    q: str | None = Query(default=None, max_length=120),
    status: str | None = None,
):
    orders = (
        select(
            Order.customer_id,
            func.count().label("n"),
            func.coalesce(func.sum(Order.total_paise - Order.refunded_paise), 0).label("spend"),
        )
        .where(Order.payment_status.in_(PAID))
        .group_by(Order.customer_id)
        .subquery()
    )
    stmt = (
        select(User, func.coalesce(orders.c.n, 0), func.coalesce(orders.c.spend, 0))
        .outerjoin(orders, orders.c.customer_id == User.id)
        .where(~User.roles.any(Role.is_staff.is_(True)))
    )
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.email.ilike(like), User.full_name.ilike(like), User.phone.ilike(like)))
    if status:
        stmt = stmt.where(User.status == status)
    rows, total = await paginate(session, stmt.order_by(User.created_at.desc()), params, scalars=False)
    return {
        "items": [
            {**user_brief(u), "order_count": n, "total_spend_paise": int(spend)} for u, n, spend in rows
        ],
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
    }


@router.get("/customers/{user_id}")
async def customer_detail(user_id: uuid.UUID, _: UsersRead, session: DB):
    u = await session.get(User, user_id)
    if u is None or u.is_staff:
        raise NotFound("Customer not found")
    recent = (
        await session.scalars(
            select(Order).where(Order.customer_id == u.id).order_by(Order.created_at.desc()).limit(20)
        )
    ).all()
    n, spend = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Order.total_paise - Order.refunded_paise), 0)).where(
                Order.customer_id == u.id, Order.payment_status.in_(PAID)
            )
        )
    ).one()
    return {
        **user_brief(u),
        "order_count": n,
        "total_spend_paise": int(spend),
        "orders": [
            {
                "id": o.id,
                "order_number": o.order_number,
                "status": o.status,
                "payment_status": o.payment_status,
                "total_paise": o.total_paise,
                "created_at": o.created_at,
            }
            for o in recent
        ],
    }


class StatusIn(BaseModel):
    status: str = Field(pattern="^(active|suspended)$")
    reason: str = Field(min_length=3, max_length=255)


@router.post("/users/{user_id}/status", summary="Suspend or reactivate an account")
async def set_status(user_id: uuid.UUID, data: StatusIn, actor: UsersManage, session: DB, request: Request):
    u = await session.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    if u.id == actor.id:
        raise ValidationFailed("You cannot change your own account status")
    if u.has_role("super_admin") and not actor.has_role("super_admin"):
        raise Forbidden("Only a super admin can change another super admin")
    before = u.status
    u.status = data.status
    u.suspended_reason = data.reason if data.status == "suspended" else None
    if data.status == "suspended":
        await identity.revoke_all_sessions(session, u.id)
    audit(
        session,
        actor=actor,
        action=f"user.{data.status}",
        entity_type="user",
        entity_id=u.id,
        before={"status": before},
        after={"status": u.status, "reason": data.reason},
        request=request,
    )
    await session.commit()
    return user_brief(u)


# ---------------------------------------------------------------- staff


@router.get("/staff")
async def list_staff(_: UsersManage, session: DB):
    rows = (
        await session.scalars(
            select(User).where(User.roles.any(Role.is_staff.is_(True))).order_by(User.full_name)
        )
    ).all()
    return [user_brief(u) for u in rows]


@router.get("/roles")
async def list_roles(_: UsersManage, session: DB):
    rows = (await session.scalars(select(Role).where(Role.is_staff.is_(True)).order_by(Role.id))).all()
    return [
        {"code": r.code, "name": r.name, "permissions": sorted(p.code for p in r.permissions)} for r in rows
    ]


class StaffIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    roles: list[str] = Field(min_length=1)


class RolesIn(BaseModel):
    roles: list[str]


def _check_grant(actor: User, roles: list[str]) -> None:
    unknown = set(roles) - set(STAFF_ROLES)
    if unknown:
        raise ValidationFailed(f"Unknown role: {', '.join(sorted(unknown))}")
    if {"super_admin", "admin"} & set(roles) and not actor.has_role("super_admin"):
        raise Forbidden("Only a super admin can grant admin or super admin")


async def _roles(session, codes: list[str]) -> list[Role]:
    return list((await session.scalars(select(Role).where(Role.code.in_(codes)))).all())


@router.post("/staff", status_code=201, summary="Invite a staff member (emails a set-password link)")
async def invite_staff(data: StaffIn, actor: UsersManage, session: DB, request: Request):
    _check_grant(actor, data.roles)
    user = await identity.get_user_by_email(session, data.email)
    if user is not None and user.is_staff:
        raise Conflict("This person is already on the team", code="already_staff")
    if user is None:
        user = User(email=data.email.lower(), full_name=data.full_name, status="active")
        session.add(user)
        await session.flush()
        await session.refresh(user, ["roles"])
    user.roles = [*user.roles, *[r for r in await _roles(session, data.roles) if r not in user.roles]]
    await identity.invite_staff(session, user, actor)
    audit(
        session,
        actor=actor,
        action="staff.invite",
        entity_type="user",
        entity_id=user.id,
        after={"roles": data.roles},
        request=request,
    )
    await session.commit()
    await session.refresh(user, ["roles"])
    return user_brief(user)


@router.put("/staff/{user_id}/roles")
async def set_roles(user_id: uuid.UUID, data: RolesIn, actor: UsersManage, session: DB, request: Request):
    u = await session.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    if u.id == actor.id:
        raise ValidationFailed("You cannot change your own roles")
    current_staff = [c for c in u.role_codes if c in STAFF_ROLES]
    _check_grant(actor, data.roles)
    if {"super_admin", "admin"} & set(current_staff) and not actor.has_role("super_admin"):
        raise Forbidden("Only a super admin can change an admin's roles")
    keep = [r for r in u.roles if r.code not in STAFF_ROLES]  # customer / seller roles stay
    u.roles = keep + await _roles(session, data.roles)
    if not data.roles:
        await identity.revoke_all_sessions(session, u.id)  # access removed: end admin sessions now
    audit(
        session,
        actor=actor,
        action="staff.roles",
        entity_type="user",
        entity_id=u.id,
        before={"roles": current_staff},
        after={"roles": data.roles},
        request=request,
    )
    await session.commit()
    await session.refresh(u, ["roles"])
    return user_brief(u)
