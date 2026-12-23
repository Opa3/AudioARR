"""What this app tells the shared overview (``docs/gesamtuebersicht.md``).

The models are the contract with the other app and read the same there (Filmarr:
``filmarr/core/dashboard/feed.py``). A new field has a default, so an older version of the
other app still understands the feed.

- **stuck**: what waits for a person: requests that wait for approval, requests that need a
  decision or failed, open reports, and services that are away. The one waiting longest first.
- **loading**: requests AudioARR works on right now (search, download, import, M4B), the
  furthest first.
- **recent**: books that came into the library in the last days, the newest first.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlencode

from pydantic import BaseModel, BeforeValidator, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr import __version__
from audioarr.api.v1.views import wish_load_options
from audioarr.core.discover.rows import book_options
from audioarr.core.downloads import ACTIVE_STAGES
from audioarr.core.progress import RequestProgress, Stage, request_progress
from audioarr.core.service_names import SERVICE_NAMES, outage_page
from audioarr.core.settings import AppSettings
from audioarr.core.system.outages import open_outages
from audioarr.db.models import (
    Book,
    Download,
    LibraryItem,
    ProblemReport,
    ReportReason,
    ReportStatus,
    Wish,
    WishStatus,
)

type Language = Literal["de", "en"]

APP = "audioarr"
SHOWN = 10
"""Items per section. ``total`` says how many there are."""
TEXT_LIMIT = 300
"""A longer reason (a message of the download client) is cut."""
MAX_ITEMS = 100
"""The most items a section of the other app's feed may have. The apps send ``SHOWN``."""
MAX_TOTAL = 1_000_000
EARLIEST = datetime(1970, 1, 1, tzinfo=UTC)
LATEST = datetime(2100, 1, 1, tzinfo=UTC)


def _shortened(limit: int) -> BeforeValidator:
    """Cut a longer text instead of refusing it: the feed of the other app is read, not
    trusted, and one long title must not cost its whole part of the page."""

    def cut(value: object) -> object:
        return value[:limit] if isinstance(value, str) else value

    return BeforeValidator(cut)


Short = Annotated[str, _shortened(120)]
Title = Annotated[str, _shortened(300)]
Sentence = Annotated[str, _shortened(600)]


class FeedItem(BaseModel):
    id: Short
    """Unique in this section (the page drops a repeated one)."""
    media: Literal["book", "movie", "series"] | None = None
    kind: Short
    """What it is, as a code the other app words itself: ``approval``, ``attention``,
    ``service``, ``downloading``, ``added``, ..."""
    title: Title
    subtitle: Title | None = None
    """The author of a book, the year of a film."""
    text: Sentence | None = None
    """One sentence about it, in the language asked for."""
    progress: float | None = None
    """0 to 1 while it loads."""
    at: datetime
    """Since when it waits, since when it loads, when it arrived. AudioARR: for a request that
    is importing or converting, the last change of the request."""
    path: str
    """Where it is in the app that serves the feed, with a slash at the start."""

    @field_validator("progress")
    @classmethod
    def _a_share(cls, value: float | None) -> float | None:
        return None if value is None else min(1.0, max(0.0, value))

    @field_validator("at")
    @classmethod
    def _a_sensible_time(cls, value: datetime) -> datetime:
        # A time without a zone is UTC; one far outside the years of this software cannot be
        # sorted everywhere and is a mistake of the sender.
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        if not EARLIEST <= value < LATEST:
            raise ValueError("a time between 1970 and 2100")
        return value

    @field_validator("path")
    @classmethod
    def _inside_the_app(cls, value: str) -> str:
        # The page puts the address of the other app before it for a link. Anything but a
        # path would move the link elsewhere (``@host`` or ``.host`` change the host).
        if not value.startswith("/") or value.startswith("//") or "\\" in value:
            raise ValueError("a path of the app starts with one slash")
        return value


class FeedSection(BaseModel):
    total: int = Field(ge=0, le=MAX_TOTAL)
    items: list[FeedItem] = Field(max_length=MAX_ITEMS)


class Feed(BaseModel):
    app: Literal["audioarr", "filmarr"]
    version: Short
    stuck: FeedSection
    loading: FeedSection
    recent: FeedSection


_TEXTS: dict[Language, dict[str, str]] = {
    "de": {
        "approval": "{who} wartet auf die Freigabe.",
        "approval_nobody": "Wartet auf die Freigabe.",
        "attention": "Der Download oder Import braucht eine Entscheidung.",
        "failed": "Es hat nicht geklappt.",
        "report": "Gemeldet von {who}: {reason}.",
        "service_down": "Ist nicht erreichbar.",
        "service_refused": "Lässt AudioARR nicht herein.",
        "volumes": "{done} von {total} Bänden sind da.",
    },
    "en": {
        "approval": "{who} is waiting for approval.",
        "approval_nobody": "Waiting for approval.",
        "attention": "The download or import needs a decision.",
        "failed": "It did not work out.",
        "report": "Reported by {who}: {reason}.",
        "service_down": "Is not reachable.",
        "service_refused": "Turns AudioARR away.",
        "volumes": "{done} of {total} volumes are there.",
    },
}

_REASONS: dict[Language, dict[ReportReason, str]] = {
    "de": {
        ReportReason.WRONG_BOOK: "falsches Buch",
        ReportReason.BROKEN_FILE: "Datei defekt",
        ReportReason.WRONG_LANGUAGE: "falsche Sprache",
        ReportReason.CHAPTERS: "Kapitel fehlen oder stimmen nicht",
        ReportReason.QUALITY: "Qualität",
        ReportReason.OTHER: "etwas anderes",
    },
    "en": {
        ReportReason.WRONG_BOOK: "wrong book",
        ReportReason.BROKEN_FILE: "broken file",
        ReportReason.WRONG_LANGUAGE: "wrong language",
        ReportReason.CHAPTERS: "chapters missing or wrong",
        ReportReason.QUALITY: "quality",
        ReportReason.OTHER: "something else",
    },
}

_RUNNING = (
    WishStatus.CONVERTING,
    WishStatus.IMPORTING,
    WishStatus.DOWNLOADING,
    WishStatus.SEARCHING,
    WishStatus.PENDING,
)
"""Statuses in which AudioARR works on its own, the ones closest to the end first."""


async def build_feed(
    session: AsyncSession,
    *,
    settings: AppSettings,
    now: datetime,
    language: Language = "de",
    days: int = 7,
) -> Feed:
    return Feed(
        app=APP,
        version=__version__,
        stuck=await _stuck(session, language),
        loading=await _loading(session, settings, now, language),
        recent=await _recent(session, now - timedelta(days=days)),
    )


def _names(book: Book | None, *, limit: int = 2) -> str | None:
    """The authors of a book, the first few."""
    if book is None or not book.author_links:
        return None
    names = [link.author.name for link in book.author_links[:limit]]
    more = "" if len(book.author_links) <= limit else " u. a."
    return ", ".join(names) + more


def _what(wish: Wish) -> tuple[str, str | None]:
    """Title and subtitle of a wish: the book with its authors, or the series."""
    if wish.book is not None:
        return wish.book.title, _names(wish.book)
    if wish.series is not None:
        return wish.series.name, None
    return f"#{wish.id}", None


def _cut(text: str) -> str:
    return text if len(text) <= TEXT_LIMIT else text[: TEXT_LIMIT - 1].rstrip() + "…"


async def _stuck(session: AsyncSession, language: Language) -> FeedSection:
    texts = _TEXTS[language]
    approving = (Wish.parent_id.is_(None), Wish.status == WishStatus.AWAITING_APPROVAL)
    # As the start page counts its "Eingriff nötig": a series wish stands for its volumes.
    stuck = (
        Wish.parent_id.is_(None),
        Wish.status.in_((WishStatus.NEEDS_ATTENTION, WishStatus.FAILED)),
    )
    open_report = ProblemReport.status == ReportStatus.OPEN

    total = 0
    items: list[FeedItem] = []
    for where, since in ((approving, Wish.created_at), (stuck, Wish.updated_at)):
        total += await session.scalar(select(func.count(Wish.id)).where(*where)) or 0
        wishes = await session.scalars(
            select(Wish)
            .where(*where)
            .order_by(since, Wish.id)
            .limit(SHOWN)
            .options(*wish_load_options())
        )
        for wish in wishes:
            title, subtitle = _what(wish)
            if wish.status is WishStatus.AWAITING_APPROVAL:
                kind = "approval"
                text = (
                    texts["approval"].format(who=wish.requested_by)
                    if wish.requested_by
                    else texts["approval_nobody"]
                )
                at = wish.created_at
            else:
                kind = "attention" if wish.status is WishStatus.NEEDS_ATTENTION else "failed"
                text = _cut(wish.status_message) if wish.status_message else texts[kind]
                at = wish.updated_at
            items.append(
                FeedItem(
                    id=f"wish:{wish.id}",
                    media="book",
                    kind=kind,
                    title=title,
                    subtitle=subtitle,
                    text=text,
                    at=at,
                    path=f"/wishes/{wish.id}",
                )
            )

    total += await session.scalar(select(func.count(ProblemReport.id)).where(open_report)) or 0
    reports = list(
        await session.scalars(
            select(ProblemReport)
            .where(open_report)
            .order_by(ProblemReport.created_at, ProblemReport.id)
            .limit(SHOWN)
        )
    )
    book_ids = {report.book_id for report in reports if report.book_id is not None}
    books = {
        book.id: book
        for book in await session.scalars(
            select(Book).where(Book.id.in_(book_ids)).options(*book_options())
        )
    }
    for report in reports:
        items.append(
            FeedItem(
                id=f"report:{report.id}",
                media="book",
                kind="report",
                title=report.title,
                subtitle=_names(books.get(report.book_id)) if report.book_id is not None else None,
                text=texts["report"].format(
                    who=report.reported_by, reason=_REASONS[language][report.reason]
                ),
                at=report.created_at,
                path=f"/reports/{report.id}",
            )
        )

    outages = await open_outages(session)
    total += len(outages)
    for outage in outages:
        items.append(
            FeedItem(
                id=f"service:{outage.name}",
                kind="service",
                title=SERVICE_NAMES.get(outage.name, outage.name),
                text=texts["service_refused" if outage.refused else "service_down"],
                at=outage.failing_since or outage.checked_at,
                path=outage_page(outage.name, refused=outage.refused),
            )
        )

    items.sort(key=lambda item: (item.at, item.id))
    return FeedSection(total=total, items=items[:SHOWN])


def _share(progress: RequestProgress) -> float | None:
    """How far a running request has come, 0 to 1, or ``None`` where nothing says."""
    if progress.volumes is not None and progress.volumes.total > 0:
        return min(1.0, progress.volumes.available / progress.volumes.total)
    if progress.stage in (Stage.IMPORTING, Stage.CONVERTING):
        # The download is done; the files are on their way into the library, or into one M4B.
        return 1.0
    if progress.percent is not None:
        return min(1.0, max(0.0, progress.percent / 100))
    return None


def _furthest(share: float | None) -> float:
    return -1.0 if share is None else share


async def _loading(
    session: AsyncSession, settings: AppSettings, now: datetime, language: Language
) -> FeedSection:
    where = (Wish.parent_id.is_(None), Wish.status.in_(_RUNNING))
    running = list(await session.scalars(select(Wish).where(*where).options(*wish_load_options())))
    progress = await request_progress(session, running, settings=settings, now=now)
    shares = {wish.id: _share(progress[wish.id]) for wish in running}
    started = await _download_starts(session, [w.id for w in running if w.book_id is not None])

    # The furthest first, as the page puts it: those without a number last, and among equals
    # the one in the later step. The cut at ``SHOWN`` follows the same order.
    running.sort(
        key=lambda wish: (
            -_furthest(shares[wish.id]),
            _RUNNING.index(wish.status),
            wish.id,
        )
    )
    items: list[FeedItem] = []
    for wish in running[:SHOWN]:
        title, subtitle = _what(wish)
        volumes = progress[wish.id].volumes
        text = (
            _TEXTS[language]["volumes"].format(done=volumes.available, total=volumes.total)
            if volumes is not None and volumes.total > 0
            else None
        )
        items.append(
            FeedItem(
                id=f"wish:{wish.id}",
                media="book",
                kind=wish.status.value,
                title=title,
                subtitle=subtitle,
                text=text,
                progress=shares[wish.id],
                at=started.get(wish.id, wish.updated_at)
                if wish.status is WishStatus.DOWNLOADING
                else wish.updated_at,
                path=f"/wishes/{wish.id}",
            )
        )
    return FeedSection(total=len(running), items=items)


async def _download_starts(session: AsyncSession, wish_ids: list[int]) -> dict[int, datetime]:
    """When the download of a wish started: its ``updated_at`` moves with every percent."""
    if not wish_ids:
        return {}
    starts: dict[int, datetime] = {}
    for download in await session.scalars(
        select(Download)
        .where(Download.wish_id.in_(wish_ids), Download.stage.in_(ACTIVE_STAGES))
        .order_by(Download.id)
    ):
        if download.wish_id is not None:
            starts[download.wish_id] = download.created_at
    return starts


def _library_path(title: str) -> str:
    return "/library?" + urlencode({"view": "books", "q": title})


async def _recent(session: AsyncSession, since: datetime) -> FeedSection:
    where = (
        LibraryItem.is_missing.is_(False),
        LibraryItem.book_id.is_not(None),
        LibraryItem.created_at >= since,
    )
    total = await session.scalar(
        select(func.count(func.distinct(LibraryItem.book_id))).where(*where)
    )
    items = await session.scalars(
        select(LibraryItem)
        .where(*where)
        .options(selectinload(LibraryItem.book).options(*book_options()))
        .order_by(LibraryItem.created_at.desc(), LibraryItem.id.desc())
        .limit(SHOWN * 4)
    )
    found: dict[int, FeedItem] = {}
    for item in items:
        book = item.book
        if book is None or book.id in found:
            continue
        found[book.id] = FeedItem(
            id=f"book:{book.id}",
            media="book",
            kind="added",
            title=book.title,
            subtitle=_names(book),
            at=item.created_at,
            path=_library_path(book.title),
        )
        if len(found) == SHOWN:
            break
    return FeedSection(total=total or 0, items=list(found.values()))
