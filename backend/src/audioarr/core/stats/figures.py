"""Library, disks, requests, downloads and imports in numbers (AP-220, AP-221).

Everything is read from the database (and, for the disks, from the file system) when the page
asks. Nothing here writes. Months are calendar months in UTC, the last ``MONTHS`` including the
current one.
"""

import asyncio
import os
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from statistics import median
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.db.models import (
    Download,
    DownloadStage,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    LibraryItem,
    Release,
    ReleaseBlock,
    User,
    Wish,
    WishStatus,
)

MONTHS = 12
LARGEST = 10
"""Biggest books listed."""

OPEN_WISH = frozenset(
    {
        WishStatus.AWAITING_APPROVAL,
        WishStatus.PENDING,
        WishStatus.SEARCHING,
        WishStatus.NOT_FOUND,
        WishStatus.DOWNLOADING,
        WishStatus.IMPORTING,
        WishStatus.NEEDS_ATTENTION,
        WishStatus.CONVERTING,
    }
)
ENDED_WISH = frozenset({WishStatus.CANCELLED, WishStatus.REJECTED})
ACTIVE_DOWNLOAD = frozenset(
    {
        DownloadStage.PENDING,
        DownloadStage.QUEUED,
        DownloadStage.DOWNLOADING,
        DownloadStage.STALLED,
        DownloadStage.PAUSED,
        DownloadStage.CHECKING,
    }
)
RUNNING_IMPORT = frozenset(
    {
        ImportStatus.PENDING,
        ImportStatus.ANALYZING,
        ImportStatus.IMPORTING,
        ImportStatus.VERIFYING,
        ImportStatus.CONVERTING,
    }
)


def last_months(now: datetime, count: int = MONTHS) -> list[str]:
    """``YYYY-MM`` of the last ``count`` months, the oldest first, ending with ``now``'s."""
    year, month = now.year, now.month
    found = []
    for _ in range(count):
        found.append(f"{year:04d}-{month:02d}")
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return found[::-1]


def month_of(moment: datetime) -> str:
    return f"{moment.year:04d}-{moment.month:02d}"


# ------------------------------------------------------------------------- library (AP-220)


class Share(BaseModel):
    """One part of the library: a format or a language."""

    key: str | None
    """``None``: not known (not read yet, or the files did not say)."""
    items: int
    size_bytes: int
    duration_seconds: float


class LargeItem(BaseModel):
    id: int
    book_id: int | None
    title: str
    path: str
    """Relative to the library folder."""
    size_bytes: int
    duration_seconds: float | None
    audio_format: str | None
    managed: bool


class LibraryFigures(BaseModel):
    items: int
    """Book folders found in the library. Folders missing at the last scan are left out."""
    managed_items: int
    """Of those, created by AudioARR."""
    unmatched_items: int
    """Not matched to a book of the catalog yet."""
    size_bytes: int
    managed_size_bytes: int
    duration_seconds: float
    formats: list[Share]
    languages: list[Share]
    largest: list[LargeItem]
    scanned_at: datetime | None
    """Latest scan of the library folder. ``None``: never scanned."""


async def library_size(session: AsyncSession) -> int:
    """Bytes of all audiobooks in the library, folders missing at the last scan left out."""
    total = await session.scalar(
        select(func.sum(LibraryItem.size_bytes)).where(LibraryItem.is_missing.is_(False))
    )
    return int(total or 0)


async def library_figures(session: AsyncSession) -> LibraryFigures:
    present = LibraryItem.is_missing.is_(False)
    size = func.coalesce(LibraryItem.size_bytes, 0)
    row = (
        await session.execute(
            select(
                func.count(LibraryItem.id),
                func.coalesce(func.sum(case((LibraryItem.managed, 1), else_=0)), 0),
                func.coalesce(func.sum(case((LibraryItem.book_id.is_(None), 1), else_=0)), 0),
                func.coalesce(func.sum(size), 0),
                func.coalesce(func.sum(case((LibraryItem.managed, size), else_=0)), 0),
                func.coalesce(func.sum(LibraryItem.duration_seconds), 0.0),
                func.max(LibraryItem.last_scanned_at),
            ).where(present)
        )
    ).one()

    async def shares(column: Any) -> list[Share]:
        rows = await session.execute(
            select(
                column,
                func.count(LibraryItem.id),
                func.coalesce(func.sum(size), 0),
                func.coalesce(func.sum(LibraryItem.duration_seconds), 0.0),
            )
            .where(present)
            .group_by(column)
        )
        found = [
            Share(
                key=str(key) if key is not None else None,
                items=int(items),
                size_bytes=int(total),
                duration_seconds=float(duration),
            )
            for key, items, total, duration in rows
        ]
        return sorted(found, key=lambda share: (-share.size_bytes, share.key or "~"))

    largest = await session.scalars(
        select(LibraryItem)
        .options(selectinload(LibraryItem.book))
        .where(present, LibraryItem.size_bytes.is_not(None))
        .order_by(LibraryItem.size_bytes.desc(), LibraryItem.id)
        .limit(LARGEST)
    )
    return LibraryFigures(
        items=int(row[0]),
        managed_items=int(row[1]),
        unmatched_items=int(row[2]),
        size_bytes=int(row[3]),
        managed_size_bytes=int(row[4]),
        duration_seconds=float(row[5]),
        scanned_at=row[6],
        formats=await shares(LibraryItem.audio_format),
        languages=await shares(LibraryItem.language),
        largest=[_large(item) for item in largest],
    )


def _large(item: LibraryItem) -> LargeItem:
    detected = item.detected.get("title") if isinstance(item.detected, dict) else None
    title = (
        item.book.title
        if item.book is not None
        else detected
        if isinstance(detected, str) and detected.strip()
        else PurePosixPath(item.path).name or item.path
    )
    return LargeItem(
        id=item.id,
        book_id=item.book_id,
        title=title,
        path=item.path,
        size_bytes=item.size_bytes or 0,
        duration_seconds=item.duration_seconds,
        audio_format=str(item.audio_format) if item.audio_format is not None else None,
        managed=item.managed,
    )


# --------------------------------------------------------------------------- disks (AP-220)

DiskUse = Literal["library", "downloads"]


class DiskFigures(BaseModel):
    """One file system, as AudioARR sees it. Library and downloads on the same one (hardlinks)
    are one entry with both uses."""

    uses: list[DiskUse]
    paths: list[str]
    total_bytes: int | None = None
    used_bytes: int | None = None
    free_bytes: int | None = None
    error: str | None = None
    """Why the folder could not be measured, in German."""


@dataclass(frozen=True)
class _Measured:
    use: DiskUse
    path: str
    device: int | None
    total: int = 0
    used: int = 0
    free: int = 0
    error: str | None = None


def _measure(use: DiskUse, path: str) -> _Measured:
    try:
        device = Path(path).stat().st_dev
        usage = os.statvfs(path)
    except FileNotFoundError:
        return _Measured(use, path, None, error=f"Ordner {path} fehlt")
    except OSError as exc:
        return _Measured(use, path, None, error=f"{path}: {exc.strerror or exc}")
    total = usage.f_blocks * usage.f_frsize
    free = usage.f_bavail * usage.f_frsize
    # Like df: "used" is what is taken, the reserve of root counts neither as used nor free.
    used = (usage.f_blocks - usage.f_bfree) * usage.f_frsize
    return _Measured(use, path, device, total=total, used=used, free=free)


def _measure_all(paths: Sequence[tuple[DiskUse, str]]) -> list[DiskFigures]:
    found: list[DiskFigures] = []
    by_device: dict[int, DiskFigures] = {}
    for use, path in paths:
        measured = _measure(use, path)
        if measured.device is not None and measured.device in by_device:
            same = by_device[measured.device]
            if use not in same.uses:
                same.uses.append(use)
            if path not in same.paths:
                same.paths.append(path)
            continue
        figures = DiskFigures(
            uses=[use],
            paths=[path],
            total_bytes=measured.total if measured.error is None else None,
            used_bytes=measured.used if measured.error is None else None,
            free_bytes=measured.free if measured.error is None else None,
            error=measured.error,
        )
        if measured.device is not None:
            by_device[measured.device] = figures
        found.append(figures)
    return found


async def disk_figures(library_root: str, download_roots: Iterable[str]) -> list[DiskFigures]:
    """Library folder first, then the download folders. Each file system once.

    A download folder inside another one (qBittorrent's category folder below a mapped folder)
    is left out: qBittorrent may not have created it yet.
    """
    roots = list(dict.fromkeys(download_roots))
    outer = [
        root
        for root in roots
        if not any(other != root and root.startswith(other.rstrip("/") + "/") for other in roots)
    ]
    paths: list[tuple[DiskUse, str]] = [("library", library_root)]
    paths += [("downloads", root) for root in outer]
    return await asyncio.to_thread(_measure_all, paths)


# ------------------------------------------------------------------------ requests (AP-221)


class RequestCounts(BaseModel):
    total: int = 0
    open: int = 0
    """Not done yet, waiting for approval included."""
    awaiting_approval: int = 0
    fulfilled: int = 0
    failed: int = 0
    cancelled: int = 0
    """Cancelled or rejected."""

    def count(self, status: WishStatus) -> None:
        self.total += 1
        if status in OPEN_WISH:
            self.open += 1
            if status is WishStatus.AWAITING_APPROVAL:
                self.awaiting_approval += 1
        elif status is WishStatus.FULFILLED:
            self.fulfilled += 1
        elif status is WishStatus.FAILED:
            self.failed += 1
        elif status in ENDED_WISH:
            self.cancelled += 1


class PersonRequests(RequestCounts):
    login: str | None
    """``None``: wishes AudioARR made by itself (monitored series and authors)."""
    name: str | None = None
    """Display name from Keycloak, if the person has logged in."""
    last_at: datetime | None = None


class MonthCount(BaseModel):
    month: str
    """``YYYY-MM``."""
    count: int = 0


class RequestFigures(BaseModel):
    """Requests as people make them: a series counts once, not once per volume."""

    totals: RequestCounts
    people: list[PersonRequests]
    """The most requests first."""
    months: list[MonthCount]
    """New requests per month."""


async def request_figures(session: AsyncSession, now: datetime) -> RequestFigures:
    rows = await session.execute(
        select(Wish.requested_by, Wish.status, Wish.created_at).where(Wish.parent_id.is_(None))
    )
    totals = RequestCounts()
    people: dict[str | None, PersonRequests] = {}
    months = {month: MonthCount(month=month) for month in last_months(now)}
    for login, status, created_at in rows:
        totals.count(status)
        person = people.setdefault(login, PersonRequests(login=login))
        person.count(status)
        if person.last_at is None or created_at > person.last_at:
            person.last_at = created_at
        if (bucket := months.get(month_of(created_at))) is not None:
            bucket.count += 1
    logins = [login for login in people if login is not None]
    if logins:
        names = await session.execute(
            select(User.login, User.display_name).where(User.login.in_(logins))
        )
        for login, name in names:
            people[login].name = name
    ranked = sorted(people.values(), key=lambda p: (-p.total, p.login is None, p.login or ""))
    return RequestFigures(totals=totals, people=ranked, months=list(months.values()))


# ----------------------------------------------------------------------- downloads (AP-221)


class IndexerShare(BaseModel):
    name: str | None
    """``None``: the release is not known any more (or the download was added by hand)."""
    downloads: int
    size_bytes: int
    succeeded: int = 0
    """Arrived completely and was not blocked afterwards."""
    failed: int = 0
    """Broke off, vanished or turned out to be unusable. Running and cancelled downloads are
    neither."""
    success_rate: float | None = None
    """``succeeded`` of both, from 0 to 1. ``None``: none has ended yet."""
    median_seconds: float | None = None
    """From the start to complete, of those that succeeded: half were faster."""


class MonthDownloads(BaseModel):
    month: str
    downloads: int = 0
    size_bytes: int = 0


class DownloadFigures(BaseModel):
    total: int
    completed: int
    """Files were complete at some point."""
    active: int
    """Waiting or loading right now."""
    seeding: int
    failed: int
    automatic: int
    """Started by AudioARR on its own, the rest by a person."""
    downloaded_bytes: int
    """Size of the completed downloads."""
    uploaded_bytes: int
    """Estimate from ratio times size, as qBittorrent last reported it."""
    seeding_seconds: int
    average_ratio: float | None
    indexers: list[IndexerShare]
    months: list[MonthDownloads]
    """Completed downloads per month."""


_FAILURE_EVENTS = ("download.failed", "download.missing", "download.healed")
_BROKEN = frozenset({DownloadStage.ERROR, DownloadStage.MISSING})


async def download_figures(session: AsyncSession, now: datetime) -> DownloadFigures:
    rows = (
        await session.execute(
            select(
                Download.stage,
                Download.automatic,
                Download.size_bytes,
                Download.ratio,
                Download.seeding_seconds,
                Download.completed_at,
                Release.indexer_name,
                Download.id,
                Download.error,
                Download.created_at,
            ).outerjoin(Release, Release.id == Download.release_id)
        )
    ).all()
    stages = Counter(stage for stage, *_ in rows)
    # A failed download does not stay in that stage: it is removed and searched again. What
    # happened to it is told by its error text and by the history.
    reported = set(
        await session.scalars(
            select(HistoryEvent.download_id).where(HistoryEvent.event_type.in_(_FAILURE_EVENTS))
        )
    )
    failed = sum(
        1 for row in rows if row.stage is DownloadStage.ERROR or row.error or row.id in reported
    )
    blocked = set(
        await session.scalars(
            select(ReleaseBlock.download_id).where(ReleaseBlock.download_id.is_not(None))
        )
    )
    done = [row for row in rows if row.completed_at is not None]
    ratios = [row.ratio for row in done if row.ratio is not None]
    indexers: dict[str | None, IndexerShare] = {}
    durations: defaultdict[str | None, list[float]] = defaultdict(list)
    for row in rows:
        share = indexers.setdefault(
            row.indexer_name, IndexerShare(name=row.indexer_name, downloads=0, size_bytes=0)
        )
        share.downloads += 1
        share.size_bytes += row.size_bytes or 0
        if row.id in blocked:
            share.failed += 1
        elif row.completed_at is not None:
            share.succeeded += 1
            durations[row.indexer_name].append(
                max((row.completed_at - row.created_at).total_seconds(), 0.0)
            )
        elif row.stage in _BROKEN or row.error or row.id in reported:
            share.failed += 1
    for name, share in indexers.items():
        ended = share.succeeded + share.failed
        share.success_rate = share.succeeded / ended if ended else None
        share.median_seconds = median(durations[name]) if durations[name] else None
    months = {month: MonthDownloads(month=month) for month in last_months(now)}
    for row in done:
        if (bucket := months.get(month_of(row.completed_at))) is not None:
            bucket.downloads += 1
            bucket.size_bytes += row.size_bytes or 0
    return DownloadFigures(
        total=len(rows),
        completed=len(done),
        active=sum(stages[stage] for stage in ACTIVE_DOWNLOAD),
        seeding=stages[DownloadStage.SEEDING],
        failed=failed,
        automatic=sum(1 for row in rows if row.automatic),
        downloaded_bytes=sum(row.size_bytes or 0 for row in done),
        uploaded_bytes=round(sum((row.ratio or 0) * (row.size_bytes or 0) for row in done)),
        seeding_seconds=sum(row.seeding_seconds or 0 for row in rows),
        average_ratio=sum(ratios) / len(ratios) if ratios else None,
        indexers=sorted(
            indexers.values(),
            key=lambda share: (-share.downloads, share.name is None, share.name or ""),
        ),
        months=list(months.values()),
    )


# ------------------------------------------------------------------------- imports (AP-221)


class ImportFigures(BaseModel):
    completed: int
    needs_attention: int
    failed: int
    running: int
    months: list[MonthCount] = Field(default_factory=list)
    """Books brought into the library per month (finished imports)."""


async def import_figures(session: AsyncSession, now: datetime) -> ImportFigures:
    statuses = Counter(
        {
            status: int(count)
            for status, count in await session.execute(
                select(ImportJob.status, func.count(ImportJob.id)).group_by(ImportJob.status)
            )
        }
    )
    months = {month: MonthCount(month=month) for month in last_months(now)}
    finished = await session.scalars(
        select(ImportJob.finished_at).where(
            ImportJob.status == ImportStatus.COMPLETED, ImportJob.finished_at.is_not(None)
        )
    )
    for moment in finished:
        if moment is not None and (bucket := months.get(month_of(moment))) is not None:
            bucket.count += 1
    return ImportFigures(
        completed=statuses[ImportStatus.COMPLETED],
        needs_attention=statuses[ImportStatus.NEEDS_ATTENTION],
        failed=statuses[ImportStatus.FAILED],
        running=sum(statuses[status] for status in RUNNING_IMPORT),
        months=list(months.values()),
    )
