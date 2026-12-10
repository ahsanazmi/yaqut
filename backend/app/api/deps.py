"""Request dependencies: DB session, authentication, CSRF and role/permission checks."""

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

import jwt
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionLocal
from app.core.errors import Forbidden, Unauthorized
from app.core.security import constant_time_equals, decode_access_token
from app.modules.identity.models import User

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"
CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "x-csrf-token"


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


DB = Annotated[AsyncSession, Depends(get_db)]


def check_csrf(request: Request) -> None:
    """Double-submit check for cookie-authenticated, state-changing requests."""
    if request.method in SAFE_METHODS:
        return
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get(CSRF_HEADER)
    if not cookie or not header or not constant_time_equals(cookie, header):
        raise Forbidden("Missing or invalid CSRF token", code="csrf_failed")


async def get_current_user_optional(request: Request, session: DB) -> User | None:
    token: str | None = None
    from_cookie = False
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    elif request.cookies.get(ACCESS_COOKIE):
        token = request.cookies[ACCESS_COOKIE]
        from_cookie = True
    if not token:
        return None
    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized("Session expired", code="token_expired") from exc
    except jwt.InvalidTokenError as exc:
        raise Unauthorized("Invalid session", code="invalid_token") from exc
    if from_cookie:
        check_csrf(request)
    user = await session.get(User, uuid.UUID(payload["sub"]))
    if user is None or user.status != "active":
        raise Unauthorized("Account unavailable", code="account_unavailable")
    request.state.user = user
    return user


async def get_current_user(user: Annotated[User | None, Depends(get_current_user_optional)]) -> User:
    if user is None:
        raise Unauthorized()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
OptionalUser = Annotated[User | None, Depends(get_current_user_optional)]


def require_roles(*codes: str):
    async def _dep(user: CurrentUser) -> User:
        if not user.has_role(*codes):
            raise Forbidden()
        return user

    return _dep


def require_permission(code: str):
    """Staff permission check. super_admin implicitly holds every permission."""

    async def _dep(user: CurrentUser) -> User:
        if not user.is_staff:
            raise Forbidden()
        if not (user.has_role("super_admin") or code in user.permission_codes):
            raise Forbidden(f"Missing permission: {code}")
        return user

    return _dep


def require_verified_email(user: CurrentUser) -> User:
    if user.email_verified_at is None:
        raise Forbidden("Please verify your email address first", code="email_not_verified")
    return user


StaffUser = Annotated[
    User, Depends(require_roles("admin", "super_admin", "finance", "catalog_moderator", "support"))
]
