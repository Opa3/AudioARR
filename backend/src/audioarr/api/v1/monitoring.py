"""Monitoring of series and authors (AP-035): switch it on or off, check now.

What monitoring does is in ``core/monitoring.py``. Admins only.
"""

from datetime import datetime
from typing import Self

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, model_validator

from audioarr.api.deps import CurrentUserDep, MonitorDep, SessionDep
from audioarr.core.monitoring import set_author_monitoring, set_series_monitoring
from audioarr.core.types import Language
from audioarr.core.wishes import ProfileNotFoundError
from audioarr.db.base import utcnow
from audioarr.db.models import Author, Job, JobStatus, Series

router = APIRouter()


class SeriesMonitoringIn(BaseModel):
    monitored: bool
    quality_profile_id: int | None = None
    """Profile of the wishes monitoring creates. ``None``: the default profile."""


class AuthorMonitoringIn(SeriesMonitoringIn):
    language: Language | None = None
    """Language of the books to watch. Required when ``monitored`` is true."""

    @model_validator(mode="after")
    def _language_when_monitored(self) -> Self:
        if self.monitored and self.language is None:
            raise ValueError("language is required to monitor an author")
        return self


class MonitoringOut(BaseModel):
    monitored: bool
    since: datetime | None
    """New books are those released on or after this day."""
    language: Language
    quality_profile_id: int | None
    checked_at: datetime | None
    """When the metadata provider was last asked."""


class MonitorRun(BaseModel):
    job_id: int
    status: JobStatus
    created_at: datetime


def series_monitoring(series: Series) -> MonitoringOut:
    return MonitoringOut(
        monitored=series.monitored,
        since=series.monitored_since,
        language=series.language,
        quality_profile_id=series.monitor_profile_id,
        checked_at=series.volumes_checked_at,
    )


def author_monitoring(author: Author) -> MonitoringOut | None:
    """``None`` for an author nobody chose a language for yet."""
    if author.monitor_language is None:
        return None
    return MonitoringOut(
        monitored=author.monitored,
        since=author.monitored_since,
        language=author.monitor_language,
        quality_profile_id=author.monitor_profile_id,
        checked_at=author.works_checked_at,
    )


@router.put("/series/{series_id}/monitoring")
async def monitor_series(
    series_id: int,
    body: SeriesMonitoringIn,
    session: SessionDep,
    monitor: MonitorDep,
    user: CurrentUserDep,
) -> MonitoringOut:
    """Wish new volumes of the series on their own, or stop doing so.

    Switching it on starts a check, so announced and just released volumes show up soon.
    """
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Serie {series_id} gibt es nicht")
    try:
        await set_series_monitoring(
            session,
            series,
            monitored=body.monitored,
            profile_id=body.quality_profile_id,
            by=user.name,
            now=utcnow(),
        )
    except ProfileNotFoundError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    await session.commit()
    if body.monitored:
        await monitor.enqueue()
    return series_monitoring(series)


@router.put("/authors/{author_id}/monitoring")
async def monitor_author(
    author_id: int,
    body: AuthorMonitoringIn,
    session: SessionDep,
    monitor: MonitorDep,
    user: CurrentUserDep,
) -> MonitoringOut | None:
    """Wish new books of the author in one language on their own, or stop doing so."""
    author = await session.get(Author, author_id)
    if author is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Autor {author_id} gibt es nicht")
    try:
        await set_author_monitoring(
            session,
            author,
            monitored=body.monitored,
            language=body.language,
            profile_id=body.quality_profile_id,
            by=user.name,
            now=utcnow(),
        )
    except ProfileNotFoundError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    await session.commit()
    if body.monitored:
        await monitor.enqueue()
    return author_monitoring(author)


@router.post("/monitoring/check", status_code=status.HTTP_202_ACCEPTED)
async def check_now(monitor: MonitorDep) -> MonitorRun:
    """Look for new books of monitored series and authors now. Queued at most once."""
    job: Job = await monitor.enqueue()
    return MonitorRun(job_id=job.id, status=job.status, created_at=job.created_at)
