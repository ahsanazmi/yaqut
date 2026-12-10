"""Celery application: background jobs and the periodic scheduler (beat)."""

from celery import Celery

from app.core.config import settings
from app.core.logging import configure_logging

configure_logging(settings.log_level)

celery_app = Celery("calligraphy", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    include=["app.workers.tasks"],
    beat_schedule={
        "outbox-relay": {"task": "outbox.relay", "schedule": 10.0},
        "expire-unpaid-orders": {"task": "orders.expire_unpaid", "schedule": 60.0},
        "expire-reservations": {"task": "inventory.expire_reservations", "schedule": 120.0},
        "retry-refunds": {"task": "payments.retry_refunds", "schedule": 600.0},
        "auto-cancel-unaccepted": {"task": "orders.auto_cancel_unaccepted", "schedule": 900.0},
        "release-matured-funds": {"task": "ledger.release_matured_funds", "schedule": 3600.0},
        "marketplace-jobs": {"task": "marketplace.run_jobs", "schedule": 15.0},
        "marketplace-order-imports": {"task": "marketplace.schedule_imports", "schedule": 300.0},
    },
)


@celery_app.task(name="system.ping")
def ping() -> str:
    return "pong"
