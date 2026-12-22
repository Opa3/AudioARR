"""Author page and search for authors: the whole list of the provider, one entry per book."""

from datetime import date, timedelta

from audioarr.core.discover import author_page, find_people, one_per_book
from audioarr.core.discover.books import PEOPLE_ENTRIES
from audioarr.core.types import EditionKind, Language
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import FakeMetadata, edition

SANDERSON = ("Brandon Sanderson",)
MISTBORN = "B0MISTBORN"
STORMLIGHT = "B0STORMLIT"


def _book(
    asin: str,
    title: str,
    *,
    days: int = 0,
    series: tuple[str, str | None, str | None] | None = None,
    **options: object,
) -> EditionMetadata:
    """A book of Brandon Sanderson, released ``days`` days ago."""
    made = edition(
        asin,
        title,
        authors=SANDERSON,
        series=(series,) if series else (),
        **options,  # type: ignore[arg-type]
    )
    return made.model_copy(update={"release_date": date(2026, 1, 1) - timedelta(days=days)})


def _asins(editions: list[EditionMetadata]) -> list[str]:
    return [found.provider_id for found in editions]


# --- one_per_book ------------------------------------------------------------------------


def test_productions_of_one_book_show_once() -> None:
    new = _book("B0NEW00001", "Kinder des Nebels (Die Nebelgeborenen 1)", runtime_minutes=1500)
    old = _book("B0OLD00001", "Kinder des Nebels", runtime_minutes=1400)
    drama = _book("B0DRAMA001", "Kinder des Nebels", kind=EditionKind.AUDIO_DRAMA)
    short = _book("B0SHORT001", "Kinder des Nebels (gekürzt)", abridged=True)
    other = _book("B0OTHER001", "Elantris")

    # The longest unabridged reading stays, where the first production stood.
    assert _asins(one_per_book([short, other, drama, old, new])) == ["B0NEW00001", "B0OTHER001"]


def test_an_edition_filed_under_the_series_is_shown_first() -> None:
    plain = _book("B0PLAIN001", "Kinder des Nebels", runtime_minutes=2000)
    filed = _book("B0FILED001", "Kinder des Nebels", series=("Die Nebelgeborenen", "1", MISTBORN))

    assert _asins(one_per_book([plain, filed])) == ["B0FILED001"]


def test_volumes_and_other_titles_stay_apart() -> None:
    one = _book("B0LEGION01", "Legion", series=("Legion", "1", "B0LEGIONSE"))
    two = _book("B0LEGION02", "Legion: Skin Deep", series=("Legion", "2", "B0LEGIONSE"))
    # German volumes that share a title are still two volumes.
    first = _book("B0PART0001", "Der Weg der Könige", series=("Sturmlicht", "1", STORMLIGHT))
    second = _book("B0PART0002", "Der Weg der Könige", series=("Sturmlicht", "2", STORMLIGHT))
    # The same volume, once without its number: one book.
    again = _book("B0PART0003", "Der Weg der Könige", series=("Sturmlicht", None, STORMLIGHT))

    kept = one_per_book([one, two, first, second, again])

    assert _asins(kept) == ["B0LEGION01", "B0LEGION02", "B0PART0001", "B0PART0002"]


# --- author_page -------------------------------------------------------------------------


async def test_author_page_lists_the_whole_catalog_once_per_book() -> None:
    """235 entries at Audible, most of them in other languages: the German books come from
    all of them, not from the newest 50."""
    foreign = [
        _book(f"B0EN{index:06d}", f"Book {index}", days=index, language=Language.EN)
        for index in range(190)
    ]
    german = [_book(f"B0DE{index:06d}", f"Buch {index}", days=index * 5 + 2) for index in range(40)]
    volumes = [
        _book("B0MIST0002", "Krieger des Feuers", days=1, series=("Nebel", "2", MISTBORN)),
        _book("B0MIST0001", "Kinder des Nebels", days=3, series=("Nebel", "1", MISTBORN)),
        _book("B0MIST001A", "Kinder des Nebels", days=900, series=("Nebel", "1", MISTBORN)),
    ]
    other_author = edition("B0SOMEONE1", "Von jemand anderem", authors=("Brandon Sanderson Jr.",))
    metadata = FakeMetadata(editions=[*foreign, *german, *volumes, other_author])

    page = await author_page(metadata, "  brandon   sanderson ", Language.DE)

    assert page.name == "brandon sanderson"
    assert page.complete is True
    (series,) = page.series
    assert _asins(series.editions) == ["B0MIST0001", "B0MIST0002"]
    assert len(page.standalone) == 40
    # Newest first.
    assert _asins(page.standalone)[:2] == ["B0DE000000", "B0DE000001"]
    assert metadata.calls == ["catalog:brandon sanderson"]


async def test_author_page_says_when_the_list_was_too_long() -> None:
    metadata = FakeMetadata(
        editions=[_book(f"B0DE{index:06d}", f"Buch {index}", days=index) for index in range(1001)]
    )

    page = await author_page(metadata, "Brandon Sanderson", Language.DE)

    assert page.complete is False
    assert len(page.standalone) == 1000


# --- find_people -------------------------------------------------------------------------


async def test_people_count_what_the_author_page_shows() -> None:
    books = [_book(f"B0DE{index:06d}", f"Buch {index}", days=index) for index in range(60)]
    again = _book("B0DEAGAIN1", "Buch 3 (Neuaufnahme)", days=4000)
    english = _book("B0EN000001", "A Book", language=Language.EN)
    other = edition("B0OTHER001", "Etwas", authors=("Anna Sanderson", "Brandon Sanderson"))
    metadata = FakeMetadata(editions=[*books, again, english, other])

    people = await find_people(metadata, None, "sanderson", narrators=False, language=Language.DE)
    page = await author_page(metadata, "Brandon Sanderson", Language.DE)

    assert [(person.name, person.books, person.complete) for person in people] == [
        ("Brandon Sanderson", 61, True),
        ("Anna Sanderson", 1, True),
    ]
    assert len(page.standalone) == 61
    assert people[0].cover_url == "https://covers.test/B0DE000000.jpg"


async def test_people_of_a_list_that_is_too_long_are_not_complete() -> None:
    metadata = FakeMetadata(
        editions=[
            _book(f"B0DE{index:06d}", f"Buch {index}", days=index)
            for index in range(PEOPLE_ENTRIES + 1)
        ]
    )

    (person,) = await find_people(metadata, None, "brandon", narrators=False, language=Language.DE)

    assert person.books == PEOPLE_ENTRIES
    assert person.complete is False


async def test_narrators_still_count_their_newest_hits() -> None:
    metadata = FakeMetadata(
        editions=[
            _book("B0DE000001", "Buch 1", narrators=("Detlef Bierstedt",)),
            _book("B0DE000002", "Buch 1 (Neuaufnahme)", narrators=("Detlef Bierstedt",)),
        ]
    )

    (person,) = await find_people(
        metadata, metadata, "bierstedt", narrators=True, language=Language.DE
    )

    assert (person.books, person.complete) == (2, False)
    assert (
        await find_people(metadata, None, "bierstedt", narrators=True, language=Language.DE) == []
    )
