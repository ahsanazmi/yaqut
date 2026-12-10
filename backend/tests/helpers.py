"""Shared helpers for API tests: users with roles, authenticated clients, outbox draining."""

import uuid
from datetime import UTC, datetime

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.identity.models import CustomerProfile, Role, User

PASSWORD = "Sup3rSecret!pw"


class SessionClient(AsyncClient):
    """AsyncClient that may be used in `async with` after requests were already made."""

    async def __aenter__(self):
        from httpx._client import ClientState

        if self._state == ClientState.OPENED:
            return self
        return await super().__aenter__()

    async def __aexit__(self, *exc):
        # Keep the client reusable across several `async with` blocks in one test
        # (ASGITransport holds no sockets, so there is nothing to leak).
        return None

    auto_csrf = True

    async def request(self, method, url, **kwargs):
        # Mirror the browser client: echo the (possibly rotated) csrf cookie in the header.
        if self.auto_csrf:
            token = None
            for cookie in self.cookies.jar:
                if cookie.name == "csrf_token":
                    token = cookie.value
            if token:
                self.headers["X-CSRF-Token"] = token
        return await super().request(method, url, **kwargs)


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


async def create_user(*roles: str, verified: bool = True, email: str | None = None) -> User:
    async with SessionLocal() as s:
        role_rows = (await s.scalars(select(Role).where(Role.code.in_(roles or ("customer",))))).all()
        user = User(
            email=email or unique_email(roles[0] if roles else "customer"),
            full_name="Test User",
            password_hash=hash_password(PASSWORD),
            email_verified_at=datetime.now(UTC) if verified else None,
            roles=list(role_rows),
        )
        s.add(user)
        await s.flush()
        s.add(CustomerProfile(user_id=user.id))
        await s.commit()
        return user


async def login_client(app, email: str, password: str = PASSWORD) -> AsyncClient:
    """Return a client authenticated via cookies, sending the CSRF header automatically."""
    c = SessionClient(transport=ASGITransport(app=app), base_url="http://test")
    r = await c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = c.cookies.get("csrf_token")
    return c


async def client_for(app, *roles: str, verified: bool = True) -> tuple[AsyncClient, User]:
    user = await create_user(*roles, verified=verified)
    return await login_client(app, user.email), user


async def drain_outbox() -> int:
    from app.events.bus import relay_once

    return await relay_once(SessionLocal, limit=500)
