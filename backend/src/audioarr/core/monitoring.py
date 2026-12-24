"""Monitoring of series and authors: new books are wished on their own (AP-035).

- A monitored **series** wishes every volume that is released on or after the day monitoring
  was switched on, once it is out. Older gaps stay a matter of the series wish ("Lücken
  wünschen").
- A monitored **author** does the same for books in ``monitor_language`` that name the author.
- Skipped are books in the library, books that ever had a wish (cancelled and rejected ones
  too: a person decided about them), books a person deleted from the library
  (``core/library/deletion.py``), omnibus editions ("1-3"), series volumes without a
  position, other languages and books without a release date.
- Announced books (release date in the future) wait and are wished on their release day.
- A new volume joins the open series wish of its series, if there is one. Otherwise it gets a
  wish of its own with the profile chosen for monitoring.

The checks with the metadata provider run as job ``monitor.check`` (``jobs/monitoring.py``);
this module only works on the catalog.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import is_omnibus_position, text_key
from audioarr.core.history import record
from audioarr.core.library.deletion import was_deleted
from audioarr.core.types import Language
from audioarr.core.wishes import (
    add_volume_to_series_wish,
    owned_elsewhere,
    owned_item,
    resolve_profile,
    searchable_series_wish,
    wish_book,
)
from audioarr.db.models import Author, Book, BookAuthor, Series, SeriesBook, Wish
from audioarr.integrations.metadata.base import EditionMetadata

__all__ = [
    "NewBook",
    "find_new_books",
    "is_new",
    "is_watched",
    "names_author",
    "set_author_monitoring",
    "set_series_monitoring",
    "wish_new_books",
]


@dataclass(frozen=True)
class NewBook:
    """A book that monitoring wishes, and why."""

    book: Book
    series: Series | None
    """The monitored series it belongs to, ``None`` when it came through its author."""
    reason: str
    profile_id: int | None
    """Profile chosen for the monitoring that found it. ``None``: the default profile."""


def _actor(login: str | None) -> str:
    return f"user:{login}" if login else "system"


async def set_series_monitoring(
    session: AsyncSession,
    series: Series,
    *,
    monitored: bool,
    profile_id: int | None = None,
    by: str | None = None,
    now: datetime,
) -> None:
    """Switch monitoring of a series on or off. Flushes, does not commit.

    Switching it off and on again starts anew: only books released from then on are new.
    Profile (and for authors the language) stay when it is switched off, for the next time.
    """
    if profile_id is not None:
        await resolve_profile(session, profile_id)
    was = series.monitored
    series.monitored = monitored
    series.monitor_profile_id = profile_id
    if monitored and (not was or series.monitored_since is None):
        series.monitored_since = now
    if not monitored:
        series.monitored_since = None
    if was != monitored:
        record(
            session,
            "series.monitored" if monitored else "series.unmonitored",
            f"Serie „{series.name}“ wird überwacht"
            if monitored
            else f"Serie „{series.name}“ wird nicht mehr überwacht",
            actor=_actor(by),
            series_id=series.id,
        )
    await session.flush()


async def set_author_monitoring(
    session: AsyncSession,
    author: Author,
    *,
    monitored: bool,
    language: Language | None = None,
    profile_id: int | None = None,
    by: str | None = None,
    now: datetime,
) -> None:
    """Switch monitoring of an author on or off. Flushes, does not commit.

    Monitoring needs a language: an author writes in one, but is translated into others.
    Profile and language stay when it is switched off, for the next time.
    """
    if monitored and language is None:
        raise ValueError("monitoring an author needs a language")
    if profile_id is not None:
        await resolve_profile(session, profile_id)
    was = author.monitored
    author.monitored = monitored
    if language is not None and language is not author.monitor_language:
        author.monitor_language = language
        author.works_checked_at = None
    author.monitor_profile_id = profile_id
    if monitored and (not was or author.monitored_since is None):
        author.monitored_since = now
        author.works_checked_at = None
    if not monitored:
        author.monitored_since = None
    if was != monitored:
        record(
            session,
            "author.monitored" if monitored else "author.unmonitored",
            f"{author.name} wird überwacht ({language.value.upper()})"
            if monitored and language is not None
            else f"{author.name} wird nicht mehr überwacht",
            actor=_actor(by),
            author_id=author.id,
        )
    await session.flush()


def is_new(release_date: date | None, since: datetime | None, today: date) -> bool:
    """Released between the start of monitoring and today, both days included."""
    if release_date is None or since is None:
        return False
    return since.date() <= release_date <= today


def names_author(edition: EditionMetadata, author: Author) -> bool:
    """The edition lists this author (not only as translator or in a similar name)."""
    wanted = text_key(author.name)
    return any(text_key(name) == wanted for name in edition.authors)


def is_watched(book: Book) -> bool:
    """A monitored series or author covers this book (in its language).

    Needs ``series_links.series`` and ``author_links.author`` loaded. Says nothing about the
    release date: the calendar uses it to mark what monitoring takes care of.
    """
    for link in book.series_links:
        series = link.series
        if (
            series.monitored
            and series.language is book.language
            and link.position is not None
            and not is_omnibus_position(link.position)
        ):
            return True
    return any(
        link.author.monitored and link.author.monitor_language is book.language
        for link in book.author_links
    )


async def _ever_wished(session: AsyncSession, book_id: int) -> bool:
    found = await session.scalar(select(Wish.id).where(Wish.book_id == book_id).limit(1))
    return found is not None


async def _wanted(session: AsyncSession, book: Book) -> bool:
    if any(is_omnibus_position(link.position) for link in book.series_links):
        return False
    if await owned_item(session, book.id) is not None:
        return False
    if await owned_elsewhere(session, [book]) or await was_deleted(session, book.id):
        return False
    return not await _ever_wished(session, book.id)


async def find_new_books(session: AsyncSession, *, today: date) -> list[NewBook]:
    """Books of monitored series and authors that should be wished now, each book once.

    Series come first, so a volume that is new through its series and through its author
    joins the series.
    """
    found: dict[int, NewBook] = {}
    series_rows = await session.scalars(
        select(Series)
        .where(Series.monitored.is_(True))
        .options(
            selectinload(Series.book_links)
            .selectinload(SeriesBook.book)
            .selectinload(Book.series_links)
        )
        .order_by(Series.id)
    )
    for series in series_rows:
        for link in series.book_links:
            book = link.book
            if (
                book.id in found
                or link.position is None
                or book.language is not series.language
                or not is_new(book.release_date, series.monitored_since, today)
            ):
                continue
            if await _wanted(session, book):
                found[book.id] = NewBook(
                    book=book,
                    series=series,
                    reason=f"neuer Band von „{series.name}“",
                    profile_id=series.monitor_profile_id,
                )

    author_rows = await session.scalars(
        select(Author)
        .where(Author.monitored.is_(True), Author.monitor_language.is_not(None))
        .options(
            selectinload(Author.book_links)
            .selectinload(BookAuthor.book)
            .selectinload(Book.series_links)
        )
        .order_by(Author.id)
    )
    for author in author_rows:
        for book in _by_release(link.book for link in author.book_links):
            if (
                book.id in found
                or book.language is not author.monitor_language
                or not is_new(book.release_date, author.monitored_since, today)
            ):
                continue
            if await _wanted(session, book):
                found[book.id] = NewBook(
                    book=book,
                    series=None,
                    reason=f"neues Buch von {author.name}",
                    profile_id=author.monitor_profile_id,
                )
    return list(found.values())


def _by_release(books: Iterable[Book]) -> list[Book]:
    return sorted(books, key=lambda book: (book.release_date or date.min, book.id))


async def wish_new_books(session: AsyncSession, *, today: date) -> list[Wish]:
    """Wish every book ``find_new_books`` returns. Flushes, does not commit.

    Returns the book wishes to search for.
    """
    wishes: list[Wish] = []
    for new in await find_new_books(session, today=today):
        parent = (
            await searchable_series_wish(session, new.series.id) if new.series is not None else None
        )
        if parent is not None:
            wish = await add_volume_to_series_wish(session, parent, new.book, reason=new.reason)
        else:
            wish = await wish_book(session, new.book, profile_id=new.profile_id, reason=new.reason)
        wishes.append(wish)
    return wishes
