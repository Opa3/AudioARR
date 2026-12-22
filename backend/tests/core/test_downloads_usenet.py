"""Usenet downloads with SABnzbd (AP-048): no seeding, a failed job is blocked and searched
again, the job and its folder go after the import."""

from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import (
    SABNZBD,
    ClientSetup,
    GrabError,
    PollResult,
    client_setup,
    grab,
    poll_downloads,
    usenet_job_folder,
)
from audioarr.core.search import SearchBudget, load_wish, search_wish
from audioarr.core.settings import (
    DownloadSettings,
    PathMapping,
    QbittorrentSettings,
    SabnzbdSettings,
    SearchSettings,
)
from audioarr.core.wishes import wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Download,
    DownloadStage,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    Release,
    Wish,
    WishStatus,
)
from audioarr.integrations.download_clients.base import (
    DownloadState,
    DownloadStatus,
    InvalidDownloadIdError,
)
from audioarr.integrations.indexers.base import DownloadProtocol, ReleaseCandidate

from ..fakes import RAD_2, FakeDownloadClient, FakeIndexer, mam_hit

QBT = QbittorrentSettings(url="http://qbittorrent.test:8080", category="audioarr")
TITLE = "Robert Jordan - Die Jagd beginnt [GER / M4B]"
NZB = ReleaseCandidate(
    indexer_id="4",
    indexer_name="Usenet audiobooks",
    guid="https://usenet.example/details/1",
    title=TITLE,
    size_bytes=500_000_000,
    download_url="http://prowlarr.test/4/download?apikey=secret-key&file=jagd",
    protocol=DownloadProtocol.USENET,
)
TORRENT = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


@pytest.fixture
def category_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "usenet" / "audioarr"
    folder.mkdir(parents=True)
    return folder


def _sab(category_folder: Path, **values: object) -> SabnzbdSettings:
    return SabnzbdSettings.model_validate(
        {
            "url": "http://sabnzbd.test:8080",
            "api_key": SecretStr("sab-key"),
            "category": "AudioARR",
            "path_mappings": [PathMapping(remote="/downloads", local=str(category_folder.parent))],
        }
        | values
    )


async def _searched(
    session: AsyncSession, cipher: SecretCipher, *hits: ReleaseCandidate
) -> tuple[Wish, list[Release]]:
    edition = await add_edition(session, RAD_2)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    created = await wish_book(session, book)
    await session.commit()
    wish = await load_wish(session, created.id)
    assert wish is not None
    releases = await search_wish(
        session,
        wish,
        FakeIndexer({"Die Jagd beginnt Robert Jordan": list(hits or (NZB,))}),
        cipher=cipher,
        settings=SearchSettings(),
        budget=SearchBudget(),
        usenet=True,
    )
    await session.commit()
    return wish, releases


async def _grab(
    session: AsyncSession,
    cipher: SecretCipher,
    client: FakeDownloadClient,
    wish: Wish,
    release: Release,
    settings: SabnzbdSettings | QbittorrentSettings,
) -> Download:
    download = await grab(
        session,
        release,
        wish,
        client,
        cipher=cipher,
        client_settings=settings,
        download_settings=DownloadSettings(),
        automatic=True,
    )
    await session.commit()
    return download


async def _poll(
    session: AsyncSession,
    client: FakeDownloadClient,
    settings: SabnzbdSettings | QbittorrentSettings,
    *,
    library_root: str | None = None,
) -> PollResult:
    result = await poll_downloads(
        session,
        client,
        client_settings=settings,
        settings=DownloadSettings(),
        library_root=library_root,
    )
    await session.commit()
    return result


def _job_folder_with_a_book(folder: Path) -> None:
    folder.mkdir()
    (folder / "book.m4b").write_bytes(b"audio")


def _there(path: Path) -> bool:
    return path.exists()


async def _event_types(session: AsyncSession) -> list[str]:
    return list((await session.scalars(select(HistoryEvent.event_type))).all())


async def test_a_usenet_release_goes_to_sabnzbd_and_is_not_seeded(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient("SABnzbd")

    (release,) = releases
    assert release.attributes["protocol"] == "usenet"
    assert release.rejections == []
    download = await _grab(session, cipher, client, wish, release, _sab(category_folder))

    (added,) = client.added
    assert (added.category, added.name) == ("audioarr", TITLE)
    assert added.seed_ratio_limit is None and added.seed_time_limit_minutes is None
    assert download.client == SABNZBD
    assert not download.min_seed_seconds
    assert wish.status is WishStatus.DOWNLOADING
    grabbed = await session.scalar(
        select(HistoryEvent).where(HistoryEvent.event_type == "release.grabbed")
    )
    assert grabbed is not None
    assert grabbed.data["client"] == SABNZBD


@pytest.mark.parametrize(
    ("save_path", "mappings"),
    [
        # YAMS: SABnzbd sees the media folder as /data, like AudioARR, so /data/books is the
        # library itself.
        ("/data/books", []),
        ("/data/books/usenet", []),
        ("/books", [PathMapping(remote="/books", local="/data/books")]),
    ],
)
async def test_a_category_folder_in_the_library_is_refused(
    session: AsyncSession,
    cipher: SecretCipher,
    category_folder: Path,
    save_path: str,
    mappings: list[PathMapping],
) -> None:
    wish, (release,) = await _searched(session, cipher)
    client = FakeDownloadClient("SABnzbd")
    settings = _sab(category_folder, save_path=save_path, path_mappings=mappings)

    with pytest.raises(GrabError, match=r"liegt in der Bibliothek"):
        await grab(
            session,
            release,
            wish,
            client,
            cipher=cipher,
            client_settings=settings,
            download_settings=DownloadSettings(),
            automatic=False,
            library_root="/data/books/",
        )

    assert client.added == []
    assert client.categories == {}
    assert wish.status is not WishStatus.DOWNLOADING


async def test_a_category_folder_beside_the_library_is_fine(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path
) -> None:
    wish, (release,) = await _searched(session, cipher)
    client = FakeDownloadClient("SABnzbd")
    settings = _sab(category_folder, save_path="/data/downloads/usenet/audioarr")

    await grab(
        session,
        release,
        wish,
        client,
        cipher=cipher,
        client_settings=settings,
        download_settings=DownloadSettings(),
        automatic=False,
        library_root="/data/books",
    )

    assert client.categories == {"audioarr": "/data/downloads/usenet/audioarr"}
    assert len(client.added) == 1


async def test_each_release_goes_to_the_client_of_its_protocol(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path
) -> None:
    wish, releases = await _searched(session, cipher, NZB, TORRENT)
    by_protocol = {release.attributes["protocol"]: release for release in releases}

    with pytest.raises(GrabError, match="mit SABnzbd"):
        await _grab(session, cipher, FakeDownloadClient(), wish, by_protocol["usenet"], QBT)
    with pytest.raises(GrabError, match="mit qBittorrent"):
        await _grab(
            session,
            cipher,
            FakeDownloadClient("SABnzbd"),
            wish,
            by_protocol["torrent"],
            _sab(category_folder),
        )


async def test_a_failed_usenet_download_is_blocked_and_searched_again(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient("SABnzbd")
    settings = _sab(category_folder)
    download = await _grab(session, cipher, client, wish, releases[0], settings)
    assert download.client_id is not None

    client.update(download.client_id, state=DownloadState.ERROR, error="Out of retention")
    result = await _poll(session, client, settings)

    assert result.failed == [download.id]
    assert client.removed == [(download.client_id, True)]
    assert download.stage is DownloadStage.REMOVED
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message is not None
    assert "Out of retention" in wish.status_message
    assert releases[0].attributes["blocked"] is True
    assert "download.failed" in await _event_types(session)


async def test_a_usenet_job_stuck_for_long_is_let_go_of_with_its_files(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path
) -> None:
    """No seed duty with Usenet: the job goes, whatever it has downloaded."""
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient("SABnzbd")
    settings = _sab(category_folder)
    download = await _grab(session, cipher, client, wish, releases[0], settings)
    assert download.client_id is not None
    client.update(download.client_id, state=DownloadState.DOWNLOADING, progress=0.7)
    heal = DownloadSettings(heal_stalled=True, heal_after_hours=24)
    await poll_downloads(session, client, client_settings=settings, settings=heal)
    download.progress_changed_at = utcnow() - timedelta(hours=25)
    await session.commit()

    result = await poll_downloads(session, client, client_settings=settings, settings=heal)
    await session.commit()

    assert result.healed == [wish.id]
    assert client.removed == [(download.client_id, True)]
    assert download.stage is DownloadStage.REMOVED
    assert wish.status is WishStatus.NOT_FOUND
    assert releases[0].attributes["blocked"] is True
    assert "download.healed" in await _event_types(session)


async def test_after_the_import_the_job_and_its_folder_go(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path, tmp_path: Path
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient("SABnzbd")
    settings = _sab(category_folder)
    download = await _grab(session, cipher, client, wish, releases[0], settings)
    assert download.client_id is not None
    job_folder = category_folder / "Die Jagd beginnt"
    _job_folder_with_a_book(job_folder)

    client.update(
        download.client_id,
        state=DownloadState.COMPLETED,
        progress=1.0,
        content_path="/downloads/audioarr/Die Jagd beginnt",
    )
    await _poll(session, client, settings)

    job = await session.scalar(select(ImportJob))
    assert job is not None
    assert job.source_path == str(job_folder)
    assert wish.status is WishStatus.IMPORTING
    # Nothing goes while the import still reads the files.
    await _poll(session, client, settings)
    assert client.removed == []
    assert _there(job_folder)

    job.status = ImportStatus.COMPLETED
    await session.commit()
    result = await _poll(session, client, settings, library_root=str(tmp_path / "library"))

    assert result.removed == [download.id]
    assert client.removed == [(download.client_id, True)]
    assert not _there(job_folder)
    assert _there(category_folder)
    assert download.stage is DownloadStage.REMOVED
    removed = await session.scalar(
        select(HistoryEvent).where(HistoryEvent.event_type == "download.removed")
    )
    assert removed is not None
    assert removed.message is not None
    assert "aus SABnzbd entfernt" in removed.message


async def test_without_clean_up_the_job_stays(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient("SABnzbd")
    settings = _sab(category_folder, remove_after_import=False)
    download = await _grab(session, cipher, client, wish, releases[0], settings)
    assert download.client_id is not None
    client.update(
        download.client_id,
        state=DownloadState.COMPLETED,
        progress=1.0,
        content_path="/downloads/audioarr/Die Jagd beginnt",
    )
    await _poll(session, client, settings)
    job = await session.scalar(select(ImportJob))
    assert job is not None
    job.status = ImportStatus.COMPLETED
    await session.commit()

    await _poll(session, client, settings)

    assert client.removed == []
    assert download.stage is not DownloadStage.REMOVED


class _RefusingClient(FakeDownloadClient):
    """The adapter refuses every id for a delete, as SABnzbd's did for its newer job ids."""

    async def remove(self, client_id: str, *, category: str, delete_files: bool) -> None:
        raise InvalidDownloadIdError("Not a SABnzbd job id")


async def test_a_download_the_client_refuses_does_not_stop_the_poll(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path, tmp_path: Path
) -> None:
    wish, releases = await _searched(session, cipher)
    client = _RefusingClient("SABnzbd")
    settings = _sab(category_folder)
    download = await _grab(session, cipher, client, wish, releases[0], settings)
    assert download.client_id is not None
    _job_folder_with_a_book(category_folder / "Die Jagd beginnt")
    client.update(
        download.client_id,
        state=DownloadState.COMPLETED,
        progress=1.0,
        content_path="/downloads/audioarr/Die Jagd beginnt",
    )
    await _poll(session, client, settings)
    job = await session.scalar(select(ImportJob))
    assert job is not None
    job.status = ImportStatus.COMPLETED
    # A second download, behind the first one, still running.
    other = Download(
        client=SABNZBD,
        client_id="other-job",
        name="Other",
        stage=DownloadStage.QUEUED,
        category="audioarr",
    )
    session.add(other)
    client.downloads["other-job"] = DownloadStatus(
        client_id="other-job",
        name="Other",
        state=DownloadState.DOWNLOADING,
        progress=0.5,
        category="audioarr",
    )
    await session.commit()

    result = await _poll(session, client, settings, library_root=str(tmp_path / "library"))

    assert result.errors == [download.id]
    assert result.removed == []
    assert download.stage is not DownloadStage.REMOVED
    assert (other.stage, other.progress) == (DownloadStage.DOWNLOADING, 0.5)


async def test_each_client_polls_only_its_own_downloads(
    session: AsyncSession, cipher: SecretCipher, category_folder: Path
) -> None:
    wish, releases = await _searched(session, cipher)
    sabnzbd = FakeDownloadClient("SABnzbd")
    await _grab(session, cipher, sabnzbd, wish, releases[0], _sab(category_folder))
    qbittorrent = FakeDownloadClient()

    result = await _poll(session, qbittorrent, QBT)

    assert result.updated == 0
    assert (await _poll(session, sabnzbd, _sab(category_folder))).updated == 1


SETUP = ClientSetup(key=SABNZBD, category="audioarr", save_path=None, mappings=())


@pytest.mark.parametrize(
    ("path", "setup", "library", "deleted"),
    [
        ("/data/usenet/audioarr/Book", SETUP, None, True),
        ("/data/usenet/AudioARR/Book", SETUP, None, True),
        ("/data/usenet/audioarr", SETUP, None, False),
        ("/data/usenet/tv/Show", SETUP, None, False),
        ("/audioarr/Book", SETUP, None, False),
        ("data/usenet/audioarr/Book", SETUP, None, False),
        ("/data/usenet/audioarr/Book", SETUP, "/data/usenet/audioarr/Book/x", False),
        ("/srv/books/audioarr/Book", SETUP, "/srv/books", False),
        (
            "/data/usenet/books/Book",
            ClientSetup(
                key=SABNZBD, category="audioarr", save_path="/data/usenet/books", mappings=()
            ),
            None,
            True,
        ),
        (
            "/data/usenet/audioarr/Book",
            ClientSetup(
                key=SABNZBD, category="audioarr", save_path="/data/usenet/books", mappings=()
            ),
            None,
            False,
        ),
    ],
)
def test_only_a_job_folder_of_the_category_is_deleted(
    path: str, setup: ClientSetup, library: str | None, deleted: bool
) -> None:
    assert usenet_job_folder(path, setup, library) is deleted


def test_the_category_of_sabnzbd_is_lower_case(category_folder: Path) -> None:
    setup = client_setup(_sab(category_folder))

    assert (setup.key, setup.category, setup.seeds, setup.remove_after_import) == (
        SABNZBD,
        "audioarr",
        False,
        True,
    )
