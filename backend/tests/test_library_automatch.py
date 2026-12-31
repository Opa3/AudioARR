"""Folders without a book are linked on their own when Audible names the book for certain
(``core/library/automatch.py``)."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from audioarr.core.importer.ffprobe import ProbeResult
from audioarr.core.types import EditionKind, Language
from audioarr.db.models import Edition, HistoryEvent, LibraryCheck, LibraryItem
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.metadata.base import EditionMetadata, SeriesRef

from .fakes import edition
from .test_library_sync import AUDIO, Setup, setup  # noqa: F401  (pytest fixture)

# The series is called differently at Audible, and the authors stand in another order.
SEA_DIR = "Paul Ferber/Die Küstenbande (DE)/46 - Der Ruf des Leuchtturms"
SEA = edition(
    "B0COAST001",
    "Der Ruf des Leuchtturms",
    authors=("Jonas Ebeling", "Mira Tannhof"),
    series=(("Die Küsten-Kids", "46", None),),
    kind=EditionKind.AUDIO_DRAMA,
    runtime_minutes=75,
)
OTHER = edition("B0OTHER001", "Diener des Leuchtturms", authors=("Nils Harder",))


def _sea_metadata(**changes: Any) -> str:
    data: dict[str, Any] = {
        "title": "Der Ruf des Leuchtturms",
        "authors": ["Mira Tannhof", "Jonas Ebeling"],
        "series": ["Die Küstenbande (DE) #46"],
    }
    return json.dumps(data | changes)


def _offer(setup: Setup, *editions: EditionMetadata) -> None:  # noqa: F811
    for entry in editions:
        setup.metadata.editions[entry.provider_id] = entry


def _minutes(setup: Setup, minutes: int) -> None:  # noqa: F811
    def probe(_path: Path) -> ProbeResult:
        return ProbeResult(duration=minutes * 60, has_audio=True)

    setup.sync.probe = probe


def _searches(setup: Setup) -> list[str]:  # noqa: F811
    return [call for call in setup.metadata.calls if call.startswith("search:")]


async def _linked_asin(setup: Setup, path: str) -> str | None:  # noqa: F811
    item = (await setup.items())[path]
    if item.edition_id is None:
        assert item.book_id is None
        return None
    async with setup.sessions() as session:
        linked = await session.get(Edition, item.edition_id)
    assert linked is not None
    return linked.asin


async def test_a_folder_without_asin_is_found_at_audible(setup: Setup) -> None:  # noqa: F811
    _offer(setup, SEA, OTHER)
    setup.add(SEA_DIR, {"a.mp3": AUDIO, "metadata.json": _sea_metadata()})
    _minutes(setup, 74)

    result = await setup.run()

    assert (result["searched"], result["linked"], result["unmatched"]) == (1, 1, 0)
    assert await _linked_asin(setup, SEA_DIR) == "B0COAST001"
    item = (await setup.items())[SEA_DIR]
    assert item.detected["auto_linked"] == {"by": "search", "asin": "B0COAST001"}
    async with setup.sessions() as session:
        check = await session.scalar(
            select(LibraryCheck).where(LibraryCheck.library_item_id == item.id)
        )
        messages = list(
            await session.scalars(
                select(HistoryEvent.message).where(HistoryEvent.event_type == "library.linked")
            )
        )
    # Found by a search, so nothing is moved without a person looking.
    assert check is not None and check.sure is False
    assert messages == [
        f"Automatisch zugeordnet: {SEA_DIR} → „Der Ruf des Leuchtturms“ (B0COAST001), "
        "Suche bei Audible"
    ]


async def test_another_book_of_the_author_is_never_linked(setup: Setup) -> None:  # noqa: F811
    """Audible does not list the book and answers with another one of the same author."""
    guide = edition(
        "000000001X",
        "Sina Korvin's Guide to Tides and Stars",
        authors=("Sina Korvin",),
        language=Language.EN,
    )

    async def whatever(query: str, **_: Any) -> list[EditionMetadata]:
        setup.metadata.calls.append(f"search:{query}")
        return [guide.model_copy(deep=True)]

    setup.metadata.search = whatever  # type: ignore[method-assign]
    folder = "Sina Korvin/Second Voyage II Harbour Reckoning"
    setup.add(folder)

    result = await setup.run()

    assert (result["searched"], result["linked"], result["unmatched"]) == (1, 0, 1)
    assert await _linked_asin(setup, folder) is None


async def test_another_volume_number_is_not_linked(setup: Setup) -> None:  # noqa: F811
    _offer(setup, SEA)
    folder = "Mira Tannhof/Die Küstenbande (DE)/47 - Der Ruf des Leuchtturms"
    metadata = _sea_metadata(series=["Die Küstenbande (DE) #47"])
    setup.add(folder, {"a.mp3": AUDIO, "metadata.json": metadata})

    await setup.run()

    assert await _linked_asin(setup, folder) is None


async def test_the_length_decides_between_reading_and_drama(setup: Setup) -> None:  # noqa: F811
    reading = edition(
        "B0COAST002",
        "Der Ruf des Leuchtturms",
        authors=("Mira Tannhof",),
        runtime_minutes=280,
    )
    _offer(setup, reading, SEA)
    setup.add(SEA_DIR, {"a.mp3": AUDIO, "metadata.json": _sea_metadata()})
    _minutes(setup, 282)

    await setup.run()

    assert await _linked_asin(setup, SEA_DIR) == "B0COAST002"


async def test_reading_and_drama_without_a_length_are_left_alone(
    setup: Setup,  # noqa: F811
) -> None:
    reading = edition("B0COAST002", "Der Ruf des Leuchtturms", authors=("Mira Tannhof",))
    _offer(setup, reading, SEA)
    setup.add(SEA_DIR, {"a.mp3": AUDIO, "metadata.json": _sea_metadata()})

    await setup.run()

    assert await _linked_asin(setup, SEA_DIR) is None


async def test_a_length_that_does_not_fit_is_not_linked(setup: Setup) -> None:  # noqa: F811
    _offer(setup, SEA)
    setup.add(SEA_DIR, {"a.mp3": AUDIO, "metadata.json": _sea_metadata()})
    _minutes(setup, 600)

    await setup.run()

    assert await _linked_asin(setup, SEA_DIR) is None


async def test_a_folder_is_searched_once_until_asked_again(setup: Setup) -> None:  # noqa: F811
    _offer(setup, SEA)
    setup.add(SEA_DIR, {"a.mp3": AUDIO, "metadata.json": _sea_metadata()})
    _minutes(setup, 300)
    await setup.run()
    first = _searches(setup)
    await setup.run()
    assert _searches(setup) == first

    _minutes(setup, 74)
    await setup.sync.enqueue_lookup(retry_failed=True)
    result = await setup.look_up()

    assert (result["searched"], result["linked"]) == (1, 1)
    assert len(_searches(setup)) == len(first) + 1
    assert await _linked_asin(setup, SEA_DIR) == "B0COAST001"


async def test_audible_down_is_tried_again(setup: Setup) -> None:  # noqa: F811
    search = setup.metadata.search

    async def down(query: str, **_: Any) -> list[EditionMetadata]:
        raise IntegrationUnavailableError("Audible: no answer")

    setup.metadata.search = down  # type: ignore[method-assign]
    _offer(setup, SEA)
    setup.add(SEA_DIR, {"a.mp3": AUDIO, "metadata.json": _sea_metadata()})
    assert (await setup.run())["linked"] == 0

    setup.metadata.search = search  # type: ignore[method-assign]

    assert (await setup.run())["linked"] == 1


async def test_switched_off_nothing_is_searched(setup: Setup) -> None:  # noqa: F811
    await setup.store.update("library", {"auto_match": False})
    _offer(setup, SEA)
    setup.add(SEA_DIR, {"a.mp3": AUDIO, "metadata.json": _sea_metadata()})

    result = await setup.run()

    assert (result["searched"], result["linked"]) == (0, 0)
    assert _searches(setup) == []


async def test_a_folder_in_the_trash_is_left_alone(setup: Setup) -> None:  # noqa: F811
    async with setup.sessions() as session:
        session.add(
            LibraryItem(
                path=SEA_DIR,
                managed=False,
                files=[],
                is_missing=True,
                detected={"title": "Der Ruf des Leuchtturms", "authors": ["Mira Tannhof"]},
            )
        )
        await session.commit()
    _offer(setup, SEA)

    await setup.run()

    assert _searches(setup) == []


# --- books Audible sells in parts ---------------------------------------------------------

SALT_DIR = "Mara Vendel/The Tide Cycle/01 - Salzkrone"


def _part(number: int, numbered: str, minutes: int, *, in_series: bool = True) -> EditionMetadata:
    """ "The Tide Cycle <number>", part of a book as Audible lists it: under the name of the
    series, with "Die Gezeiten-Saga 1.1" as subtitle."""
    return edition(
        f"B0TIDE000{number}",
        f"The Tide Cycle {number}",
        authors=("Mara Vendel",),
        series=(("Die Gezeiten-Saga", numbered, None),) if in_series else (),
        runtime_minutes=minutes,
    ).model_copy(update={"subtitle": f"Die Gezeiten-Saga {numbered}"})


PART_1 = _part(1, "1.1", 624)
PART_2 = _part(2, "1.2", 874)
PART_3 = _part(3, "2.1", 683)


async def test_a_part_of_a_book_is_found_by_series_and_length(setup: Setup) -> None:  # noqa: F811
    _offer(setup, PART_1, PART_2, PART_3)
    setup.add(SALT_DIR)
    _minutes(setup, 610)

    result = await setup.run()

    assert result["linked"] == 1
    assert await _linked_asin(setup, SALT_DIR) == "B0TIDE0001"
    assert _searches(setup) == [
        "search:Salzkrone Mara Vendel",
        "search:The Tide Cycle Salzkrone",
        "search:The Tide Cycle Mara Vendel",
    ]


async def test_without_a_length_no_part_is_linked(setup: Setup) -> None:  # noqa: F811
    _offer(setup, PART_1, PART_2)
    setup.add(SALT_DIR)

    await setup.run()

    assert await _linked_asin(setup, SALT_DIR) is None


async def test_a_story_between_two_volumes_is_no_part(setup: Setup) -> None:  # noqa: F811
    _offer(setup, _part(4, "1.5", 620))
    setup.add(SALT_DIR)
    _minutes(setup, 620)

    await setup.run()

    assert await _linked_asin(setup, SALT_DIR) is None


async def test_parts_of_the_same_length_need_the_folder_to_name_one(
    setup: Setup,  # noqa: F811
) -> None:
    _offer(setup, PART_1, _part(2, "1.2", 630))
    named = f"{SALT_DIR} (Teil 2)"
    other = "Mara Vendel/The Tide Cycle (DE)/01 - Salzkrone"
    setup.add(named)
    setup.add(other)
    _minutes(setup, 627)

    await setup.run()

    assert await _linked_asin(setup, named) == "B0TIDE0002"
    assert await _linked_asin(setup, other) is None


async def test_a_part_listed_without_its_series_is_still_found(
    setup: Setup,  # noqa: F811
) -> None:
    folder = "Mara Vendel/The Tide Cycle/03 - Ebbenfeuer"
    _offer(setup, _part(5, "3.1", 847), _part(6, "3.2", 960, in_series=False))
    setup.add(folder)
    _minutes(setup, 955)

    await setup.run()

    assert await _linked_asin(setup, folder) == "B0TIDE0006"


# A long series of audio dramas: Audible titles every episode "<series> und ...", spells the
# series with "???" and names the writer of the episode, while the folders name the series
# itself, leave it out of the title and put the inventor of the series or "N.N." as author.
TOWER_SERIES = "Die Turm Fragezeichen (DE)"


def _episode(
    number: str,
    title: str,
    *,
    series: str = "Die Turm ???",
    kind: EditionKind = EditionKind.AUDIO_DRAMA,
    prefixed: bool = True,
) -> EditionMetadata:
    return edition(
        f"B0TURM{number:0>4}",
        f"{series} {title}" if prefixed else title,
        authors=("Mira Tannhof",),
        series=((series, number, None),),
        kind=kind,
        runtime_minutes=70,
    ).model_copy(update={"subtitle": f"{series} {number}"})


def _episode_folder(number: str, title: str, author: str) -> tuple[str, dict[str, bytes | str]]:
    data = {"title": title, "authors": [author], "series": [f"{TOWER_SERIES} #{number}"]}
    return (
        f"Jo Wandel/{TOWER_SERIES}/{number} - {title}",
        {"a.mp3": AUDIO, "metadata.json": json.dumps(data)},
    )


@pytest.mark.parametrize(
    ("title", "author"),
    [
        ("und der stumme Wächter", "Jo Wandel"),
        ("und der stumme Wächter", "N.N."),
        ("und der stumme Wächter", "Mira Tannhof"),
        ("Der stumme Wächter", "Jo Wandel"),
        ("und der stumme Wächter (Neuauflage)", "Jo Wandel"),
    ],
)
async def test_an_episode_titled_with_its_series_is_found(
    setup: Setup,  # noqa: F811
    title: str,
    author: str,
) -> None:
    _offer(setup, _episode("12", "und der stumme Wächter"))
    folder, files = _episode_folder("12", title, author)
    setup.add(folder, files)
    _minutes(setup, 71)

    await setup.run()

    assert await _linked_asin(setup, folder) == "B0TURM0012"
    assert not any("N.N." in call or "Neuauflage" in call for call in _searches(setup))


@pytest.mark.parametrize(
    "offered",
    [
        # The number alone is not enough.
        _episode("12", "und das Nebelhorn"),
        # The title alone neither: another number, or another series of the same name.
        _episode("13", "und der stumme Wächter"),
        _episode("12", "und der stumme Wächter", series="Die Turm ??? Junior"),
        # A reading is a book with one author: another one makes it another book.
        _episode("12", "und der stumme Wächter", kind=EditionKind.READING),
    ],
)
async def test_an_episode_needs_series_number_and_title(
    setup: Setup,  # noqa: F811
    offered: EditionMetadata,
) -> None:
    _offer(setup, offered)
    folder, files = _episode_folder("12", "und der stumme Wächter", "Jo Wandel")
    setup.add(folder, files)
    # Close, but not exactly as long: then another title or author could still be right.
    _minutes(setup, 75)

    await setup.run()

    assert await _linked_asin(setup, folder) is None


async def test_an_episode_titled_without_its_series_is_found(
    setup: Setup,  # noqa: F811
) -> None:
    # Audible names the series of such an episode in the subtitle only.
    _offer(setup, _episode("14", "Der Ruf der Möwen", prefixed=False))
    folder, files = _episode_folder("14", "Der Ruf der Möwen", "Jo Wandel")
    setup.add(folder, files)
    _minutes(setup, 71)

    await setup.run()

    # "Der Ruf der Möwen Jo Wandel" finds nothing, series and title do.
    assert await _linked_asin(setup, folder) == "B0TURM0014"


async def test_a_special_without_a_number_is_found(setup: Setup) -> None:  # noqa: F811
    special = _episode("0", "Die Nacht der Möwen", prefixed=False).model_copy(
        update={"series": [SeriesRef(name="Die Turm ??? Specials", position=None)]}
    )
    _offer(setup, special)
    folder, files = _episode_folder("93", "Die Nacht der Möwen", "Jo Wandel")
    setup.add(folder, files)
    _minutes(setup, 71)

    await setup.run()

    assert await _linked_asin(setup, folder) == special.asin


async def test_the_length_of_a_folder_with_many_files_is_read(
    setup: Setup,  # noqa: F811
) -> None:
    _offer(setup, PART_1, PART_2)
    setup.add(SALT_DIR, {f"{number:03}.mp3": AUDIO for number in range(200)})

    def probe(_path: Path) -> ProbeResult:
        return ProbeResult(duration=610 * 60 / 200, has_audio=True)

    setup.sync.probe = probe

    await setup.run()

    assert await _linked_asin(setup, SALT_DIR) == "B0TIDE0001"


async def test_the_length_audiobookshelf_shows_is_used(setup: Setup) -> None:  # noqa: F811
    # Every region lists the parts under its own ASINs.
    _offer(
        setup, PART_1, PART_2, PART_1.model_copy(update={"provider_id": "B0TIDE0009", "asin": None})
    )
    # The test files are no real audio: probing them gives no length.
    setup.add(SALT_DIR)
    setup.adapters.fake_library.show(SALT_DIR, title="Salzkrone", duration_seconds=610 * 60)

    await setup.run()

    assert await _linked_asin(setup, SALT_DIR) == "B0TIDE0001"


# --- the same recording under another title ------------------------------------------------


def _unnumbered_folder(title: str) -> tuple[str, dict[str, bytes | str]]:
    data = {"title": title, "authors": ["Jo Wandel"], "series": [TOWER_SERIES]}
    return (
        f"Jo Wandel/{TOWER_SERIES}/{title}",
        {"a.mp3": AUDIO, "metadata.json": json.dumps(data)},
    )


def _tower_reading(title: str, series: str, minutes: int) -> EditionMetadata:
    return edition(
        "B0TURMREAD",
        title,
        authors=("Nils Harder",),
        series=((series, None, None),),
        kind=EditionKind.READING,
        runtime_minutes=minutes,
    ).model_copy(update={"subtitle": "Die Turm ???"})


async def test_an_episode_whose_folder_names_no_number_is_found(
    setup: Setup,  # noqa: F811
) -> None:
    _offer(setup, _episode("12", "und der stumme Wächter"))
    folder, files = _unnumbered_folder("Der stumme Wächter")
    setup.add(folder, files)

    await setup.run()

    assert await _linked_asin(setup, folder) == "B0TURM0012"


@pytest.mark.parametrize(
    ("title", "minutes", "found"),
    [
        ("Der stumme Wächter - Teil 01", 71, "B0TURM0012"),
        # A part of it is no match.
        ("Der stumme Wächter - Teil 01", 35, None),
        # Close is not enough when the title differs.
        ("Der stumme Wächter - Teil 01", 75, None),
    ],
)
async def test_a_folder_named_as_part_holds_the_whole_episode(
    setup: Setup,  # noqa: F811
    title: str,
    minutes: int,
    found: str | None,
) -> None:
    _offer(setup, _episode("12", "und der stumme Wächter"))
    folder, files = _unnumbered_folder(title)
    setup.add(folder, files)
    _minutes(setup, minutes)

    await setup.run()

    assert await _linked_asin(setup, folder) == found


@pytest.mark.parametrize(
    ("minutes", "found"), [(233, "B0TURMREAD"), (70, "B0TURM0012"), (150, None)]
)
async def test_the_length_finds_the_reading_of_an_episode(
    setup: Setup,  # noqa: F811
    minutes: int,
    found: str | None,
) -> None:
    # The reading has the narrator in its title, no number and another series and author.
    reading = _tower_reading(
        "Rita Sommer liest ...und der stumme Wächter", "Die Turm ??? Hörbücher", 233
    )
    _offer(setup, _episode("12", "und der stumme Wächter"), reading)
    folder, files = _episode_folder("12", "und der stumme Wächter (Hohe Qualität)", "Jo Wandel")
    setup.add(folder, files)
    _minutes(setup, minutes)

    await setup.run()

    assert await _linked_asin(setup, folder) == found


@pytest.mark.parametrize(("minutes", "found"), [(184, "B0TURMREAD"), (120, None)])
async def test_a_title_with_words_in_front_needs_the_same_length(
    setup: Setup,  # noqa: F811
    minutes: int,
    found: str | None,
) -> None:
    _offer(setup, _tower_reading("Sommerkalender - Stille Nächte am Turm", "Die Turm ???", 183))
    folder, files = _unnumbered_folder("Stille Nächte am Turm")
    setup.add(folder, files)
    _minutes(setup, minutes)

    await setup.run()

    assert await _linked_asin(setup, folder) == found


async def test_a_folder_left_where_it_is_still_gets_its_book(setup: Setup) -> None:  # noqa: F811
    await setup.store.update("library", {"auto_match": False})
    setup.add(SEA_DIR, {"a.mp3": AUDIO, "metadata.json": _sea_metadata()})
    await setup.run()
    async with setup.sessions() as session:
        check = await session.scalar(select(LibraryCheck))
        assert check is not None
        # "So lassen" in the review of the library.
        check.ignored = True
        await session.commit()
    await setup.store.update("library", {"auto_match": True})
    _offer(setup, SEA)

    await setup.look_up()

    assert await _linked_asin(setup, SEA_DIR) == "B0COAST001"
