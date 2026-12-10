"""Celery task definitions. Tasks are thin wrappers that run async service code."""

import asyncio
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.workers.celery_app import celery_app


def _run(job: Callable[[async_sessionmaker], Awaitable[int]]) -> int:
    """Run an async job with its own engine (each task gets a fresh event loop)."""

    async def main() -> int:
        engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            return await job(async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession))
        finally:
            await engine.dispose()

    return asyncio.run(main())


@celery_app.task(name="outbox.relay")
def relay_outbox() -> int:
    from app.events.bus import relay_once

    return _run(lambda sf: relay_once(sf, limit=200))


@celery_app.task(name="orders.expire_unpaid")
def expire_unpaid_orders() -> int:
    from app.modules.orders.service import expire_unpaid_orders as job

    return _run(job)


@celery_app.task(name="inventory.expire_reservations")
def expire_reservations() -> int:
    """Safety net for reservations not owned by a pending order (e.g. marketplace holds)."""
    from app.modules.inventory.service import expire_stale_reservations

    async def job(sf) -> int:
        async with sf() as session:
            released = await expire_stale_reservations(session)
            await session.commit()
            return len(released)

    return _run(job)


@celery_app.task(name="payments.retry_refunds")
def retry_refunds() -> int:
    from app.modules.payments.service import retry_pending_refunds

    return _run(retry_pending_refunds)


@celery_app.task(name="orders.auto_cancel_unaccepted")
def auto_cancel_unaccepted() -> int:
    from app.modules.orders.fulfilment import auto_cancel_unaccepted as job
    from app.modules.payments.service import execute_refund

    async def run(sf) -> int:
        refund_ids = await job(sf)
        for rid in refund_ids:
            async with sf() as session:
                await execute_refund(session, rid)
                await session.commit()
        return len(refund_ids)

    return _run(run)


@celery_app.task(name="ledger.release_matured_funds")
def release_matured_funds() -> int:
    from app.modules.orders.fulfilment import release_matured_funds as job

    return _run(job)


@celery_app.task(name="marketplace.run_jobs")
def run_marketplace_jobs() -> int:
    from app.modules.marketplace.service import run_due_jobs

    return _run(lambda sf: run_due_jobs(sf, limit=50))


@celery_app.task(name="marketplace.schedule_imports")
def schedule_marketplace_imports() -> int:
    from app.modules.marketplace.service import schedule_order_imports

    return _run(schedule_order_imports)
