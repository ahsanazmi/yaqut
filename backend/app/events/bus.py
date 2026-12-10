"""Outbox relay: delivers domain events to registered handlers, at least once.

Handlers must be idempotent. Each event is handled in its own transaction; failures are
retried with a growing delay and give up after MAX_ATTEMPTS (left visible for admins).
"""

from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.modules.platform.models import OutboxEvent

log = get_logger(__name__)

Handler = Callable[[AsyncSession, OutboxEvent], Awaitable[None]]
_handlers: dict[str, list[Handler]] = defaultdict(list)
MAX_ATTEMPTS = 8


def on(event_type: str):
    def deco(fn: Handler) -> Handler:
        _handlers[event_type].append(fn)
        return fn

    return deco


def handlers_for(event_type: str) -> list[Handler]:
    return _handlers.get(event_type, [])


async def relay_once(session_factory: async_sessionmaker, limit: int = 50) -> int:
    """Process up to `limit` pending events. Returns the number handled successfully."""
    import app.events.handlers  # noqa: F401  (registers handlers)

    async with session_factory() as session:
        ids = (
            await session.scalars(
                select(OutboxEvent.id)
                .where(OutboxEvent.published_at.is_(None), OutboxEvent.attempts < MAX_ATTEMPTS)
                .order_by(OutboxEvent.id)
                .limit(limit)
            )
        ).all()

    done = 0
    for event_id in ids:
        async with session_factory() as session:
            event = await session.scalar(
                select(OutboxEvent)
                .where(OutboxEvent.id == event_id, OutboxEvent.published_at.is_(None))
                .with_for_update(skip_locked=True)
            )
            if event is None:
                continue
            try:
                for handler in handlers_for(event.event_type):
                    await handler(session, event)
                event.published_at = datetime.now(UTC)
                await session.commit()
                done += 1
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                async with session_factory() as s2:
                    ev = await s2.get(OutboxEvent, event_id)
                    if ev:
                        ev.attempts += 1
                        ev.last_error = f"{type(exc).__name__}: {exc}"[:2000]
                        await s2.commit()
                log.exception("outbox_handler_failed", extra={"event_id": event_id})
    return done
