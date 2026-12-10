import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.notifications.email import render_email, send_email
from app.modules.notifications.models import Notification, NotificationDelivery

log = get_logger(__name__)


def notify(
    session: AsyncSession,
    user_id: uuid.UUID,
    type: str,
    title: str,
    body: str = "",
    link: str | None = None,
    **data,
) -> None:
    """Create an in-app notification in the current transaction."""
    session.add(Notification(user_id=user_id, type=type, title=title, body=body, link=link, data=data))


async def deliver_email(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    to: str,
    template: str,
    subject: str,
    title: str,
    paragraphs: list[str],
    cta: tuple[str, str] | None = None,
) -> None:
    """Send an email and record the attempt. Raises on failure so the outbox retries."""
    delivery = NotificationDelivery(
        user_id=user_id, channel="email", template=template, recipient=to, attempts=1, status="pending"
    )
    session.add(delivery)
    html_body, text_body = render_email(title, paragraphs, cta)
    message_id = await asyncio.to_thread(send_email, to, subject, html_body, text_body)
    delivery.status = "sent"
    delivery.provider_message_id = message_id
    delivery.sent_at = datetime.now(UTC)
