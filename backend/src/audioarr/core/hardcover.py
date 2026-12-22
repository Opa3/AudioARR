"""Hardcover as the second source for the order of a series (AP-032).

Audible sometimes lists volumes of a series without a position, and it only knows what it sells
as an audiobook. Hardcover files the books of a series with their positions, and the editions of
a book with ASIN and ISBN. ``check_series`` brings the two together:

- **Fill in:** a volume without a position gets Hardcover's, if one of its editions (by ASIN or
  ISBN-13) belongs to a book of Hardcover in a series with the same name (same significant
  words), the book is no compilation, and Hardcover gives exactly one position for it. A
  position the catalog has is never overwritten; Audible gives one later, Audible wins. A
  volume whose position was fixed by hand (``position_locked``) stays as it is.
- **Differences:** where both have a position and they differ, the result says so. Nothing
  changes.
- **Works:** the books of that Hardcover series the catalog has no volume for at their
  position. Usually books without an audiobook, or not yet with one.

German and English series are separate at Hardcover as at Audible. A German edition that
Hardcover files only under the English series ("The Wheel of Time") is left alone, because
German editions often split a book into several volumes.

The Hardcover series is remembered in ``series.hardcover_id``, a book in ``books.hardcover_id``.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import is_omnibus_position, position_sort
from audioarr.core.history import record
from audioarr.core.releases.scoring import name_fits_book
from audioarr.db.models import Book, Series, SeriesBook
from audioarr.integrations.metadata.hardcover import HardcoverBook, HardcoverPosition


class SeriesOrderSource(Protocol):
    """What ``check_series`` needs of ``HardcoverClient``."""

    async def positions(
        self, asins: Sequence[str], isbns: Sequence[str] = ()
    ) -> list[HardcoverPosition]: ...

    async def series_books(self, series_id: int) -> list[HardcoverBook]: ...


@dataclass(frozen=True)
class FilledPosition:
    book_id: int
    title: str
    position: str


@dataclass(frozen=True)
class DifferentPosition:
    book_id: int
    title: str
    ours: str
    theirs: str


@dataclass(frozen=True)
class MissingWork:
    title: str
    position: str
    release_year: int | None


@dataclass
class SeriesCheck:
    hardcover_id: int | None = None
    hardcover_name: str | None = None
    filled: list[FilledPosition] = field(default_factory=list)
    different: list[DifferentPosition] = field(default_factory=list)
    missing: list[MissingWork] = field(default_factory=list)


def _isbn13(value: str | None) -> str | None:
    """Hardcover compares ISBN-13 without hyphens."""
    digits = re.sub(r"[^0-9]", "", value or "")
    return digits if len(digits) == 13 else None


def same_series(name: str, other: str) -> bool:
    """Both names have the same significant words ("Das Rad der Zeit", "Rad der Zeit")."""
    return name_fits_book(name, other, ()) and name_fits_book(other, name, ())


async def check_series(
    session: AsyncSession, series_id: int, source: SeriesOrderSource, *, works: bool = True
) -> SeriesCheck:
    """Compare a series of the catalog with Hardcover and fill in missing positions.

    ``works`` also lists Hardcover's books the catalog lacks (one more request). Raises the
    source's ``IntegrationError``. The caller commits.
    """
    series = await session.scalar(
        select(Series)
        .where(Series.id == series_id)
        .options(
            selectinload(Series.book_links)
            .selectinload(SeriesBook.book)
            .selectinload(Book.editions)
        )
    )
    result = SeriesCheck()
    if series is None:
        return result
    links = [link for link in series.book_links if not is_omnibus_position(link.position)]
    asins = sorted({e.asin for link in links for e in link.book.editions if e.asin})
    isbns = sorted(
        {isbn for link in links for e in link.book.editions if (isbn := _isbn13(e.isbn))}
    )
    found = [
        hit
        for hit in await source.positions(asins, isbns)
        if not hit.compilation and same_series(hit.series_name, series.name)
    ]
    if not found:
        return result
    chosen, _ = Counter(hit.series_id for hit in found).most_common(1)[0]
    found = [hit for hit in found if hit.series_id == chosen]
    result.hardcover_id = chosen
    result.hardcover_name = found[0].series_name
    series.hardcover_id = str(chosen)

    for link in links:
        book = link.book
        own_asins = {e.asin.upper() for e in book.editions if e.asin}
        own_isbns = {isbn for e in book.editions if (isbn := _isbn13(e.isbn))}
        hits = [hit for hit in found if own_asins & set(hit.asins) or own_isbns & set(hit.isbns)]
        theirs = {hit.position for hit in hits if hit.position is not None}
        if len(theirs) != 1:
            continue
        position = theirs.pop()
        if len({hit.book_id for hit in hits}) == 1 and book.hardcover_id is None:
            book.hardcover_id = str(hits[0].book_id)
        if link.position is None:
            if link.position_locked:
                continue
            link.position = position
            link.position_sort = position_sort(position)
            result.filled.append(FilledPosition(book.id, book.title, position))
        elif position_sort(link.position) != position_sort(position):
            result.different.append(DifferentPosition(book.id, book.title, link.position, position))

    if works:
        have = {link.position_sort for link in links if link.position_sort is not None}
        result.missing = [
            MissingWork(book.title, book.position, book.release_year)
            for book in await source.series_books(chosen)
            if book.position is not None and position_sort(book.position) not in have
        ]

    if result.filled:
        volumes = ", ".join(f"Band {f.position} „{f.title}“" for f in result.filled)
        record(
            session,
            "series.positions_filled",
            f"Bandnummern von Hardcover übernommen: {volumes}",
            series_id=series.id,
            data={"hardcover_series_id": chosen},
        )
    return result
