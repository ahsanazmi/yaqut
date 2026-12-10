"""Razorpay webhook endpoint.

Configure in the Razorpay Dashboard → Webhooks with URL `<api>/api/v1/payments/razorpay/webhook`,
the secret in RAZORPAY_WEBHOOK_SECRET, and events: payment.captured, payment.failed, order.paid,
refund.processed, refund.failed.
"""

import hashlib
import json
from datetime import UTC, datetime

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from app.api.deps import DB
from app.core.logging import get_logger
from app.modules.payments import service
from app.modules.payments.razorpay import verify_webhook_signature

log = get_logger(__name__)
router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("/razorpay/webhook", include_in_schema=True, summary="Razorpay webhook receiver")
async def razorpay_webhook(
    request: Request,
    session: DB,
    signature: str | None = Header(default=None, alias="X-Razorpay-Signature"),
    event_id: str | None = Header(default=None, alias="X-Razorpay-Event-Id"),
):
    body = await request.body()
    if not verify_webhook_signature(body, signature):
        log.warning("razorpay_webhook_bad_signature")
        return JSONResponse({"detail": "invalid signature"}, status_code=400)
    try:
        payload = json.loads(body)
    except ValueError:
        return JSONResponse({"detail": "invalid body"}, status_code=400)
    event_type = str(payload.get("event", "unknown"))[:64]
    event_id = (
        event_id or f"{event_type}:{payload.get('created_at')}:{hashlib.sha256(body).hexdigest()[:32]}"
    )[:100]

    event = await service.store_webhook(session, event_id, event_type, payload, True)
    if event.status in ("processed", "ignored"):
        await session.commit()
        return {"status": "duplicate"}
    event.attempts += 1
    await session.commit()

    try:
        event = await service.store_webhook(session, event_id, event_type, payload, True)
        refunds = await service.process_webhook(session, event)
        if event.status != "ignored":
            event.status = "processed"
        event.processed_at = datetime.now(UTC)
        event.error = None
        await session.commit()
    except Exception as exc:  # noqa: BLE001 — record and let Razorpay retry
        await session.rollback()
        event = await service.store_webhook(session, event_id, event_type, payload, True)
        event.status = "failed"
        event.error = f"{type(exc).__name__}: {exc}"[:2000]
        await session.commit()
        log.exception("razorpay_webhook_failed", extra={"event_id": event_id, "type": event_type})
        return JSONResponse({"detail": "processing failed"}, status_code=500)

    for rid in refunds:
        await service.execute_refund(session, rid)
        await session.commit()
    return {"status": "ok"}
