"""Monitoring of series and authors: which books count as new and how they are wished."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition, add_series
from audioarr.core.monitoring import (
    find_new_books,
    is_new,
    names_author,
    set_author_monitoring,
    set_series_monitoring,
    wish_new_books,
)
from audioarr.core.types import Language
from audioarr.core.wishes import ProfileNotFoundError, cancel_wish, wish_book, wish_series
from audioarr.db.models import (
    Author,
    Book,
    HistoryEvent,
    LibraryItem,
    QualityProfile,
    Series,
    Wish,
    WishStatus,
)
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import RAD_1, RAD_2, RAD_3, RAD_BOX, edition, rad_der_zeit, rad_der_zeit_series

SINCE = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
TODAY = date(2026, 11, 18)


def released(metadata: EditionMetadata, day: date) -> EditionMetadata:
    return metadata.model_copy(update={"release_date": day})


RAD_4 = rad_der_zeit("4", "Der Schatten erhebt sich", "B0RAD00004")
RAD_5 = rad_der_zeit("5", "Die Feuer des Himmels", "B0RAD00005")


async def _series(session: AsyncSession, *volumes: EditionMetadata) -> Series:
    series = await add_series(session, rad_der_zeit_series(*volumes))
    await set_series_monitoring(session, series, monitored=True, now=SINCE)
    return series


async def _titles(session: AsyncSession) -> list[str]:
    return [new.book.title for new in await find_new_books(session, today=TODAY)]


def test_new_means_released_between_start_and_today() -> None:
    assert is_new(date(2026, 11, 1), SINCE, TODAY)
    assert is_new(TODAY, SINCE, TODAY)
    assert not is_new(date(2026, 10, 31), SINCE, TODAY)  # before monitoring started
    assert not is_new(date(2026, 11, 19), SINCE, TODAY)  # announced, not out yet
    assert not is_new(None, SINCE, TODAY)
    assert not is_new(TODAY, None, TODAY)


async def test_switching_series_monitoring_on_and_off(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series())
    profile = QualityProfile(name="Hörspiel")
    session.add(profile)
    await session.flush()

    await set_series_monitoring(
        session, series, monitored=True, profile_id=profile.id, by="alex", now=SINCE
    )
    later = datetime(2026, 11, 5, tzinfo=UTC)
    await set_series_monitoring(session, series, monitored=True, profile_id=profile.id, now=later)

    assert series.monitored is True
    assert series.monitored_since == SINCE  # switching it on again keeps the start
    assert series.monitor_profile_id == profile.id

    await set_series_monitoring(
        session, series, monitored=False, profile_id=profile.id, by="alex", now=later
    )
    await session.commit()

    assert series.monitored is False
    assert series.monitored_since is None
    assert series.monitor_profile_id == profile.id  # kept for the next time
    events = list(
        await session.scalars(
            select(HistoryEvent.event_type)
            .where(HistoryEvent.series_id == series.id)
            .order_by(HistoryEvent.id)
        )
    )
    assert events == ["series.monitored", "series.unmonitored"]


async def test_monitoring_with_an_unknown_profile_is_refused(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series())

    with pytest.raises(ProfileNotFoundError):
        await set_series_monitoring(session, series, monitored=True, profile_id=999, now=SINCE)


async def test_an_author_needs_a_language_to_be_monitored(session: AsyncSession) -> None:
    await add_edition(session, RAD_1)
    author = await session.scalar(select(Author).where(Author.name == "Robert Jordan"))
    assert author is not None

    with pytest.raises(ValueError, match="language"):
        await set_author_monitoring(session, author, monitored=True, now=SINCE)

    await set_author_monitoring(session, author, monitored=True, language=Language.DE, now=SINCE)
    author.works_checked_at = SINCE
    await set_author_monitoring(session, author, monitored=True, language=Language.EN, now=SINCE)

    assert (author.monitored, author.monitor_language) == (True, Language.EN)
    assert author.works_checked_at is None  # the other language has to be fetched first

    await set_author_monitoring(session, author, monitored=False, now=SINCE)
    assert (author.monitored, author.monitored_since) == (False, None)
    assert author.monitor_language is Language.EN  # kept for the next time


async def test_only_volumes_released_since_the_start_are_new(session: AsyncSession) -> None:
    await _series(
        session,
        released(RAD_1, date(2020, 1, 1)),
        released(RAD_2, date(2026, 10, 31)),
        released(RAD_3, date(2026, 11, 1)),
        released(RAD_4, TODAY),
        released(RAD_5, date(2027, 1, 15)),  # announced
    )

    assert await _titles(session) == ["Die Hoffnung des Drachen", "Der Schatten erhebt sich"]


async def test_owned_wished_omnibus_and_unpositioned_volumes_are_not_new(
    session: AsyncSession,
) -> None:
    day = date(2026, 11, 10)
    no_position = rad_der_zeit("", "Die Welt des Rads", "B0RADWORLD").model_copy(
        update={"series": [RAD_1.series[0].model_copy(update={"position": None})]}
    )
    await _series(
        session,
        released(RAD_1, day),
        released(RAD_2, day),
        released(RAD_3, day),
        released(RAD_4, day),
        released(RAD_BOX, day),
        released(no_position, day),
    )
    books = {book.title: book for book in await session.scalars(select(Book))}
    session.add(
        LibraryItem(path="Robert Jordan/Das Rad der Zeit/01", book_id=books["Drohende Schatten"].id)
    )
    await wish_book(session, books["Die Jagd beginnt"])
    cancelled = await wish_book(session, books["Die Hoffnung des Drachen"])
    await cancel_wish(session, cancelled)  # a person decided against it
    await session.flush()

    assert await _titles(session) == ["Der Schatten erhebt sich"]


async def test_an_unmonitored_series_wishes_nothing(session: AsyncSession) -> None:
    series = await _series(session, released(RAD_4, TODAY))
    await set_series_monitoring(session, series, monitored=False, now=SINCE)

    assert await _titles(session) == []


async def test_new_volume_gets_a_wish_with_the_monitoring_profile(session: AsyncSession) -> None:
    profile = QualityProfile(name="Ungekürzt")
    session.add(profile)
    await session.flush()
    series = await add_series(session, rad_der_zeit_series(released(RAD_4, TODAY)))
    await set_series_monitoring(session, series, monitored=True, profile_id=profile.id, now=SINCE)

    (wish,) = await wish_new_books(session, today=TODAY)
    await session.commit()

    assert wish.parent_id is None
    assert wish.quality_profile_id == profile.id
    assert wish.requested_by is None
    event = await session.scalar(select(HistoryEvent).where(HistoryEvent.wish_id == wish.id))
    assert event is not None
    assert event.actor == "system"
    assert "neuer Band von „Das Rad der Zeit“" in (event.message or "")
    # Nothing is wished twice.
    assert await wish_new_books(session, today=TODAY) == []


async def test_new_volume_joins_the_open_series_wish(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2))
    result = await wish_series(session, series, requested_by="alex")
    await session.flush()
    await set_series_monitoring(session, series, monitored=True, now=SINCE)
    await add_series(session, rad_der_zeit_series(RAD_1, RAD_2, released(RAD_3, TODAY)))

    (wish,) = await wish_new_books(session, today=TODAY)
    await session.commit()

    assert wish.parent_id == result.wish.id
    assert wish.requested_by == "alex"
    children = list(await session.scalars(select(Wish).where(Wish.parent_id == result.wish.id)))
    assert len(children) == 3


async def test_a_finished_series_wish_is_not_reopened(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1))
    result = await wish_series(session, series)
    result.wish.status = WishStatus.FULFILLED
    await set_series_monitoring(session, series, monitored=True, now=SINCE)
    await add_series(session, rad_der_zeit_series(RAD_1, released(RAD_2, TODAY)))

    (wish,) = await wish_new_books(session, today=TODAY)

    assert wish.parent_id is None
    assert result.wish.status is WishStatus.FULFILLED


async def test_new_books_of_a_monitored_author_in_its_language(session: AsyncSession) -> None:
    fitzek = ("Sebastian Fitzek",)
    new_book = released(edition("B0FITZ0001", "Der Nachtwandler", authors=fitzek), TODAY)
    old_book = released(
        edition("B0FITZ0002", "Das Joshua-Profil", authors=fitzek), date(2015, 1, 1)
    )
    english = released(
        edition("B0FITZ0003", "The Package", authors=fitzek, language=Language.EN), TODAY
    )
    announced = released(edition("B0FITZ0004", "Der Erbe", authors=fitzek), date(2027, 3, 1))
    for metadata in (new_book, old_book, english, announced):
        await add_edition(session, metadata)
    author = await session.scalar(select(Author).where(Author.name == "Sebastian Fitzek"))
    assert author is not None
    await set_author_monitoring(session, author, monitored=True, language=Language.DE, now=SINCE)

    found = await find_new_books(session, today=TODAY)

    assert [new.book.title for new in found] == ["Der Nachtwandler"]
    assert found[0].series is None
    assert found[0].reason == "neues Buch von Sebastian Fitzek"


async def test_a_volume_new_through_series_and_author_is_wished_once(
    session: AsyncSession,
) -> None:
    series = await _series(session, released(RAD_4, TODAY))
    author = await session.get(Author, series.author_id)
    assert author is not None
    await set_author_monitoring(session, author, monitored=True, language=Language.DE, now=SINCE)

    found = await find_new_books(session, today=TODAY)

    assert [(new.book.title, new.series is not None) for new in found] == [
        ("Der Schatten erhebt sich", True)
    ]


def test_an_edition_names_its_author_exactly() -> None:
    author = Author(name="Sebastian Fitzek")

    assert names_author(edition("B0X0000001", "A", authors=("sebastian  fitzek",)), author)
    assert not names_author(edition("B0X0000002", "B", authors=("Sebastian Fitzeks",)), author)
