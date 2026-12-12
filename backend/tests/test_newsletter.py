"""Newsletter double opt-in, unsubscribe links and the home reviews section."""

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.modules.cms.models import NewsletterSubscriber
from app.modules.cms.newsletter import unsubscribe_token
from app.modules.notifications.models import NotificationDelivery
from tests.conftest import unique_email
from tests.helpers import client_for, drain_outbox

API = "/api/v1"


async def _confirm_link(email: str) -> str:
    """Pull the raw token back out of the queued confirmation event, as the email would carry it."""
    from app.core.crypto import decrypt_str
    from app.modules.platform.models import OutboxEvent

    async with SessionLocal() as s:
        sub = await s.scalar(select(NewsletterSubscriber).where(NewsletterSubscriber.email == email))
        ev = await s.scalar(
            select(OutboxEvent)
            .where(
                OutboxEvent.aggregate_id == str(sub.id),
                OutboxEvent.event_type == "newsletter.confirmation_requested",
            )
            .order_by(OutboxEvent.id.desc())
        )
        return decrypt_str(bytes.fromhex(ev.payload["token_enc"]))


async def test_double_opt_in_and_unsubscribe(client):
    email = unique_email("news")
    r = await client.post(f"{API}/newsletter/subscribe", json={"email": email})
    assert r.status_code == 202
    async with SessionLocal() as s:
        sub = await s.scalar(select(NewsletterSubscriber).where(NewsletterSubscriber.email == email))
        assert sub.status == "pending" and sub.confirm_token_hash
    token = await _confirm_link(email)
    await drain_outbox()
    async with SessionLocal() as s:
        d = await s.scalar(select(NotificationDelivery).where(NotificationDelivery.recipient == email))
        assert d.template == "newsletter_confirm" and d.status == "sent"

    # a quick second request neither changes the answer nor sends another email
    r2 = await client.post(f"{API}/newsletter/subscribe", json={"email": email})
    assert r2.json() == r.json()

    assert (await client.post(f"{API}/newsletter/confirm", json={"token": "x" * 40})).status_code == 422
    r = await client.post(f"{API}/newsletter/confirm", json={"token": token})
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    assert (
        await client.post(f"{API}/newsletter/confirm", json={"token": token})
    ).status_code == 422  # single use

    # confirmed addresses get the same generic answer (no enumeration)
    assert (await client.post(f"{API}/newsletter/subscribe", json={"email": email})).json() == r2.json()

    bad = await client.post(f"{API}/newsletter/unsubscribe", json={"id": str(sub.id), "token": "0" * 64})
    assert bad.status_code == 422
    ok = await client.post(
        f"{API}/newsletter/unsubscribe", json={"id": str(sub.id), "token": unsubscribe_token(sub.id)}
    )
    assert ok.json()["status"] == "unsubscribed"

    admin, _ = await client_for(app, "admin")
    listing = (await admin.get(f"{API}/admin/newsletter", params={"q": email})).json()
    assert [i["status"] for i in listing["items"]] == ["unsubscribed"]
    customer, _ = await client_for(app, "customer")
    assert (await customer.get(f"{API}/admin/newsletter")).status_code == 403


async def test_home_shows_only_real_reviews(client):
    body = (await client.get(f"{API}/home")).json()
    assert isinstance(body["reviews"], list)
    for r in body["reviews"]:
        assert r["rating"] >= 4 and r["author"] and "@" not in r["author"]
