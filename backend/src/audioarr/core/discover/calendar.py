"""The release calendar of the request app (``docs/entdecken.md``, "Kalender").

What comes out in the next months in one language, for the person who looks, each book once
with the reasons it is listed for:

- from AudioARR's own database: the books the person asked for or keeps on the watchlist, the
  next volumes of series that are in the library, that the person asked for or that are
  monitored, and the books of monitored authors;
- from the catalog of the metadata provider, through ``CatalogBrowser``: what the person's
  favourite narrators read next, and the announced best sellers. When the provider fails,
  the calendar shows the rest and says so (``Calendar.incomplete``).

A book shows the release day AudioARR acts on: the one of the book in the catalog, which
follows the provider (``core/catalog.py``). Like the rows of the discover page, a book
without an ASIN is left out.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql import ColumnElement

from audioarr.core.catalog import is_omnibus_position
from audioarr.core.discover.rows import (
    MAX_FAVORITE_NARRATORS,
    Viewer,
    best_sellers,
    book_options,
    edition_metadata,
    favorite_narrators,
    narrator_books,
)
from audioarr.core.monitoring import is_watched
from audioarr.core.types import Language
from audioarr.db.models import (
    Author,
    Book,
    BookAuthor,
    Edition,
    LibraryItem,
    Series,
    SeriesBook,
    WatchlistItem,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import CatalogBrowser, EditionMetadata

DAYS_AHEAD = 365
MAX_ENTRIES = 300

_CLOSED = (WishStatus.CANCELLED, WishStatus.REJECTED)


class Reason(StrEnum):
    """Why a book is in someone's calendar. The UI words it."""

    REQUESTED = "requested"
    """There is a request for it (the person's own; admins see everyone's). Its search starts
    on the release day."""
    WATCHLIST = "watchlist"
    """On the person's watchlist: requested in their name on the release day."""
    SERIES = "series"
    """The next volume of a series in the library, one the person asked for, or a monitored
    one."""
    AUTHOR = "author"
    """By a monitored author."""
    NARRATOR = "narrator"
    """Read by one of the person's favourite narrators."""
    BESTSELLER = "bestseller"
    """Among the best sellers of the marketplace before it is out."""


_ORDER = {reason: index for index, reason in enumerate(Reason)}


@dataclass(frozen=True)
class CalendarRequest:
    language: Language
    viewer: Viewer
    today: date
    days_ahead: int = DAYS_AHEAD
    limit: int = MAX_ENTRIES

    @property
    def until(self) -> date:
        return self.today + timedelta(days=self.days_ahead)


@dataclass(frozen=True)
class CalendarEntry:
    edition: EditionMetadata
    release_date: date
    reasons: tuple[Reason, ...]
    """Most personal first."""
    monitored: bool = False
    """A monitored series or author covers the book: AudioARR wishes it on the release day."""
    narrator: str | None = None
    """With ``Reason.NARRATOR``: the favourite narrator who reads it."""


@dataclass(frozen=True)
class Calendar:
    entries: list[CalendarEntry]
    """By release day, then title."""
    incomplete: bool = False
    """The provider did not answer: favourite narrators and best sellers are missing."""


@dataclass
class _Found:
    edition: EditionMetadata
    release_date: date
    reasons: set[Reason] = field(default_factory=set)
    monitored: bool = False
    narrator: str | None = None


async def load_calendar(
    session: AsyncSession, browser: CatalogBrowser | None, request: CalendarRequest
) -> Calendar:
    """The calendar of ``request.viewer`` from today on. Never raises for the provider."""
    by_book = await _from_database(session, request)
    found: dict[str, _Found] = {entry.edition.provider_id: entry for entry in by_book.values()}

    incomplete = False
    if browser is not None:
        try:
            listed = await _from_provider(session, browser, request)
        except IntegrationError:
            listed, incomplete = [], True
        asins = [edition.provider_id for edition, _reason, _narrator in listed]
        known = await _books_of(session, asins)
        for edition, reason, narrator in listed:
            book_id = known.get(edition.provider_id)
            entry = by_book.get(book_id) if book_id is not None else None
            entry = entry or found.get(edition.provider_id)
            if entry is None:
                if edition.release_date is None:
                    continue
                entry = _Found(edition=edition, release_date=edition.release_date)
                found[edition.provider_id] = entry
            entry.reasons.add(reason)
            entry.narrator = entry.narrator or narrator

    entries = [
        CalendarEntry(
            edition=entry.edition,
            release_date=entry.release_date,
            reasons=tuple(sorted(entry.reasons, key=_ORDER.__getitem__)),
            monitored=entry.monitored,
            narrator=entry.narrator,
        )
        for entry in found.values()
    ]
    entries.sort(key=lambda entry: (entry.release_date, entry.edition.title.casefold()))
    return Calendar(entries=entries[: request.limit], incomplete=incomplete)


# --- from the database --------------------------------------------------------------------


def _announced(request: CalendarRequest) -> list[ColumnElement[bool]]:
    return [
        Book.language == request.language,
        Book.release_date >= request.today,
        Book.release_date <= request.until,
    ]


async def _from_database(session: AsyncSession, request: CalendarRequest) -> dict[int, _Found]:
    """Announced books of the catalog that concern the viewer, by book id."""
    viewer = request.viewer
    reasons: dict[int, set[Reason]] = {}

    def note(book_ids: Iterable[int | None], reason: Reason) -> None:
        for book_id in book_ids:
            if book_id is not None:
                reasons.setdefault(book_id, set()).add(reason)

    # Requests the viewer may see: their own, for admins everyone's (``docs/portal.md``).
    own: ColumnElement[bool] = Wish.status.not_in(_CLOSED)
    if not viewer.is_admin:
        own = own & (Wish.requested_by == viewer.login)

    note(
        await session.scalars(
            select(Wish.book_id)
            .join(Book, Book.id == Wish.book_id)
            .where(own, Wish.status != WishStatus.FULFILLED, *_announced(request))
        ),
        Reason.REQUESTED,
    )
    if viewer.user_id is not None:
        note(
            await session.scalars(
                select(WatchlistItem.book_id)
                .join(Book, Book.id == WatchlistItem.book_id)
                .where(
                    WatchlistItem.user_id == viewer.user_id,
                    WatchlistItem.handled_at.is_(None),
                    *_announced(request),
                )
            ),
            Reason.WATCHLIST,
        )

    in_library = (
        select(SeriesBook.series_id)
        .join(LibraryItem, LibraryItem.book_id == SeriesBook.book_id)
        .where(LibraryItem.is_missing.is_(False))
    )
    # Another volume of the series was asked for: the request for a book itself does not make
    # the book the next volume of "their" series.
    other = aliased(SeriesBook)
    asked_volume = (
        select(other.series_id)
        .join(Wish, Wish.book_id == other.book_id)
        .where(
            own,
            other.series_id == SeriesBook.series_id,
            other.book_id != SeriesBook.book_id,
        )
        .exists()
    )
    asked_series = select(Wish.series_id).where(Wish.series_id.is_not(None), own)
    monitored = select(Series.id).where(Series.monitored.is_(True))
    owned = select(LibraryItem.book_id).where(
        LibraryItem.book_id.is_not(None), LibraryItem.is_missing.is_(False)
    )
    links = await session.execute(
        select(SeriesBook.book_id, SeriesBook.position)
        .join(Book, Book.id == SeriesBook.book_id)
        .where(
            or_(
                SeriesBook.series_id.in_(in_library),
                asked_volume,
                SeriesBook.series_id.in_(asked_series),
                SeriesBook.series_id.in_(monitored),
            ),
            Book.id.not_in(owned),
            *_announced(request),
        )
    )
    note(
        (book_id for book_id, position in links if not is_omnibus_position(position)),
        Reason.SERIES,
    )
    note(
        await session.scalars(
            select(BookAuthor.book_id)
            .join(Book, Book.id == BookAuthor.book_id)
            .join(Author, Author.id == BookAuthor.author_id)
            .where(
                Author.monitored.is_(True),
                Author.monitor_language == Book.language,
                Book.id.not_in(owned),
                *_announced(request),
            )
        ),
        Reason.AUTHOR,
    )
    if not reasons:
        return {}

    books = await session.scalars(
        select(Book).where(Book.id.in_(reasons)).options(*book_options()).order_by(Book.id)
    )
    found: dict[int, _Found] = {}
    for book in books:
        edition = edition_metadata(book)
        if edition is None or book.release_date is None:
            continue
        found[book.id] = _Found(
            edition=edition,
            release_date=book.release_date,
            reasons=reasons[book.id],
            monitored=is_watched(book),
        )
    return found


async def _books_of(session: AsyncSession, asins: list[str]) -> dict[str, int]:
    """The book in the catalog per ASIN, for the editions AudioARR has seen."""
    if not asins:
        return {}
    rows = await session.execute(
        select(Edition.asin, Edition.book_id).where(Edition.asin.in_(asins))
    )
    return {asin: book_id for asin, book_id in rows if asin}


# --- from the provider's catalog ----------------------------------------------------------


async def _from_provider(
    session: AsyncSession, browser: CatalogBrowser, request: CalendarRequest
) -> list[tuple[EditionMetadata, Reason, str | None]]:
    """Announced editions the provider lists, each with why and, for narrators, with whom."""

    def announced(edition: EditionMetadata) -> bool:
        day = edition.release_date
        return day is not None and request.today <= day <= request.until

    listed: list[tuple[EditionMetadata, Reason, str | None]] = []
    if request.viewer.user_id is not None:
        names = await favorite_narrators(session, request.viewer.user_id)
        for name in names[:MAX_FAVORITE_NARRATORS]:
            for edition in await narrator_books(browser, name, request.language, limit=20):
                if announced(edition):
                    listed.append((edition, Reason.NARRATOR, name))
    for edition in await best_sellers(browser, request.language):
        if announced(edition):
            listed.append((edition, Reason.BESTSELLER, None))
    return listed
