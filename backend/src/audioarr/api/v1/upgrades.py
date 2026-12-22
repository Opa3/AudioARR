"""Books in the library below the cutoff of their quality profile, and what the automatic
upgrades do about them (``core/upgrades.py``, ``jobs/upgrades.py``).

An upgrade by hand is a wish: ``POST /wishes`` with ``upgrade``.
"""

from datetime import datetime
from enum import StrEnum

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select

from audioarr.api.deps import SessionDep, SettingsStoreDep, UpgradeScannerDep
from audioarr.api.v1.schemas import BookSummary, WishRef
from audioarr.api.v1.views import book_load_options, book_summary
from audioarr.core.upgrades import (
    BelowCutoff,
    CheckOutcome,
    Obstacle,
    Reason,
    below_cutoff,
    upgrade_check,
)
from audioarr.db.base import utcnow
from audioarr.db.models import AudioFormat, Book, JobStatus, LibraryItem
from audioarr.jobs.upgrades import DAY, checked_since

router = APIRouter()


class UpgradeState(StrEnum):
    """Where a book below the cutoff stands."""

    RUNNING = "running"
    """An open wish looks for a better release or downloads it."""
    SKIPPED = "skipped"
    """A person took it out: it stays as it is."""
    BLOCKED = "blocked"
    """The automatic leaves it alone (``obstacle``); a person can still ask for an upgrade."""
    WAITING = "waiting"
    """Not looked up at the indexers yet, or due again."""
    CHECKED = "checked"
    """Looked up, nothing better found. Looked up again after ``recheck_days``."""


class UpgradeEntry(BaseModel):
    library_item_id: int
    book: BookSummary
    path: str
    managed: bool
    """AudioARR imported the folder itself."""
    audio_format: AudioFormat | None
    """What is there. ``None``: nobody knows."""
    bitrate_kbps: int | None
    abridged: bool | None
    reasons: list[Reason]
    """Why it is below the cutoff, most important first."""
    target_format: AudioFormat | None
    """What the cutoff of its profile asks for: this format or one the profile ranks higher."""
    target_bitrate_kbps: int | None
    target_unabridged: bool
    profile: str | None
    """Name of the quality profile that applies."""
    state: UpgradeState
    obstacle: Obstacle | None
    skip: bool
    checked_at: datetime | None
    outcome: CheckOutcome | None
    hits: int
    """Releases of the last look that are certainly this book, better or not."""
    wish: WishRef | None
    """The open wish for the book."""


class UpgradeList(BaseModel):
    items: list[UpgradeEntry]
    total: int
    """Entries that fit ``state`` and ``q``."""
    counts: dict[UpgradeState, int]
    """All books below the cutoff per state, whatever the filter."""
    automatic: bool
    """``upgrades.automatic``."""
    books_per_day: int
    checked_today: int
    """Folders looked up at the indexers in the last 24 hours."""
    recheck_days: int
    only_free: bool


class SkipBody(BaseModel):
    skip: bool


class ScanRun(BaseModel):
    job_id: int
    status: JobStatus
    created_at: datetime


def _state(entry: BelowCutoff) -> UpgradeState:
    if entry.wish is not None:
        return UpgradeState.RUNNING
    if entry.skipped:
        return UpgradeState.SKIPPED
    if entry.obstacle is not None:
        return UpgradeState.BLOCKED
    if entry.check is None or entry.check.checked_at is None:
        return UpgradeState.WAITING
    return UpgradeState.CHECKED


def _entry(entry: BelowCutoff, book: Book, state: UpgradeState) -> UpgradeEntry:
    check = entry.check
    target = entry.target
    return UpgradeEntry(
        library_item_id=entry.item.id,
        book=book_summary(book),
        path=entry.item.path,
        managed=entry.item.managed,
        audio_format=entry.quality.audio_format,
        bitrate_kbps=entry.quality.bitrate_kbps,
        abridged=entry.quality.abridged,
        reasons=list(entry.reasons),
        target_format=target.audio_format,
        target_bitrate_kbps=target.bitrate_kbps,
        target_unabridged=target.unabridged,
        profile=entry.profile.name if entry.profile is not None else None,
        state=state,
        obstacle=entry.obstacle,
        skip=entry.skipped,
        checked_at=check.checked_at if check is not None else None,
        outcome=CheckOutcome(check.outcome) if check is not None and check.outcome else None,
        hits=check.hits if check is not None else 0,
        wish=WishRef(id=entry.wish.id, status=entry.wish.status) if entry.wish else None,
    )


def _fits(book: Book, words: list[str]) -> bool:
    text = " ".join(
        [
            book.title,
            book.subtitle or "",
            *(link.author.name for link in book.author_links),
            *(link.series.name for link in book.series_links),
        ]
    ).casefold()
    return all(word in text for word in words)


@router.get("")
async def list_upgrades(
    session: SessionDep,
    store: SettingsStoreDep,
    state: UpgradeState | None = None,
    reason: Reason | None = None,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> UpgradeList:
    """Books in the library below the cutoff of their quality profile, by title.

    ``state`` and ``reason`` narrow the list, ``q`` searches title, author and series.
    """
    settings = store.current.upgrades
    now = utcnow()
    found = await below_cutoff(session)
    # Due again counts as waiting: the automatic looks it up next.
    recheck_before = now.timestamp() - settings.recheck_days * DAY.total_seconds()
    states: dict[int, UpgradeState] = {}
    for entry in found:
        entry_state = _state(entry)
        if (
            entry_state is UpgradeState.CHECKED
            and entry.check is not None
            and entry.check.checked_at is not None
            and entry.check.checked_at.timestamp() <= recheck_before
        ):
            entry_state = UpgradeState.WAITING
        states[entry.item.id] = entry_state
    counts = dict.fromkeys(UpgradeState, 0)
    for entry_state in states.values():
        counts[entry_state] += 1

    books = {
        book.id: book
        for book in await session.scalars(
            select(Book)
            .where(Book.id.in_([entry.book_id for entry in found]))
            .options(*book_load_options())
        )
    }
    words = (q or "").casefold().split()
    fitting = [
        entry
        for entry in found
        if entry.book_id in books
        and (state is None or states[entry.item.id] is state)
        and (reason is None or reason in entry.reasons)
        and _fits(books[entry.book_id], words)
    ]
    fitting.sort(key=lambda entry: (books[entry.book_id].title.casefold(), entry.item.id))
    return UpgradeList(
        items=[
            _entry(entry, books[entry.book_id], states[entry.item.id])
            for entry in fitting[offset : offset + limit]
        ],
        total=len(fitting),
        counts=counts,
        automatic=settings.automatic,
        books_per_day=settings.books_per_day,
        checked_today=await checked_since(session, now - DAY),
        recheck_days=settings.recheck_days,
        only_free=settings.only_free,
    )


@router.put("/{library_item_id}/skip", status_code=status.HTTP_204_NO_CONTENT)
async def set_skip(library_item_id: int, body: SkipBody, session: SessionDep) -> None:
    """Take a folder out of the automatic upgrades, or back in. An upgrade by hand stays
    possible either way."""
    item = await session.get(LibraryItem, library_item_id)
    if item is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Bibliothekseintrag {library_item_id} gibt es nicht"
        )
    check = await upgrade_check(session, item.id)
    check.skip = body.skip
    await session.commit()


@router.post("/scan", status_code=status.HTTP_202_ACCEPTED)
async def scan_now(scanner: UpgradeScannerDep) -> ScanRun:
    """Look for better releases now, as far as ``upgrades.books_per_day`` allows today, also
    while ``upgrades.automatic`` is off. Queued at most once."""
    job = await scanner.enqueue()
    return ScanRun(job_id=job.id, status=job.status, created_at=job.created_at)
