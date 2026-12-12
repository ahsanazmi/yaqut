import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import encrypt_str
from app.core.errors import Conflict, Forbidden, Unauthorized, ValidationFailed
from app.core.rate_limit import client_ip
from app.core.security import (
    create_access_token,
    hash_password,
    hash_token,
    new_opaque_token,
    password_needs_rehash,
    verify_password,
)
from app.modules.identity.models import (
    CustomerProfile,
    OneTimeToken,
    Permission,
    RefreshToken,
    Role,
    User,
)
from app.modules.identity.schemas import RegisterIn
from app.modules.platform.service import audit, emit

VERIFY_TTL = timedelta(hours=48)
RESET_TTL = timedelta(hours=1)


def _now() -> datetime:
    return datetime.now(UTC)


async def get_role(session: AsyncSession, code: str) -> Role:
    role = await session.scalar(select(Role).where(Role.code == code))
    if role is None:  # pragma: no cover - seeded by migration
        raise RuntimeError(f"Role {code} missing; run migrations")
    return role


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == email.strip().lower()))


async def register_customer(session: AsyncSession, data: RegisterIn, request: Request | None) -> User:
    email = data.email.strip().lower()
    if await get_user_by_email(session, email):
        raise Conflict("An account with this email already exists", code="email_taken")
    if data.phone and await session.scalar(select(User.id).where(User.phone == data.phone)):
        raise Conflict("An account with this phone number already exists", code="phone_taken")
    user = User(
        email=email,
        phone=data.phone,
        full_name=data.full_name,
        password_hash=hash_password(data.password),
        roles=[await get_role(session, "customer")],
    )
    session.add(user)
    await session.flush()
    session.add(CustomerProfile(user_id=user.id, marketing_opt_in=data.marketing_opt_in))
    await _issue_one_time_token(session, user, "email_verify")
    audit(session, actor=user, action="user.register", entity_type="user", entity_id=user.id, request=request)
    return user


async def _issue_one_time_token(
    session: AsyncSession,
    user: User,
    purpose: str,
    *,
    event: str | None = None,
    ttl: timedelta | None = None,
    **extra,
) -> None:
    # Invalidate earlier unused tokens of the same purpose.
    await session.execute(
        update(OneTimeToken)
        .where(
            OneTimeToken.user_id == user.id, OneTimeToken.purpose == purpose, OneTimeToken.used_at.is_(None)
        )
        .values(used_at=_now())
    )
    raw = new_opaque_token()
    ttl = ttl or (VERIFY_TTL if purpose == "email_verify" else RESET_TTL)
    session.add(
        OneTimeToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=hash_token(raw),
            created_at=_now(),
            expires_at=_now() + ttl,
        )
    )
    event = event or (
        "user.email_verification_requested" if purpose == "email_verify" else "user.password_reset_requested"
    )
    # The raw token is encrypted in the outbox payload so it is never stored in clear text.
    emit(session, event, "user", user.id, user_id=user.id, token_enc=encrypt_str(raw).hex(), **extra)


async def invite_staff(session: AsyncSession, user: User, invited_by: User) -> None:
    """Email a 72-hour link to set a password (reuses the password-reset token flow)."""
    await _issue_one_time_token(
        session,
        user,
        "password_reset",
        event="user.staff_invited",
        ttl=timedelta(hours=72),
        invited_by=invited_by.full_name,
    )


async def _consume_one_time_token(session: AsyncSession, raw: str, purpose: str) -> User:
    tok = await session.scalar(
        select(OneTimeToken)
        .where(OneTimeToken.token_hash == hash_token(raw), OneTimeToken.purpose == purpose)
        .with_for_update()
    )
    if tok is None or tok.used_at is not None or tok.expires_at < _now():
        raise ValidationFailed("This link is invalid or has expired", code="invalid_token")
    tok.used_at = _now()
    user = await session.get(User, tok.user_id)
    if user is None or user.status != "active":
        raise ValidationFailed("This link is invalid or has expired", code="invalid_token")
    return user


async def authenticate(session: AsyncSession, email: str, password: str) -> User:
    user = await get_user_by_email(session, email)
    if not verify_password(password, user.password_hash if user else None) or user is None:
        raise Unauthorized("Incorrect email or password", code="invalid_credentials")
    if user.status != "active":
        raise Forbidden("This account is suspended. Please contact support.", code="account_suspended")
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


async def issue_session(
    session: AsyncSession, user: User, request: Request | None, family_id: uuid.UUID | None = None
) -> tuple[str, str]:
    """Create a refresh token (new family unless rotating) and an access token."""
    raw = new_opaque_token()
    family = family_id or uuid.uuid4()
    rt = RefreshToken(
        user_id=user.id,
        token_hash=hash_token(raw),
        family_id=family,
        created_at=_now(),
        expires_at=_now() + timedelta(days=settings.refresh_token_ttl_days),
        user_agent=request.headers.get("user-agent", "")[:255] if request else None,
        ip=client_ip(request) if request and request.client else None,
    )
    session.add(rt)
    user.last_login_at = _now()
    access = create_access_token(user.id, user.role_codes, family)
    return access, raw


async def rotate_refresh_token(
    session: AsyncSession, raw: str, request: Request | None
) -> tuple[User, str, str]:
    current = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)).with_for_update()
    )
    if current is None:
        raise Unauthorized("Session expired", code="session_expired")
    if current.revoked_at is not None:
        # Reuse of a rotated token: assume theft, revoke the whole family.
        await revoke_family(session, current.family_id)
        await session.commit()
        raise Unauthorized("Session expired", code="session_reused")
    if current.expires_at < _now():
        raise Unauthorized("Session expired", code="session_expired")
    user = await session.get(User, current.user_id)
    if user is None or user.status != "active":
        raise Unauthorized("Session expired", code="session_expired")
    access, new_raw = await issue_session(session, user, request, family_id=current.family_id)
    await session.flush()
    new_row = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(new_raw)))
    current.revoked_at = _now()
    current.replaced_by_id = new_row.id if new_row else None
    return user, access, new_raw


async def revoke_family(session: AsyncSession, family_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def revoke_all_sessions(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def logout(session: AsyncSession, raw: str | None) -> None:
    if not raw:
        return
    rt = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)))
    if rt:
        await revoke_family(session, rt.family_id)


async def request_email_verification(session: AsyncSession, user: User) -> None:
    if user.email_verified_at:
        raise Conflict("Email is already verified", code="already_verified")
    await _issue_one_time_token(session, user, "email_verify")


async def verify_email(session: AsyncSession, raw: str) -> User:
    user = await _consume_one_time_token(session, raw, "email_verify")
    if user.email_verified_at is None:
        user.email_verified_at = _now()
    return user


async def request_password_reset(session: AsyncSession, email: str) -> None:
    user = await get_user_by_email(session, email)
    # Always behave the same whether or not the account exists (no enumeration).
    if user and user.status == "active":
        await _issue_one_time_token(session, user, "password_reset")


async def reset_password(session: AsyncSession, raw: str, new_password: str, request: Request | None) -> User:
    user = await _consume_one_time_token(session, raw, "password_reset")
    user.password_hash = hash_password(new_password)
    # Completing a reset proves control of the inbox.
    user.email_verified_at = user.email_verified_at or _now()
    await revoke_all_sessions(session, user.id)
    emit(session, "user.password_changed", "user", user.id, user_id=user.id)
    audit(
        session,
        actor=user,
        action="user.password_reset",
        entity_type="user",
        entity_id=user.id,
        request=request,
    )
    return user


async def change_password(
    session: AsyncSession, user: User, current: str, new: str, request: Request | None
) -> None:
    if not verify_password(current, user.password_hash):
        raise ValidationFailed("Current password is incorrect", code="invalid_password")
    user.password_hash = hash_password(new)
    await revoke_all_sessions(session, user.id)
    emit(session, "user.password_changed", "user", user.id, user_id=user.id)
    audit(
        session,
        actor=user,
        action="user.password_change",
        entity_type="user",
        entity_id=user.id,
        request=request,
    )


async def staff_with_permission(session: AsyncSession, code: str) -> list[User]:
    """Active staff who hold `code` (super admins hold every permission)."""
    return list(
        (
            await session.scalars(
                select(User).where(
                    User.status == "active",
                    User.roles.any(
                        or_(Role.code == "super_admin", Role.permissions.any(Permission.code == code))
                    ),
                )
            )
        ).all()
    )
