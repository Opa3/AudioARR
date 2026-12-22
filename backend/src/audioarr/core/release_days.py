"""Release days of announced books (``docs/wuensche.md``, "Angekündigte Bücher").

- A wish for a book that is not out yet is not searched: the tracker cannot have it, and every
  search counts against its limits. The wish waits, and ``search.missing`` starts its search
  on the release day.
- Publishers move release days. The catalog follows the provider for announced books
  (``core/catalog.py``); ``awaited_editions`` names the editions to ask the provider about
  again, because someone waits for their book.
- A volume that is only planned has no day yet (``types.is_undated``). Its placeholder at the
  provider never gets one: the edition that comes out is a new entry of the series. So the
  volumes of the series are asked for again (``awaited_series``).
"""

from datetime import date

from sqlalchemy import ColumnElement, Select, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import RELEASE_DAY_GRACE
from audioarr.core.types import UNKNOWN_DAY_FROM, Language
from audioarr.db.models import Book, Edition, SeriesBook, WatchlistItem, Wish, WishStatus

WAITING_MESSAGE = "Noch nicht erschienen. Die Suche startet am Erscheinungstag."
"""Status message of a wish that waits for the release day of its book."""

WAITING_STATUSES = (
    WishStatus.AWAITING_APPROVAL,
    WishStatus.PENDING,
    WishStatus.SEARCHING,
    WishStatus.NOT_FOUND,
)
"""Wishes that have no release yet: their book's release day matters."""


def days_until_release(book: Book | None, today: date) -> int | None:
    """How many days ``book`` is still away, ``None`` when it is out or has no release day."""
    if book is None or book.release_date is None or book.release_date <= today:
        return None
    return (book.release_date - today).days


def _awaited() -> ColumnElement[bool]:
    """Someone waits for the book: an open wish without a release, or a watchlist."""
    wished = select(Wish.book_id).where(
        Wish.book_id.is_not(None), Wish.status.in_(WAITING_STATUSES)
    )
    watched = select(WatchlistItem.book_id).where(WatchlistItem.handled_at.is_(None))
    return or_(Book.id.in_(wished), Book.id.in_(watched))


def awaited_series() -> Select[int]:
    """Ids of the series with a planned volume without a release day that someone waits for."""
    return (
        select(SeriesBook.series_id)
        .join(Book, Book.id == SeriesBook.book_id)
        .where(Book.release_date >= UNKNOWN_DAY_FROM, _awaited())
    )


async def awaited_editions(
    session: AsyncSession, *, today: date, limit: int
) -> list[tuple[str, Language]]:
    """ASIN and language of the editions whose release day someone waits for, soonest first.

    These are the editions that gave their book its release day, of books that are announced
    or only just out, with an open wish or on a watchlist. Books of monitored and followed
    series and of monitored authors are asked about by their own checks (``monitor.check``),
    planned volumes without a day with their series (``awaited_series``).
    """
    rows = await session.execute(
        select(Edition.asin, Book.language)
        .join(Book, Book.id == Edition.book_id)
        .where(
            Edition.asin.is_not(None),
            Book.release_date.is_not(None),
            Book.release_date >= today - RELEASE_DAY_GRACE,
            Book.release_date < UNKNOWN_DAY_FROM,
            Edition.release_date == Book.release_date,
            _awaited(),
        )
        .order_by(Book.release_date, Book.id, Edition.id)
        .limit(limit)
    )
    return [(asin, language) for asin, language in rows if asin]
