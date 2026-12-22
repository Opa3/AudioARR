"""Announced books: who waits for which release day (``core/release_days.py``)."""

from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition
from audioarr.core.release_days import awaited_editions, awaited_series, days_until_release
from audioarr.core.types import Language
from audioarr.core.wishes import wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import Book, Series, User, WatchlistItem, WishStatus
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import EYE, RAD_1, RAD_2, RAD_2_ABRIDGED, RAD_3, STANDALONE

TODAY = date(2027, 3, 1)


def _in(metadata: EditionMetadata, days: int) -> EditionMetadata:
    return metadata.model_copy(update={"release_date": TODAY + timedelta(days=days)})


async def _book(session: AsyncSession, metadata: EditionMetadata) -> Book:
    edition = await add_edition(session, metadata, today=TODAY)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    return book


def test_days_until_release() -> None:
    def book(day: date | None) -> Book:
        return Book(title="x", language=Language.DE, release_date=day)

    assert days_until_release(book(TODAY + timedelta(days=11)), TODAY) == 11
    assert days_until_release(book(TODAY), TODAY) is None
    assert days_until_release(book(TODAY - timedelta(days=1)), TODAY) is None
    assert days_until_release(book(None), TODAY) is None
    assert days_until_release(None, TODAY) is None


async def test_wished_and_watched_announced_books_are_awaited(session: AsyncSession) -> None:
    later = await _book(session, _in(RAD_3, 40))
    sooner = await _book(session, _in(EYE, 5))
    watched = await _book(session, _in(STANDALONE, 20))
    await _book(session, _in(RAD_1, 30))  # announced, nobody waits for it
    await wish_book(session, later)
    await wish_book(session, sooner, requested_by="anna", needs_approval=True)
    user = User(login="anna", role="user")
    session.add(user)
    await session.flush()
    session.add(WatchlistItem(user_id=user.id, book_id=watched.id))
    await session.commit()

    found = await awaited_editions(session, today=TODAY, limit=10)

    assert found == [
        ("B0EYE00001", Language.EN),
        ("B0STAND001", Language.DE),
        ("B0RAD00003", Language.DE),
    ]
    assert await awaited_editions(session, today=TODAY, limit=1) == [("B0EYE00001", Language.EN)]


async def test_books_that_are_out_or_done_are_not_awaited(session: AsyncSession) -> None:
    old = await _book(session, _in(RAD_1, -400))
    just_out = await _book(session, _in(RAD_2, -3))
    done = await _book(session, _in(RAD_3, 30))
    handled = await _book(session, _in(STANDALONE, 30))
    await wish_book(session, old)
    await wish_book(session, just_out)
    (await wish_book(session, done)).status = WishStatus.CANCELLED
    user = User(login="anna", role="user")
    session.add(user)
    await session.flush()
    session.add(WatchlistItem(user_id=user.id, book_id=handled.id, handled_at=utcnow()))
    await session.commit()

    # Only just out still counts: a move announced on the day itself is noticed late.
    assert await awaited_editions(session, today=TODAY, limit=10) == [("B0RAD00002", Language.DE)]


async def test_only_the_edition_that_gave_the_release_day_is_asked(session: AsyncSession) -> None:
    book = await _book(session, _in(RAD_2, 12))
    await _book(session, _in(RAD_2_ABRIDGED, 40))
    await wish_book(session, book)
    await session.commit()

    assert await awaited_editions(session, today=TODAY, limit=10) == [("B0RAD00002", Language.DE)]


async def test_a_series_with_an_awaited_volume_without_a_day_is_looked_at(
    session: AsyncSession,
) -> None:
    planned = await _book(session, RAD_3.model_copy(update={"release_date": date(2200, 1, 1)}))
    await _book(session, _in(EYE, 5))
    await session.commit()
    assert list(await session.scalars(awaited_series())) == []  # nobody waits for it

    await wish_book(session, planned)
    await session.commit()

    [series_id] = await session.scalars(awaited_series())
    series = await session.get(Series, series_id)
    assert series is not None and series.name == "Das Rad der Zeit"
