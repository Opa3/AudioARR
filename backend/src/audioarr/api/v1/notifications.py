"""What notifications were sent, and which did not arrive (AP-120)."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from audioarr.api.deps import SessionDep, SummariesDep
from audioarr.db.models import NotificationDelivery

router = APIRouter()


class DeliveryOut(BaseModel):
    id: int
    history_id: int
    """The history event the message reports. ``0`` for the weekly summary."""
    event_type: str
    channel: str
    """``email``, ``matrix``, ``ntfy`` or ``webhook``."""
    recipient: str
    """``admins`` or the login of the person who wished something."""
    title: str
    status: Literal["sent", "failed"]
    error: str | None
    """Why the last attempt failed. Failed messages are retried a few times."""
    attempts: int
    updated_at: datetime


@router.get("/deliveries")
async def list_deliveries(
    session: SessionDep,
    status: Literal["sent", "failed"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[DeliveryOut]:
    """Sent and failed messages, newest first."""
    query = select(NotificationDelivery)
    if status is not None:
        query = query.where(NotificationDelivery.status == status)
    rows = await session.scalars(
        query.order_by(
            NotificationDelivery.updated_at.desc(), NotificationDelivery.id.desc()
        ).limit(limit)
    )
    return [
        DeliveryOut(
            id=row.id,
            history_id=row.history_id,
            event_type=row.event_type,
            channel=row.channel,
            recipient=row.recipient,
            title=row.title,
            status="failed" if row.status == "failed" else "sent",
            error=row.error,
            attempts=row.attempts,
            updated_at=row.updated_at,
        )
        for row in rows
    ]


class SummaryResult(BaseModel):
    sent: int
    """Channels the summary went out over."""
    failed: list[str]
    """Channel and error per message that did not arrive."""
    skipped: str | None
    """``no_channel``: no admin channel is switched on."""


@router.post("/summary")
async def send_admin_summary(summaries: SummariesDep) -> SummaryResult:
    """Send the weekly summary of the admins now, over every channel that is switched on. To
    try it out: also when it has nothing in it, and whether or not it is switched on."""
    outcome = await summaries.send_to_admins(force=True)
    return SummaryResult(sent=outcome.sent, failed=outcome.failed, skipped=outcome.skipped)
