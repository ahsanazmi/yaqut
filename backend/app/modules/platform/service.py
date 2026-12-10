"""Audit logging, outbox writing and settings helpers shared by all modules."""

import uuid
from typing import Any

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_var
from app.core.rate_limit import client_ip
from app.modules.platform.models import AuditLog, OutboxEvent, WebsiteSetting

# Defaults for runtime settings; admins override them in website_settings.
DEFAULT_SETTINGS: dict[str, dict] = {
    "commission": {"default_rate_bps": 1500},
    "shipping": {"default_flat_paise": 9900, "free_shipping_above_paise": 249900},
    "tax": {"prices_include_tax": True, "tcs_rate_bps": 50, "tds_rate_bps": 10},
    "payments": {"cod_enabled": True, "cod_max_order_paise": 1500000},
    "orders": {"return_window_days": 7, "auto_cancel_unaccepted_hours": 72},
    "payouts": {"schedule": "weekly", "min_payout_paise": 50000},
    "homepage": {
        "hero_title": "Islamic wall art",
        "hero_subtitle": "Handmade calligraphy from independent artists: Arabic, Urdu and Quranic "
        "art for homes, mosques and gifting.",
    },
    "contact": {"support_email": "support@example.com", "support_phone": ""},
}


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def audit(
    session: AsyncSession,
    *,
    actor=None,
    action: str,
    entity_type: str,
    entity_id: Any = None,
    before: dict | None = None,
    after: dict | None = None,
    request: Request | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=getattr(actor, "id", None),
            actor_roles=",".join(actor.role_codes) if actor is not None else None,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            before=_jsonable(before) if before else None,
            after=_jsonable(after) if after else None,
            ip=client_ip(request) if request else None,
            user_agent=(request.headers.get("user-agent", "")[:255] if request else None),
            request_id=request_id_var.get(),
        )
    )


def emit(session: AsyncSession, event_type: str, aggregate_type: str, aggregate_id: Any, **payload) -> None:
    """Queue a domain event in the current transaction (transactional outbox)."""
    session.add(
        OutboxEvent(
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=str(aggregate_id),
            payload=_jsonable(payload),
        )
    )


async def get_setting(session: AsyncSession, key: str) -> dict:
    row = await session.get(WebsiteSetting, key)
    base = dict(DEFAULT_SETTINGS.get(key, {}))
    if row:
        base.update(row.value)
    return base


async def all_settings(session: AsyncSession) -> dict[str, dict]:
    rows = (await session.execute(select(WebsiteSetting))).scalars().all()
    out = {k: dict(v) for k, v in DEFAULT_SETTINGS.items()}
    for r in rows:
        out.setdefault(r.key, {}).update(r.value)
    return out
