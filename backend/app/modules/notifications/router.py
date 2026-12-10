import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update

from app.api.deps import DB, CurrentUser
from app.core.errors import NotFound
from app.modules.notifications.models import Notification

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: uuid.UUID
    type: str
    title: str
    body: str
    link: str | None
    read: bool
    created_at: datetime


def _out(n: Notification) -> NotificationOut:
    return NotificationOut(
        id=n.id,
        type=n.type,
        title=n.title,
        body=n.body,
        link=n.link,
        read=n.read_at is not None,
        created_at=n.created_at,
    )


@router.get("", response_model=list[NotificationOut])
async def list_notifications(
    user: CurrentUser, session: DB, limit: int = Query(30, le=100), unread: bool = False
):
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = (await session.scalars(stmt.order_by(Notification.created_at.desc()).limit(limit))).all()
    return [_out(n) for n in rows]


@router.get("/unread-count")
async def unread_count(user: CurrentUser, session: DB):
    count = await session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
    )
    return {"count": count or 0}


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(notification_id: uuid.UUID, user: CurrentUser, session: DB):
    n = await session.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise NotFound()
    n.read_at = n.read_at or datetime.now(UTC)
    await session.commit()
    return _out(n)


@router.post("/read-all", status_code=204)
async def mark_all_read(user: CurrentUser, session: DB):
    await session.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()
