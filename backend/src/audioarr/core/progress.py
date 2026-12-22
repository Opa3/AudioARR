"""Where a request stands, in words the person who asked understands (AP-190).

Built from what AudioARR knows anyway: the status of the wish, progress and remaining time of
its download, the M4B conversion of the book, when the regular search looks again, and the
library item Audiobookshelf shows. It never names releases, indexers, trackers or paths,
because portal users see it.

Stages in order: awaiting approval, searching, downloading (percent and remaining time),
importing, creating the M4B (percent, only while the encoder runs), available (with the link to
Audiobookshelf). Rejected and cancelled requests end there. Problems keep the stage they
happened in and carry a hint ("an admin is looking at it").
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.downloads import ACTIVE_STAGES, COMPLETE_STAGES, FOUND_WAITING
from audioarr.core.library.links import book_links, series_link
from audioarr.core.settings import AppSettings
from audioarr.core.upgrades import UPGRADE_SEARCH_INTERVAL
from audioarr.db.models import Download, DownloadStage, ImportJob, Wish, WishStatus
from audioarr.db.models.m4b import M4bConversion, M4bStatus


class Stage(StrEnum):
    AWAITING_APPROVAL = "awaiting_approval"
    SEARCHING = "searching"
    DOWNLOADING = "downloading"
    IMPORTING = "importing"
    CONVERTING = "converting"
    """The library server merges the files into one M4B."""
    AVAILABLE = "available"
    """In Audiobookshelf, ready to listen."""
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class Hint(StrEnum):
    """A sentence for people who are not admins. The UI words it."""

    WAITING_FOR_RELEASE = "waiting_for_release"
    """Announced, not out yet: the search starts on the release day (``release_date``)."""
    NOT_FOUND = "not_found"
    """No fitting release yet; searched again at ``next_search_at``."""
    STALLED = "stalled"
    """The download has not moved for a while."""
    QUEUED = "queued"
    """The download client has other downloads to do first."""
    PAUSED = "paused"
    """Somebody, or the download client itself, paused the download."""
    WAITING_TURN = "waiting_turn"
    """A release is found, the download starts later (daily limit, client away)."""
    ADMIN_CHECKING = "admin_checking"
    """Something needs a decision; an admin looks at it."""
    FAILED = "failed"
    """It did not work out; an admin looks at it."""


STALLED_AFTER = timedelta(minutes=30)
"""A download without progress for this long gets the hint ``stalled``. Shorter than the
admin's ``downloads.stalled_hours``: it only explains the waiting, it changes nothing."""

ENCODING_STATUSES = frozenset({M4bStatus.ENCODING, M4bStatus.VERIFYING})
"""An M4B conversion in these states is shown as a stage. Waiting for the end of seeding or for
the chapter review can take days, while the book is already playable: that counts as
available."""

_SEARCH_STATUSES = frozenset({WishStatus.PENDING, WishStatus.SEARCHING, WishStatus.NOT_FOUND})
_PROBLEM_STATUSES = frozenset({WishStatus.NEEDS_ATTENTION, WishStatus.FAILED})


@dataclass(frozen=True)
class VolumeCounts:
    """How the volumes of a series request stand. ``total`` leaves out rejected and cancelled
    volumes."""

    total: int = 0
    available: int = 0
    converting: int = 0
    importing: int = 0
    downloading: int = 0
    searching: int = 0
    awaiting_approval: int = 0
    problems: int = 0


@dataclass(frozen=True)
class RequestProgress:
    stage: Stage
    hint: Hint | None = None
    percent: int | None = None
    """Download or M4B conversion, 0 to 100."""
    eta_seconds: int | None = None
    """Remaining time of the download, as the download client estimates it."""
    next_search_at: datetime | None = None
    """When the regular search looks again (``not_found``). ``None``: soon."""
    release_date: date | None = None
    """With ``waiting_for_release``."""
    library_url: str | None = None
    """Page of the book (or series) in Audiobookshelf, once it is available."""
    volumes: VolumeCounts | None = None
    """Series requests only."""


@dataclass
class _Facts:
    downloads: dict[int, Download] = field(default_factory=dict)
    """Latest download per book wish."""
    imported: set[int] = field(default_factory=set)
    """Book wishes with an import job."""
    encoding: dict[int, M4bConversion] = field(default_factory=dict)
    """Running M4B conversion per book."""
    links: dict[int, str] = field(default_factory=dict)
    """Audiobookshelf page per book."""


async def request_progress(
    session: AsyncSession,
    wishes: Sequence[Wish],
    *,
    settings: AppSettings,
    now: datetime,
) -> dict[int, RequestProgress]:
    """Progress of each wish and of each volume of a series wish, by wish id.

    The wishes need ``book`` and, for series wishes, ``children`` with their ``book`` loaded
    (``api.v1.views.wish_load_options``).
    """
    book_wishes = list(_book_wishes(wishes))
    facts = await _facts(session, book_wishes, settings=settings)
    progress: dict[int, RequestProgress] = {}
    for wish in book_wishes:
        progress[wish.id] = _book_progress(wish, facts, settings=settings, now=now)
    for wish in wishes:
        if wish.series_id is not None:
            children = [progress[child.id] for child in wish.children if child.id in progress]
            link = None
            if any(child.stage is Stage.AVAILABLE for child in children) and wish.series:
                link = await series_link(session, settings.audiobookshelf, wish.series)
            progress[wish.id] = series_progress(wish.status, children, link=link)
    return progress


def _book_wishes(wishes: Iterable[Wish]) -> Iterable[Wish]:
    for wish in wishes:
        if wish.book_id is not None:
            yield wish
        elif wish.series_id is not None:
            yield from (child for child in wish.children if child.book_id is not None)


async def _facts(session: AsyncSession, wishes: Sequence[Wish], *, settings: AppSettings) -> _Facts:
    facts = _Facts()
    ids = [wish.id for wish in wishes]
    if not ids:
        return facts
    for download in await session.scalars(
        select(Download).where(Download.wish_id.in_(ids)).order_by(Download.id)
    ):
        if download.wish_id is not None:
            facts.downloads[download.wish_id] = download
    imported = await session.scalars(
        select(ImportJob.wish_id).where(ImportJob.wish_id.in_(ids)).distinct()
    )
    facts.imported = {wish_id for wish_id in imported if wish_id is not None}
    fulfilled = {
        wish.book_id
        for wish in wishes
        if wish.book_id is not None and wish.status is WishStatus.FULFILLED
    }
    if fulfilled:
        for conversion in await session.scalars(
            select(M4bConversion)
            .where(
                M4bConversion.book_id.in_(fulfilled),
                M4bConversion.status.in_(ENCODING_STATUSES),
            )
            .order_by(M4bConversion.id)
        ):
            if conversion.book_id is not None:
                facts.encoding[conversion.book_id] = conversion
        facts.links = await book_links(session, settings.audiobookshelf, fulfilled)
    return facts


def _book_progress(
    wish: Wish, facts: _Facts, *, settings: AppSettings, now: datetime
) -> RequestProgress:
    status = wish.status
    download = facts.downloads.get(wish.id)
    if status is WishStatus.AWAITING_APPROVAL:
        return RequestProgress(stage=Stage.AWAITING_APPROVAL)
    if status is WishStatus.REJECTED:
        return RequestProgress(stage=Stage.REJECTED)
    if status is WishStatus.CANCELLED:
        return RequestProgress(stage=Stage.CANCELLED)
    if status in _SEARCH_STATUSES:
        return _searching(wish, settings=settings, now=now)
    if status is WishStatus.DOWNLOADING:
        return _downloading(download, now=now)
    if status is WishStatus.IMPORTING:
        return RequestProgress(stage=Stage.IMPORTING)
    if status is WishStatus.CONVERTING:
        return RequestProgress(stage=Stage.CONVERTING)
    if status in _PROBLEM_STATUSES:
        hint = Hint.ADMIN_CHECKING if status is WishStatus.NEEDS_ATTENTION else Hint.FAILED
        return RequestProgress(stage=_problem_stage(wish, download, facts), hint=hint)
    # Fulfilled.
    conversion = facts.encoding.get(wish.book_id) if wish.book_id is not None else None
    if conversion is not None:
        percent = int(conversion.progress) if conversion.progress is not None else None
        return RequestProgress(stage=Stage.CONVERTING, percent=_clamp(percent))
    link = facts.links.get(wish.book_id) if wish.book_id is not None else None
    return RequestProgress(stage=Stage.AVAILABLE, library_url=link)


def _searching(wish: Wish, *, settings: AppSettings, now: datetime) -> RequestProgress:
    release_date = wish.book.release_date if wish.book is not None else None
    if release_date is not None and release_date > now.date():
        return RequestProgress(
            stage=Stage.SEARCHING, hint=Hint.WAITING_FOR_RELEASE, release_date=release_date
        )
    if wish.status is not WishStatus.NOT_FOUND:
        waiting = wish.status is WishStatus.PENDING and (wish.status_message or "").startswith(
            FOUND_WAITING
        )
        return RequestProgress(stage=Stage.SEARCHING, hint=Hint.WAITING_TURN if waiting else None)
    interval = (
        UPGRADE_SEARCH_INTERVAL
        if wish.replaces_item_id is not None
        else timedelta(hours=settings.search.interval_hours)
    )
    next_search = wish.last_searched_at + interval if wish.last_searched_at else None
    if next_search is not None and next_search <= now:
        next_search = None
    return RequestProgress(stage=Stage.SEARCHING, hint=Hint.NOT_FOUND, next_search_at=next_search)


def _downloading(download: Download | None, *, now: datetime) -> RequestProgress:
    if download is None or download.stage not in ACTIVE_STAGES:
        return RequestProgress(stage=Stage.DOWNLOADING)
    since = download.progress_changed_at or download.created_at
    hint: Hint | None = None
    # Waiting in the queue or paused is no standstill, however long it takes.
    if download.stage is DownloadStage.QUEUED:
        hint = Hint.QUEUED
    elif download.stage is DownloadStage.PAUSED:
        hint = Hint.PAUSED
    elif download.stage is DownloadStage.STALLED or (
        since is not None and now - since >= STALLED_AFTER
    ):
        hint = Hint.STALLED
    return RequestProgress(
        stage=Stage.DOWNLOADING,
        hint=hint,
        percent=_clamp(int(download.progress * 100)),
        eta_seconds=None if hint else download.eta_seconds,
    )


def _problem_stage(wish: Wish, download: Download | None, facts: _Facts) -> Stage:
    """The stage a problem happened in, from what exists of the wish."""
    if download is not None and (
        download.completed_at is not None or download.stage in COMPLETE_STAGES
    ):
        return Stage.IMPORTING
    if wish.id in facts.imported:
        return Stage.IMPORTING
    if download is not None and download.removed_at is None and download.stage in ACTIVE_STAGES:
        return Stage.DOWNLOADING
    return Stage.SEARCHING


def series_progress(
    status: WishStatus, volumes: Sequence[RequestProgress], *, link: str | None = None
) -> RequestProgress:
    """A series request: counts per stage, and the stage of the work that is furthest along.

    "5 of 12 volumes available, 2 downloading": the UI words it from ``volumes``.
    """
    counts = _count(volumes)
    if status is WishStatus.REJECTED:
        return RequestProgress(stage=Stage.REJECTED, volumes=counts)
    if status is WishStatus.CANCELLED and counts.available == 0:
        return RequestProgress(stage=Stage.CANCELLED, volumes=counts)
    hint = Hint.ADMIN_CHECKING if counts.problems else None
    stage = Stage.AVAILABLE
    for candidate, count in (
        (Stage.DOWNLOADING, counts.downloading),
        (Stage.CONVERTING, counts.converting),
        (Stage.IMPORTING, counts.importing),
        (Stage.SEARCHING, counts.searching),
        (Stage.AWAITING_APPROVAL, counts.awaiting_approval),
    ):
        if count:
            stage = candidate
            break
    if stage is Stage.AVAILABLE and counts.available == 0:
        # Nothing open and nothing available: the volumes all ran into problems.
        stage = Stage.SEARCHING
    return RequestProgress(
        stage=stage, hint=hint, library_url=link if counts.available else None, volumes=counts
    )


def _count(volumes: Sequence[RequestProgress]) -> VolumeCounts:
    open_volumes = [
        volume for volume in volumes if volume.stage not in (Stage.REJECTED, Stage.CANCELLED)
    ]

    def stage_count(stage: Stage) -> int:
        return sum(
            volume.stage is stage and volume.hint not in _PROBLEM_HINTS for volume in open_volumes
        )

    return VolumeCounts(
        total=len(open_volumes),
        available=stage_count(Stage.AVAILABLE),
        converting=stage_count(Stage.CONVERTING),
        importing=stage_count(Stage.IMPORTING),
        downloading=stage_count(Stage.DOWNLOADING),
        searching=stage_count(Stage.SEARCHING),
        awaiting_approval=stage_count(Stage.AWAITING_APPROVAL),
        problems=sum(volume.hint in _PROBLEM_HINTS for volume in open_volumes),
    )


_PROBLEM_HINTS = frozenset({Hint.ADMIN_CHECKING, Hint.FAILED})


def _clamp(percent: int | None) -> int | None:
    if percent is None:
        return None
    return max(0, min(100, percent))
