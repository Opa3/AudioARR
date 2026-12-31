"""The stored result of the chapter check: rows, views and counts (``docs/kapitel.md``)."""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.chapters.check import ChapterStatus, ChapterVerdict
from audioarr.core.chapters.proposal import Fit, Proposal
from audioarr.core.library import inventory
from audioarr.core.m4b.existing import item_title
from audioarr.db.models import Book, BookAuthor, ChapterCheck, LibraryItem
from audioarr.db.text import fold

PROBLEMS = (ChapterStatus.MISSING.value, ChapterStatus.BROKEN.value)
"""What counts as a problem. ``tracks`` is a hint: such a book has usable marks."""
DURATION_TOLERANCE = 1.0
"""Seconds the audio may differ from the last check and still be the same files."""


class View(StrEnum):
    PROBLEMS = "problems"
    """Missing or broken, not left as it is."""
    MISSING = "missing"
    BROKEN = "broken"
    TRACKS = "tracks"
    REPAIRED = "repaired"
    IGNORED = "ignored"
    ALL = "all"


class Summary(BaseModel):
    checked: int = 0
    ok: int = 0
    missing: int = 0
    broken: int = 0
    tracks: int = 0
    ignored: int = 0
    repaired: int = 0
    sure: int = 0
    """Missing or broken with chapters from Audible that fit exactly."""
    sure_tracks: int = 0
    """The same for books whose chapters are only their files."""
    waiting: int = 0
    """Not looked up at Audible yet."""
    checked_at: datetime | None = None


def present() -> ColumnElement[bool]:
    """Books that are there and that Audiobookshelf knows."""
    return and_(LibraryItem.is_missing.is_(False), LibraryItem.abs_item_id.is_not(None))


def _joined() -> Select[ChapterCheck, LibraryItem]:
    return (
        select(ChapterCheck, LibraryItem)
        .join(LibraryItem, LibraryItem.id == ChapterCheck.library_item_id)
        .where(present())
    )


def _view(view: View) -> list[ColumnElement[bool]]:
    open_ = ChapterCheck.ignored.is_(False)
    if view is View.PROBLEMS:
        return [ChapterCheck.status.in_(PROBLEMS), open_]
    if view in (View.MISSING, View.BROKEN, View.TRACKS):
        return [ChapterCheck.status == view.value, open_]
    if view is View.REPAIRED:
        return [ChapterCheck.repaired_at.is_not(None)]
    if view is View.IGNORED:
        return [ChapterCheck.ignored.is_(True), ChapterCheck.status != ChapterStatus.OK.value]
    return []


def sure(statuses: Sequence[str] = PROBLEMS) -> list[ColumnElement[bool]]:
    """Rows a repair needs no person for: Audible's chapters fit the audio exactly."""
    return [
        ChapterCheck.status.in_(list(statuses)),
        ChapterCheck.ignored.is_(False),
        ChapterCheck.fit == Fit.EXACT.value,
    ]


async def list_rows(
    session: AsyncSession,
    *,
    view: View = View.PROBLEMS,
    query: str | None = None,
    fit: Fit | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[tuple[ChapterCheck, LibraryItem]], int]:
    """One page of a view, by path, and how many rows the view has."""
    conditions = _view(view)
    if fit is not None:
        conditions.append(ChapterCheck.fit == fit.value)
    if query and query.strip():
        pattern = f"%{query.strip().lower()}%"
        folded = f"%{fold(query.strip())}%"
        titles = select(Book.id).where(func.fold(Book.title).like(folded))
        conditions.append(
            or_(
                func.fold(LibraryItem.path).like(folded),
                LibraryItem.book_id.in_(titles),
                func.lower(cast(LibraryItem.detected, String)).like(pattern),
            )
        )
    total = await session.scalar(
        select(func.count(ChapterCheck.library_item_id))
        .join(LibraryItem, LibraryItem.id == ChapterCheck.library_item_id)
        .where(present(), *conditions)
    )
    rows = await session.execute(
        _joined()
        .where(*conditions)
        .options(
            selectinload(LibraryItem.book)
            .selectinload(Book.author_links)
            .selectinload(BookAuthor.author)
        )
        .order_by(func.lower(LibraryItem.path))
        .limit(limit)
        .offset(offset)
    )
    return [(row, item) for row, item in rows], int(total or 0)


async def summarize(session: AsyncSession) -> Summary:
    async def count(*conditions: ColumnElement[bool]) -> int:
        statement = (
            select(func.count(ChapterCheck.library_item_id))
            .join(LibraryItem, LibraryItem.id == ChapterCheck.library_item_id)
            .where(present(), *conditions)
        )
        return int(await session.scalar(statement) or 0)

    open_ = ChapterCheck.ignored.is_(False)
    checked_at = await session.scalar(
        select(func.max(ChapterCheck.checked_at))
        .join(LibraryItem, LibraryItem.id == ChapterCheck.library_item_id)
        .where(present())
    )
    return Summary(
        checked=await count(),
        ok=await count(ChapterCheck.status == ChapterStatus.OK.value),
        missing=await count(ChapterCheck.status == ChapterStatus.MISSING.value, open_),
        broken=await count(ChapterCheck.status == ChapterStatus.BROKEN.value, open_),
        tracks=await count(ChapterCheck.status == ChapterStatus.TRACKS.value, open_),
        ignored=await count(*_view(View.IGNORED)),
        repaired=await count(*_view(View.REPAIRED)),
        sure=await count(*sure()),
        sure_tracks=await count(*sure([ChapterStatus.TRACKS.value])),
        waiting=await count(
            ChapterCheck.status != ChapterStatus.OK.value, open_, ChapterCheck.fit.is_(None)
        ),
        checked_at=checked_at,
    )


async def load(session: AsyncSession, item_id: int) -> tuple[ChapterCheck, LibraryItem] | None:
    found = (
        await session.execute(
            _joined()
            .where(ChapterCheck.library_item_id == item_id)
            .options(
                selectinload(LibraryItem.book)
                .selectinload(Book.author_links)
                .selectinload(BookAuthor.author),
                selectinload(LibraryItem.edition),
            )
        )
    ).first()
    return (found[0], found[1]) if found else None


def record(
    session: AsyncSession, row: ChapterCheck | None, item_id: int, verdict: ChapterVerdict
) -> ChapterCheck:
    """Write what the check found. Does not touch ``checked_at`` (the caller knows the time).

    Other audio than last time (another length) makes what Audible offered worthless: the
    proposal is dropped and looked up again.
    """
    if row is None:
        row = ChapterCheck(library_item_id=item_id, ignored=False)
        session.add(row)
    elif not _same_audio(row.duration, verdict.duration):
        forget_proposal(row)
    row.status = verdict.status.value
    row.findings = [
        finding.model_dump(mode="json", exclude_none=True) for finding in verdict.findings
    ]
    row.chapter_count = verdict.chapter_count
    row.duration = verdict.duration
    if verdict.status is ChapterStatus.OK:
        # Nothing left to leave as it is.
        row.ignored = False
        row.ignored_by = None
        row.ignored_at = None
    return row


def _same_audio(before: float | None, now: float | None) -> bool:
    if before is None or now is None:
        return before is None and now is None
    return abs(before - now) <= DURATION_TOLERANCE


def forget_proposal(row: ChapterCheck) -> None:
    row.fit = None
    row.proposal = None
    row.asin = None
    row.looked_up_at = None


def set_proposal(row: ChapterCheck, proposal: Proposal, now: datetime) -> None:
    row.fit = proposal.fit.value
    row.asin = proposal.asin
    row.proposal = proposal.model_dump(mode="json")
    row.looked_up_at = now


def proposal_of(row: ChapterCheck) -> Proposal | None:
    return Proposal.model_validate(row.proposal) if row.proposal else None


def candidate_asins(row: ChapterCheck, item: LibraryItem) -> list[str]:
    """The editions at Audible this book may be, the most trusted first.

    What a person typed, then the ASIN of the folder (``metadata.json`` or Audiobookshelf, a
    wrong one already replaced), then the edition AudioARR linked, then the folder's own ASIN
    even if it was found to name another book: the length decides which one fits.
    """
    edition = item.edition.asin if item.edition is not None else None
    found: list[str] = []
    for asin in (row.asin_by_hand, inventory.item_asin(item), edition, inventory.folder_asin(item)):
        cleaned = (asin or "").strip().upper()
        if cleaned and cleaned not in found:
            found.append(cleaned)
    return found


def _facts(item: LibraryItem) -> dict[str, Any]:
    return item.detected or {}


def title_of(item: LibraryItem) -> str:
    return item_title(item)


def authors_of(item: LibraryItem) -> list[str]:
    if item.book is not None and item.book.author_links:
        return [link.author.name for link in item.book.author_links]
    return [str(name) for name in _facts(item).get("authors") or []]


def series_of(item: LibraryItem) -> str | None:
    entries = _facts(item).get("series") or []
    if not entries or not isinstance(entries[0], dict) or not entries[0].get("name"):
        return None
    first = entries[0]
    return f"{first['name']} #{first['sequence']}" if first.get("sequence") else str(first["name"])


def context_of(item: LibraryItem) -> list[str]:
    """Names that do not make a chapter name meaningful: title, series, authors."""
    series = [
        str(entry["name"])
        for entry in _facts(item).get("series") or []
        if isinstance(entry, dict) and entry.get("name")
    ]
    return [text for text in (title_of(item), *series, *authors_of(item)) if text]
