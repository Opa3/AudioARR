"""What happened, newest first (AP-085)."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import or_, select

from audioarr.api.deps import SessionDep
from audioarr.db.models import HistoryEvent, Wish

router = APIRouter()


class HistoryOut(BaseModel):
    id: int
    occurred_at: datetime
    event_type: str
    """Dotted name such as ``wish.created``, ``release.grabbed``, ``download.completed``."""
    actor: str
    """``user:<login>`` or ``system``."""
    message: str | None
    data: dict[str, Any]
    book_id: int | None
    series_id: int | None
    wish_id: int | None
    download_id: int | None
    import_job_id: int | None


@router.get("")
async def list_history(
    session: SessionDep,
    wish_id: int | None = None,
    book_id: int | None = None,
    download_id: int | None = None,
    event_type: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[HistoryOut]:
    """``wish_id`` of a series wish includes the events of its volumes.

    ``event_type`` ending in a dot (``download.``) matches all events of that kind.
    """
    query = select(HistoryEvent)
    if wish_id is not None:
        volumes = select(Wish.id).where(Wish.parent_id == wish_id)
        query = query.where(or_(HistoryEvent.wish_id == wish_id, HistoryEvent.wish_id.in_(volumes)))
    if book_id is not None:
        query = query.where(HistoryEvent.book_id == book_id)
    if download_id is not None:
        query = query.where(HistoryEvent.download_id == download_id)
    if event_type:
        if event_type.endswith("."):
            query = query.where(HistoryEvent.event_type.startswith(event_type, autoescape=True))
        else:
            query = query.where(HistoryEvent.event_type == event_type)
    query = query.order_by(HistoryEvent.occurred_at.desc(), HistoryEvent.id.desc())
    events = await session.scalars(query.limit(limit).offset(offset))
    return [
        HistoryOut(
            id=event.id,
            occurred_at=event.occurred_at,
            event_type=event.event_type,
            actor=event.actor,
            message=event.message,
            data=event.data or {},
            book_id=event.book_id,
            series_id=event.series_id,
            wish_id=event.wish_id,
            download_id=event.download_id,
            import_job_id=event.import_job_id,
        )
        for event in events
    ]
