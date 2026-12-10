import pytest
from sqlalchemy import select

from app.core.crypto import decrypt_str
from app.core.db import SessionLocal
from app.main import app
from app.modules.platform.models import OutboxEvent
from tests.helpers import PASSWORD, client_for, create_user, drain_outbox, login_client, unique_email


async def _latest_token(user_id, event_type: str) -> str:
    async with SessionLocal() as s:
        ev = await s.scalar(
            select(OutboxEvent)
            .where(OutboxEvent.event_type == event_type, OutboxEvent.aggregate_id == str(user_id))
            .order_by(OutboxEvent.id.desc())
        )
        return decrypt_str(bytes.fromhex(ev.payload["token_enc"]))


async def test_register_sets_cookies_and_returns_customer(client):
    email = unique_email()
    r = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": "abcd1234xyz", "full_name": "Amina  Khan"}
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["roles"] == ["customer"]
    assert body["user"]["full_name"] == "Amina Khan"
    assert body["user"]["email_verified"] is False
    assert {"access_token", "refresh_token", "csrf_token"} <= set(r.cookies.keys())


async def test_register_duplicate_email_conflict(client):
    email = unique_email()
    payload = {"email": email, "password": "abcd1234xyz", "full_name": "A User"}
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    r = await client.post("/api/v1/auth/register", json={**payload, "email": email.upper()})
    assert r.status_code == 409
    assert r.json()["code"] == "email_taken"


@pytest.mark.parametrize("pw", ["short1", "allletters", "12345678901"])
async def test_register_rejects_weak_passwords(client, pw):
    r = await client.post(
        "/api/v1/auth/register", json={"email": unique_email(), "password": pw, "full_name": "X Y"}
    )
    assert r.status_code == 422


async def test_login_wrong_password(client):
    user = await create_user()
    r = await client.post("/api/v1/auth/login", json={"email": user.email, "password": "wrong-pass-1"})
    assert r.status_code == 401
    assert r.json()["code"] == "invalid_credentials"


async def test_login_unknown_email_same_error(client):
    r = await client.post("/api/v1/auth/login", json={"email": unique_email(), "password": "whatever123"})
    assert r.status_code == 401
    assert r.json()["code"] == "invalid_credentials"


async def test_me_requires_auth(client):
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_csrf_required_for_cookie_auth_mutations():
    c, _ = await client_for(app, "customer")
    async with c:
        c.auto_csrf = False
        del c.headers["X-CSRF-Token"]
        r = await c.patch("/api/v1/auth/me", json={"full_name": "New Name"})
        assert r.status_code == 403
        assert r.json()["code"] == "csrf_failed"


async def test_bearer_token_auth_does_not_need_csrf(client):
    user = await create_user()
    r = await client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    token = r.json()["access_token"]
    client.cookies.clear()
    r = await client.patch(
        "/api/v1/auth/me", json={"full_name": "Bearer User"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 200
    assert r.json()["full_name"] == "Bearer User"


async def test_refresh_rotation_and_reuse_detection():
    user = await create_user()
    c = await login_client(app, user.email)
    async with c:
        old_refresh = c.cookies.get("refresh_token")
        r = await c.post("/api/v1/auth/refresh")
        assert r.status_code == 200, r.text
        new_refresh = c.cookies.get("refresh_token")
        assert new_refresh != old_refresh

        # Replaying the old (rotated) token revokes the whole family...
        c.cookies.set("refresh_token", old_refresh, path="/api/v1/auth")
        r = await c.post("/api/v1/auth/refresh")
        assert r.status_code == 401
        assert r.json()["code"] == "session_reused"
        # ...so the newer token is dead too.
        c.cookies.set("refresh_token", new_refresh, path="/api/v1/auth")
        assert (await c.post("/api/v1/auth/refresh")).status_code == 401


async def test_logout_revokes_refresh():
    user = await create_user()
    c = await login_client(app, user.email)
    async with c:
        refresh = c.cookies.get("refresh_token")
        csrf = c.cookies.get("csrf_token")
        assert (await c.post("/api/v1/auth/logout")).status_code == 204
        c.cookies.set("refresh_token", refresh, path="/api/v1/auth")
        c.cookies.set("csrf_token", csrf)
        assert (await c.post("/api/v1/auth/refresh")).status_code == 401


async def test_email_verification_flow(client):
    email = unique_email()
    r = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": "abcd1234xyz", "full_name": "V U"}
    )
    user_id = r.json()["user"]["id"]
    token = await _latest_token(user_id, "user.email_verification_requested")
    r = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert r.status_code == 200
    assert r.json()["email_verified"] is True
    # single use
    assert (await client.post("/api/v1/auth/verify-email", json={"token": token})).status_code == 422
    # outbox handler delivers the email (console backend in tests) without error
    assert await drain_outbox() >= 1


async def test_password_reset_flow_revokes_sessions(client):
    user = await create_user()
    c = await login_client(app, user.email)
    r = await client.post("/api/v1/auth/forgot-password", json={"email": user.email})
    assert r.status_code == 202
    # unknown email returns the same response (no account enumeration)
    r2 = await client.post("/api/v1/auth/forgot-password", json={"email": unique_email()})
    assert r2.status_code == 202 and r2.json() == r.json()

    token = await _latest_token(user.id, "user.password_reset_requested")
    r = await client.post("/api/v1/auth/reset-password", json={"token": token, "password": "brandNew123"})
    assert r.status_code == 204
    async with c:
        assert (await c.post("/api/v1/auth/refresh")).status_code == 401
    login = await client.post("/api/v1/auth/login", json={"email": user.email, "password": "brandNew123"})
    assert login.status_code == 200


async def test_suspended_user_cannot_login(client):
    user = await create_user()
    async with SessionLocal() as s:
        from app.modules.identity.models import User

        u = await s.get(User, user.id)
        u.status = "suspended"
        await s.commit()
    r = await client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert r.status_code == 403


async def test_password_reset_email_is_actually_delivered(client):
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.notifications.models import NotificationDelivery

    user = await create_user()
    assert (await client.post("/api/v1/auth/forgot-password", json={"email": user.email})).status_code == 202
    await drain_outbox()
    async with SessionLocal() as s:
        rows = (
            await s.scalars(select(NotificationDelivery).where(NotificationDelivery.user_id == user.id))
        ).all()
    assert [(d.template, d.status) for d in rows] == [("password_reset", "sent")]
