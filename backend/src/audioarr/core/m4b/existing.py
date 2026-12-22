"""Books of the existing library that could become one M4B (AP-078, ``docs/m4b.md``).

The library reading (``core/library``) knows every book folder with its number of audio files.
A candidate is a folder Audiobookshelf knows that has more than one audio file and no running
or finished conversion. Whether it really gets merged is still the M4B job's decision (profile,
formats), which the dry run shows before anything changes.
"""

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel
from sqlalchemy import Select, String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.db.models import (
    ACTIVE_M4B_STATUSES,
    AudioFormat,
    Book,
    BookAuthor,
    ImportJob,
    LibraryItem,
    M4bConversion,
    M4bStatus,
)

MAX_GROUP = 20
"""Books per dry run or start: one at a time or in small groups, never the whole library."""


class LastConversion(BaseModel):
    id: int
    status: M4bStatus
    message: str | None
    error: str | None


class Candidate(BaseModel):
    library_item_id: int
    rel_path: str
    title: str
    authors: list[str]
    series: str | None
    managed: bool
    """AudioARR imported it. Otherwise it is from the existing library."""
    book_id: int | None
    file_count: int
    audio_format: AudioFormat | None
    size_bytes: int | None
    last_conversion: LastConversion | None
    """The newest one: failed, cancelled or skipped (a running or finished one excludes it)."""


def _facts(item: LibraryItem) -> dict[str, Any]:
    return item.detected or {}


def item_title(item: LibraryItem) -> str:
    if item.book is not None:
        return item.book.title
    title = _facts(item).get("title") or (_facts(item).get("server") or {}).get("title")
    return str(title) if title else item.path.rstrip("/").rsplit("/", 1)[-1]


def _authors(item: LibraryItem) -> list[str]:
    if item.book is not None and item.book.author_links:
        return [link.author.name for link in item.book.author_links]
    return [str(name) for name in _facts(item).get("authors") or []]


def _series(item: LibraryItem) -> str | None:
    entries = _facts(item).get("series") or []
    if not entries or not isinstance(entries[0], dict) or not entries[0].get("name"):
        return None
    first = entries[0]
    return f"{first['name']} #{first['sequence']}" if first.get("sequence") else first["name"]


def _base_query() -> Select[LibraryItem]:
    blocked = select(M4bConversion.library_item_id).where(
        M4bConversion.library_item_id.is_not(None),
        M4bConversion.status.in_([*ACTIVE_M4B_STATUSES, M4bStatus.COMPLETED]),
    )
    return select(LibraryItem).where(
        LibraryItem.is_missing.is_(False),
        LibraryItem.abs_item_id.is_not(None),
        LibraryItem.file_count > 1,
        LibraryItem.id.not_in(blocked),
    )


async def candidates(
    session: AsyncSession,
    *,
    query: str | None = None,
    audio_format: AudioFormat | None = None,
    managed: bool | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Candidate]:
    """Multi-file books, by path. ``query`` matches the folder path or the book title."""
    statement = _base_query()
    if query:
        pattern = f"%{query.strip().lower()}%"
        titles = select(Book.id).where(func.lower(Book.title).like(pattern))
        statement = statement.where(
            or_(
                func.lower(LibraryItem.path).like(pattern),
                LibraryItem.book_id.in_(titles),
                func.lower(cast(LibraryItem.detected, String)).like(pattern),
            )
        )
    if audio_format is not None:
        statement = statement.where(LibraryItem.audio_format == audio_format)
    if managed is not None:
        statement = statement.where(LibraryItem.managed.is_(managed))
    statement = (
        statement.options(
            selectinload(LibraryItem.book)
            .selectinload(Book.author_links)
            .selectinload(BookAuthor.author)
        )
        .order_by(func.lower(LibraryItem.path))
        .limit(limit)
        .offset(offset)
    )
    items = list(await session.scalars(statement))
    last = await _last_conversions(session, [item.id for item in items])
    return [
        Candidate(
            library_item_id=item.id,
            rel_path=item.path,
            title=item_title(item),
            authors=_authors(item),
            series=_series(item),
            managed=item.managed,
            book_id=item.book_id,
            file_count=item.file_count,
            audio_format=item.audio_format,
            size_bytes=item.size_bytes,
            last_conversion=last.get(item.id),
        )
        for item in items
    ]


async def count_candidates(session: AsyncSession) -> int:
    statement = _base_query().with_only_columns(func.count(LibraryItem.id))
    return int(await session.scalar(statement) or 0)


async def _last_conversions(
    session: AsyncSession, item_ids: Sequence[int]
) -> dict[int, LastConversion]:
    if not item_ids:
        return {}
    rows = await session.scalars(
        select(M4bConversion)
        .where(M4bConversion.library_item_id.in_(item_ids))
        .order_by(M4bConversion.id.desc())
    )
    found: dict[int, LastConversion] = {}
    for row in rows:
        if row.library_item_id is not None and row.library_item_id not in found:
            found[row.library_item_id] = LastConversion(
                id=row.id, status=row.status, message=row.message, error=row.error
            )
    return found


async def load_items(session: AsyncSession, item_ids: Sequence[int]) -> list[LibraryItem]:
    """The rows in the order asked for, with what the dry run reads. Unknown ids are left out."""
    rows = await session.scalars(
        select(LibraryItem)
        .where(LibraryItem.id.in_(item_ids))
        .options(
            selectinload(LibraryItem.book),
            selectinload(LibraryItem.edition),
            selectinload(LibraryItem.import_job).selectinload(ImportJob.download),
        )
    )
    by_id = {row.id: row for row in rows}
    return [by_id[item_id] for item_id in dict.fromkeys(item_ids) if item_id in by_id]
