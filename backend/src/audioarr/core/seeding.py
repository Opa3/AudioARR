"""Seed protection (UP-21, AP-210, AP-211): every download reaches its minimum seed time.

MyAnonamouse wants every torrent seeded for 72 hours within 30 days of the download, else it
counts as a hit and run. Torrents that have not seeded their 72 hours yet are "unsatisfied", and
the account may only have a limited number of them (User 50, Power User 100, VIP 150).

What AudioARR does about it, for every download with a minimum seed time:

* The ratio limit goes to qBittorrent only once the minimum seed time is reached. qBittorrent
  stops seeding at whichever limit comes first, so a ratio of 1.0 reached after a day would
  otherwise end seeding at 24 of 72 hours.
* A download stopped in qBittorrent before its time is started again (``keep_seeding``), at
  most ``MAX_RESUMES`` times in ``RESUME_WINDOW``: something that stops it every time is a
  matter for a person.
* A download whose minimum seed time is in danger carries ``seed_warning``. A new warning is a
  history event (``download.seed_risk``) and with it a notification; ``download.seed_safe``
  says when the danger is over.

The rules apply to every tracker that asks for a minimum seed time; AudioARR's only tracker is
MyAnonamouse. Usenet downloads (SABnzbd) are not seeded and not affected.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.history import record
from audioarr.core.settings import DownloadSettings, MamSettings
from audioarr.db.models import Download, DownloadStage, HistoryEvent, Release
from audioarr.integrations.download_clients.base import DownloadClient, DownloadStatus

logger = logging.getLogger(__name__)

MAM_SOURCE = "myanonamouse"
MAX_RESUMES = 3
RESUME_WINDOW = timedelta(hours=6)
OFFLINE_WARNING_AFTER = timedelta(hours=6)
"""qBittorrent without network or not reachable this long: unsatisfied downloads lose time."""

_SEEDING = frozenset({DownloadStage.SEEDING})
_COMPLETE = frozenset({DownloadStage.SEEDING, DownloadStage.COMPLETED})


@dataclass(frozen=True)
class SeedLimits:
    required_seconds: int
    """Never removed before this much seed time (the larger of setting and tracker rule)."""
    ratio_limit: float | None
    """Stop seeding at this ratio, once ``required_seconds`` are reached. ``None``: never."""
    time_limit_minutes: int | None
    """Stop seeding after this long. Never below ``required_seconds``. ``None``: never."""


def seed_limits(release: Release | None, settings: DownloadSettings) -> SeedLimits:
    """The seed rules of one release. The tracker's minimum ratio and time are never undercut."""
    attributes = (release.attributes if release is not None else None) or {}
    required = settings.min_seed_hours * 3600
    tracker = attributes.get("minimum_seed_time_seconds")
    if isinstance(tracker, int | float):
        required = max(required, int(tracker))
    time_limit = None
    if settings.seed_time_limit_hours is not None:
        time_limit = max(settings.seed_time_limit_hours * 3600, required) // 60
    ratio = settings.seed_ratio_limit
    minimum_ratio = attributes.get("minimum_ratio")
    if ratio is not None and isinstance(minimum_ratio, int | float):
        ratio = max(ratio, float(minimum_ratio))
    return SeedLimits(required, ratio, time_limit)


def is_mam(release: Release | None) -> bool:
    return release is not None and (release.attributes or {}).get("source") == MAM_SOURCE


def is_satisfied(download: Download) -> bool:
    """Seeded its minimum seed time (or has none)."""
    required = download.min_seed_seconds or 0
    return (
        required <= 0
        or download.seed_satisfied_at is not None
        or (download.seeding_seconds or 0) >= required
    )


def seed_deadline(download: Download, settings: MamSettings) -> datetime | None:
    """By when the minimum seed time has to be reached. ``None``: no minimum."""
    if (download.min_seed_seconds or 0) <= 0 or download.created_at is None:
        return None
    return download.created_at + timedelta(days=settings.seed_window_days)


def seed_risk(download: Download, settings: MamSettings, now: datetime) -> str | None:
    """Why the minimum seed time of ``download`` is in danger, or ``None``."""
    if is_satisfied(download):
        return None
    required = download.min_seed_seconds or 0
    seeded = download.seeding_seconds or 0
    deadline = seed_deadline(download, settings)
    progress = f"{_hours(seeded)} von {_hours(required)} Stunden geseedet"
    until = f" Frist bis {_date(deadline)}." if deadline else ""
    if download.stage is DownloadStage.COMPLETED:
        return f"In qBittorrent angehalten, {progress}.{until} Bitte in qBittorrent fortsetzen."
    if download.stage is DownloadStage.ERROR:
        error = f" ({download.error})" if download.error else ""
        return f"qBittorrent meldet einen Fehler{error}, {progress}.{until}"
    if download.stage is DownloadStage.MISSING:
        return (
            f"Aus qBittorrent verschwunden, {progress}.{until} Den Torrent wieder hinzufügen "
            "und bis zur Frist seeden."
        )
    if download.stage is DownloadStage.REMOVED or deadline is None:
        return None
    if now + timedelta(seconds=required - seeded) > deadline:
        return (
            f"Die Frist reicht nicht mehr: {progress}, noch {_hours(required - seeded)} "
            f"Stunden nötig, Frist bis {_date(deadline)}."
        )
    return None


async def protect_seeding(
    session: AsyncSession,
    download: Download,
    status: DownloadStatus,
    client: DownloadClient,
    *,
    category: str,
    release: Release | None,
    settings: DownloadSettings,
    mam: MamSettings,
    now: datetime,
) -> None:
    """Keep a download seeding until its minimum seed time, after ``poll`` read its status."""
    required = download.min_seed_seconds or 0
    if required <= 0 or download.client_id is None:
        return
    limits = seed_limits(release, settings)
    seeded = download.seeding_seconds or 0
    if download.seed_satisfied_at is None and seeded >= required:
        download.seed_satisfied_at = now
        if limits.ratio_limit is not None:
            # The ratio limit was held back until now.
            await client.set_share_limits(
                download.client_id,
                category=category,
                ratio_limit=limits.ratio_limit,
                seed_time_limit_minutes=limits.time_limit_minutes,
            )
        record(
            session,
            "download.seed_satisfied",
            f"Mindest-Seedzeit erreicht ({_hours(required)} Stunden): {download.name}",
            download_id=download.id,
            wish_id=download.wish_id,
        )
    elif download.seed_satisfied_at is None:
        if status.ratio_limit is not None:
            # A ratio limit (older AudioARR, set by hand) would stop seeding too early.
            await client.set_share_limits(
                download.client_id,
                category=category,
                ratio_limit=None,
                seed_time_limit_minutes=limits.time_limit_minutes,
            )
            logger.info("Ratio limit of %s held back until the minimum seed time", download.name)
        if download.stage is DownloadStage.COMPLETED and mam.keep_seeding:
            await _resume(session, download, client, category=category, now=now)
    await check_seed_risk(session, download, mam, now)


async def _resume(
    session: AsyncSession,
    download: Download,
    client: DownloadClient,
    *,
    category: str,
    now: datetime,
) -> None:
    recent = await session.scalar(
        select(func.count(HistoryEvent.id)).where(
            HistoryEvent.event_type == "download.resumed",
            HistoryEvent.download_id == download.id,
            HistoryEvent.occurred_at >= now - RESUME_WINDOW,
        )
    )
    if (recent or 0) >= MAX_RESUMES:
        return
    await client.resume(download.client_id or "", category=category)
    download.stage = DownloadStage.SEEDING
    seeded, required = download.seeding_seconds or 0, download.min_seed_seconds or 0
    record(
        session,
        "download.resumed",
        f"Wieder gestartet, die Mindest-Seedzeit fehlt noch ({_hours(seeded)} von "
        f"{_hours(required)} Stunden): {download.name}",
        download_id=download.id,
        wish_id=download.wish_id,
    )


async def check_seed_risk(
    session: AsyncSession, download: Download, settings: MamSettings, now: datetime
) -> str | None:
    """Update ``seed_warning``; a new warning and its end go into the history."""
    risk = seed_risk(download, settings, now)
    if risk is not None and download.seed_warning is None:
        download.seed_warned_at = now
        record(
            session,
            "download.seed_risk",
            f"Hit & Run droht: {download.name}. {risk}",
            download_id=download.id,
            wish_id=download.wish_id,
            data={"reason": risk},
        )
    elif risk is None and download.seed_warning is not None:
        download.seed_warned_at = None
        why = "Mindest-Seedzeit erreicht" if is_satisfied(download) else "seedet wieder"
        record(
            session,
            "download.seed_safe",
            f"Kein Hit & Run mehr in Sicht ({why}): {download.name}",
            download_id=download.id,
            wish_id=download.wish_id,
        )
    download.seed_warning = risk
    return risk


def unsatisfied_query(now: datetime, settings: MamSettings):  # type: ignore[no-untyped-def]
    """AudioARR's own MyAnonamouse downloads that have not seeded their minimum time yet.

    Only those of the last ``seed_window_days``: older ones are hits and runs already or
    satisfied. Downloads removed by AudioARR (cancelled before they were complete) do not count.
    """
    return (
        select(Download)
        .join(Release, Release.id == Download.release_id)
        .where(
            Release.attributes["source"].as_string() == MAM_SOURCE,
            Download.created_at >= now - timedelta(days=settings.seed_window_days),
            Download.min_seed_seconds > 0,
            Download.seed_satisfied_at.is_(None),
            Download.seeding_seconds.is_(None)
            | (Download.seeding_seconds < Download.min_seed_seconds),
            Download.stage != DownloadStage.REMOVED,
        )
    )


async def unsatisfied_count(session: AsyncSession, settings: MamSettings, now: datetime) -> int:
    subquery = unsatisfied_query(now, settings).subquery()
    return await session.scalar(select(func.count()).select_from(subquery)) or 0


async def mam_grabs_since(session: AsyncSession, since: datetime) -> int:
    """MyAnonamouse downloads AudioARR started after ``since`` (not yet in the account's count)."""
    count = await session.scalar(
        select(func.count(Download.id))
        .join(Release, Release.id == Download.release_id)
        .where(
            Release.attributes["source"].as_string() == MAM_SOURCE,
            Download.created_at > since,
        )
    )
    return count or 0


async def at_risk(session: AsyncSession) -> list[Download]:
    """Downloads with a seed warning, oldest warning first."""
    return list(
        await session.scalars(
            select(Download)
            .where(Download.seed_warning.is_not(None))
            .order_by(Download.seed_warned_at, Download.id)
        )
    )


def _hours(seconds: int) -> str:
    hours = max(seconds, 0) / 3600
    return f"{hours:.0f}" if hours >= 10 or hours.is_integer() else f"{hours:.1f}".replace(".", ",")


def _date(when: datetime | None) -> str:
    if when is None:
        return ""
    return f"{when.astimezone():%d.%m.%Y %H:%M} Uhr"
