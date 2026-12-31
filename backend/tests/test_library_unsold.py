"""The book of a folder Audible does not sell is created on its own (``core/library/unsold.py``)."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from audioarr.core.importer.ffprobe import ProbeResult
from audioarr.core.library import automatch
from audioarr.core.types import Language
from audioarr.db.models import Book, Edition, HistoryEvent, LibraryCheck, LibraryItem
from audioarr.integrations.base import IntegrationAuthError, IntegrationUnavailableError
from audioarr.integrations.metadata.base import EditionMetadata
from audioarr.integrations.metadata.books import BookHit

from .fakes import edition
from .test_library_sync import AUDIO, Setup, setup  # noqa: F401  (pytest fixture)

SALT_DIR = "Mara Vendel/The Tide Cycle/01 - Salzkrone"
"""Names no language."""
HARBOR_DIR = "Sam Ortega/Hafenlichter (DE)/02 - Der Lotse"


def _part(number: int, numbered: str, minutes: int) -> EditionMetadata:
    return edition(
        f"B0TIDE000{number}",
        f"The Tide Cycle {number}",
        authors=("Mara Vendel",),
        series=(("Die Gezeiten-Saga", numbered, None),),
        runtime_minutes=minutes,
    )


PARTS = [_part(1, "1.1", 624), _part(2, "1.2", 874)]
SALT = BookHit(
    source="dnb",
    title="Salzkrone",
    authors=["Mara Vendel"],
    language=Language.DE,
    isbn="9783000000017",
    publisher="Muschelverlag",
)
PILOT = BookHit(source="dnb", title="Der Lotse", authors=["Sam Ortega"], language=Language.DE)


class Shelf:
    """One folder of the library, read and matched."""

    def __init__(self, setup: Setup, path: str) -> None:  # noqa: F811
        self.setup = setup
        self.path = path
        self.sources = setup.adapters.fake_dnb
        setup.add(path)

    def minutes(self, minutes: int) -> None:
        def probe(_path: Path) -> ProbeResult:
            return ProbeResult(duration=minutes * 60, has_audio=True)

        self.setup.sync.probe = probe

    async def item(self) -> LibraryItem:
        return (await self.setup.items())[self.path]

    async def book(self) -> dict[str, Any] | None:
        item = await self.item()
        async with self.setup.sessions() as session:
            book = await session.get(Book, item.book_id) if item.book_id else None
            if book is None:
                return None
            await session.refresh(book, ["series_links", "author_links"])
            [link] = book.series_links
            await session.refresh(link, ["series"])
            return {
                "title": book.title,
                "language": book.language,
                "series": (link.series.name, link.position),
            }

    async def why(self) -> str:
        item = await self.item()
        assert item.book_id is None
        return str(item.detected["auto_match"].get("why"))


def _offer(setup: Setup, *editions: EditionMetadata) -> None:  # noqa: F811
    for entry in editions:
        setup.metadata.editions[entry.provider_id] = entry


async def test_a_whole_book_audible_sells_in_parts_is_created(
    setup: Setup,  # noqa: F811
) -> None:
    _offer(setup, *PARTS)
    shelf = Shelf(setup, SALT_DIR)
    shelf.minutes(1490)
    shelf.sources.found = [SALT]

    result = await setup.run()

    assert (result["linked"], result["unmatched"]) == (1, 0)
    assert await shelf.book() == {
        "title": "Salzkrone",
        "language": Language.DE,
        "series": ("The Tide Cycle", "1"),
    }
    item = await shelf.item()
    assert item.detected["auto_linked"] == {"by": "own", "source": "dnb"}
    async with setup.sessions() as session:
        created = await session.get(Edition, item.edition_id)
        assert created is not None
        assert (created.asin, created.isbn, created.publisher) == (
            None,
            "9783000000017",
            "Muschelverlag",
        )
        [message] = await session.scalars(
            select(HistoryEvent.message).where(HistoryEvent.event_type == "library.linked")
        )
        # A person did not confirm it: nothing is moved because of it.
        check = await session.scalar(select(LibraryCheck))
    assert message == (
        f"Automatisch angelegt: {SALT_DIR} → „Salzkrone“, nicht bei Audible, Angaben aus: "
        "Deutsche Nationalbibliothek"
    )
    assert check is not None and check.sure is False


async def test_the_folder_describes_a_book_no_source_knows(setup: Setup) -> None:  # noqa: F811
    _offer(setup, *PARTS)
    shelf = Shelf(setup, SALT_DIR)
    shelf.minutes(1498)
    # Other books of the search are not the one in the folder.
    shelf.sources.found = [
        SALT.model_copy(update={"title": "Salzkrone und Sturm"}),
        SALT.model_copy(update={"authors": ["Nils Harder"]}),
    ]

    await setup.run()

    # The language is that of the parts.
    assert await shelf.book() == {
        "title": "Salzkrone",
        "language": Language.DE,
        "series": ("The Tide Cycle", "1"),
    }
    assert (await shelf.item()).detected["auto_linked"] == {"by": "own", "source": "folder"}


@pytest.mark.parametrize(
    ("minutes", "why"),
    [(480, "(10:24 und 14:34 Std.), der Ordner ist 8:00 Std. lang"), (None, "nicht lesbar")],
)
async def test_a_length_that_is_neither_part_nor_whole_stays_open(
    setup: Setup,  # noqa: F811
    minutes: int | None,
    why: str,
) -> None:
    _offer(setup, *PARTS)
    shelf = Shelf(setup, SALT_DIR)
    if minutes:
        shelf.minutes(minutes)
    shelf.sources.found = [SALT]

    await setup.run()

    assert why in await shelf.why()


async def test_the_whole_book_needs_every_part(setup: Setup) -> None:  # noqa: F811
    _offer(setup, PARTS[0], _part(3, "1.3", 874))
    shelf = Shelf(setup, SALT_DIR)
    shelf.minutes(1498)

    await setup.run()

    assert "in Teilen" in await shelf.why()


@pytest.mark.parametrize("found", [[PILOT], []])
async def test_a_book_audible_does_not_list_is_created(
    setup: Setup,  # noqa: F811
    found: list[BookHit],
) -> None:
    shelf = Shelf(setup, HARBOR_DIR)
    shelf.sources.found = found

    await setup.run()

    assert await shelf.book() == {
        "title": "Der Lotse",
        "language": Language.DE,
        "series": ("Hafenlichter", "2"),
    }
    assert shelf.sources.queries == [("Der Lotse Sam Ortega", Language.DE)]


async def test_a_source_names_the_language(setup: Setup) -> None:  # noqa: F811
    folder = "Sam Ortega/Hafenlichter/02 - Der Lotse"
    shelf = Shelf(setup, folder)
    await setup.run()
    assert "Sprache" in await shelf.why()

    shelf.sources.found = [PILOT]
    await setup.sync.enqueue_lookup(retry_failed=True)
    await setup.look_up()

    book = await shelf.book()
    assert book is not None and book["language"] is Language.DE


@pytest.mark.parametrize(
    ("title", "series"),
    [
        # The volume exists under another name: the folder is named wrongly.
        ("Die Hafenmeisterin", ("Hafenlichter", "2", None)),
        # Written a little differently.
        ("Der alte Lotse", ("Lichter am Kai", "7", None)),
    ],
)
async def test_a_book_audible_probably_lists_is_not_created(
    setup: Setup,  # noqa: F811
    title: str,
    series: tuple[str, str | None, str | None],
) -> None:
    hit = edition("B0HARBOR02", title, authors=("Sam Ortega",), series=(series,))
    # Audible finds it for every search.
    _offer(setup, hit.model_copy(update={"subtitle": "Hafenlichter 2 Der Lotse"}))
    shelf = Shelf(setup, HARBOR_DIR)
    shelf.sources.found = [PILOT]

    await setup.run()

    assert f"„{title}“" in await shelf.why()


async def test_the_second_book_is_not_the_first(setup: Setup) -> None:  # noqa: F811
    first = edition("B0VOYAGE01", "Hafenreise", authors=("Sam Ortega",))
    _offer(setup, first.model_copy(update={"subtitle": "Hafenlichter 2 II"}))
    shelf = Shelf(setup, "Sam Ortega/Hafenlichter (DE)/02 - Hafenreise II")
    # The subtitle is what lets the fake find it; Audible lists the first book only.
    setup.metadata.editions["B0VOYAGE01"] = first

    await setup.run()

    book = await shelf.book()
    assert book is not None and book["title"] == "Hafenreise II"


async def test_a_source_that_is_down_is_asked_again(setup: Setup) -> None:  # noqa: F811
    shelf = Shelf(setup, HARBOR_DIR)
    shelf.sources.error = IntegrationUnavailableError("connection refused")
    await setup.run()
    assert "antworten gerade nicht" in await shelf.why()

    shelf.sources.error = None
    await setup.run()

    assert await shelf.book() is not None


async def test_a_source_that_refuses_does_not_block(setup: Setup) -> None:  # noqa: F811
    shelf = Shelf(setup, HARBOR_DIR)
    shelf.sources.error = IntegrationAuthError("token expired")

    await setup.run()

    assert await shelf.book() is not None


async def test_the_model_looks_before_the_folder_alone_counts(
    setup: Setup,  # noqa: F811
) -> None:
    shelf = Shelf(setup, HARBOR_DIR)
    # As if a provider was set up; what it answers is tested in api/test_ai_library_match.py.
    setup.sync._has_model = lambda: True  # type: ignore[method-assign]

    async def ask() -> None:
        return None

    setup.sync._ask_model = ask  # type: ignore[method-assign]
    await setup.run()
    assert "die KI sieht" in await shelf.why()
    searched = list(setup.metadata.calls)
    await setup.run()
    assert setup.metadata.calls == searched

    async with setup.sessions() as session:
        row = await session.scalar(select(LibraryItem))
        assert row is not None
        automatch.note_checked(row, "de", None)
        await session.commit()
        assert await automatch.waiting(session)
    await setup.run()

    assert await shelf.book() is not None


async def test_what_the_model_suspects_at_audible_is_not_created(
    setup: Setup,  # noqa: F811
) -> None:
    shelf = Shelf(setup, HARBOR_DIR)
    setup.sync._has_model = lambda: True  # type: ignore[method-assign]

    async def ask() -> None:
        return None

    setup.sync._ask_model = ask  # type: ignore[method-assign]
    await setup.run()
    async with setup.sessions() as session:
        row = await session.scalar(select(LibraryItem))
        assert row is not None
        automatch.note_checked(row, "de", "Der Hafenlotse")
        await session.commit()
        assert not await automatch.waiting(session)

    await setup.run()

    assert "„Der Hafenlotse“" in await shelf.why()


async def test_another_book_in_the_same_place_is_not_taken(setup: Setup) -> None:  # noqa: F811
    first = Shelf(setup, HARBOR_DIR)
    await setup.run()
    assert await first.book() is not None

    second = Shelf(setup, "Sam Ortega/Hafenlichter (DE)/02 - Kaltes Wasser")
    # With the suffix in the name the catalog does not see right away that it is the series.
    data = {
        "title": "Kaltes Wasser",
        "authors": ["Sam Ortega"],
        "series": ["Hafenlichter (DE) #2"],
    }
    setup.add(second.path, {"teil1.mp3": AUDIO, "metadata.json": json.dumps(data)})
    await setup.run()

    assert "ist schon „Der Lotse“" in await second.why()


async def test_a_book_in_another_language_is_not_created(
    setup: Setup,  # noqa: F811
) -> None:
    shelf = Shelf(setup, "Sam Ortega/Hafenlichter/02 - Der Lotse")
    shelf.sources.found = [PILOT]
    async with setup.sessions() as session:
        session.add(
            LibraryItem(
                path=shelf.path,
                detected={"title": "Der Lotse", "authors": ["Sam Ortega"], "other_language": True},
            )
        )
        await session.commit()
        assert await automatch.unsearched(session, ai=False) == []


async def test_switched_off_no_book_is_created(setup: Setup) -> None:  # noqa: F811
    await setup.store.update("library", {"auto_match": False})
    shelf = Shelf(setup, HARBOR_DIR)

    await setup.run()

    assert (await shelf.item()).book_id is None
    assert shelf.sources.queries == []


@pytest.mark.parametrize(("minutes", "position"), [(18, None), (590, "open")])
async def test_a_number_that_belongs_to_another_book_is_left_out(
    setup: Setup,  # noqa: F811
    minutes: int,
    position: str | None,
) -> None:
    # Audible has another second volume. As long as the folder, it may be the same book under
    # another name; much longer, the folder holds something else with a number that is taken.
    second = edition(
        "B0HARBOR02",
        "Die Hafenmeisterin",
        authors=("Sam Ortega",),
        series=(("Hafenlichter", "2", None),),
        runtime_minutes=600,
    )
    _offer(setup, second.model_copy(update={"subtitle": "Hafenlichter 2"}))
    shelf = Shelf(setup, HARBOR_DIR)
    shelf.minutes(minutes)

    await setup.run()

    if position == "open":
        assert "Audible führt Band 2 von „Hafenlichter“" in await shelf.why()
        return
    assert await shelf.book() == {
        "title": "Der Lotse",
        "language": Language.DE,
        "series": ("Hafenlichter", None),
    }


@pytest.mark.parametrize(
    ("isbn", "read", "language"),
    [
        ("978-1-00-000001-7", "en", Language.EN),
        # Only one of the two speaks against the name of the series folder.
        ("978-1-00-000001-7", "de", Language.DE),
        ("978-3-00-000001-7", "en", Language.DE),
        (None, "en", Language.DE),
    ],
)
async def test_an_english_volume_in_a_german_series_folder(
    setup: Setup,  # noqa: F811
    isbn: str | None,
    read: str,
    language: Language,
) -> None:
    data = {
        "title": "The Pilot",
        "authors": ["Sam Ortega"],
        "series": ["Hafenlichter (DE) #2"],
        "isbn": isbn,
    }
    folder = "Sam Ortega/Hafenlichter (DE)/02 - The Pilot"
    shelf = Shelf(setup, folder)
    setup.add(folder, {"teil1.mp3": AUDIO, "metadata.json": json.dumps(data)})
    setup.sync._has_model = lambda: True  # type: ignore[method-assign]

    async def ask() -> None:
        return None

    setup.sync._ask_model = ask  # type: ignore[method-assign]
    await setup.run()
    async with setup.sessions() as session:
        row = await session.scalar(select(LibraryItem))
        assert row is not None
        automatch.note_checked(row, read, None)
        await session.commit()

    await setup.run()

    book = await shelf.book()
    assert book is not None and book["language"] is language
