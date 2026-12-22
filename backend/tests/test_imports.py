"""The import as jobs: from a finished download to a book Audiobookshelf shows in its place."""

from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.importer import ImportProblem, ProblemCode, analyze
from audioarr.core.importer.executor import RECYCLE_FOLDER
from audioarr.core.imports import (
    ImportDecisionError,
    choose_folder,
    folder_choices,
    load_import,
    problem_text,
    restart_import,
)
from audioarr.core.search import SearchBudget
from audioarr.core.settings import SettingsStore
from audioarr.core.upgrades import wish_upgrade
from audioarr.core.wishes import cancel_wish, retry_wish, wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AudioFormat,
    Author,
    Book,
    Download,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    Job,
    JobStatus,
    LibraryItem,
    QualityProfile,
    Release,
    Series,
    Wish,
    WishStatus,
)
from audioarr.integrations.download_clients.base import DownloadState
from audioarr.integrations.library.base import LibraryMatch, LibrarySearchHit
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.importing import IMPORT_RUN, IMPORT_VERIFY, ImportRunner
from audioarr.jobs.m4b import M4B_CONVERT, M4bRunner
from audioarr.jobs.pipeline import POLL_DOWNLOADS, SEARCH_WISH, WishPipeline
from audioarr.jobs.registry import JobContext, RetryLater
from audioarr.jobs.request_tags import LIBRARY_TAG_REQUESTERS, RequesterTags

from .fakes import RAD_1, RAD_2, FakeAdapters, FakeIndexer, FakeMetadata, edition, mam_hit
from .importer.conftest import FakeProbe, add_library_book, audio_result, make_files
from .importer.test_images import jpeg, png

GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / MP3]", filetypes=("mp3",))
QUERY = "Die Jagd beginnt Robert Jordan"
TARGET = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
FULL_LENGTH = 900 * 60.0

type Sessions = async_sessionmaker[AsyncSession]


class Setup:
    def __init__(
        self,
        sessions: Sessions,
        store: SettingsStore,
        adapters: FakeAdapters,
        pipeline: WishPipeline,
        runner: ImportRunner,
        probe: FakeProbe,
        downloads: Path,
        library: Path,
    ) -> None:
        self.sessions = sessions
        self.store = store
        self.adapters = adapters
        self.pipeline = pipeline
        self.runner = runner
        self.probe = probe
        self.downloads = downloads
        self.library = library
        self.covers: dict[str, bytes] = {}
        """Images on the internet, by link."""


@pytest.fixture
async def setup(session_factory: Sessions, tmp_path: Path) -> Setup:
    cipher = SecretCipher.load_or_create(tmp_path / "secret.key")
    store = SettingsStore(session_factory, cipher)
    await store.load()
    library = tmp_path / "books"
    library.mkdir()
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    await store.update("prowlarr", {"url": "http://prowlarr.test", "api_key": "k"})
    await store.update("qbittorrent", {"url": "http://qbittorrent.test:8080"})
    await store.update("library", {"root": str(library)})
    await store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "abs-token", "library_id": "lib-books"},
    )
    adapters = FakeAdapters(FakeIndexer({QUERY: [GOOD]}))
    probe = FakeProbe(audio_result(FULL_LENGTH))
    registry = JobRegistry()
    queue = JobQueue(session_factory, registry)

    covers: dict[str, bytes] = {}

    async def fetch_cover(url: str) -> bytes | None:
        return covers.get(url)

    runner = ImportRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        metadata=FakeMetadata(),
        queue=queue,
        fetch_cover=fetch_cover,
        analyzer=partial(analyze, probe=probe),
    )
    runner.register(registry)
    M4bRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        metadata=FakeMetadata(),
        queue=queue,
    ).register(registry)
    RequesterTags(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        queue=queue,
    ).register(registry)
    pipeline = WishPipeline(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        cipher=cipher,
        budget=SearchBudget(),
        queue=queue,
        imports=runner,
    )
    pipeline.register(registry)
    setup = Setup(session_factory, store, adapters, pipeline, runner, probe, downloads, library)
    setup.covers = covers
    return setup


def _context(kind: str, payload: dict[str, Any]) -> JobContext:
    return JobContext(job_id=1, kind=kind, payload=payload, attempt=1, max_attempts=3)


async def _downloaded(setup: Setup, files: dict[str, bytes | str] | None = None) -> int:
    """A wish for "Die Jagd beginnt" whose download just finished. Returns the wish id."""
    async with setup.sessions() as session:
        edition = await add_edition(session, RAD_2)
        book = await session.get(Book, edition.book_id)
        assert book is not None
        wish_id = (await wish_book(session, book)).id
        await session.commit()
    await setup.pipeline.search_wish(_context(SEARCH_WISH, {"wish_id": wish_id}))

    source = make_files(
        setup.downloads / "Die Jagd beginnt",
        files or {"Die Jagd beginnt.mp3": b"ID3" + b"\x01" * 200},
    )
    client = setup.adapters.fake_client
    [client_id] = client.downloads
    client.update(client_id, state=DownloadState.SEEDING, progress=1.0, content_path=str(source))
    await setup.pipeline.poll_downloads(_context(POLL_DOWNLOADS, {}))
    return wish_id


async def _import_job(setup: Setup) -> ImportJob:
    async with setup.sessions() as session:
        job: ImportJob | None = await session.scalar(select(ImportJob))
        assert job is not None
        return job


async def _wish(setup: Setup, wish_id: int) -> Wish:
    async with setup.sessions() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        return wish


async def _queued(setup: Setup, kind: str) -> list[dict[str, Any]]:
    async with setup.sessions() as session:
        return [
            dict(job.payload) for job in await session.scalars(select(Job).where(Job.kind == kind))
        ]


async def _run(setup: Setup) -> Any:
    job = await _import_job(setup)
    return await setup.runner.run(_context(IMPORT_RUN, {"import_job_id": job.id}))


async def _verify(setup: Setup, since: str | None = None) -> Any:
    job = await _import_job(setup)
    payload = {"import_job_id": job.id, "since": since or utcnow().isoformat()}
    return await setup.runner.verify(_context(IMPORT_VERIFY, payload))


async def test_a_finished_download_lands_in_the_library_and_is_checked(setup: Setup) -> None:
    wish_id = await _downloaded(setup)
    job = await _import_job(setup)
    assert await _queued(setup, IMPORT_RUN) == [{"import_job_id": job.id}]

    assert await _run(setup) == {"status": "verifying", "rel_path": TARGET}
    assert (setup.library / TARGET / "Die Jagd beginnt.mp3").exists()
    assert (setup.library / TARGET / "metadata.json").exists()
    assert [entry["import_job_id"] for entry in await _queued(setup, IMPORT_VERIFY)] == [job.id]

    with pytest.raises(RetryLater):
        await _verify(setup)
    assert setup.adapters.fake_library.scans == ["lib-books"]
    with pytest.raises(RetryLater):
        await _verify(setup)

    shown = setup.adapters.fake_library.show(
        TARGET, title="Die Jagd beginnt", series=("Das Rad der Zeit", "2")
    )
    assert await _verify(setup) == {"verified": True, "abs_item_id": shown.id, "match": "updated"}
    # Audiobookshelf matches the book at Audible by the ASIN of the wished edition.
    assert setup.adapters.fake_library.matches == [(shown.id, "audible.de", "B0RAD00002")]
    # The M4B job decides by settings and profile whether to merge the files (UP-07).
    assert await _queued(setup, M4B_CONVERT) == [{"import_job_id": job.id, "abs_item_id": shown.id}]
    # The book gets the tag "Angefragt von …" of the people who asked for it.
    assert await _queued(setup, LIBRARY_TAG_REQUESTERS) == [{"book_ids": [job.book_id]}]

    wish = await _wish(setup, wish_id)
    assert wish.status is WishStatus.FULFILLED
    assert wish.status_message == f"In der Bibliothek: {TARGET}"
    # The request app tells by it that the book has arrived.
    assert wish.fulfilled_at is not None
    async with setup.sessions() as session:
        item = await session.scalar(select(LibraryItem))
        assert item is not None
        assert (item.path, item.managed, item.abs_item_id) == (TARGET, True, shown.id)
        assert item.file_count == 1
        imported = await session.get(ImportJob, job.id)
        assert imported is not None and imported.status is ImportStatus.COMPLETED
        # The folders are remembered, so the next volume lands next to this one.
        assert await session.scalar(select(Author.folder_name)) == "Robert Jordan"
        assert await session.scalar(select(Series.folder_name)) == "Das Rad der Zeit (DE)"
        assert await session.scalar(select(Book.folder_name)) == "02 - Die Jagd beginnt"


async def test_a_doubtful_download_waits_for_a_decision(setup: Setup) -> None:
    setup.probe.default = audio_result(600.0)
    wish_id = await _downloaded(setup)

    result = await _run(setup)

    assert result == {"status": "needs_attention", "search_again": False}
    wish = await _wish(setup, wish_id)
    assert wish.status is WishStatus.NEEDS_ATTENTION
    assert wish.status_message is not None and "Laufzeit" in wish.status_message
    assert not (setup.library / TARGET).exists()

    async with setup.sessions() as session:
        job = await session.scalar(select(ImportJob))
        assert job is not None
        job.result = {**(job.result or {}), "accept": ["runtime_mismatch"]}
        job.status = ImportStatus.PENDING
        await session.commit()
    assert (await _run(setup))["status"] == "verifying"


async def test_an_ambiguous_author_folder_is_chosen_and_kept(setup: Setup) -> None:
    add_library_book(setup.library, "Jordan, Robert/Der Drache")
    add_library_book(setup.library, "Robert  Jordan/Die Jagd")
    wish_id = await _downloaded(setup)

    assert (await _run(setup))["status"] == "needs_attention"
    async with setup.sessions() as session:
        job = await load_import(session, (await _import_job(setup)).id)
        assert job is not None
        assert folder_choices(job) == {
            ProblemCode.AUTHOR_FOLDER_AMBIGUOUS: ("Jordan, Robert", "Robert  Jordan")
        }
        with pytest.raises(ImportDecisionError, match="steht nicht zur Wahl"):
            choose_folder(job, "Robert Jordan")
        chosen = choose_folder(job, "Jordan, Robert")
        restart_import(session, job, by="alex", note=chosen)
        await session.commit()

    assert (await _run(setup))["status"] == "verifying"
    target = "Jordan, Robert/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
    assert (setup.library / target / "Die Jagd beginnt.mp3").exists()
    assert (await _wish(setup, wish_id)).status is WishStatus.IMPORTING
    async with setup.sessions() as session:
        # The next book of the author lands there as well.
        assert await session.scalar(select(Author.folder_name)) == "Jordan, Robert"


async def test_an_unusable_download_blocks_its_release(setup: Setup) -> None:
    wish_id = await _downloaded(
        setup, {"Die Jagd beginnt.mp3": b"ID3" + b"\x01" * 200, "setup.exe": b"MZ" + b"\x00" * 50}
    )

    result = await _run(setup)

    assert result == {"status": "failed", "search_again": True}
    wish = await _wish(setup, wish_id)
    assert wish.status is WishStatus.NOT_FOUND
    assert {"wish_id": wish_id} in await _queued(setup, SEARCH_WISH)
    async with setup.sessions() as session:
        release = await session.scalar(select(Release))
        assert release is not None and release.attributes["blocked"] is True


async def test_a_wrong_series_in_audiobookshelf_needs_attention(setup: Setup) -> None:
    wish_id = await _downloaded(setup)
    await _run(setup)
    with pytest.raises(RetryLater):
        await _verify(setup)
    setup.adapters.fake_library.show(
        TARGET, title="Die Jagd beginnt", series=("Das Rad der Zeit", "3")
    )

    result = await _verify(setup)

    assert result["verified"] is False
    wish = await _wish(setup, wish_id)
    assert wish.status is WishStatus.NEEDS_ATTENTION
    assert wish.status_message is not None and "Band 3 statt 2" in wish.status_message


async def test_a_book_audiobookshelf_never_shows_needs_attention(setup: Setup) -> None:
    wish_id = await _downloaded(setup)
    await _run(setup)
    with pytest.raises(RetryLater):
        await _verify(setup)

    long_ago = (utcnow() - timedelta(minutes=11)).isoformat()
    assert await _verify(setup, since=long_ago) == {"verified": False}

    wish = await _wish(setup, wish_id)
    assert wish.status is WishStatus.NEEDS_ATTENTION
    assert wish.status_message is not None and "zeigt" in wish.status_message


async def test_without_audiobookshelf_the_import_completes_unchecked(setup: Setup) -> None:
    await setup.store.update("audiobookshelf", {"url": ""})
    wish_id = await _downloaded(setup)
    await _run(setup)

    assert await _verify(setup) == {"verified": False}

    wish = await _wish(setup, wish_id)
    assert wish.status is WishStatus.FULFILLED
    assert wish.status_message is not None and "nicht geprüft" in wish.status_message


async def _verified(setup: Setup) -> tuple[Any, ImportJob]:
    await _downloaded(setup)
    await _run(setup)
    with pytest.raises(RetryLater):
        await _verify(setup)
    setup.adapters.fake_library.show(
        TARGET, title="Die Jagd beginnt", series=("Das Rad der Zeit", "2")
    )
    result = await _verify(setup)
    return result, await _import_job(setup)


def _steps(job: ImportJob, name: str) -> list[tuple[str, str]]:
    return [(step["status"], step.get("message", "")) for step in job.steps if step["name"] == name]


async def test_the_cover_comes_from_audible(setup: Setup) -> None:
    setup.covers["https://covers.test/B0RAD00002.jpg"] = jpeg(2400, 2400)

    await _downloaded(setup)
    await _run(setup)

    job = await _import_job(setup)
    assert _steps(job, "cover") == [("done", "Cover von Audible, 2400 \u00d7 2400 Pixel")]
    assert (setup.library / TARGET / "cover.jpg").read_bytes() == jpeg(2400, 2400)
    assert setup.adapters.fake_library.searches == []
    # The image itself is not kept in the database.
    assert "data" not in (job.result or {})["plan"]["cover"]


async def test_without_an_audible_cover_itunes_through_audiobookshelf(setup: Setup) -> None:
    apple = "https://is1-ssl.mzstatic.com/image/thumb/x/rm_image.jpg/600x600bb.jpg"
    setup.adapters.fake_library.search_hits["itunes"] = [
        LibrarySearchHit(title="Die Jagd beginnt", author="Robert Jordan", cover=apple)
    ]
    setup.covers[apple] = png(600, 600)

    await _downloaded(setup)
    await _run(setup)

    job = await _import_job(setup)
    assert _steps(job, "cover") == [("done", "Cover von iTunes, 600 \u00d7 600 Pixel")]
    assert setup.adapters.fake_library.searches == [("Die Jagd beginnt", "Robert Jordan", "itunes")]


async def test_without_any_cover(setup: Setup) -> None:
    await _downloaded(setup)
    await _run(setup)

    assert _steps(await _import_job(setup), "cover") == [("done", "Kein Cover gefunden")]


def _match_steps(job: ImportJob) -> list[tuple[str, str]]:
    return [
        (step["status"], step.get("message", "")) for step in job.steps if step["name"] == "match"
    ]


async def test_the_match_is_noted_in_the_steps(setup: Setup) -> None:
    result, job = await _verified(setup)

    assert result["match"] == "updated"
    assert job.status is ImportStatus.COMPLETED
    assert _match_steps(job) == [("done", "Mit audible.de abgeglichen")]


async def test_a_failed_match_does_not_fail_the_import(setup: Setup) -> None:
    setup.adapters.fake_library.match_result = LibraryMatch(warning="No audible.de match found")

    result, job = await _verified(setup)

    assert result == {"verified": True, "abs_item_id": "li_1", "match": "not_found"}
    assert job.status is ImportStatus.COMPLETED
    assert _match_steps(job) == [
        ("failed", "Audiobookshelf findet B0RAD00002 bei audible.de nicht")
    ]


async def test_an_unreachable_audiobookshelf_during_the_match_is_only_noted(setup: Setup) -> None:
    setup.adapters.fake_library.unreachable = True

    result, job = await _verified(setup)

    assert result["verified"] is True and result["match"] == "failed"
    assert job.status is ImportStatus.COMPLETED
    [(status, message)] = _match_steps(job)
    assert status == "failed" and "connection refused" in message


async def test_the_match_can_be_turned_off(setup: Setup) -> None:
    await setup.store.update("audiobookshelf", {"match_after_import": False})

    result, job = await _verified(setup)

    assert result["match"] == "off"
    assert setup.adapters.fake_library.matches == []
    assert _match_steps(job) == []


# --- the book is in the target folder already ---------------------------------------------

OTHER_EDITION = edition("B0RAD0002X", "Die Jagd beginnt (Ungekürzt)")


async def _in_target_folder(setup: Setup, book: Any) -> int:
    """``book`` as an old folder at the place where the download would go. Returns its item id."""
    make_files(setup.library, {f"{TARGET}/01.mp3": b"old"})
    async with setup.sessions() as session:
        edition_row = await add_edition(session, book)
        item = LibraryItem(path=TARGET, book_id=edition_row.book_id, file_count=1)
        session.add(item)
        await session.commit()
        return item.id


async def test_a_book_there_as_another_audible_edition_settles_the_wish(setup: Setup) -> None:
    """Audible lists some books twice. The folder holds the other ASIN: the wish is done, and
    nobody has to decide about a download that has no place to go."""
    item_id = await _in_target_folder(setup, OTHER_EDITION)
    wish_id = await _downloaded(setup)

    result = await _run(setup)

    assert result == {"status": "cancelled", "present": TARGET}
    wish = await _wish(setup, wish_id)
    assert wish.status is WishStatus.FULFILLED
    assert wish.status_message == f"Schon in der Bibliothek: {TARGET}"
    assert wish.fulfilled_at is not None
    job = await _import_job(setup)
    assert job.status is ImportStatus.CANCELLED
    assert _steps(job, "plan") == [("cancelled", f"Schon in der Bibliothek: {TARGET}")]
    # Nothing was written: the old folder is as it was.
    assert [path.name for path in (setup.library / TARGET).iterdir()] == ["01.mp3"]
    async with setup.sessions() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.found_in_library")
        )
        assert event is not None and event.wish_id == wish_id
        assert event.data["library_item_id"] == item_id


async def test_the_wished_book_itself_in_the_target_folder_settles_the_wish(
    setup: Setup,
) -> None:
    """The book came into the library while its download ran: the finished one has no place."""
    wish_id = await _downloaded(setup)
    await _in_target_folder(setup, RAD_2)

    assert (await _run(setup))["status"] == "cancelled"
    assert (await _wish(setup, wish_id)).status is WishStatus.FULFILLED


async def test_another_volume_in_the_target_folder_still_needs_a_decision(
    setup: Setup,
) -> None:
    wish_id = await _downloaded(setup)
    await _in_target_folder(setup, RAD_1)

    result = await _run(setup)

    assert result == {"status": "needs_attention", "search_again": False}
    assert (await _wish(setup, wish_id)).status is WishStatus.NEEDS_ATTENTION
    assert (await _import_job(setup)).status is ImportStatus.NEEDS_ATTENTION


async def test_a_wanted_edition_is_not_settled_by_another_one_in_the_folder(
    setup: Setup,
) -> None:
    """Whoever pinned an edition may want exactly that one: a person decides."""
    await _in_target_folder(setup, OTHER_EDITION)
    wish_id = await _downloaded(setup)
    async with setup.sessions() as session:
        book = await session.scalar(select(Book))
        wish = await session.get(Wish, wish_id)
        assert book is not None and wish is not None
        wish.edition_id = (await add_edition(session, RAD_2)).id
        await session.commit()

    assert (await _run(setup))["status"] == "needs_attention"
    assert (await _wish(setup, wish_id)).status is WishStatus.NEEDS_ATTENTION


async def test_cancelling_a_wish_ends_the_import_that_waits_for_it(setup: Setup) -> None:
    setup.probe.default = audio_result(600.0)
    wish_id = await _downloaded(setup)
    assert (await _run(setup))["status"] == "needs_attention"

    async with setup.sessions() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await cancel_wish(session, wish)
        await session.commit()

    job = await _import_job(setup)
    assert job.status is ImportStatus.CANCELLED
    assert job.finished_at is not None
    assert _steps(job, "plan")[-1] == ("cancelled", "Der Wunsch wurde abgebrochen")


async def test_an_import_by_hand_ends_the_earlier_one_that_waited(setup: Setup) -> None:
    setup.probe.default = audio_result(600.0)
    wish_id = await _downloaded(setup)
    assert (await _run(setup))["status"] == "needs_attention"
    waiting = await _import_job(setup)

    setup.probe.default = audio_result(FULL_LENGTH)
    source = make_files(
        setup.downloads / "Robert Jordan - Die Jagd beginnt",
        {"Die Jagd beginnt.mp3": b"ID3" + b"\x01" * 200},
    )
    async with setup.sessions() as session:
        book_id = waiting.book_id
        session.add(
            ImportJob(
                source_path=str(source), wish_id=wish_id, book_id=book_id, result={"manual": True}
            )
        )
        await session.commit()
        by_hand = await session.scalar(select(ImportJob).where(ImportJob.id != waiting.id))
    assert by_hand is not None
    ran = await setup.runner.run(_context(IMPORT_RUN, {"import_job_id": by_hand.id}))
    assert ran is not None and ran["status"] == "verifying"
    with pytest.raises(RetryLater):
        await setup.runner.verify(
            _context(IMPORT_VERIFY, {"import_job_id": by_hand.id, "since": utcnow().isoformat()})
        )
    setup.adapters.fake_library.show(
        TARGET, title="Die Jagd beginnt", series=("Das Rad der Zeit", "2")
    )
    await setup.runner.verify(
        _context(IMPORT_VERIFY, {"import_job_id": by_hand.id, "since": utcnow().isoformat()})
    )

    assert (await _wish(setup, wish_id)).status is WishStatus.FULFILLED
    async with setup.sessions() as session:
        earlier = await session.get(ImportJob, waiting.id)
        assert earlier is not None and earlier.status is ImportStatus.CANCELLED


# --- upgrades ----------------------------------------------------------------------------

OLD = "Robert Jordan/Die Jagd beginnt (alt)"
BETTER = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]")


async def _owned_mp3(setup: Setup) -> tuple[int, int]:
    """ "Die Jagd beginnt" as an old MP3 in the library. Returns book and item id."""
    make_files(setup.library, {f"{OLD}/01.mp3": b"old"})
    async with setup.sessions() as session:
        edition = await add_edition(session, RAD_2)
        item = LibraryItem(
            path=OLD,
            book_id=edition.book_id,
            audio_format=AudioFormat.MP3,
            size_bytes=200_000_000,
            duration_seconds=FULL_LENGTH,
        )
        session.add(item)
        await session.commit()
        return edition.book_id, item.id


async def _upgrade_downloaded(setup: Setup, book_id: int) -> int:
    setup.adapters.fake_indexer.hits[QUERY] = [GOOD, BETTER]
    async with setup.sessions() as session:
        book = await session.get(Book, book_id)
        assert book is not None
        wish_id = (await wish_upgrade(session, book, requested_by="alex")).id
        await session.commit()
    await setup.pipeline.search_wish(_context(SEARCH_WISH, {"wish_id": wish_id}))
    source = make_files(
        setup.downloads / "Die Jagd beginnt M4B", {"Die Jagd beginnt.m4b": b"\x00" * 300}
    )
    client = setup.adapters.fake_client
    [client_id] = client.downloads
    client.update(client_id, state=DownloadState.SEEDING, progress=1.0, content_path=str(source))
    await setup.pipeline.poll_downloads(_context(POLL_DOWNLOADS, {}))
    return wish_id


async def test_an_upgrade_replaces_the_old_book(setup: Setup) -> None:
    book_id, item_id = await _owned_mp3(setup)
    wish_id = await _upgrade_downloaded(setup, book_id)
    async with setup.sessions() as session:
        grabbed = await session.scalar(select(Release).where(Release.wish_id == wish_id))
        rejected = await session.scalar(select(Release).where(Release.title == GOOD.title))
    assert grabbed is not None and rejected is not None
    assert rejected.rejections == ["Nicht besser als das Vorhandene (MP3, 30 kbit/s)"]

    assert (await _run(setup))["status"] == "verifying"

    # In the folder of the old book: Audiobookshelf keeps the item and its listening progress.
    assert (setup.library / OLD / "Die Jagd beginnt.m4b").exists()
    assert not (setup.library / OLD / "01.mp3").exists()
    assert not (setup.library / TARGET).exists()
    [holder] = (setup.library / RECYCLE_FOLDER).glob("*/Die Jagd beginnt (alt)")
    assert (holder / "01.mp3").read_bytes() == b"old"
    async with setup.sessions() as session:
        [item] = await session.scalars(select(LibraryItem))
        assert (item.id, item.path, item.book_id) == (item_id, OLD, book_id)
        assert item.managed
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "import.replaced")
        )
        assert event is not None
        assert event.message is not None and event.message.startswith(f"Ersetzt: {OLD}")


async def test_an_import_below_a_profile_that_allows_upgrades_wishes_one(setup: Setup) -> None:
    async with setup.sessions() as session:
        profile = await session.scalar(select(QualityProfile).where(QualityProfile.is_default))
        assert profile is not None
        profile.allow_upgrades = True
        await session.commit()
    wish_id = await _downloaded(setup)
    await _run(setup)
    with pytest.raises(RetryLater):
        await _verify(setup)
    setup.adapters.fake_library.show(
        TARGET, title="Die Jagd beginnt", series=("Das Rad der Zeit", "2")
    )
    await _verify(setup)

    assert (await _wish(setup, wish_id)).status is WishStatus.FULFILLED
    async with setup.sessions() as session:
        upgrade = await session.scalar(select(Wish).where(Wish.replaces_item_id.is_not(None)))
        assert upgrade is not None
        assert upgrade.status is WishStatus.PENDING
        assert upgrade.last_searched_at is not None


async def test_an_import_by_hand_without_a_wish_fulfils_the_waiting_one(setup: Setup) -> None:
    source = make_files(
        setup.downloads / "Robert Jordan - Die Jagd beginnt",
        {"Die Jagd beginnt.mp3": b"ID3" + b"\x01" * 200},
    )
    async with setup.sessions() as session:
        edition = await add_edition(session, RAD_2)
        book = await session.get(Book, edition.book_id)
        assert book is not None
        wish_id = (await wish_book(session, book)).id
        session.add(ImportJob(source_path=str(source), book_id=book.id, result={"manual": True}))
        await session.commit()

    assert (await _run(setup))["status"] == "verifying"
    with pytest.raises(RetryLater):
        await _verify(setup)
    setup.adapters.fake_library.show(
        TARGET, title="Die Jagd beginnt", series=("Das Rad der Zeit", "2")
    )
    await _verify(setup)

    wish = await _wish(setup, wish_id)
    assert wish.status is WishStatus.FULFILLED
    assert wish.status_message == f"Schon in der Bibliothek: {TARGET}"


async def _set_import(setup: Setup, status: ImportStatus) -> int:
    async with setup.sessions() as session:
        job: ImportJob | None = await session.scalar(select(ImportJob))
        assert job is not None
        job.status = status
        await session.commit()
        return job.id


async def test_an_import_interrupted_during_the_transfer_is_carried_out_again(
    setup: Setup,
) -> None:
    await _downloaded(setup)
    await _set_import(setup, ImportStatus.IMPORTING)

    assert (await _run(setup))["status"] == "verifying"
    assert (setup.library / TARGET / "Die Jagd beginnt.mp3").is_file()


async def test_an_import_left_half_way_without_a_job_is_queued_again_at_start(
    setup: Setup,
) -> None:
    await _downloaded(setup)
    import_id = await _set_import(setup, ImportStatus.IMPORTING)
    async with setup.sessions() as session:
        await session.execute(delete(Job).where(Job.kind == IMPORT_RUN))
        await session.commit()

    await setup.runner.resume_interrupted()

    assert await _queued(setup, IMPORT_RUN) == [{"import_job_id": import_id}]


async def test_an_import_whose_job_gave_up_is_ended_at_start(setup: Setup) -> None:
    wish_id = await _downloaded(setup)
    await _set_import(setup, ImportStatus.IMPORTING)
    async with setup.sessions() as session:
        for job in await session.scalars(select(Job).where(Job.kind == IMPORT_RUN)):
            job.status = JobStatus.FAILED
        await session.commit()

    await setup.runner.resume_interrupted()

    assert (await _import_job(setup)).status is ImportStatus.FAILED
    assert (await _wish(setup, wish_id)).status is WishStatus.NEEDS_ATTENTION


async def test_an_unexpected_error_on_the_last_attempt_does_not_leave_the_import_running(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _downloaded(setup)
    job = await _import_job(setup)

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr("audioarr.jobs.importing.execute_import", broken)
    last = JobContext(
        job_id=1, kind=IMPORT_RUN, payload={"import_job_id": job.id}, attempt=3, max_attempts=3
    )

    with pytest.raises(RuntimeError):
        await setup.runner.run(last)

    assert (await _import_job(setup)).status is ImportStatus.FAILED


NEXT = mam_hit("Die Jagd beginnt by Robert Jordan [GER / MP3 v2]", filetypes=("mp3",))


async def _download_rows(setup: Setup) -> list[Download]:
    async with setup.sessions() as session:
        return list(await session.scalars(select(Download).order_by(Download.id)))


async def test_after_an_unusable_download_the_next_release_is_loaded(setup: Setup) -> None:
    setup.adapters.fake_indexer.hits = {QUERY: [GOOD]}
    wish_id = await _downloaded(
        setup, {"Die Jagd beginnt.mp3": b"ID3" + b"\x01" * 200, "setup.exe": b"MZ" + b"\x00" * 50}
    )
    await _run(setup)
    setup.adapters.fake_indexer.hits = {QUERY: [GOOD, NEXT]}

    await setup.pipeline.search_wish(_context(SEARCH_WISH, {"wish_id": wish_id}))

    first, second = await _download_rows(setup)
    assert first.wish_id is None
    assert second.wish_id == wish_id
    assert (await _wish(setup, wish_id)).status is WishStatus.DOWNLOADING


async def test_a_retried_wish_is_not_held_by_the_download_of_its_cancelled_import(
    setup: Setup,
) -> None:
    setup.probe.default = audio_result(600.0)
    wish_id = await _downloaded(setup)
    await _run(setup)
    async with setup.sessions() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await cancel_wish(session, wish)
        await retry_wish(session, wish)
        await session.commit()
    setup.adapters.fake_indexer.hits = {QUERY: [GOOD, NEXT]}

    await setup.pipeline.search_wish(_context(SEARCH_WISH, {"wish_id": wish_id}))

    first, second = await _download_rows(setup)
    assert first.wish_id is None
    assert second.wish_id == wish_id


async def test_a_download_at_the_wrong_path_does_not_block_its_release(setup: Setup) -> None:
    wish_id = await _downloaded(setup)
    async with setup.sessions() as session:
        job = await session.scalar(select(ImportJob))
        assert job is not None
        job.source_path = str(setup.downloads / "somewhere else")
        await session.commit()

    result = await _run(setup)

    assert result == {"status": "needs_attention", "search_again": False}
    assert (await _wish(setup, wish_id)).status is WishStatus.NEEDS_ATTENTION
    async with setup.sessions() as session:
        release = await session.scalar(select(Release))
        assert release is not None and not release.attributes.get("blocked")


def test_the_fixed_details_of_the_importer_are_worded_in_german() -> None:
    empty = ImportProblem(code=ProblemCode.UNREADABLE_AUDIO, detail="empty", rel_path="01.mp3")
    taken = ImportProblem(code=ProblemCode.TARGET_EXISTS, detail="folder is not empty")

    assert problem_text(empty).endswith("(01.mp3: leere Datei)")
    assert problem_text(taken).endswith("(der Ordner ist nicht leer)")
