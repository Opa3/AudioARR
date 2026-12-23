"""E-book requests: scoring of hits, filing, and the way from search to the folder."""

from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.crypto import SecretCipher
from audioarr.core.ebooks.filing import BookFacts, FilingError, choose_file, file_ebook
from audioarr.core.ebooks.folder import folder_problem
from audioarr.core.ebooks.requests import (
    EbookExistsError,
    WantedEbook,
    cancel_request,
    create_request,
)
from audioarr.core.releases.parser import parse_release_name
from audioarr.core.releases.scoring import WantedBook, score_ebook
from audioarr.core.search import SearchBudget
from audioarr.core.settings import LibrarySettings, SettingsStore
from audioarr.core.types import Language
from audioarr.db.models import (
    Download,
    DownloadStage,
    EbookRequest,
    EbookStatus,
    HistoryEvent,
    Job,
    Release,
    ReleaseBlock,
)
from audioarr.integrations.download_clients.base import DownloadState
from audioarr.integrations.indexers.base import ReleaseCandidate
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.ebooks import EBOOK_CHECK, EBOOK_SEARCH, EbookJobs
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


def _file(path: Path, content: bytes = b"book") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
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
    assert (root / first.path).read_bytes() == b"book"
    assert book.exists()
    assert len(list(root.rglob("*.epub"))) == 1


def test_filing_without_an_ebook_fails(tmp_path: Path) -> None:
    source = tmp_path / "downloads" / "x"
    _file(source / "track.mp3")
    root = tmp_path / "ebooks"
    root.mkdir()

    with pytest.raises(FilingError):
        file_ebook(source, root, FACTS, LibrarySettings())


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
    return ebooks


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
    assert (ebook_folder / request.path).read_bytes() == b"book"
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
