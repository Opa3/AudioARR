"""A series of the catalog compared with Hardcover: missing numbers filled in, nothing else."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_series
from audioarr.core.hardcover import check_series, same_series
from audioarr.db.models import Book, HistoryEvent, SeriesBook
from audioarr.integrations.metadata.hardcover import HardcoverBook, HardcoverPosition

from ..fakes import (
    RAD_1,
    RAD_2,
    RAD_3,
    RAD_BOX,
    FakeHardcover,
    rad_der_zeit,
    rad_der_zeit_series,
)


def hit(
    asin: str,
    position: str | None,
    *,
    series: str = "Das Rad der Zeit",
    series_id: int = 77,
    book_id: int | None = None,
    compilation: bool = False,
) -> HardcoverPosition:
    return HardcoverPosition(
        asins=(asin,),
        book_id=book_id or int(asin[-2:]) + 1000,
        book_title=asin,
        series_id=series_id,
        series_name=series,
        position=position,
        compilation=compilation,
    )


UNNUMBERED_3 = rad_der_zeit("", "Die Hoffnung des Drachen", "B0RAD00003")


async def _positions(session: AsyncSession) -> dict[str, str | None]:
    rows = await session.execute(
        select(Book.title, SeriesBook.position).join(SeriesBook, SeriesBook.book_id == Book.id)
    )
    return {row.title: row.position for row in rows}


async def test_a_missing_number_is_filled_in(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2, UNNUMBERED_3, RAD_BOX))
    source = FakeHardcover(
        [hit("B0RAD00001", "1"), hit("B0RAD00002", "2"), hit("B0RAD00003", "3")],
        [
            HardcoverBook(book_id=1, title="Drohende Schatten", position="1"),
            HardcoverBook(book_id=2, title="Die Jagd beginnt", position="2"),
            HardcoverBook(book_id=3, title="Die Hoffnung des Drachen", position="3"),
            HardcoverBook(
                book_id=4, title="Der Wiedergeborene Drache", position="4", release_year=1993
            ),
        ],
    )

    result = await check_series(session, series.id, source)

    assert (result.hardcover_id, result.hardcover_name) == (77, "Das Rad der Zeit")
    assert [(item.title, item.position) for item in result.filled] == [
        ("Die Hoffnung des Drachen", "3")
    ]
    assert result.different == []
    assert [(item.position, item.title, item.release_year) for item in result.missing] == [
        ("4", "Der Wiedergeborene Drache", 1993)
    ]
    positions = await _positions(session)
    assert positions["Die Hoffnung des Drachen"] == "3"
    assert series.hardcover_id == "77"
    # The omnibus edition is not asked for.
    [(asins, _)] = source.asked
    assert asins == ["B0RAD00001", "B0RAD00002", "B0RAD00003"]
    event = await session.scalar(select(HistoryEvent))
    assert event is not None
    assert (
        event.message == "Bandnummern von Hardcover übernommen: Band 3 „Die Hoffnung des Drachen“"
    )


async def test_numbers_of_the_catalog_stay_and_differences_are_reported(
    session: AsyncSession,
) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2, RAD_3))
    source = FakeHardcover([hit("B0RAD00001", "1"), hit("B0RAD00002", "2.5")])

    result = await check_series(session, series.id, source, works=False)

    assert result.filled == []
    assert [(item.title, item.ours, item.theirs) for item in result.different] == [
        ("Die Jagd beginnt", "2", "2.5")
    ]
    assert (await _positions(session))["Die Jagd beginnt"] == "2"
    assert source.series_asked == []


async def test_another_series_or_a_compilation_or_two_numbers_change_nothing(
    session: AsyncSession,
) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, UNNUMBERED_3))
    source = FakeHardcover(
        [
            # German editions filed under the English original: left alone.
            hit("B0RAD00003", "2", series="The Wheel of Time", series_id=5),
            hit("B0RAD00001", "1-3", compilation=True),
        ]
    )

    result = await check_series(session, series.id, source)

    assert result.hardcover_id is None
    assert (await _positions(session))["Die Hoffnung des Drachen"] is None

    unclear = FakeHardcover(
        [hit("B0RAD00003", "3"), hit("B0RAD00003", "4", book_id=2000), hit("B0RAD00001", "1")]
    )
    result = await check_series(session, series.id, unclear, works=False)
    assert result.hardcover_id == 77 and result.filled == []


async def test_a_volume_fixed_by_hand_keeps_its_empty_number(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, UNNUMBERED_3))
    link = await session.scalar(
        select(SeriesBook).join(Book).where(Book.title == "Die Hoffnung des Drachen")
    )
    assert link is not None
    link.position_locked = True
    source = FakeHardcover([hit("B0RAD00001", "1"), hit("B0RAD00003", "3")])

    result = await check_series(session, series.id, source, works=False)

    assert result.filled == []
    assert (await _positions(session))["Die Hoffnung des Drachen"] is None


async def test_an_unknown_series_asks_nothing(session: AsyncSession) -> None:
    source = FakeHardcover([])
    result = await check_series(session, 999, source)
    assert result.hardcover_id is None and source.asked == []


def test_series_names_are_compared_by_their_words() -> None:
    assert same_series("Das Rad der Zeit", "Rad der Zeit")
    assert same_series("Das Rad der Zeit (Hörbuch)", "Das Rad der Zeit") is False
    assert same_series("The Wheel of Time", "Das Rad der Zeit") is False
