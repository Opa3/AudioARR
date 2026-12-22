from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import (
    UnsupportedLanguageError,
    add_edition,
    add_series,
    is_omnibus_position,
    known_books,
    page_asin,
    position_sort,
    rank_editions,
)
from audioarr.core.types import EditionKind, Language
from audioarr.db.models import (
    Author,
    Book,
    Edition,
    HistoryEvent,
    QualityProfile,
    Series,
    SeriesBook,
)
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import (
    EYE,
    FOREIGN,
    RAD_1,
    RAD_2,
    RAD_2_ABRIDGED,
    RAD_3,
    RAD_BOX,
    STANDALONE,
    WOT_DE,
    edition,
    rad_der_zeit_series,
)


async def _count(session: AsyncSession, model: type[object]) -> int:
    return (await session.scalar(select(func.count()).select_from(model))) or 0


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        ("1", 1.0),
        ("1.5", 1.5),
        ("2,5", 2.5),
        ("1-3", 1.0),
        ("Band 4", 4.0),
        ("", None),
        (None, None),
    ],
)
def test_position_sort(position: str | None, expected: float | None) -> None:
    assert position_sort(position) == expected


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        ("1-3", True),
        ("1 \u2013 3", True),
        ("1,2", True),
        ("1", False),
        ("1.5", False),
        (None, False),
    ],
)
def test_omnibus_positions(position: str | None, expected: bool) -> None:
    assert is_omnibus_position(position) is expected


async def test_edition_brings_book_author_and_series(session: AsyncSession) -> None:
    created = await add_edition(session, RAD_1)
    await session.commit()

    book = await session.scalar(
        select(Book)
        .where(Book.id == created.book_id)
        .options(
            selectinload(Book.series_links).selectinload(SeriesBook.series),
            selectinload(Book.author_links),
        )
    )
    assert book is not None
    assert book.title == "Drohende Schatten"
    assert book.language is Language.DE
    [link] = book.series_links
    assert (link.series.name, link.position, link.position_sort, link.is_primary) == (
        "Das Rad der Zeit",
        "1",
        1.0,
        True,
    )
    assert link.series.audible_id == WOT_DE
    assert created.narrators == ["Helmut Krauss"]
    assert created.metadata_source == "audible"


async def test_adding_the_same_edition_twice_changes_nothing(session: AsyncSession) -> None:
    first = await add_edition(session, RAD_1)
    second = await add_edition(session, RAD_1)
    await session.commit()

    assert first.id == second.id
    assert await _count(session, Book) == 1
    assert await _count(session, Edition) == 1
    assert await _count(session, Author) == 1
    assert await _count(session, Series) == 1
    assert await _count(session, SeriesBook) == 1


async def test_same_volume_in_another_edition_is_the_same_book(session: AsyncSession) -> None:
    unabridged = await add_edition(session, RAD_2)
    abridged = await add_edition(session, RAD_2_ABRIDGED)
    await session.commit()

    assert unabridged.book_id == abridged.book_id
    assert abridged.abridged is True
    assert await _count(session, Book) == 1


async def test_audio_drama_of_a_standalone_is_the_same_book(session: AsyncSession) -> None:
    reading = await add_edition(session, STANDALONE)
    drama = await add_edition(
        session,
        edition(
            "B0STAND002",
            "Ein  Einzelband",
            authors=("Anna Autorin",),
            kind=EditionKind.AUDIO_DRAMA,
        ),
    )
    await session.commit()

    assert reading.book_id == drama.book_id
    assert drama.kind is EditionKind.AUDIO_DRAMA


async def test_languages_are_kept_apart(session: AsyncSession) -> None:
    german = await add_edition(session, RAD_1)
    english = await add_edition(session, EYE)
    await session.commit()

    assert german.book_id != english.book_id
    series = (await session.scalars(select(Series).order_by(Series.language))).all()
    assert [(row.name, row.language) for row in series] == [
        ("Das Rad der Zeit", Language.DE),
        ("The Wheel of Time", Language.EN),
    ]
    # Same author row for both languages.
    assert await _count(session, Author) == 1


async def test_other_languages_are_refused(session: AsyncSession) -> None:
    with pytest.raises(UnsupportedLanguageError, match="Un libro"):
        await add_edition(session, FOREIGN)


async def test_primary_series_does_not_change_later(session: AsyncSession) -> None:
    first = await add_edition(
        session,
        edition(
            "B0MULTI001",
            "Kinder des Nebels",
            authors=("Brandon Sanderson",),
            series=(("Die Nebelgeborenen", "1", "B0MISTDE01"), ("Die Kosmeer", None, "B0COSMDE1")),
        ),
    )
    await session.commit()
    again = await add_edition(
        session,
        edition(
            "B0MULTI001",
            "Kinder des Nebels",
            authors=("Brandon Sanderson",),
            series=(("Die Kosmeer", "5", "B0COSMDE1"), ("Die Nebelgeborenen", "1", "B0MISTDE01")),
        ),
    )
    await session.commit()

    links = (
        await session.scalars(
            select(SeriesBook)
            .where(SeriesBook.book_id == again.book_id)
            .options(selectinload(SeriesBook.series))
        )
    ).all()
    assert first.book_id == again.book_id
    by_name = {link.series.name: link for link in links}
    assert by_name["Die Nebelgeborenen"].is_primary
    assert not by_name["Die Kosmeer"].is_primary
    assert by_name["Die Kosmeer"].position == "5"


async def test_series_brings_all_volumes(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series())
    await session.commit()

    links = (
        await session.scalars(
            select(SeriesBook)
            .where(SeriesBook.series_id == series.id)
            .order_by(SeriesBook.position_sort, SeriesBook.position)
        )
    ).all()
    assert [link.position for link in links] == ["1", "1-3", "2", "3"]
    assert series.audible_id == WOT_DE


async def test_series_skips_volumes_in_another_language(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, EYE))
    await session.commit()

    assert await _count(session, Book) == 1
    assert series.language is Language.DE


def test_rank_editions_prefers_unabridged_and_the_profile_kind() -> None:
    reading = Edition(title="a", language=Language.DE, abridged=False, kind=EditionKind.READING)
    short = Edition(title="b", language=Language.DE, abridged=True, kind=EditionKind.READING)
    drama = Edition(title="c", language=Language.DE, abridged=False, kind=EditionKind.AUDIO_DRAMA)

    assert rank_editions([short, drama, reading]) == [drama, reading, short]
    drama_profile = QualityProfile(
        name="h", preferred_kind=EditionKind.AUDIO_DRAMA, prefer_unabridged=True
    )
    assert rank_editions([short, reading, drama], drama_profile)[0] is drama
    no_preference = QualityProfile(name="x", prefer_unabridged=False)
    assert rank_editions([short, reading], no_preference)[0] is short


def test_the_book_page_shows_the_pinned_edition_else_the_best() -> None:
    reading = Edition(
        title="a", asin="B0RAD00002", language=Language.DE, abridged=False, kind=EditionKind.READING
    )
    short = Edition(
        title="b", asin="B0RAD0002K", language=Language.DE, abridged=True, kind=EditionKind.READING
    )
    no_asin = Edition(title="c", language=Language.DE, abridged=False, kind=EditionKind.AUDIO_DRAMA)

    assert page_asin([short, reading]) == "B0RAD00002"
    assert page_asin([short, reading], short) == "B0RAD0002K"
    # The best edition without an ASIN has no book page: the next one has.
    assert page_asin([short, no_asin]) == "B0RAD0002K"
    assert page_asin([no_asin], no_asin) is None
    assert page_asin([]) is None


async def test_omnibus_is_a_book_of_its_own(session: AsyncSession) -> None:
    single = await add_edition(session, RAD_1)
    box = await add_edition(session, RAD_BOX)
    await session.commit()

    assert single.book_id != box.book_id


# --- known_books: which book an edition belongs to, without saving anything ------------------

OTHER_PRODUCTIONS = [
    # Known by its ASIN.
    RAD_2,
    # Another production of a known volume: same series and position.
    RAD_2_ABRIDGED,
    edition("B0RAD0002N", "Die Jagd beginnt (Neuaufnahme)", series=(("Rad", "2", WOT_DE),)),
    # The series only by name (an older listing without the ASIN of the series).
    edition("B0RAD0002A", "Die Jagd beginnt", series=(("das rad  der Zeit", "2", None),)),
    # A volume AudioARR does not know, and one without a position.
    RAD_3,
    edition("B0RAD0000X", "Die Jagd beginnt", series=(("Das Rad der Zeit", None, WOT_DE),)),
    # The same series and position in English is another book.
    edition("B0RAD0002E", "The Great Hunt", series=(("Rad", "2", WOT_DE),), language=Language.EN),
    # Standalone: same title and first author, however it is spelled.
    edition("B0STAND002", "ein  EINZELBAND", authors=("Anna Autorin", "Jemand"), narrators=()),
    # Another first author, another title, another language, or filed under a series.
    edition("B0STAND003", "Ein Einzelband", authors=("Jemand", "Anna Autorin")),
    edition("B0STAND004", "Ein anderer Einzelband", authors=("Anna Autorin",)),
    edition("B0STAND005", "Ein Einzelband", authors=("Anna Autorin",), language=Language.EN),
    edition(
        "B0STAND006", "Ein Einzelband", authors=("Anna Autorin",), series=(("Reihe", "1", None),)
    ),
    # An author AudioARR has never seen, and a language it does not manage.
    edition("B0NOBODY01", "Ein Einzelband", authors=("Niemand",)),
    FOREIGN,
]


async def test_known_books_finds_what_add_edition_would_take(session: AsyncSession) -> None:
    """Whatever ``add_edition`` files under an existing book, ``known_books`` names up front;
    whatever would become a new book, it leaves out."""
    for known in (RAD_1, RAD_2, STANDALONE):
        await add_edition(session, known)
    await session.commit()
    before = set(await session.scalars(select(Book.id)))

    found = await known_books(session, OTHER_PRODUCTIONS)

    assert await _count(session, Edition) == 3  # nothing was saved
    for candidate in OTHER_PRODUCTIONS:
        if candidate.language is None:
            assert candidate.provider_id not in found
            continue
        async with session.begin_nested() as trial:
            added = await add_edition(session, candidate)
            expected = added.book_id if added.book_id in before else None
            await trial.rollback()
        session.expire_all()
        assert found.get(candidate.provider_id) == expected, candidate.provider_id
    assert set(found) == {"B0RAD00002", "B0RAD0002K", "B0RAD0002N", "B0RAD0002A", "B0STAND002"}


async def test_known_books_with_an_empty_catalog(session: AsyncSession) -> None:
    assert await known_books(session, []) == {}
    assert await known_books(session, OTHER_PRODUCTIONS) == {}


# --- release days ----------------------------------------------------------------------------

TODAY = date(2027, 3, 1)


def _on(metadata: EditionMetadata, day: date) -> EditionMetadata:
    return metadata.model_copy(update={"release_date": day})


async def _release_day(session: AsyncSession, book_id: int) -> date | None:
    book = await session.get(Book, book_id)
    assert book is not None
    return book.release_date


async def _moves(session: AsyncSession) -> list[str]:
    events = await session.scalars(
        select(HistoryEvent).where(HistoryEvent.event_type == "book.release_moved")
    )
    return [event.message or "" for event in events]


async def test_an_announced_release_day_follows_the_provider(session: AsyncSession) -> None:
    first = await add_edition(session, _on(STANDALONE, date(2027, 3, 12)), today=TODAY)

    await add_edition(session, _on(STANDALONE, date(2027, 3, 26)), today=TODAY)
    await session.commit()

    assert await _release_day(session, first.book_id) == date(2027, 3, 26)
    assert await _moves(session) == [
        "Erscheinungstag von „Ein Einzelband“ verschoben: 12.03.2027 → 26.03.2027"
    ]

    # Asked again with the same answer: nothing moves, nothing is written.
    await add_edition(session, _on(STANDALONE, date(2027, 3, 26)), today=TODAY)
    await session.commit()
    assert len(await _moves(session)) == 1


async def test_a_release_day_that_just_passed_still_follows(session: AsyncSession) -> None:
    first = await add_edition(session, _on(STANDALONE, date(2027, 2, 25)), today=TODAY)

    await add_edition(session, _on(STANDALONE, date(2027, 3, 20)), today=TODAY)

    assert await _release_day(session, first.book_id) == date(2027, 3, 20)


async def test_the_release_day_of_a_book_that_is_out_stays(session: AsyncSession) -> None:
    first = await add_edition(session, _on(STANDALONE, date(2020, 5, 1)), today=TODAY)

    # A new issue of an old book gets a new date at the provider: the book is not new again.
    await add_edition(session, _on(STANDALONE, date(2027, 2, 20)), today=TODAY)
    await session.commit()

    assert await _release_day(session, first.book_id) == date(2020, 5, 1)
    assert await _moves(session) == []


async def test_a_release_day_corrected_by_hand_stays(session: AsyncSession) -> None:
    first = await add_edition(session, _on(STANDALONE, date(2027, 3, 12)), today=TODAY)
    book = await session.get(Book, first.book_id)
    assert book is not None
    book.release_date = date(2027, 4, 1)
    await session.flush()

    await add_edition(session, _on(STANDALONE, date(2027, 3, 26)), today=TODAY)

    assert await _release_day(session, first.book_id) == date(2027, 4, 1)


async def test_another_edition_does_not_move_the_release_day(session: AsyncSession) -> None:
    reading = await add_edition(session, _on(RAD_2, date(2027, 3, 12)), today=TODAY)
    short = await add_edition(session, _on(RAD_2_ABRIDGED, date(2027, 4, 2)), today=TODAY)
    assert short.book_id == reading.book_id

    await add_edition(session, _on(RAD_2_ABRIDGED, date(2027, 4, 9)), today=TODAY)

    assert await _release_day(session, reading.book_id) == date(2027, 3, 12)


PLACEHOLDER_DAY = date(2200, 1, 1)


def _placeholder(asin: str, title: str, position: str = "3") -> EditionMetadata:
    """A volume Audible only plans: no narrator, runtime or cover, released in 2200."""
    return edition(
        asin,
        title,
        series=(("Das Rad der Zeit", position, WOT_DE),),
        narrators=(),
        runtime_minutes=None,
    ).model_copy(update={"release_date": PLACEHOLDER_DAY, "cover_url": None})


async def test_the_edition_that_comes_out_takes_over_from_a_placeholder(
    session: AsyncSession,
) -> None:
    planned = await add_edition(
        session, _placeholder("B0HOLDER03", "The Dragon Reborn"), today=TODAY
    )
    # Long out already, and another ASIN than the placeholder: still the day of this volume.
    out = await add_edition(session, _on(RAD_3, date(2026, 12, 18)), today=TODAY)
    await session.commit()

    assert out.book_id == planned.book_id
    book = await session.get(Book, planned.book_id)
    assert book is not None
    assert (book.release_date, book.title) == (date(2026, 12, 18), "Die Hoffnung des Drachen")
    assert await _moves(session) == [
        "Erscheinungstag von „Die Hoffnung des Drachen“ steht fest: 18.12.2026"
    ]
    # Asked again, the placeholder does not bring its date back.
    await add_edition(session, _placeholder("B0HOLDER03", "The Dragon Reborn"), today=TODAY)
    assert await _release_day(session, book.id) == date(2026, 12, 18)
    editions = list(await session.scalars(select(Edition).where(Edition.book_id == book.id)))
    assert [e.asin for e in rank_editions(editions)] == ["B0RAD00003", "B0HOLDER03"]


async def test_a_title_corrected_by_hand_survives_the_placeholder(session: AsyncSession) -> None:
    planned = await add_edition(
        session, _placeholder("B0HOLDER03", "The Dragon Reborn"), today=TODAY
    )
    book = await session.get(Book, planned.book_id)
    assert book is not None
    book.title = "Rand al'Thor"
    await session.flush()

    await add_edition(session, _on(RAD_3, date(2027, 3, 20)), today=TODAY)

    assert (book.release_date, book.title) == (date(2027, 3, 20), "Rand al'Thor")
