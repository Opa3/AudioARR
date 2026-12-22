"""Gaps in the series of the library: holes, boxes, announced volumes (core/library/gaps.py)."""

from datetime import date, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition, add_series
from audioarr.core.library.gaps import GapSeries, OwnedAs, VolumeState, library_gaps
from audioarr.core.types import Language
from audioarr.core.wishes import wish_book, wish_series
from audioarr.db.base import utcnow
from audioarr.db.models import Book, Edition, LibraryItem, Series, SeriesBook
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import EYE, RAD_1, RAD_2, RAD_3, RAD_BOX, rad_der_zeit, rad_der_zeit_series

TODAY = date(2026, 11, 22)
RAD_4 = rad_der_zeit("4", "Der Schatten erhebt sich", "B0RAD00004")
RAD_5 = rad_der_zeit("5", "Das Feuer des Himmels", "B0RAD00005")
RAD_NOVELLA = rad_der_zeit("0.5", "Der neue Frühling", "B0RAD000V5")


async def _series(session: AsyncSession, *volumes: EditionMetadata) -> Series:
    series = await add_series(session, rad_der_zeit_series(*volumes))
    series.volumes_checked_at = utcnow()
    await session.flush()
    return series


async def _own(session: AsyncSession, *asins: str) -> None:
    for asin in asins:
        found = await session.scalar(select(Edition).where(Edition.asin == asin))
        assert found is not None
        session.add(LibraryItem(book_id=found.book_id, edition_id=found.id, path=f"x/{asin}"))
    await session.flush()


async def _book(session: AsyncSession, asin: str) -> Book:
    found = await session.scalar(select(Edition).where(Edition.asin == asin))
    assert found is not None
    book = await session.get(Book, found.book_id)
    assert book is not None
    return book


async def _only(session: AsyncSession, language: Language | None = None) -> GapSeries:
    found = await library_gaps(session, today=TODAY, language=language)
    [series] = found.series
    return series


def _states(series: GapSeries) -> dict[str | None, str]:
    return {volume.position: volume.state.value for volume in series.volumes}


async def test_a_hole_is_told_apart_from_the_series_going_on(session: AsyncSession) -> None:
    await _series(session, RAD_1, RAD_2, RAD_3, RAD_4, RAD_5)
    await _own(session, "B0RAD00001", "B0RAD00003")

    series = await _only(session)

    assert _states(series) == {
        "1": "owned",
        "2": "missing",
        "3": "owned",
        "4": "missing",
        "5": "missing",
    }
    assert [(v.position, v.hole) for v in series.volumes if v.requestable] == [
        ("2", True),
        ("4", False),
        ("5", False),
    ]
    assert (series.total, series.owned, series.wished, series.missing, series.holes) == (
        5,
        2,
        0,
        3,
        1,
    )
    assert series.author == "Robert Jordan"
    # Covers and links need the edition of what is not there; owned volumes need none.
    editions = {v.position: v.edition.provider_id if v.edition else None for v in series.volumes}
    assert editions == {
        "1": None,
        "2": "B0RAD00002",
        "3": None,
        "4": "B0RAD00004",
        "5": "B0RAD00005",
    }


async def test_a_volume_before_the_first_owned_one_is_a_hole_too(session: AsyncSession) -> None:
    await _series(session, RAD_NOVELLA, RAD_1, RAD_2)
    await _own(session, "B0RAD00002")

    series = await _only(session)

    assert [(v.position, v.hole) for v in series.volumes if v.requestable] == [
        ("0.5", True),
        ("1", True),
    ]


async def test_an_owned_omnibus_covers_its_volumes(session: AsyncSession) -> None:
    """Audible lists the box "1-3" next to volumes 1, 2 and 3: with the box in the library
    only volume 4 is missing."""
    series_row = await _series(session, RAD_1, RAD_2, RAD_3, RAD_BOX, RAD_4)
    await _own(session, "B0RADBOX13")

    series = await _only(session)

    by_position = {volume.position: volume for volume in series.volumes}
    for position in ("1", "2", "3"):
        assert by_position[position].state is VolumeState.OWNED
        assert by_position[position].owned_as is OwnedAs.OMNIBUS
        assert not by_position[position].requestable
    assert by_position["1-3"].omnibus and by_position["1-3"].state is VolumeState.OWNED
    assert (by_position["4"].requestable, by_position["4"].hole) == (True, False)
    # The box is not counted next to the three volumes it holds.
    assert (series.total, series.owned, series.missing, series.holes) == (4, 3, 1, 0)

    # A series wish knows nothing about boxes: these volumes are left out by their ASIN.
    assert sorted(series.skip_asins) == ["B0RAD00001", "B0RAD00002", "B0RAD00003"]
    skip = {(await _book(session, asin)).id for asin in series.skip_asins}
    result = await wish_series(session, series_row, skip_book_ids=skip)
    assert [wish.book_id for wish in result.created] == [by_position["4"].book_id]


async def test_an_omnibus_that_is_not_owned_is_no_gap(session: AsyncSession) -> None:
    await _series(session, RAD_1, RAD_2, RAD_BOX)
    await _own(session, "B0RAD00001")

    series = await _only(session)

    box = next(volume for volume in series.volumes if volume.omnibus)
    assert (box.state, box.requestable, box.hole) == (VolumeState.MISSING, False, False)
    assert (series.total, series.owned, series.missing) == (2, 1, 1)


async def test_an_owned_omnibus_alone_counts_as_a_volume(session: AsyncSession) -> None:
    """Audible lists only the box and volume 4: the box stands for itself in "1 of 2"."""
    await _series(session, RAD_BOX, RAD_4)
    await _own(session, "B0RADBOX13")

    series = await _only(session)

    assert (series.total, series.owned, series.missing, series.holes) == (2, 1, 1, 0)


async def test_wished_volumes_are_on_their_way_not_missing(session: AsyncSession) -> None:
    await _series(session, RAD_1, RAD_2, RAD_3)
    await _own(session, "B0RAD00001")
    wish = await wish_book(session, await _book(session, "B0RAD00002"))

    series = await _only(session)

    second = next(volume for volume in series.volumes if volume.position == "2")
    assert (second.state, second.wish_id, second.requestable) == (
        VolumeState.WISHED,
        wish.id,
        False,
    )
    assert (series.owned, series.wished, series.missing) == (1, 1, 1)
    assert series.wish is None


async def test_a_series_with_everything_requested_stays_listed(session: AsyncSession) -> None:
    """After the one click the series does not vanish: its volumes are on their way."""
    series_row = await _series(session, RAD_1, RAD_2, RAD_3)
    await _own(session, "B0RAD00001")
    result = await wish_series(session, series_row)

    series = await _only(session)

    assert (series.missing, series.wished) == (0, 2)
    assert series.wish is not None and series.wish.id == result.wish.id


async def test_complete_series_and_series_without_a_volume_are_left_out(
    session: AsyncSession,
) -> None:
    await _series(session, RAD_1, RAD_2)
    await add_edition(session, EYE)  # a series nobody owns a volume of
    await _own(session, "B0RAD00001", "B0RAD00002")

    found = await library_gaps(session, today=TODAY)

    assert found.series == []


async def test_announced_volumes_are_marked(session: AsyncSession) -> None:
    soon = RAD_3.model_copy(update={"release_date": TODAY + timedelta(days=30)})
    out = RAD_2.model_copy(update={"release_date": TODAY - timedelta(days=30)})
    await _series(session, RAD_1, out, soon)
    await _own(session, "B0RAD00001")

    series = await _only(session)

    assert [(v.position, v.announced, v.release_date) for v in series.volumes] == [
        ("1", False, None),
        ("2", False, TODAY - timedelta(days=30)),
        ("3", True, TODAY + timedelta(days=30)),
    ]
    # Announced volumes can be asked for; the wish waits for the release day.
    assert series.missing == 2


async def test_volumes_without_a_number_are_not_part_of_the_one_click(
    session: AsyncSession,
) -> None:
    await _series(session, RAD_1, RAD_2)
    extra = await add_edition(session, rad_der_zeit("9", "Die Welt des Rads", "B0RADWORLD"))
    await _own(session, "B0RAD00001")
    await session.execute(
        update(SeriesBook)
        .where(SeriesBook.book_id == extra.book_id)
        .values(position=None, position_sort=None)
    )
    session.expire_all()

    series = await _only(session)

    unnumbered = next(volume for volume in series.volumes if volume.position is None)
    assert (unnumbered.state, unnumbered.requestable, unnumbered.hole) == (
        VolumeState.MISSING,
        False,
        False,
    )
    assert (series.total, series.missing) == (3, 1)


async def test_language_filter_and_unchecked_series(session: AsyncSession) -> None:
    await _series(session, RAD_1, RAD_2)
    await add_edition(session, EYE)
    await _own(session, "B0RAD00001", "B0EYE00001")

    everything = await library_gaps(session, today=TODAY)
    english = await library_gaps(session, today=TODAY, language=Language.EN)

    assert [series.name for series in everything.series] == ["Das Rad der Zeit"]
    assert english.series == []
    # "The Wheel of Time" has a volume in the library, but its volumes were never fetched:
    # what it misses is not known yet. The count does not depend on the language filter.
    assert (everything.unchecked, english.unchecked) == (1, 1)
