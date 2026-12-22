"""Write the history (``history`` table): who or what did what, and when."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.db.models import HistoryEvent


def record(
    session: AsyncSession,
    event_type: str,
    message: str,
    *,
    actor: str = "system",
    data: dict[str, Any] | None = None,
    author_id: int | None = None,
    series_id: int | None = None,
    book_id: int | None = None,
    wish_id: int | None = None,
    download_id: int | None = None,
    import_job_id: int | None = None,
) -> HistoryEvent:
    """Add an event to the session. It is written together with the caller's change.

    ``data`` must never contain credentials or download links.
    """
    event = HistoryEvent(
        event_type=event_type,
        message=message,
        actor=actor,
        data=data or {},
        author_id=author_id,
        series_id=series_id,
        book_id=book_id,
        wish_id=wish_id,
        download_id=download_id,
        import_job_id=import_job_id,
    )
    session.add(event)
    return event
