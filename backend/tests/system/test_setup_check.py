"""The set-up check (core/system/setup_check.py): connections, categories and folders."""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.config import Settings
from audioarr.core.crypto import SecretCipher
from audioarr.core.settings import SettingsStore
from audioarr.core.system import Area, CheckStatus, Finding, HealthChecks, SetupChecker
from audioarr.core.system import setup_check as module
from audioarr.db.models import Download, DownloadStage
from audioarr.integrations.base import ConnectionTestResult, IntegrationUnavailableError
from audioarr.integrations.download_clients.base import (
    ClientCategory,
    DownloadState,
    DownloadStatus,
)
from audioarr.integrations.indexers.base import IndexerInfo
from audioarr.integrations.library.base import LibraryInfo
from tests.fakes import FakeAdapters

type Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)

HASH_ONE = "1" * 40
HASH_TWO = "2" * 40
HASH_THREE = "3" * 40
NZO = "SABnzbd_nzo_book0001"


class Folders:
    """A library and a download folder next to each other, like the YAMS set-up."""

    def __init__(self, root: Path) -> None:
        self.library = root / "data" / "books"
        self.downloads = root / "data" / "downloads" / "torrents" / "audioarr"
        self.library.mkdir(parents=True)
        self.downloads.mkdir(parents=True)


@pytest.fixture
def folders(tmp_path: Path) -> Folders:
    return Folders(tmp_path)


@pytest.fixture(autouse=True)
def plenty_of_room(monkeypatch: pytest.MonkeyPatch) -> None:
    """The check warns about little room, so what a test reads from the disk of the machine
    that runs it must not decide the result: a runner with a nearly full disk fails otherwise."""
    monkeypatch.setattr(module, "_free_bytes", lambda _path: 500 * 1024**3)


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    return settings_store


@pytest.fixture
def adapters() -> FakeAdapters:
    return FakeAdapters()


@pytest.fixture
def checker(
    tmp_path: Path, session_factory: Sessions, store: SettingsStore, adapters: FakeAdapters
) -> SetupChecker:
    settings = Settings(config_dir=tmp_path / "config", static_dir=tmp_path / "static")
    settings.config_dir.mkdir()
    health = HealthChecks(
        settings=settings,
        session_factory=session_factory,
        settings_store=store,
        adapters=adapters,  # type: ignore[arg-type]
        which=lambda tool: f"/usr/bin/{tool}",
    )
    return SetupChecker(
        session_factory=session_factory,
        settings_store=store,
        adapters=adapters,  # type: ignore[arg-type]
        health=health,
        clock=lambda: NOW,
        timeout=2.0,
    )


async def set_up(store: SettingsStore, folders: Folders) -> None:
    """Everything that is needed, in order."""
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})
    await store.update(
        "qbittorrent", {"url": "http://qbittorrent:8081", "save_path": str(folders.downloads)}
    )
    await store.update(
        "audiobookshelf",
        {"url": "http://abs:13378", "token": "t" * 32, "library_id": "lib-books"},
    )
    await store.update("library", {"root": str(folders.library)})


def by_id(findings: tuple[Finding, ...]) -> dict[str, Finding]:
    return {finding.id: finding for finding in findings}


async def add_download(
    session_factory: Sessions,
    adapters: FakeAdapters,
    *,
    client_id: str,
    name: str,
    category: str,
    stage: DownloadStage = DownloadStage.SEEDING,
    content_path: str | None = None,
    client: str = "qbittorrent",
) -> None:
    """A download of AudioARR, and what the client says about it."""
    async with session_factory() as session:
        session.add(
            Download(
                client=client,
                client_id=client_id,
                name=name,
                stage=stage,
                content_path=content_path,
            )
        )
        await session.commit()
    adapters.fake_client.downloads[client_id] = DownloadStatus(
        client_id=client_id,
        name=name,
        state=DownloadState.SEEDING,
        progress=1.0,
        category=category,
    )


# ------------------------------------------------------------------------- a good set-up


async def test_a_good_set_up_has_nothing_to_complain_about(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    adapters: FakeAdapters,
    session_factory: Sessions,
) -> None:
    await set_up(store, folders)
    book = folders.downloads / "Die Jagd beginnt"
    book.mkdir()
    await add_download(
        session_factory,
        adapters,
        client_id=HASH_ONE,
        name="Die Jagd beginnt",
        category="audioarr",
        content_path=str(book),
    )

    report = await checker.run()
    found = by_id(report.findings)

    assert report.checked_at == NOW
    assert checker.latest is report
    assert report.status is CheckStatus.OK
    assert [f.status for f in report.findings if f.status is CheckStatus.ERROR] == []
    assert found["connection.prowlarr"].status is CheckStatus.OK
    assert found["connection.prowlarr_indexers"].message.startswith("1 Indexer für Hörbücher")
    assert found["connection.library"].message == "„Hörbücher“ (ohne Ordner)."
    assert found["connection.sabnzbd"].status is CheckStatus.SKIPPED
    assert found["category.qbittorrent"].status is CheckStatus.OK
    assert found["category.qbittorrent.moved"].message == (
        "Der bekannte Download liegt in der Kategorie „audioarr“."
    )
    assert found["path.library"].status is CheckStatus.OK
    assert found["path.download.qbittorrent"].status is CheckStatus.OK
    assert found["path.separate"].status is CheckStatus.OK
    assert found["path.files"].status is CheckStatus.OK
    assert found["path.hardlink"].status is CheckStatus.OK
    assert {f.area for f in report.findings} == set(Area)


async def test_nothing_is_changed_in_the_services_or_the_folders(
    checker: SetupChecker, store: SettingsStore, folders: Folders, adapters: FakeAdapters
) -> None:
    await set_up(store, folders)

    await checker.run()

    assert adapters.fake_client.added == []
    assert adapters.fake_client.removed == []
    assert adapters.fake_client.categories == {}
    assert list(folders.library.iterdir()) == []
    assert list(folders.downloads.iterdir()) == []


# --------------------------------------------------------------------------- connections


async def test_a_fresh_installation_says_what_is_missing(checker: SetupChecker) -> None:
    found = by_id((await checker.run()).findings)

    assert found["connection.prowlarr"].status is CheckStatus.ERROR
    assert found["connection.audiobookshelf"].status is CheckStatus.ERROR
    assert found["connection.download_client"].status is CheckStatus.ERROR
    assert found["connection.download_client"].link == "/settings/connections#qbittorrent-title"
    assert found["connection.qbittorrent"].status is CheckStatus.SKIPPED
    assert found["connection.searxng"].status is CheckStatus.SKIPPED
    assert found["connection.filmarr"].status is CheckStatus.SKIPPED
    assert found["connection.prowlarr_indexers"].status is CheckStatus.SKIPPED
    assert found["path.library"].status is CheckStatus.ERROR


async def test_one_download_client_is_enough(
    checker: SetupChecker, store: SettingsStore, folders: Folders
) -> None:
    await set_up(store, folders)

    found = by_id((await checker.run()).findings)

    assert "connection.download_client" not in found


async def test_a_connection_that_fails_is_an_error_with_its_reason(
    checker: SetupChecker, store: SettingsStore, folders: Folders, adapters: FakeAdapters
) -> None:
    await set_up(store, folders)

    async def refused() -> ConnectionTestResult:
        raise IntegrationUnavailableError("Prowlarr: connection refused")

    adapters.fake_indexer.test = refused  # type: ignore[method-assign]

    found = by_id((await checker.run()).findings)

    assert found["connection.prowlarr"].status is CheckStatus.ERROR
    assert found["connection.prowlarr"].message == "Prowlarr: connection refused."
    assert found["connection.prowlarr_indexers"].status is CheckStatus.SKIPPED


async def test_prowlarr_without_an_indexer_for_audiobooks(
    checker: SetupChecker, store: SettingsStore, folders: Folders, adapters: FakeAdapters
) -> None:
    await set_up(store, folders)

    async def only_a_film_indexer() -> list[IndexerInfo]:
        return [IndexerInfo(id="2", name="Film", supports_audiobooks=False)]

    adapters.fake_indexer.list_indexers = only_a_film_indexer  # type: ignore[method-assign]

    found = by_id((await checker.run()).findings)

    assert found["connection.prowlarr_indexers"].status is CheckStatus.ERROR
    assert (
        "Prowlarr hat keinen eingeschalteten Indexer"
        in found["connection.prowlarr_indexers"].message
    )


async def test_an_indexer_number_that_prowlarr_does_not_have(
    checker: SetupChecker, store: SettingsStore, folders: Folders
) -> None:
    await set_up(store, folders)
    await store.update("prowlarr", {"indexer_id": "77"})

    found = by_id((await checker.run()).findings)

    assert found["connection.prowlarr_indexers"].status is CheckStatus.WARNING
    assert "77" in found["connection.prowlarr_indexers"].message


@pytest.mark.parametrize(
    ("library_id", "libraries", "message"),
    [
        ("", [LibraryInfo(id="a", name="A", media_type="book")], "keine Bibliothek ausgewählt"),
        ("zzz", [LibraryInfo(id="a", name="A", media_type="book")], "gibt es in Audiobookshelf"),
        ("a", [LibraryInfo(id="a", name="Podcasts", media_type="podcast")], "keine Bibliothek für"),
    ],
)
async def test_the_chosen_audiobookshelf_library_must_be_there(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    adapters: FakeAdapters,
    library_id: str,
    libraries: list[LibraryInfo],
    message: str,
) -> None:
    await set_up(store, folders)
    await store.update("audiobookshelf", {"library_id": library_id})

    async def listed() -> list[LibraryInfo]:
        return libraries

    adapters.fake_library.list_libraries = listed  # type: ignore[method-assign]

    found = by_id((await checker.run()).findings)

    assert found["connection.library"].status is CheckStatus.ERROR
    assert message in found["connection.library"].message


# ---------------------------------------------------------------------------- categories


@pytest.mark.parametrize(("category", "app"), [("radarr", "Radarr"), ("TV-Sonarr", "Sonarr")])
async def test_the_category_of_another_app_is_refused(
    checker: SetupChecker, store: SettingsStore, folders: Folders, category: str, app: str
) -> None:
    await set_up(store, folders)
    await store.update("qbittorrent", {"category": category})

    found = by_id((await checker.run()).findings)

    finding = found["category.qbittorrent"]
    assert finding.status is CheckStatus.ERROR
    assert f"ist die Kategorie von {app}" in finding.message
    assert finding.hint is not None
    assert finding.link == "/settings/connections#qbittorrent-title"


async def test_a_category_that_exists_says_where_it_loads(
    checker: SetupChecker, store: SettingsStore, folders: Folders, adapters: FakeAdapters
) -> None:
    await set_up(store, folders)
    adapters.fake_client.categories["audioarr"] = "/data/downloads/torrents/audioarr"

    found = by_id((await checker.run()).findings)

    assert found["category.qbittorrent"].status is CheckStatus.OK
    assert "/data/downloads/torrents/audioarr" in found["category.qbittorrent"].message


async def test_downloads_in_the_category_of_another_app_are_found(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    adapters: FakeAdapters,
    session_factory: Sessions,
) -> None:
    await set_up(store, folders)
    await add_download(
        session_factory, adapters, client_id=HASH_ONE, name="Woodwalkers", category="radarr"
    )
    await add_download(
        session_factory, adapters, client_id=HASH_TWO, name="Great Hunt", category="radarr"
    )
    await add_download(
        session_factory, adapters, client_id=HASH_THREE, name="Fine", category="audioarr"
    )
    await add_download(
        session_factory,
        adapters,
        client_id="4" * 40,
        name="Removed",
        category="radarr",
        stage=DownloadStage.REMOVED,
    )

    found = by_id((await checker.run()).findings)

    moved = found["category.qbittorrent.moved"]
    assert moved.status is CheckStatus.ERROR
    assert moved.message.startswith("2 Downloads von AudioARR liegen in qBittorrent nicht in")
    assert "„radarr“ (2)" in moved.message
    assert sorted(moved.examples) == ["Great Hunt", "Woodwalkers"]
    assert moved.hint is not None
    # Only the own category counts as a good place; the removed one is not looked at.
    assert found["category.qbittorrent"].status is CheckStatus.OK


async def test_a_download_the_client_lost_is_not_a_moved_one(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    adapters: FakeAdapters,
    session_factory: Sessions,
) -> None:
    await set_up(store, folders)
    await add_download(
        session_factory, adapters, client_id=HASH_ONE, name="Gone", category="audioarr"
    )
    del adapters.fake_client.downloads[HASH_ONE]

    found = by_id((await checker.run()).findings)

    assert "category.qbittorrent.moved" not in found


async def test_usenet_category_names_are_compared_in_lower_case(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    adapters: FakeAdapters,
    session_factory: Sessions,
) -> None:
    await set_up(store, folders)
    await store.update("sabnzbd", {"url": "http://sab:8080", "api_key": "s" * 32})
    await add_download(
        session_factory, adapters, client_id=NZO, name="Book", category="Audioarr", client="sabnzbd"
    )
    adapters.fake_usenet.downloads[NZO] = adapters.fake_client.downloads[NZO]

    found = by_id((await checker.run()).findings)

    assert found["category.sabnzbd.moved"].status is CheckStatus.OK


async def test_a_client_that_does_not_answer_is_not_asked_about_categories(
    checker: SetupChecker, store: SettingsStore, folders: Folders, adapters: FakeAdapters
) -> None:
    await set_up(store, folders)

    async def down() -> ConnectionTestResult:
        raise IntegrationUnavailableError("qBittorrent: not reachable")

    adapters.fake_client.test = down  # type: ignore[method-assign]
    adapters.fake_client.unreachable = True

    found = by_id((await checker.run()).findings)

    assert found["connection.qbittorrent"].status is CheckStatus.ERROR
    assert found["category.qbittorrent"].status is CheckStatus.SKIPPED
    assert found["category.qbittorrent"].message == "Nicht geprüft: antwortet nicht."
    assert found["path.library"].status is CheckStatus.OK


async def test_a_part_that_fails_does_not_spoil_the_others(
    checker: SetupChecker, store: SettingsStore, folders: Folders, adapters: FakeAdapters
) -> None:
    await set_up(store, folders)

    async def broken() -> list[ClientCategory]:
        raise RuntimeError("boom")

    adapters.fake_client.list_categories = broken  # type: ignore[method-assign]

    found = by_id((await checker.run()).findings)

    assert found["category.qbittorrent"].status is CheckStatus.WARNING
    assert found["category.qbittorrent"].message == "Prüfung fehlgeschlagen, siehe Protokoll."
    assert found["path.library"].status is CheckStatus.OK
    assert found["connection.prowlarr"].status is CheckStatus.OK


# ------------------------------------------------------------------------------- paths


async def test_a_library_folder_that_does_not_exist(
    checker: SetupChecker, store: SettingsStore, folders: Folders, tmp_path: Path
) -> None:
    await set_up(store, folders)
    await store.update("library", {"root": str(tmp_path / "nowhere")})

    found = by_id((await checker.run()).findings)

    assert found["path.library"].status is CheckStatus.ERROR
    assert (
        found["path.library"].message
        == f"Den Ordner {tmp_path / 'nowhere'} gibt es für AudioARR nicht."
    )


async def test_a_library_folder_that_cannot_be_written(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await set_up(store, folders)
    monkeypatch.setattr(module, "_can_use", lambda _path: False)

    found = by_id((await checker.run()).findings)

    assert found["path.library"].status is CheckStatus.ERROR
    assert "darf in" in found["path.library"].message


async def test_a_download_folder_that_audioarr_does_not_see(
    checker: SetupChecker, store: SettingsStore, folders: Folders
) -> None:
    await set_up(store, folders)
    await store.update("qbittorrent", {"save_path": "/downloads/audioarr"})

    found = by_id((await checker.run()).findings)

    finding = found["path.download.qbittorrent"]
    assert finding.status is CheckStatus.ERROR
    assert "/downloads/audioarr" in finding.message


async def test_a_path_mapping_makes_the_folder_visible(
    checker: SetupChecker, store: SettingsStore, folders: Folders
) -> None:
    await set_up(store, folders)
    await store.update(
        "qbittorrent",
        {
            "save_path": "/downloads/audioarr",
            "path_mappings": [{"remote": "/downloads", "local": str(folders.downloads.parent)}],
        },
    )

    found = by_id((await checker.run()).findings)

    assert found["path.download.qbittorrent"].status is CheckStatus.OK
    assert "(bei qBittorrent: /downloads/audioarr)" in found["path.download.qbittorrent"].message


async def test_a_download_folder_inside_the_library(
    checker: SetupChecker, store: SettingsStore, folders: Folders
) -> None:
    await set_up(store, folders)
    inside = folders.library / "_downloads"
    inside.mkdir()
    await store.update("qbittorrent", {"save_path": str(inside)})

    finding = by_id((await checker.run()).findings)["path.separate"]

    assert finding.status is CheckStatus.ERROR
    assert finding.examples == (f"qBittorrent: {inside}",)


async def test_the_library_as_the_download_folder(
    checker: SetupChecker, store: SettingsStore, folders: Folders
) -> None:
    await set_up(store, folders)
    await store.update("qbittorrent", {"save_path": str(folders.library)})

    assert by_id((await checker.run()).findings)["path.separate"].status is CheckStatus.ERROR


async def test_a_download_that_lies_in_the_library(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    adapters: FakeAdapters,
    session_factory: Sessions,
) -> None:
    await set_up(store, folders)
    await store.update("qbittorrent", {"save_path": ""})
    book = folders.library / "Half a book"
    book.mkdir()
    await add_download(
        session_factory,
        adapters,
        client_id=HASH_ONE,
        name="Half a book",
        category="audioarr",
        content_path=str(book),
    )

    finding = by_id((await checker.run()).findings)["path.separate"]

    assert finding.status is CheckStatus.ERROR
    assert finding.examples == ("Half a book",)


async def test_without_a_download_folder_and_without_downloads_nothing_is_known(
    checker: SetupChecker, store: SettingsStore, folders: Folders
) -> None:
    await set_up(store, folders)
    await store.update("qbittorrent", {"save_path": ""})

    found = by_id((await checker.run()).findings)

    assert found["path.separate"].status is CheckStatus.SKIPPED
    assert found["path.download.qbittorrent"].status is CheckStatus.SKIPPED
    assert found["path.hardlink"].status is CheckStatus.SKIPPED
    assert "path.files" not in found


async def test_files_the_client_names_but_audioarr_does_not_find(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    adapters: FakeAdapters,
    session_factory: Sessions,
) -> None:
    await set_up(store, folders)
    present = folders.downloads / "There"
    present.mkdir()
    await add_download(
        session_factory,
        adapters,
        client_id=HASH_ONE,
        name="There",
        category="audioarr",
        content_path=str(present),
    )
    await add_download(
        session_factory,
        adapters,
        client_id=HASH_TWO,
        name="Not there",
        category="audioarr",
        content_path="/downloads/audioarr/Not there",
    )

    finding = by_id((await checker.run()).findings)["path.files"]

    assert finding.status is CheckStatus.ERROR
    assert finding.message.startswith("Bei 1 von 2 abgeschlossenen Downloads findet AudioARR")
    assert "/downloads/audioarr/Not there" in finding.message
    assert finding.examples == ("Not there",)


async def test_usenet_downloads_that_are_removed_after_the_import_are_not_looked_for(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    adapters: FakeAdapters,
    session_factory: Sessions,
) -> None:
    await set_up(store, folders)
    await store.update("sabnzbd", {"url": "http://sab:8080", "api_key": "s" * 32})
    await add_download(
        session_factory,
        adapters,
        client_id=NZO,
        name="Book",
        category="audioarr",
        stage=DownloadStage.COMPLETED,
        content_path="/gone/Book",
        client="sabnzbd",
    )

    assert "path.files" not in by_id((await checker.run()).findings)

    await store.update("sabnzbd", {"remove_after_import": False})

    assert by_id((await checker.run()).findings)["path.files"].status is CheckStatus.ERROR


async def test_library_and_downloads_on_different_disks_cannot_hardlink(
    checker: SetupChecker,
    store: SettingsStore,
    folders: Folders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await set_up(store, folders)
    monkeypatch.setattr(module, "_device", lambda path: 1 if path == str(folders.library) else 2)

    finding = by_id((await checker.run()).findings)["path.hardlink"]

    assert finding.status is CheckStatus.WARNING
    assert "verschiedenen Laufwerken" in finding.message


async def test_copying_needs_no_hardlinks(
    checker: SetupChecker, store: SettingsStore, folders: Folders
) -> None:
    await set_up(store, folders)
    await store.update("library", {"transfer_mode": "copy"})

    finding = by_id((await checker.run()).findings)["path.hardlink"]

    assert finding.status is CheckStatus.SKIPPED
    assert finding.message == "Eingestellt ist Kopieren, Hardlinks braucht es nicht."


async def test_every_finding_has_a_stable_id_and_a_link_only_where_something_can_be_done(
    checker: SetupChecker,
) -> None:
    report = await checker.run()

    ids = [finding.id for finding in report.findings]
    assert len(ids) == len(set(ids))
    assert all(
        f.link or f.status is not CheckStatus.ERROR or f.id.startswith("path")
        for f in report.findings
    )
    assert report.status is CheckStatus.ERROR


# -------------------------------------------------------------------------------- the API


async def test_the_api_runs_the_check_and_keeps_the_last_result(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    assert (await client.get("/api/v1/system/setup-check")).json() is None

    posted = await client.post("/api/v1/system/setup-check")

    assert posted.status_code == 200
    body = posted.json()
    assert body["status"] == "error"
    found = {finding["id"]: finding for finding in body["findings"]}
    assert found["connection.prowlarr"] == {
        "id": "connection.prowlarr",
        "area": "connections",
        "subject": "Prowlarr",
        "status": "error",
        "message": "Nicht eingerichtet, ohne den geht es nicht.",
        "hint": "Adresse und Zugang unter Einstellungen → Verbindungen eintragen.",
        "link": "/settings/connections#prowlarr-title",
        "examples": [],
    }
    assert {finding["area"] for finding in body["findings"]} == {
        "connections",
        "categories",
        "paths",
    } - {"categories"}
    assert (await client.get("/api/v1/system/setup-check")).json() == body


async def test_a_library_folder_with_little_room_is_a_warning(
    checker: SetupChecker, store: SettingsStore, folders: Folders, monkeypatch: pytest.MonkeyPatch
) -> None:
    await set_up(store, folders)
    monkeypatch.setattr(module, "_free_bytes", lambda _path: 3 * 1024**3)

    found = by_id((await checker.run()).findings)

    assert found["path.library"].status is CheckStatus.WARNING
    assert "nur noch" in found["path.library"].message


def test_two_mounts_of_one_disk_are_told_apart(tmp_path: Path) -> None:
    table = tmp_path / "mountinfo"
    table.write_text(
        "22 1 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "31 22 8:1 /media/books /books rw - ext4 /dev/sda1 rw\n"
        "32 22 8:1 /media/downloads /down\\040loads rw - ext4 /dev/sda1 rw\n",
        encoding="utf-8",
    )

    assert module._mount_point("/books/Author", str(table)) == "/books"
    assert module._mount_point("/down loads", str(table)) == "/down loads"
    assert module._mount_point("/booksellers", str(table)) == "/"
