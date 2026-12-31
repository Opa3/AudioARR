"""Reading the existing library: folders and Audiobookshelf into library_items, linked to the
catalog, and the gaps in series."""

import json
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.library import inventory
from audioarr.core.library.inventory import item_asin as inventory_item_asin
from audioarr.core.library.inventory import series_gaps
from audioarr.core.settings import SettingsStore
from audioarr.core.wishes import wish_book, wish_series
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AudioFormat,
    Author,
    Book,
    Edition,
    HistoryEvent,
    Job,
    LibraryCheck,
    LibraryItem,
    Series,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.metadata.hardcover import HardcoverPosition
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs import library as library_jobs
from audioarr.jobs.library import LIBRARY_LOOKUP, LOOKUPS_PER_RUN, LibrarySync
from audioarr.jobs.registry import JobContext, PermanentJobError
from audioarr.jobs.request_tags import LIBRARY_TAG_REQUESTERS, RequesterTags

from .fakes import (
    RAD_1,
    RAD_2,
    STANDALONE,
    WOT_DE,
    FakeAdapters,
    FakeHardcover,
    default_fake,
    edition,
    rad_der_zeit,
    rad_der_zeit_series,
)
from .importer.conftest import make_files

type Sessions = async_sessionmaker[AsyncSession]

RAD_1_DIR = "Robert Jordan/Das Rad der Zeit/01 - Drohende Schatten"
RAD_2_DIR = "Robert Jordan/Das Rad der Zeit/02 - Die Jagd beginnt"
RAD_3_DIR = "Robert Jordan/Das Rad der Zeit/03 - Die Hoffnung des Drachen"
ALONE_DIR = "Anna Autorin/Ein Einzelband"
UNKNOWN_DIR = "Niemand/Ein unbekanntes Buch"
AUDIO = b"ID3" + b"\x01" * 100


def _metadata(title: str, asin: str | None, series: str | None = None) -> str:
    data: dict[str, Any] = {"title": title, "authors": ["Robert Jordan"], "asin": asin}
    if series:
        data["series"] = [series]
    return json.dumps(data)


class Setup:
    def __init__(
        self,
        sessions: Sessions,
        store: SettingsStore,
        adapters: FakeAdapters,
        sync: LibrarySync,
        library: Path,
    ) -> None:
        self.sessions = sessions
        self.store = store
        self.adapters = adapters
        self.metadata = default_fake()
        self.sync = sync
        self.library = library

    def add(self, rel_path: str, files: dict[str, bytes | str] | None = None) -> None:
        make_files(self.library / rel_path, files or {"teil1.mp3": AUDIO})

    async def run(self) -> dict[str, Any]:
        context = JobContext(job_id=1, kind="library.sync", payload={}, attempt=1, max_attempts=2)
        result = await self.sync.run(context)
        assert isinstance(result, dict)
        return result

    async def look_up(self) -> dict[str, Any]:
        context = JobContext(job_id=2, kind=LIBRARY_LOOKUP, payload={}, attempt=1, max_attempts=2)
        result = await self.sync.look_up(context)
        assert isinstance(result, dict)
        return result

    async def items(self) -> dict[str, LibraryItem]:
        async with self.sessions() as session:
            return {item.path: item for item in await session.scalars(select(LibraryItem))}


@pytest.fixture
async def setup(session_factory: Sessions, tmp_path: Path) -> Setup:
    cipher = SecretCipher.load_or_create(tmp_path / "secret.key")
    store = SettingsStore(session_factory, cipher)
    await store.load()
    library = tmp_path / "books"
    library.mkdir()
    await store.update("library", {"root": str(library)})
    await store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "abs-token", "library_id": "lib-books"},
    )
    adapters = FakeAdapters()
    registry = JobRegistry()
    queue = JobQueue(session_factory, registry)
    result = Setup(session_factory, store, adapters, cast(LibrarySync, None), library)
    result.sync = LibrarySync(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        metadata=result.metadata,
        queue=queue,
    )
    result.sync.register(registry)
    RequesterTags(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        queue=queue,
    ).register(registry)
    return result


async def test_the_existing_library_is_read_linked_and_its_gaps_found(setup: Setup) -> None:
    setup.add(
        RAD_1_DIR,
        {
            "Drohende Schatten.m4b": AUDIO,
            "metadata.json": _metadata("Drohende Schatten", "B0RAD00001", "Das Rad der Zeit #1"),
        },
    )
    # No metadata.json: linked by series and volume once the series is known.
    setup.add(RAD_3_DIR)
    setup.add(UNKNOWN_DIR)
    setup.adapters.fake_library.show(
        RAD_1_DIR, title="Drohende Schatten", series=("Das Rad der Zeit", "1")
    )

    result = await setup.run()

    assert (result["books"], result["added"], result["missing"]) == (3, 3, 0)
    assert result["audiobookshelf"] == "gelesen"
    assert result["in_audiobookshelf"] == 1
    assert result["looked_up"] == 1
    assert result["series_refreshed"] == 1
    assert result["linked"] == 2
    assert result["unmatched"] == 1
    # The folder without an ASIN is searched by its title and author.
    assert setup.metadata.calls == [
        "edition:B0RAD00001",
        "series:B0WOTDE000",
        "search:Ein unbekanntes Buch Niemand",
    ]

    items = await setup.items()
    first, third, unknown = items[RAD_1_DIR], items[RAD_3_DIR], items[UNKNOWN_DIR]
    assert first.managed is False and first.is_missing is False
    assert first.audio_format is AudioFormat.M4B
    assert first.abs_item_id == "li_1"
    assert first.detected["asin"] == "B0RAD00001"
    assert first.detected["series"] == [{"name": "Das Rad der Zeit", "sequence": "1"}]
    assert first.edition_id is not None
    assert third.book_id is not None and third.edition_id is None
    assert unknown.book_id is None

    async with setup.sessions() as session:
        # The folders are remembered, so a new volume lands next to the old ones.
        assert await session.scalar(select(Series.folder_name)) == "Das Rad der Zeit"
        assert await session.scalar(select(Author.folder_name)) == "Robert Jordan"
        series = await session.scalar(select(Series))
        assert series is not None and series.volumes_checked_at is not None
        [gaps] = await series_gaps(session)
    assert gaps.owned == 2
    assert [(volume.position, volume.title) for volume in gaps.missing] == [
        ("2", "Die Jagd beginnt")
    ]
    # The box "1-3" is listed, but a series wish would not ask for it.
    assert [volume.position for volume in gaps.volumes] == ["1", "1-3", "2", "3"]
    assert gaps.unknown_positions == []


async def test_a_volume_owned_as_another_release_is_not_missing(setup: Setup) -> None:
    """An older release with its own ASIN and no series stays a book of its own in the
    catalog; its folder still holds volume 1."""
    old_release = edition("B0OLDRAD01", "Drohende Schatten", narrators=())
    setup.metadata.editions[old_release.provider_id] = old_release
    setup.add(RAD_1_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0OLDRAD01")})
    setup.add(RAD_2_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0RAD00002")})
    async with setup.sessions() as session:
        series_volume = await add_edition(session, RAD_1)
        await session.commit()

    await setup.run()

    async with setup.sessions() as session:
        first = await session.scalar(select(LibraryItem).where(LibraryItem.path == RAD_1_DIR))
        assert first is not None and first.book_id != series_volume.book_id
        [gaps] = await series_gaps(session)
        volumes = {volume.position: volume for volume in gaps.volumes}
        assert (volumes["1"].owned, volumes["1"].other_edition) == (True, True)
        assert (volumes["2"].owned, volumes["2"].other_edition) == (True, False)
        assert [volume.position for volume in gaps.missing] == ["3"]

        # A series wish does not download the volume again either.
        series = await session.get(Series, gaps.series_id)
        assert series is not None
        result = await wish_series(session, series)
    assert [wish.book_id for wish in result.created] == [volumes["3"].book_id]
    skipped = {book.id: reason for book, reason in result.skipped}
    assert skipped[volumes["1"].book_id] == skipped[volumes["2"].book_id] == "owned"


async def test_a_wrong_asin_gives_way_to_a_search(setup: Setup) -> None:
    """The folder holds "Die Jagd beginnt" (DE), its metadata.json the ASIN of a Spanish
    edition: Audible's answer cannot be right, so title, author and language are searched."""
    spanish = edition("B0SPANIEN1", "La gran cacería", language=None)
    setup.metadata.editions[spanish.provider_id] = spanish
    folder = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
    setup.add(
        folder, {"a.mp3": AUDIO, "metadata.json": _metadata("Die Jagd beginnt", "B0SPANIEN1")}
    )

    result = await setup.run()

    assert result["linked"] == 1
    item = (await setup.items())[folder]
    async with setup.sessions() as session:
        linked = await session.get(Edition, item.edition_id)
        assert linked is not None and linked.asin == "B0RAD00002"  # unabridged before abridged
        events = list(await session.scalars(select(HistoryEvent.event_type)))
    assert item.detected["asin_replaced"] == {
        "wrong": "B0SPANIEN1",
        "by": "B0RAD00002",
        "named": "La gran cacería",
    }
    assert "lookup_failed" not in item.detected
    assert "library.asin_replaced" in events
    async with setup.sessions() as session:
        check = await session.scalar(
            select(LibraryCheck).where(LibraryCheck.library_item_id == item.id)
        )
    assert check is not None and check.sure is False  # found by search, not by the folder
    assert "search:Die Jagd beginnt Robert Jordan" in setup.metadata.calls


async def test_a_wrong_asin_without_a_fitting_hit_says_why(setup: Setup) -> None:
    foreign = "Tobias Vandermeer/El segundo faro"
    setup.add(
        foreign,
        {
            "a.mp3": AUDIO,
            "metadata.json": json.dumps(
                {"title": "Un libro", "authors": ["Tobias Vandermeer"], "asin": "B0FOREIGN1"}
            ),
        },
    )

    result = await setup.run()

    assert result["linked"] == 0
    item = (await setup.items())[foreign]
    assert item.book_id is None
    assert item.detected["other_language"] is True
    assert item.detected["lookup_failed"] == (
        "Die ASIN B0FOREIGN1 gehört zu „Un libro“ in einer Sprache, die AudioARR nicht verwaltet. "
        "Die Suche nach „Un libro“ fand keine passende deutsche oder englische Ausgabe"
    )
    assert inventory_item_asin(item) is None
    # Asked once, not again on the next run.
    calls = list(setup.metadata.calls)
    await setup.run()
    assert setup.metadata.calls == calls


async def test_an_asin_of_another_language_than_the_folder_is_wrong(setup: Setup) -> None:
    """A German folder with the ASIN of the English edition does not link to it."""
    folder = "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten"
    setup.add(
        folder, {"a.mp3": AUDIO, "metadata.json": _metadata("Drohende Schatten", "B0EYE00001")}
    )

    await setup.run()

    item = (await setup.items())[folder]
    async with setup.sessions() as session:
        linked = await session.get(Edition, item.edition_id)
        assert linked is not None and linked.asin == "B0RAD00001"
    assert item.detected["asin_replaced"]["named"] == "The Eye of the World"


async def test_a_second_run_changes_nothing_and_asks_nobody(setup: Setup) -> None:
    setup.add(RAD_1_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0RAD00001")})
    await setup.run()
    calls = list(setup.metadata.calls)

    result = await setup.run()

    assert (result["added"], result["missing"], result["linked"]) == (0, 0, 0)
    assert result["looked_up"] == 0
    assert result["series_refreshed"] == 0
    assert setup.metadata.calls == calls


async def test_a_wish_for_a_book_found_in_the_library_is_fulfilled(setup: Setup) -> None:
    async with setup.sessions() as session:
        edition = await add_edition(session, RAD_2)
        book = await session.get(Book, edition.book_id)
        assert book is not None
        wish_id = (await wish_book(session, book)).id
        await session.commit()
    setup.add(RAD_2_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0RAD00002")})

    result = await setup.run()

    assert result["wishes_fulfilled"] == [wish_id]
    async with setup.sessions() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None and wish.status is WishStatus.FULFILLED
        assert wish.status_message == f"Schon in der Bibliothek: {RAD_2_DIR}"
        assert wish.fulfilled_at is not None
        events = await session.scalars(select(HistoryEvent.event_type))
        assert "wish.found_in_library" in set(events)
        # The book gets the tag "Angefragt von …" of the people who asked for it.
        tag_jobs = await session.scalars(select(Job).where(Job.kind == LIBRARY_TAG_REQUESTERS))
        assert [job.payload for job in tag_jobs] == [{}]


async def test_a_wish_with_a_running_download_is_left_alone(setup: Setup) -> None:
    async with setup.sessions() as session:
        edition = await add_edition(session, RAD_2)
        book = await session.get(Book, edition.book_id)
        assert book is not None
        wish = await wish_book(session, book)
        wish.status = WishStatus.DOWNLOADING
        wish_id = wish.id
        await session.commit()
    setup.add(RAD_2_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0RAD00002")})

    assert (await setup.run())["wishes_fulfilled"] == []
    async with setup.sessions() as session:
        wish_now = await session.get(Wish, wish_id)
        assert wish_now is not None and wish_now.status is WishStatus.DOWNLOADING


async def test_a_book_without_asin_is_linked_by_author_and_title(setup: Setup) -> None:
    async with setup.sessions() as session:
        await add_edition(session, STANDALONE)
        await session.commit()
    setup.add(ALONE_DIR)

    result = await setup.run()

    assert result["linked"] == 1
    items = await setup.items()
    assert items[ALONE_DIR].book_id is not None


async def test_vanished_folders_are_marked_and_come_back(setup: Setup) -> None:
    setup.add(RAD_3_DIR)
    setup.add(UNKNOWN_DIR)
    await setup.run()
    for path in (setup.library / UNKNOWN_DIR).iterdir():
        path.unlink()
    (setup.library / UNKNOWN_DIR).rmdir()

    assert (await setup.run())["missing"] == 1
    assert (await setup.items())[UNKNOWN_DIR].is_missing is True

    setup.add(UNKNOWN_DIR)
    assert (await setup.run())["returned"] == 1
    assert (await setup.items())[UNKNOWN_DIR].is_missing is False


async def test_an_empty_library_marks_nothing_missing(setup: Setup) -> None:
    """An unmounted share looks empty. That must not mark the whole library as gone."""
    setup.add(RAD_3_DIR)
    await setup.run()
    for path in (setup.library / RAD_3_DIR).iterdir():
        path.unlink()

    result = await setup.run()

    assert result["missing_kept"] is True
    assert (await setup.items())[RAD_3_DIR].is_missing is False


async def test_a_folder_imported_by_audioarr_stays_managed(setup: Setup) -> None:
    async with setup.sessions() as session:
        session.add(LibraryItem(path=RAD_3_DIR, managed=True, files=[{"path": "a.mp3", "size": 1}]))
        await session.commit()
    setup.add(RAD_3_DIR, {"a.mp3": AUDIO})

    result = await setup.run()

    assert result["added"] == 0
    item = (await setup.items())[RAD_3_DIR]
    assert item.managed is True
    assert item.files == [{"path": "a.mp3", "size": 1}]
    assert item.last_scanned_at is not None


async def test_an_unknown_asin_is_not_looked_up_again(setup: Setup) -> None:
    setup.add(UNKNOWN_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0NOTHERE1")})

    assert (await setup.run())["looked_up"] == 1
    assert (await setup.items())[UNKNOWN_DIR].detected["lookup_failed"] == (
        "Audible kennt die ASIN B0NOTHERE1 nicht. "
        "Die Suche nach „x“ fand keine passende deutsche oder englische Ausgabe"
    )
    assert (await setup.run())["looked_up"] == 0
    # Once for the wrong ASIN, once by the automatic matching.
    assert setup.metadata.calls == ["edition:B0NOTHERE1", *["search:x Robert Jordan"] * 2]


async def test_a_failure_note_of_an_older_version_is_tried_again(setup: Setup) -> None:
    """Before the search for a wrong ASIN existed, the lookup wrote "ist weder Deutsch noch
    Englisch" and never asked again. That note must not keep the search from running."""
    await setup.store.update("library", {"auto_match": False})
    spanish = edition("B0SPANIEN1", "La gran cacería", language=None)
    folder = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
    setup.add(
        folder, {"a.mp3": AUDIO, "metadata.json": _metadata("Die Jagd beginnt", "B0SPANIEN1")}
    )
    known = dict(setup.metadata.editions)
    setup.metadata.editions.clear()
    await setup.run()  # Audible knows nothing: the failure is noted by the current version
    async with setup.sessions() as session:
        row = await session.scalar(select(LibraryItem).where(LibraryItem.path == folder))
        assert row is not None and row.detected is not None
        assert row.detected["lookup_revision"] == inventory.LOOKUP_REVISION
        # What the version before 0.6.0 left behind: a note, no search, no revision.
        facts = {
            key: value
            for key, value in row.detected.items()
            if key not in ("asin_replaced", "lookup_revision", "lookup_failed")
        }
        row.detected = {
            **facts,
            "lookup_failed": "„La gran cacería“ ist weder Deutsch noch Englisch und wird nicht "
            "verwaltet",
        }
        await session.commit()
    setup.metadata.editions.update(known)
    setup.metadata.editions[spanish.provider_id] = spanish
    async with setup.sessions() as session:
        assert len(await inventory.unmatched_asins(session)) == 1

    result = await setup.run()

    assert (result["looked_up"], result["linked"]) == (1, 1)
    item = (await setup.items())[folder]
    async with setup.sessions() as session:
        linked = await session.get(Edition, item.edition_id)
    assert linked is not None and linked.asin == "B0RAD00002"
    assert item.detected["asin_replaced"]["named"] == "La gran cacería"
    assert "lookup_failed" not in item.detected


async def test_the_sync_looks_up_one_batch_and_queues_the_rest(setup: Setup) -> None:
    for number in range(LOOKUPS_PER_RUN + 2):
        asin = f"B0MANY{number:04d}"
        setup.add(f"Viele/Buch {number}", {"a.mp3": AUDIO, "metadata.json": _metadata("x", asin)})

    result = await setup.run()

    assert result["looked_up"] == LOOKUPS_PER_RUN
    assert result["lookup_queued"] is True
    async with setup.sessions() as session:
        queued = list(await session.scalars(select(Job).where(Job.kind == LIBRARY_LOOKUP)))
    assert len(queued) == 1
    rest = await setup.look_up()
    assert (rest["looked_up"], rest["remaining"], rest["stopped"]) == (2, 0, None)


async def test_the_lookup_job_links_every_folder_with_an_asin(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_jobs, "LOOKUPS_PER_RUN", 1)
    setup.add(RAD_1_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", RAD_1.provider_id)})
    setup.add(RAD_2_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", RAD_2.provider_id)})
    setup.add(ALONE_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", STANDALONE.provider_id)})

    first = await setup.run()
    assert (first["looked_up"], first["linked"], first["lookup_queued"]) == (1, 1, True)

    rest = await setup.look_up()

    assert (rest["looked_up"], rest["linked"], rest["remaining"], rest["unmatched"]) == (2, 2, 0, 0)
    items = await setup.items()
    assert all(items[path].book_id is not None for path in (RAD_1_DIR, RAD_2_DIR, ALONE_DIR))


async def test_the_lookup_job_stops_when_audible_fails(setup: Setup) -> None:
    for number in range(LOOKUPS_PER_RUN + 3):
        asin = f"B0MANY{number:04d}"
        setup.add(f"Viele/Buch {number}", {"a.mp3": AUDIO, "metadata.json": _metadata("x", asin)})
    await setup.run()

    async def down(provider_id: str, *, language: Any = None) -> None:
        raise IntegrationUnavailableError("Audible: no answer")

    setup.metadata.get_edition = down  # type: ignore[method-assign]
    rest = await setup.look_up()

    assert (rest["looked_up"], rest["remaining"]) == (0, 3)
    assert rest["stopped"] == "Audible: no answer"


async def test_failed_lookups_can_be_tried_again(setup: Setup) -> None:
    setup.add(UNKNOWN_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0NOTHERE1")})
    await setup.run()
    assert (await setup.items())[UNKNOWN_DIR].detected["lookup_failed"]

    await setup.sync.enqueue_lookup(retry_failed=True)

    assert "lookup_failed" not in (await setup.items())[UNKNOWN_DIR].detected
    assert (await setup.look_up())["looked_up"] == 1


async def test_without_audiobookshelf_the_folders_are_read_anyway(setup: Setup) -> None:
    await setup.store.update("audiobookshelf", {"url": ""})
    setup.add(RAD_3_DIR)

    result = await setup.run()

    assert result["audiobookshelf"] == "nicht eingerichtet"
    assert result["added"] == 1


async def test_audiobookshelf_down_keeps_known_ids(setup: Setup) -> None:
    setup.add(RAD_3_DIR)
    setup.adapters.fake_library.show(RAD_3_DIR, title="Die Hoffnung des Drachen")
    await setup.run()
    setup.adapters.fake_library.unreachable = True

    result = await setup.run()

    assert result["audiobookshelf"].startswith("nicht erreichbar")
    item = (await setup.items())[RAD_3_DIR]
    assert item.abs_item_id == "li_1"
    assert item.detected["server"]["title"] == "Die Hoffnung des Drachen"


async def test_an_unreadable_library_folder_stops_the_job(setup: Setup) -> None:
    await setup.store.update("library", {"root": str(setup.library / "fehlt")})

    with pytest.raises(PermanentJobError, match="nicht lesbar"):
        await setup.run()


async def test_unknown_volume_numbers_are_reported(setup: Setup) -> None:
    setup.add(RAD_3_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0RAD00003")})
    setup.metadata.series.clear()  # Audible does not answer for the series

    await setup.run()

    async with setup.sessions() as session:
        [gaps] = await series_gaps(session)
    assert gaps.missing == []
    assert gaps.unknown_positions == ["1", "2"]
    assert gaps.volumes_checked_at is not None
    assert gaps.volumes_checked_at <= utcnow()


async def test_volumes_without_number_get_hardcovers_if_it_is_on(setup: Setup) -> None:
    setup.add(RAD_1_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0RAD00001")})
    unnumbered = rad_der_zeit("", "Die Hoffnung des Drachen", "B0RAD00003")
    setup.metadata.series[WOT_DE] = rad_der_zeit_series(RAD_1, RAD_2, unnumbered)
    setup.adapters.fake_hardcover = FakeHardcover(
        [
            HardcoverPosition(
                asins=("B0RAD00003",),
                book_id=3,
                book_title="Die Hoffnung des Drachen",
                series_id=77,
                series_name="Das Rad der Zeit",
                position="3",
            )
        ]
    )
    await setup.store.update("hardcover", {"enabled": True, "token": "hc-sync-token-0123456789"})

    await setup.run()

    async with setup.sessions() as session:
        [gaps] = await series_gaps(session)
        series = await session.scalar(select(Series))
    assert gaps.unknown_positions == []
    assert [volume.position for volume in gaps.missing] == ["2", "3"]
    assert series is not None and series.hardcover_id == "77"
    [(asins, _)] = setup.adapters.fake_hardcover.asked
    assert asins == ["B0RAD00001", "B0RAD00002", "B0RAD00003"]


async def test_hardcover_switched_off_is_not_asked(setup: Setup) -> None:
    setup.add(RAD_1_DIR, {"a.mp3": AUDIO, "metadata.json": _metadata("x", "B0RAD00001")})
    unnumbered = rad_der_zeit("", "Die Hoffnung des Drachen", "B0RAD00003")
    setup.metadata.series[WOT_DE] = rad_der_zeit_series(RAD_1, unnumbered)
    await setup.store.update("hardcover", {"token": "hc-sync-token-0123456789"})

    await setup.run()

    assert setup.adapters.fake_hardcover.asked == []
