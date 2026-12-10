"""Event → notification mapping (email + in-app). Extended by each phase's events."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import decrypt_str
from app.events.bus import on
from app.modules.identity.models import User
from app.modules.notifications.service import deliver_email
from app.modules.platform.models import OutboxEvent

SITE = settings.public_site_url.rstrip("/")


async def _user(session: AsyncSession, user_id: str) -> User | None:
    return await session.get(User, uuid.UUID(user_id))


@on("user.email_verification_requested")
async def send_verification(session: AsyncSession, event: OutboxEvent) -> None:
    user = await _user(session, event.payload["user_id"])
    if not user or user.email_verified_at:
        return
    token = decrypt_str(bytes.fromhex(event.payload["token_enc"]))
    await deliver_email(
        session,
        user_id=user.id,
        to=user.email,
        template="verify_email",
        subject="Verify your email address",
        title=f"Welcome, {user.full_name}",
        paragraphs=[
            "Please confirm your email address to finish setting up your account.",
            "This link expires in 48 hours.",
        ],
        cta=("Verify email", f"{SITE}/verify-email?token={token}"),
    )


@on("user.password_reset_requested")
async def send_password_reset(session: AsyncSession, event: OutboxEvent) -> None:
    user = await _user(session, event.payload["user_id"])
    if not user:
        return
    token = decrypt_str(bytes.fromhex(event.payload["token_enc"]))
    await deliver_email(
        session,
        user_id=user.id,
        to=user.email,
        template="password_reset",
        subject="Reset your password",
        title="Reset your password",
        paragraphs=[
            "We received a request to reset your password. The link expires in 1 hour.",
            "If you did not request this, you can ignore this email.",
        ],
        cta=("Choose a new password", f"{SITE}/reset-password?token={token}"),
    )


@on("user.password_changed")
async def send_password_changed(session: AsyncSession, event: OutboxEvent) -> None:
    user = await _user(session, event.payload["user_id"])
    if not user:
        return
    await deliver_email(
        session,
        user_id=user.id,
        to=user.email,
        template="password_changed",
        subject="Your password was changed",
        title="Password changed",
        paragraphs=[
            "Your password was just changed and all other sessions were signed out.",
            "If this wasn't you, reset your password immediately and contact support.",
        ],
    )


@on("user.staff_invited")
async def send_staff_invite(session: AsyncSession, event: OutboxEvent) -> None:
    user = await _user(session, event.payload["user_id"])
    if not user or user.status != "active":
        return
    token = decrypt_str(bytes.fromhex(event.payload["token_enc"]))
    await deliver_email(
        session,
        user_id=user.id,
        to=user.email,
        template="staff_invite",
        subject="You've been invited to the admin team",
        title=f"Welcome to the team, {user.full_name}",
        paragraphs=[
            f"{event.payload.get('invited_by') or 'An administrator'} has given you access "
            "to the marketplace admin panel.",
            "Choose a password to activate your account. This link expires in 72 hours.",
        ],
        cta=("Set your password", f"{SITE}/reset-password?token={token}"),
    )
