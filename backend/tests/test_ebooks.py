"""E-book requests: scoring of hits, filing, and the way from search to the folder."""

import zipfile
from collections.abc import Sequence
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.crypto import SecretCipher
from audioarr.core.ebooks.covers import EbookCovers
from audioarr.core.ebooks.filing import BookFacts, FilingError, choose_file, file_ebook
from audioarr.core.ebooks.folder import folder_problem
from audioarr.core.ebooks.people import people_of
from audioarr.core.ebooks.requests import (
    EbookExistsError,
    WantedEbook,
    cancel_request,
    create_request,
    request_or_join,
    withdraw,
)
from audioarr.core.releases.parser import parse_release_name
from audioarr.core.releases.scoring import WantedBook, score_ebook
from audioarr.core.search import SearchBudget
from audioarr.core.settings import LibrarySettings, SettingsStore
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Download,
    DownloadStage,
    EbookRequest,
    EbookStatus,
    HistoryEvent,
    Job,
    Release,
    ReleaseBlock,
    User,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.download_clients.base import DownloadState
from audioarr.integrations.indexers.base import ReleaseCandidate
from audioarr.integrations.metadata.apple_books import StoreEbook
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.ebooks import (
    ANSWER_GIVE_UP,
    EBOOK_CHECK,
    EBOOK_SEARCH,
    NOT_SHOWN,
    SCAN_AGAIN_AFTER,
    SHOWN_GIVE_UP,
    EbookJobs,
    shown_item,
)
from audioarr.jobs.kinds import EBOOK_LINKS, LIBRARY_TAG_REQUESTERS
from audioarr.jobs.registry import JobContext

from .fakes import FakeAdapters, FakeIndexer, mam_hit

type Sessions = async_sessionmaker[AsyncSession]

GOOD = mam_hit(
    "Die Jagd beginnt by Robert Jordan [GER / EPUB]", filetypes=("epub",), size_bytes=2_000_000
)
AUDIO = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", filetypes=("m4b",))
WRONG = mam_hit(
    "Der Drache wiedergeboren by Robert Jordan [GER / EPUB]",
    filetypes=("epub",),
    size_bytes=2_000_000,
)
QUERY = "Die Jagd beginnt Robert Jordan"
BOOK = WantedEbook(title="Die Jagd beginnt", authors=["Robert Jordan"], language=Language.DE)
WANTED = WantedBook(title="Die Jagd beginnt", authors=("Robert Jordan",), language=Language.DE)
FACTS = BookFacts(
    title="Die Jagd beginnt",
    authors=["Robert Jordan"],
    series=None,
    series_position=None,
    language="de",
    year=1990,
)


# --- scoring -------------------------------------------------------------------------------


def test_scoring_takes_the_book_as_epub() -> None:
    result = score_ebook(GOOD, parse_release_name(GOOD.title), WANTED)

    assert result.rejections == []
    assert result.ebook_format == "epub"
    assert result.confidence >= 0.9


@pytest.mark.parametrize("hit", [AUDIO, WRONG])
def test_scoring_refuses_audio_and_other_books(hit: ReleaseCandidate) -> None:
    result = score_ebook(hit, parse_release_name(hit.title), WANTED)

    assert result.rejections or result.confidence < 0.9


def test_scoring_refuses_a_dead_torrent() -> None:
    dead = GOOD.model_copy(update={"seeders": 0})

    assert score_ebook(dead, parse_release_name(dead.title), WANTED).rejections


# --- folder and files ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "folder",
    ["", "books", "/", "/data/library", "/data/library/ebooks", "/data", "/data/downloads/x"],
)
def test_folder_outside_library_and_downloads(folder: str) -> None:
    assert folder_problem(folder, "/data/library", ["/data/downloads"]) is not None


def test_folder_beside_the_library_is_fine() -> None:
    assert folder_problem("/data/ebooks", "/data/library", ["/data/downloads"]) is None


def _epub() -> bytes:
    file = BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", "<container/>")
    return file.getvalue()


CONTENTS = {
    ".epub": _epub(),
    ".pdf": b"%PDF-1.7 book",
    ".mobi": bytes(60) + b"BOOKMOBI",
    ".azw3": bytes(60) + b"BOOKMOBI",
}


def _file(path: Path, content: bytes | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content or CONTENTS.get(path.suffix, b"book"))
    return path


def test_the_best_format_is_chosen(tmp_path: Path) -> None:
    files = [_file(tmp_path / f"book.{suffix}") for suffix in ("pdf", "mobi", "epub")]

    assert choose_file(files, FACTS).suffix == ".epub"


def test_several_books_need_the_one_that_fits(tmp_path: Path) -> None:
    right = _file(tmp_path / "Die Jagd beginnt.epub")
    other = _file(tmp_path / "Der Drache wiedergeboren.epub")

    assert choose_file([other, right], FACTS) == right
    with pytest.raises(FilingError):
        choose_file([other, _file(tmp_path / "Noch eins.epub")], FACTS)


def test_filing_keeps_the_download_and_runs_twice(tmp_path: Path) -> None:
    source = tmp_path / "downloads" / "Die Jagd beginnt"
    book = _file(source / "Die Jagd beginnt.epub")
    _file(source / "cover.jpg")
    root = tmp_path / "ebooks"
    root.mkdir()

    first = file_ebook(source, root, FACTS, LibrarySettings())
    again = file_ebook(source, root, FACTS, LibrarySettings())

    assert first == again
    assert first.file_format == "epub"
    assert (root / first.path).read_bytes() == CONTENTS[".epub"]
    assert book.exists()
    assert len(list(root.rglob("*.epub"))) == 1


def test_filing_without_an_ebook_fails(tmp_path: Path) -> None:
    source = tmp_path / "downloads" / "x"
    _file(source / "track.mp3")
    root = tmp_path / "ebooks"
    root.mkdir()

    with pytest.raises(FilingError):
        file_ebook(source, root, FACTS, LibrarySettings())


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("book.epub", b"MZ\x90\x00 a program"),
        ("book.epub", b"PK\x03\x04 no archive"),
        ("book.pdf", b"<html><script>alert(1)</script></html>"),
        ("book.mobi", b"\x7fELF" + bytes(100)),
        ("book.azw3", b"#!/bin/sh"),
    ],
)
def test_a_file_with_the_name_only_is_no_ebook(tmp_path: Path, name: str, content: bytes) -> None:
    source = tmp_path / "downloads" / "x"
    _file(source / name, content)
    root = tmp_path / "ebooks"
    root.mkdir()

    with pytest.raises(FilingError):
        file_ebook(source, root, FACTS, LibrarySettings())
    assert not list(root.rglob("*"))


def test_another_file_of_the_same_size_is_not_the_same(tmp_path: Path) -> None:
    root = tmp_path / "ebooks"
    root.mkdir()
    pdf = b"%PDF-1.7 " + bytes(3_000_000)
    first = _file(tmp_path / "one" / "book.pdf", pdf + b"1")
    other = _file(tmp_path / "two" / "book.pdf", pdf + b"2")

    filed = file_ebook(first, root, FACTS, LibrarySettings())
    again = file_ebook(other, root, FACTS, LibrarySettings())

    assert filed.path != again.path


def test_a_linked_file_is_no_ebook(tmp_path: Path) -> None:
    secret = _file(tmp_path / "secret.txt")
    source = tmp_path / "downloads" / "x"
    source.mkdir(parents=True)
    (source / "book.epub").symlink_to(secret)
    root = tmp_path / "ebooks"
    root.mkdir()

    with pytest.raises(FilingError):
        file_ebook(source, root, FACTS, LibrarySettings())


# --- requests and jobs ---------------------------------------------------------------------


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


@pytest.fixture
def ebook_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "ebooks"
    folder.mkdir()
    return folder


@pytest.fixture
async def store(
    session_factory: Sessions, cipher: SecretCipher, ebook_folder: Path, tmp_path: Path
) -> SettingsStore:
    settings = SettingsStore(session_factory, cipher)
    await settings.load()
    await settings.update("prowlarr", {"url": "http://prowlarr.test", "api_key": "k"})
    await settings.update("qbittorrent", {"url": "http://qbittorrent.test:8080"})
    await settings.update("library", {"root": str(tmp_path / "library")})
    await settings.update("ebooks", {"enabled": True, "folder": str(ebook_folder)})
    return settings


@pytest.fixture
def adapters() -> FakeAdapters:
    return FakeAdapters(FakeIndexer({QUERY: [WRONG, GOOD]}))


@pytest.fixture
def jobs(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
) -> EbookJobs:
    registry = JobRegistry()
    ebooks = EbookJobs(
        session_factory=session_factory,
        settings_store=store,
        adapters=lambda: cast(Adapters, adapters),
        cipher=cipher,
        budget=SearchBudget(automatic_gap=0),
        queue=JobQueue(session_factory, registry),
    )
    ebooks.register(registry)
    registry.register(LIBRARY_TAG_REQUESTERS, _nothing)
    return ebooks


async def _nothing(context: JobContext) -> None: ...


async def _request(session_factory: Sessions, book: WantedEbook = BOOK) -> int:
    async with session_factory() as session:
        request = await create_request(session, book, requested_by="alex", needs_approval=False)
        await session.commit()
        return request.id


async def _get(session_factory: Sessions, request_id: int) -> EbookRequest:
    async with session_factory() as session:
        request = await session.get(EbookRequest, request_id)
        assert request is not None
        return request


async def _search(jobs: EbookJobs, request_id: int) -> object:
    return await jobs.search(
        JobContext(
            job_id=1,
            kind=EBOOK_SEARCH,
            payload={"request_id": request_id},
            attempt=1,
            max_attempts=4,
        )
    )


async def _check(jobs: EbookJobs) -> object:
    return await jobs.check(
        JobContext(job_id=2, kind=EBOOK_CHECK, payload={}, attempt=1, max_attempts=1)
    )


async def _events(session_factory: Sessions) -> list[str]:
    async with session_factory() as session:
        return list(
            await session.scalars(select(HistoryEvent.event_type).order_by(HistoryEvent.id))
        )


async def _download(session_factory: Sessions, request_id: int) -> Download:
    request = await _get(session_factory, request_id)
    async with session_factory() as session:
        download = await session.get(Download, request.download_id)
        assert download is not None
        return download


async def _set_download(session_factory: Sessions, request_id: int, **values: object) -> None:
    request = await _get(session_factory, request_id)
    async with session_factory() as session:
        download = await session.get(Download, request.download_id)
        assert download is not None
        for name, value in values.items():
            setattr(download, name, value)
        await session.commit()


async def test_a_book_is_asked_for_once(session_factory: Sessions) -> None:
    await _request(session_factory)

    async with session_factory() as session:
        with pytest.raises(EbookExistsError):
            await create_request(
                session,
                WantedEbook(
                    title="Die Jagd  beginnt", authors=["Jordan, Robert"], language=Language.DE
                ),
                requested_by="sam",
                needs_approval=False,
            )


async def test_search_loads_the_sure_hit(
    session_factory: Sessions, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    request_id = await _request(session_factory)

    await _search(jobs, request_id)

    request = await _get(session_factory, request_id)
    assert request.status is EbookStatus.DOWNLOADING
    assert len(adapters.fake_client.added) == 1
    download = await _download(session_factory, request_id)
    assert download.wish_id is None
    assert download.automatic
    async with session_factory() as session:
        release = await session.get(Release, request.release_id)
        assert release is not None
        assert release.title == GOOD.title


async def test_an_unsure_search_loads_nothing(
    session_factory: Sessions, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    adapters.fake_indexer.hits = {QUERY: [WRONG, AUDIO]}
    request_id = await _request(session_factory)

    await _search(jobs, request_id)

    request = await _get(session_factory, request_id)
    assert request.status is EbookStatus.NOT_FOUND
    assert request.searched_at is not None
    assert adapters.fake_client.added == []


async def test_a_finished_download_is_filed(
    session_factory: Sessions,
    jobs: EbookJobs,
    ebook_folder: Path,
    tmp_path: Path,
) -> None:
    request_id = await _request(session_factory)
    await _search(jobs, request_id)
    loaded = _file(tmp_path / "torrents" / "Die Jagd beginnt.epub")
    await _set_download(
        session_factory, request_id, stage=DownloadStage.SEEDING, content_path=str(loaded)
    )

    await _check(jobs)

    request = await _get(session_factory, request_id)
    assert request.status is EbookStatus.DONE
    assert request.file_format == "epub"
    assert request.path is not None
    assert (ebook_folder / request.path).read_bytes() == CONTENTS[".epub"]
    assert loaded.exists()
    assert "ebook.done" in await _events(session_factory)


async def test_a_download_without_an_ebook_fails(
    session_factory: Sessions, jobs: EbookJobs, tmp_path: Path
) -> None:
    request_id = await _request(session_factory)
    await _search(jobs, request_id)
    loaded = _file(tmp_path / "torrents" / "track.mp3")
    await _set_download(
        session_factory, request_id, stage=DownloadStage.SEEDING, content_path=str(loaded)
    )

    await _check(jobs)

    request = await _get(session_factory, request_id)
    assert request.status is EbookStatus.FAILED
    assert request.status_message is not None
    assert "ebook.failed" in await _events(session_factory)


async def test_a_lost_download_is_blocked_and_searched_again(
    session_factory: Sessions, jobs: EbookJobs
) -> None:
    request_id = await _request(session_factory)
    await _search(jobs, request_id)
    await _set_download(session_factory, request_id, stage=DownloadStage.MISSING)

    await _check(jobs)

    request = await _get(session_factory, request_id)
    assert request.status is EbookStatus.NOT_FOUND
    assert request.download_id is None
    async with session_factory() as session:
        assert await session.scalar(select(ReleaseBlock)) is not None
        queued = await session.scalars(select(Job.payload).where(Job.kind == EBOOK_SEARCH))
        assert [payload["request_id"] for payload in queued] == [request_id]


async def test_a_withdrawn_download_is_removed(
    session_factory: Sessions, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    request_id = await _request(session_factory)
    await _search(jobs, request_id)
    client_id = next(iter(adapters.fake_client.downloads))
    adapters.fake_client.update(client_id, state=DownloadState.DOWNLOADING)
    async with session_factory() as session:
        request = await session.get(EbookRequest, request_id)
        assert request is not None
        await cancel_request(session, request, by="admin")
        await session.commit()

    await _check(jobs)

    assert adapters.fake_client.removed == [(client_id, True)]


async def test_nothing_is_searched_while_ebooks_are_off(
    session_factory: Sessions,
    store: SettingsStore,
    jobs: EbookJobs,
    adapters: FakeAdapters,
) -> None:
    await store.update("ebooks", {"enabled": False})
    request_id = await _request(session_factory)

    await _search(jobs, request_id)
    await _check(jobs)

    assert adapters.fake_indexer.queries == []
    async with session_factory() as session:
        assert await session.scalar(select(Job).where(Job.kind == EBOOK_SEARCH)) is None


# --- several people want the same book -----------------------------------------------------


async def _join(session_factory: Sessions, login: str, *, needs_approval: bool = False) -> bool:
    async with session_factory() as session:
        _, joined = await request_or_join(session, BOOK, login=login, needs_approval=needs_approval)
        await session.commit()
        return joined


async def _people(session_factory: Sessions, request_id: int) -> list[str]:
    async with session_factory() as session:
        request = await session.get(EbookRequest, request_id)
        assert request is not None
        return await people_of(session, request)


async def test_the_second_person_joins_the_request(session_factory: Sessions) -> None:
    request_id = await _request(session_factory)

    assert await _join(session_factory, "sam")

    assert await _people(session_factory, request_id) == ["alex", "sam"]
    with pytest.raises(EbookExistsError):
        await _join(session_factory, "sam")
    async with session_factory() as session:
        assert len(list(await session.scalars(select(EbookRequest)))) == 1
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "ebook.followed")
        )
        assert event is not None
        assert event.data["logins"] == ["sam"]


async def test_joining_without_the_need_of_approval_starts_the_search(
    session_factory: Sessions,
) -> None:
    async with session_factory() as session:
        request = await create_request(session, BOOK, requested_by="alex", needs_approval=True)
        await session.commit()

    await _join(session_factory, "sam", needs_approval=True)
    assert (await _get(session_factory, request.id)).status is EbookStatus.AWAITING_APPROVAL
    await _join(session_factory, "admin")
    assert (await _get(session_factory, request.id)).status is EbookStatus.SEARCHING


async def test_the_book_stays_while_someone_wants_it(session_factory: Sessions) -> None:
    request_id = await _request(session_factory)
    await _join(session_factory, "sam")

    async with session_factory() as session:
        request = await session.get(EbookRequest, request_id)
        assert request is not None
        assert not await withdraw(session, request, "alex")
        assert request.requested_by == "sam"
        assert request.status is EbookStatus.SEARCHING
        assert await people_of(session, request) == ["sam"]
        assert await withdraw(session, request, "sam")
        await session.commit()
    assert (await _get(session_factory, request_id)).status is EbookStatus.CANCELLED


# --- Audiobookshelf shows the book ---------------------------------------------------------


REL_PATH = "Robert Jordan/Die Jagd beginnt"


async def _connect(store: SettingsStore, **values: object) -> None:
    await store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "t", "library_id": "lib-books", **values},
    )
    await store.update("ebooks", {"abs_library_id": "lib-ebooks"})


async def _done(
    session_factory: Sessions, *, ago: timedelta = timedelta(0), logins: Sequence[str] = ()
) -> int:
    """A request whose file is in the e-book folder."""
    request_id = await _request(session_factory)
    async with session_factory() as session:
        session.add_all(User(login=login) for login in ("alex", *logins))
        request = await session.get(EbookRequest, request_id)
        assert request is not None
        request.status = EbookStatus.DONE
        request.path = f"{REL_PATH}/Die Jagd beginnt.epub"
        request.done_at = utcnow() - ago
        await session.commit()
    for login in logins:
        await _join(session_factory, login)
    return request_id


async def _available(session_factory: Sessions) -> list[HistoryEvent]:
    async with session_factory() as session:
        return list(
            await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "ebook.available")
            )
        )


async def test_without_a_library_people_are_told_right_away(
    session_factory: Sessions, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    request_id = await _done(session_factory, logins=["sam"])

    await _check(jobs)
    await _check(jobs)

    [event] = await _available(session_factory)
    assert event.data["logins"] == ["alex", "sam"]
    assert event.data["title"] == "Die Jagd beginnt"
    request = await _get(session_factory, request_id)
    assert request.ready_at is not None
    assert request.abs_item_id is None
    assert request.status_message is None
    assert adapters.fake_library.scans == []


async def test_people_are_told_when_audiobookshelf_shows_the_book(
    session_factory: Sessions, store: SettingsStore, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    await _connect(store)
    request_id = await _done(session_factory, logins=["sam"])

    await _check(jobs)
    await _check(jobs)

    assert adapters.fake_library.scans == ["lib-ebooks"], "asked once, not every minute"
    assert await _available(session_factory) == []

    # The audiobook of the same name in another library, and an entry without a readable file.
    adapters.fake_library.show(REL_PATH + "/", title="x", library_id="lib-books", ebook=True)
    await _check(jobs)
    assert await _available(session_factory) == []
    item = adapters.fake_library.show(
        REL_PATH, title="Die Jagd beginnt", library_id="lib-ebooks", ebook=True, tags=["Fantasy"]
    )
    await _check(jobs)

    assert len(await _available(session_factory)) == 1
    assert (await _get(session_factory, request_id)).abs_item_id == item.id
    assert adapters.fake_library.tag_writes == [
        (item.id, ["Fantasy", "Angefragt von alex", "Angefragt von sam"])
    ]


async def test_a_scan_is_asked_for_again(
    session_factory: Sessions, store: SettingsStore, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    await _connect(store)
    await _done(session_factory)
    await _check(jobs)
    assert jobs._scan_asked is not None
    jobs._scan_asked -= SCAN_AGAIN_AFTER

    await _check(jobs)

    assert adapters.fake_library.scans == ["lib-ebooks", "lib-ebooks"]


async def test_a_book_that_is_not_shown_is_told_without_a_link(
    session_factory: Sessions, store: SettingsStore, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    await _connect(store)
    request_id = await _done(session_factory, ago=SHOWN_GIVE_UP + timedelta(minutes=1))

    await _check(jobs)

    assert len(await _available(session_factory)) == 1
    request = await _get(session_factory, request_id)
    assert request.abs_item_id is None
    assert request.status_message == NOT_SHOWN

    # It turns up later: linked, tagged, and nobody is told twice.
    item = adapters.fake_library.show(REL_PATH, title="x", library_id="lib-ebooks", ebook=True)
    await _links(jobs)

    request = await _get(session_factory, request_id)
    assert request.abs_item_id == item.id
    assert request.status_message is None
    assert len(await _available(session_factory)) == 1
    async with session_factory() as session:
        assert await session.scalar(select(Job).where(Job.kind == LIBRARY_TAG_REQUESTERS))


async def test_an_unreachable_audiobookshelf_is_waited_for(
    session_factory: Sessions, store: SettingsStore, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    await _connect(store)
    adapters.fake_library.unreachable = True
    request_id = await _done(session_factory, ago=SHOWN_GIVE_UP + timedelta(minutes=1))

    await _check(jobs)
    assert await _available(session_factory) == []

    async with session_factory() as session:
        request = await session.get(EbookRequest, request_id)
        assert request is not None
        request.done_at = utcnow() - ANSWER_GIVE_UP
        await session.commit()
    await _check(jobs)
    assert len(await _available(session_factory)) == 1


async def test_no_message_before_the_tag_is_on_the_book(
    session_factory: Sessions,
    store: SettingsStore,
    jobs: EbookJobs,
    adapters: FakeAdapters,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """While each person sees only their own books, the link would lead to nothing."""
    await _connect(store)
    request_id = await _done(session_factory)
    adapters.fake_library.show(REL_PATH, title="x", library_id="lib-ebooks", ebook=True)

    async def refuse(item_id: str, tags: Sequence[str]) -> bool:
        raise IntegrationError("Audiobookshelf: 500", status_code=500)

    with monkeypatch.context() as patched:
        patched.setattr(adapters.fake_library, "set_item_tags", refuse)
        await _check(jobs)
    assert (await _get(session_factory, request_id)).ready_at is None

    await _check(jobs)

    assert (await _get(session_factory, request_id)).ready_at is not None


async def test_an_entry_that_is_gone_loses_its_link(
    session_factory: Sessions, store: SettingsStore, jobs: EbookJobs, adapters: FakeAdapters
) -> None:
    await _connect(store)
    request_id = await _done(session_factory)
    adapters.fake_library.show(REL_PATH, title="x", library_id="lib-ebooks", ebook=True)
    await _check(jobs)
    assert (await _get(session_factory, request_id)).abs_item_id is not None

    await store.update("ebooks", {"abs_library_id": ""})
    await _links(jobs)

    assert (await _get(session_factory, request_id)).abs_item_id is None


async def _links(jobs: EbookJobs) -> object:
    return await jobs.links(
        JobContext(job_id=3, kind=EBOOK_LINKS, payload={}, attempt=1, max_attempts=2)
    )


def test_the_entry_is_found_by_its_folder() -> None:
    path = "Robert Jordan/Die Jagd beginnt/Die Jagd beginnt.epub"

    assert shown_item({REL_PATH: "a", f"x/{REL_PATH}": "b"}, path) == "a"
    assert shown_item({f"ebooks/{REL_PATH}": "b"}, path) == "b"
    assert shown_item({f"x/{REL_PATH}": "b", f"y/{REL_PATH}": "c"}, path) is None
    assert shown_item({"Robert Jordan/Der Drache wiedergeboren": "d"}, path) is None
    assert shown_item({REL_PATH: "a"}, None) is None


async def test_open_requests_get_an_upright_cover(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    cipher: SecretCipher,
) -> None:
    class Store:
        calls = 0

        async def search(self, term: str, language: Language, *, limit: int) -> list[StoreEbook]:
            self.calls += 1
            return [
                StoreEbook(
                    title="Die Jagd beginnt",
                    authors="Robert Jordan",
                    cover_url="https://is1-ssl.mzstatic.com/a/600x600bb.jpg",
                )
            ]

        async def aclose(self) -> None: ...

    shop = Store()
    covers = EbookCovers(shop, session_factory)
    registry = JobRegistry()
    jobs = EbookJobs(
        session_factory=session_factory,
        settings_store=store,
        adapters=lambda: cast(Adapters, adapters),
        cipher=cipher,
        budget=SearchBudget(automatic_gap=0),
        queue=JobQueue(session_factory, registry),
        covers=lambda: covers,
    )
    jobs.register(registry)
    request_id = await _request(session_factory)

    await store.update("ebooks", {"portrait_covers": False})
    await _check(jobs)
    assert shop.calls == 0
    await store.update("ebooks", {"portrait_covers": True})
    await _check(jobs)
    await _check(jobs)

    assert shop.calls == 1
    portrait = (await _get(session_factory, request_id)).portrait_url
    assert portrait == "https://is1-ssl.mzstatic.com/a/600x600bb.jpg"
