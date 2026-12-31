import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest

from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.download_clients import qbittorrent
from audioarr.integrations.download_clients.base import (
    AddDownload,
    ConnectionStatus,
    DownloadClient,
    DownloadState,
)
from audioarr.integrations.download_clients.qbittorrent import QBittorrentClient, map_state
from audioarr.logging import redact

from .fake_qbittorrent import (
    INDEXER_URL,
    QBITTORRENT_URL,
    SESSION_COOKIE,
    FakeQBittorrent,
    make_torrent,
)

pytestmark = pytest.mark.integration

CATEGORY = "audioarr"
FOLDER = "/data/downloads/torrents/audioarr"

DOWNLOADING = "1111111111111111111111111111111111111111"
SEEDING = "2222222222222222222222222222222222222222"
STOPPED = "3333333333333333333333333333333333333333"
FOREIGN = "4444444444444444444444444444444444444444"
UNCATEGORIZED = "5555555555555555555555555555555555555555"

TORRENT_PATH = "/1/download"
TORRENT_URL = f"{INDEXER_URL}{TORRENT_PATH}?apikey=indexer-secret&file=book"


@pytest.fixture
def fake() -> FakeQBittorrent:
    return FakeQBittorrent()


@pytest.fixture
async def client(fake: FakeQBittorrent) -> AsyncIterator[QBittorrentClient]:
    async with QBittorrentClient(
        QBITTORRENT_URL, api_key=fake.api_key, transport=fake.transport
    ) as qbittorrent_client:
        yield qbittorrent_client


@pytest.fixture
async def password_client(fake: FakeQBittorrent) -> AsyncIterator[QBittorrentClient]:
    async with QBittorrentClient(
        QBITTORRENT_URL,
        username=fake.username,
        password=fake.password,
        transport=fake.transport,
    ) as qbittorrent_client:
        yield qbittorrent_client


def serve_torrent(fake: FakeQBittorrent, name: str = "Die Verwandlung") -> str:
    data, info_hash = make_torrent(name)
    fake.sources[TORRENT_PATH] = httpx.Response(200, content=data)
    return info_hash


def test_implements_the_download_client_interface(client: QBittorrentClient) -> None:
    assert isinstance(client, DownloadClient)


def test_api_key_and_password_cannot_be_combined() -> None:
    with pytest.raises(ValueError, match="either"):
        QBittorrentClient(QBITTORRENT_URL, api_key="qbt_key", username="admin", password="pw")
    with pytest.raises(ValueError, match="together"):
        QBittorrentClient(QBITTORRENT_URL, username="admin")


# --- connection test and authentication -----------------------------------------------------


async def test_connection_test_with_api_key(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    result = await client.test()

    assert result.ok
    assert result.version == "5.2.4"
    assert result.message == "WebAPI 2.14.1"
    assert not fake.calls_to("/api/v2/auth/login")
    assert all(call.headers["authorization"] == f"Bearer {fake.api_key}" for call in fake.calls)


async def test_connection_test_with_username_and_password(
    fake: FakeQBittorrent, password_client: QBittorrentClient
) -> None:
    result = await password_client.test()

    assert result.ok
    assert result.version == "5.2.4"
    assert len(fake.calls_to("/api/v2/auth/login")) == 1
    version_call = fake.calls_to("/api/v2/app/version")[0]
    assert SESSION_COOKIE in version_call.headers["cookie"]
    assert "authorization" not in version_call.headers


async def test_login_sends_a_referer_that_matches_the_address(
    fake: FakeQBittorrent, password_client: QBittorrentClient
) -> None:
    await password_client.test()

    assert fake.calls_to("/api/v2/auth/login")[0].headers["referer"] == QBITTORRENT_URL


async def test_connection_test_without_credentials_when_auth_is_bypassed() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="v5.2.4"))

    async with QBittorrentClient(QBITTORRENT_URL, transport=transport) as anonymous:
        assert (await anonymous.test()).ok


async def test_wrong_api_key_fails_with_a_hint(fake: FakeQBittorrent) -> None:
    async with QBittorrentClient(
        QBITTORRENT_URL, api_key="qbt_wrongwrongwrongwrongwrongwro", transport=fake.transport
    ) as wrong:
        result = await wrong.test()

    assert not result.ok
    assert "Zugriff verweigert" in result.message
    assert "5.2.0" in result.message
    assert "qbt_wrong" not in result.message
    assert result.refused


@pytest.mark.parametrize("legacy", [False, True])
async def test_wrong_password_fails(fake: FakeQBittorrent, legacy: bool) -> None:
    fake.legacy = legacy
    async with QBittorrentClient(
        QBITTORRENT_URL, username="admin", password="wrong-password", transport=fake.transport
    ) as wrong:
        result = await wrong.test()
        with pytest.raises(IntegrationAuthError):
            await wrong.list(category=CATEGORY)

    assert not result.ok
    assert result.refused
    assert "wrong-password" not in result.message
    assert not fake.calls_to("/api/v2/torrents/info")


async def test_rejected_login_is_not_repeated_right_away(
    fake: FakeQBittorrent, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1000.0
    monkeypatch.setattr(f"{qbittorrent.__name__}.monotonic", lambda: now)

    async with QBittorrentClient(
        QBITTORRENT_URL, username="admin", password="wrong-password", transport=fake.transport
    ) as wrong:
        for _ in range(10):
            with pytest.raises(IntegrationAuthError):
                await wrong.list(category=CATEGORY)
        assert len(fake.calls_to("/api/v2/auth/login")) == 1

        # The password was corrected in qBittorrent in the meantime.
        fake.password = "wrong-password"
        now += qbittorrent.LOGIN_COOLDOWN_SECONDS + 1
        assert len(await wrong.list(category=CATEGORY)) == 3


async def test_unreachable_server_fails_the_connection_test() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with QBittorrentClient(
        QBITTORRENT_URL, api_key="qbt_key", transport=httpx.MockTransport(handler)
    ) as unreachable:
        result = await unreachable.test()
        with pytest.raises(IntegrationUnavailableError):
            await unreachable.list(category=CATEGORY)

    assert not result.ok
    assert result.message == "qBittorrent: nicht erreichbar"


async def test_another_web_service_is_not_mistaken_for_qbittorrent() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="<html>Hello</html>"))

    async with QBittorrentClient(QBITTORRENT_URL, transport=transport) as other:
        result = await other.test()

    assert not result.ok
    assert result.version is None


async def test_expired_session_is_renewed(
    fake: FakeQBittorrent, password_client: QBittorrentClient
) -> None:
    assert len(await password_client.list(category=CATEGORY)) == 3
    fake.expire_sessions()

    assert len(await password_client.list(category=CATEGORY)) == 3
    assert len(fake.calls_to("/api/v2/auth/login")) == 2


async def test_parallel_requests_renew_the_session_only_once(
    fake: FakeQBittorrent, password_client: QBittorrentClient
) -> None:
    await password_client.list(category=CATEGORY)
    fake.expire_sessions()

    results = await asyncio.gather(*(password_client.list(category=CATEGORY) for _ in range(5)))

    assert all(len(result) == 3 for result in results)
    assert len(fake.calls_to("/api/v2/auth/login")) == 2


async def test_credentials_and_session_are_masked_in_logs(
    fake: FakeQBittorrent, client: QBittorrentClient, password_client: QBittorrentClient
) -> None:
    await password_client.test()
    session = next(iter(fake.sessions))

    text = redact(f"key={fake.api_key} password={fake.password} cookie={session}")

    assert text == "key=*** password=*** cookie=***"


# --- category -------------------------------------------------------------------------------


async def test_ensure_category_creates_it_with_its_own_folder(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    await client.ensure_category(CATEGORY, FOLDER)

    assert fake.categories[CATEGORY] == {"name": CATEGORY, "savePath": FOLDER}
    assert fake.categories["tv"]["savePath"] == "/data/downloads/torrents/tv"


async def test_ensure_category_twice_changes_nothing(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    await client.ensure_category(CATEGORY, FOLDER)
    await client.ensure_category(CATEGORY, f"{FOLDER}/")
    await client.ensure_category(CATEGORY)

    assert len(fake.calls_to("/api/v2/torrents/createCategory")) == 1
    assert not fake.calls_to("/api/v2/torrents/editCategory")


async def test_ensure_category_moves_an_existing_category(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    fake.categories[CATEGORY] = {"name": CATEGORY, "savePath": "/data/elsewhere"}

    await client.ensure_category(CATEGORY, FOLDER)

    assert fake.categories[CATEGORY]["savePath"] == FOLDER


async def test_list_categories_says_each_name_with_its_folder(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    fake.categories["empty"] = {"name": "empty", "savePath": ""}

    categories = await client.list_categories()

    assert {(c.name, c.save_path) for c in categories} == {
        ("tv", "/data/downloads/torrents/tv"),
        ("movies", "/data/downloads/torrents/movies"),
        ("empty", None),
    }
    # Only the categories: no torrent was asked for.
    assert not fake.calls_to("/api/v2/torrents/info")


async def test_categories_of_names_the_category_of_each_download_whatever_it_is(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    found = await client.categories_of([DOWNLOADING, FOREIGN, UNCATEGORIZED, "6" * 40])

    assert found == {DOWNLOADING: CATEGORY, FOREIGN: "tv", UNCATEGORIZED: ""}
    (call,) = fake.calls_to("/api/v2/torrents/info")
    assert call.params == {"hashes": f"{DOWNLOADING}|{FOREIGN}|{UNCATEGORIZED}|{'6' * 40}"}


async def test_categories_of_never_passes_on_something_that_is_no_info_hash(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    assert await client.categories_of(["all", "a|b", "../", ""]) == {}
    assert await client.categories_of([]) == {}

    assert not fake.calls_to("/api/v2/torrents/info")


# --- only the own category ------------------------------------------------------------------


async def test_list_returns_only_downloads_of_the_category(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    downloads = await client.list(category=CATEGORY)

    assert [download.client_id for download in downloads] == [DOWNLOADING, SEEDING, STOPPED]
    assert fake.calls_to("/api/v2/torrents/info")[0].params == {"category": CATEGORY}


async def test_list_drops_foreign_downloads_even_if_the_server_returns_them(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    fake.ignore_category_filter = True

    downloads = await client.list(category=CATEGORY)

    assert {download.category for download in downloads} == {CATEGORY}
    assert len(downloads) == 3


async def test_list_maps_the_fields(client: QBittorrentClient) -> None:
    downloading, seeding, stopped = await client.list(category=CATEGORY)

    assert downloading.name == "Franz Kafka - Die Verwandlung (ungekuerzt)"
    assert downloading.state is DownloadState.DOWNLOADING
    assert downloading.progress == 0.4375
    assert downloading.size_bytes == 268435456
    assert downloading.eta_seconds == 1260
    assert downloading.save_path == FOLDER
    assert downloading.content_path == f"{FOLDER}/Franz Kafka - Die Verwandlung (ungekuerzt)"
    assert downloading.error is None
    assert (downloading.downloaded_bytes, downloading.uploaded_bytes) == (117440512, 0)

    assert seeding.state is DownloadState.SEEDING
    assert seeding.progress == 1.0
    assert seeding.ratio == 1.52
    assert seeding.seeding_seconds == 259200
    assert (seeding.downloaded_bytes, seeding.uploaded_bytes) == (734003200, 1115684864)
    assert seeding.eta_seconds is None

    assert stopped.state is DownloadState.COMPLETED
    assert stopped.ratio is None
    assert stopped.content_path == f"{FOLDER}/Theodor Fontane - Effi Briest.m4b"


@pytest.mark.parametrize("category", ["", "  "])
async def test_an_empty_category_is_never_sent(
    fake: FakeQBittorrent, client: QBittorrentClient, category: str
) -> None:
    with pytest.raises(ValueError, match="category"):
        await client.list(category=category)
    with pytest.raises(ValueError, match="category"):
        await client.get(UNCATEGORIZED, category=category)
    with pytest.raises(ValueError, match="category"):
        await client.remove(UNCATEGORIZED, category=category, delete_files=True)
    with pytest.raises(ValueError, match="category"):
        await client.ensure_category(category)
    with pytest.raises(ValueError, match="category"):
        await client.add(AddDownload(source=f"magnet:?xt=urn:btih:{'ab' * 20}", category=category))

    assert not fake.calls
    assert len(fake.torrents) == 5


async def test_get_returns_a_download_of_the_category(client: QBittorrentClient) -> None:
    download = await client.get(SEEDING.upper(), category=CATEGORY)

    assert download is not None
    assert download.client_id == SEEDING
    assert download.state is DownloadState.SEEDING


@pytest.mark.parametrize("client_id", [FOREIGN, UNCATEGORIZED, "ab" * 20])
async def test_get_does_not_see_foreign_or_missing_downloads(
    client: QBittorrentClient, client_id: str
) -> None:
    assert await client.get(client_id, category=CATEGORY) is None


async def test_remove_deletes_a_download_of_the_category(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    await client.remove(STOPPED, category=CATEGORY, delete_files=True)

    assert fake.torrent(STOPPED) is None
    assert len(fake.torrents) == 4
    assert fake.calls_to("/api/v2/torrents/delete")[0].form == {
        "hashes": STOPPED,
        "deleteFiles": "true",
    }


async def test_remove_can_keep_the_files(fake: FakeQBittorrent, client: QBittorrentClient) -> None:
    await client.remove(STOPPED, category=CATEGORY, delete_files=False)

    assert fake.calls_to("/api/v2/torrents/delete")[0].form["deleteFiles"] == "false"


@pytest.mark.parametrize("client_id", [FOREIGN, UNCATEGORIZED, "ab" * 20])
async def test_remove_never_touches_foreign_downloads(
    fake: FakeQBittorrent, client: QBittorrentClient, client_id: str
) -> None:
    await client.remove(client_id, category=CATEGORY, delete_files=True)

    assert not fake.calls_to("/api/v2/torrents/delete")
    assert len(fake.torrents) == 5


@pytest.mark.parametrize("client_id", ["all", f"{STOPPED}|{FOREIGN}", "", "xyz"])
async def test_only_single_info_hashes_are_accepted(
    fake: FakeQBittorrent, client: QBittorrentClient, client_id: str
) -> None:
    with pytest.raises(ValueError, match="info hash"):
        await client.get(client_id, category=CATEGORY)
    with pytest.raises(ValueError, match="info hash"):
        await client.remove(client_id, category=CATEGORY, delete_files=True)

    assert not fake.calls
    assert len(fake.torrents) == 5


# --- adding ---------------------------------------------------------------------------------


async def test_add_uploads_the_torrent_file(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    info_hash = serve_torrent(fake)

    client_id = await client.add(
        AddDownload(source=TORRENT_URL, category=CATEGORY, save_path=FOLDER, tags=["audioarr"])
    )

    assert client_id == info_hash
    added = fake.torrent(info_hash)
    assert added is not None
    assert added["category"] == CATEGORY
    assert added["save_path"] == FOLDER

    form = fake.calls_to("/api/v2/torrents/add")[0].form
    assert form.pop("torrents") == make_torrent()[0]
    assert form == {
        "category": CATEGORY,
        "savepath": FOLDER,
        "autoTMM": "false",
        "tags": "audioarr",
        "stopped": "false",
        "paused": "false",
        "ratioLimit": "-1",
        "seedingTimeLimit": "-1",
        "inactiveSeedingTimeLimit": "-1",
    }

    download = await client.get(client_id, category=CATEGORY)
    assert download is not None
    assert download.state is DownloadState.DOWNLOADING


async def test_add_does_not_leak_credentials_to_the_indexer(
    fake: FakeQBittorrent, password_client: QBittorrentClient
) -> None:
    serve_torrent(fake)
    await password_client.list(category=CATEGORY)

    await password_client.add(AddDownload(source=TORRENT_URL, category=CATEGORY))

    indexer_call = fake.calls_to(TORRENT_PATH)[0]
    assert indexer_call.params == {"apikey": "indexer-secret", "file": "book"}
    assert "cookie" not in indexer_call.headers
    assert "authorization" not in indexer_call.headers
    assert "referer" not in indexer_call.headers


async def test_add_twice_changes_nothing(fake: FakeQBittorrent, client: QBittorrentClient) -> None:
    serve_torrent(fake)
    download = AddDownload(source=TORRENT_URL, category=CATEGORY, save_path=FOLDER)

    first = await client.add(download)
    second = await client.add(download)

    assert first == second
    assert len(fake.calls_to("/api/v2/torrents/add")) == 1
    assert len(fake.torrents) == 6


async def test_add_with_seeding_limits_and_paused(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    serve_torrent(fake)

    client_id = await client.add(
        AddDownload(
            source=TORRENT_URL,
            category=CATEGORY,
            paused=True,
            seed_ratio_limit=2.0,
            seed_time_limit_minutes=20160,
        )
    )

    form = fake.calls_to("/api/v2/torrents/add")[0].form
    assert form["ratioLimit"] == "2.0"
    assert form["seedingTimeLimit"] == "20160"
    assert form["stopped"] == "true"
    assert "savepath" not in form
    assert "autoTMM" not in form
    download = await client.get(client_id, category=CATEGORY)
    assert download is not None
    assert download.state is DownloadState.PAUSED


async def test_add_magnet_link(fake: FakeQBittorrent, client: QBittorrentClient) -> None:
    info_hash = "c12fe1c06bba254a9dc9f519b335aa7c1367a88a"
    magnet = f"magnet:?xt=urn:btih:{info_hash.upper()}&dn=Die+Verwandlung"

    client_id = await client.add(AddDownload(source=magnet, category=CATEGORY))

    assert client_id == info_hash
    assert fake.calls_to("/api/v2/torrents/add")[0].form["urls"] == magnet
    assert [call.host for call in fake.calls] == ["qbittorrent.test"] * 2


async def test_add_follows_a_redirect_to_the_torrent_file(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    data, info_hash = make_torrent()
    fake.sources[TORRENT_PATH] = httpx.Response(302, headers={"location": "/files/book.torrent"})
    fake.sources["/files/book.torrent"] = httpx.Response(200, content=data)

    assert await client.add(AddDownload(source=TORRENT_URL, category=CATEGORY)) == info_hash


async def test_add_follows_a_redirect_to_a_magnet_link(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    info_hash = "c12fe1c06bba254a9dc9f519b335aa7c1367a88a"
    magnet = f"magnet:?xt=urn:btih:{info_hash}"
    fake.sources[TORRENT_PATH] = httpx.Response(301, headers={"location": magnet})

    assert await client.add(AddDownload(source=TORRENT_URL, category=CATEGORY)) == info_hash
    assert fake.calls_to("/api/v2/torrents/add")[0].form["urls"] == magnet


async def test_add_gives_up_on_a_redirect_loop(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    fake.sources[TORRENT_PATH] = httpx.Response(302, headers={"location": TORRENT_PATH})

    with pytest.raises(IntegrationResponseError, match="Weiterleitungen"):
        await client.add(AddDownload(source=TORRENT_URL, category=CATEGORY))

    assert not fake.calls_to("/api/v2/torrents/add")


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="<html>Please log in</html>"),
        httpx.Response(200, json={"error": "not found"}),
        httpx.Response(404),
        httpx.Response(302, headers={"location": "ftp://indexer.test/book.torrent"}),
    ],
)
async def test_add_fails_cleanly_when_the_source_is_not_a_torrent(
    fake: FakeQBittorrent, client: QBittorrentClient, answer: httpx.Response
) -> None:
    fake.sources[TORRENT_PATH] = answer

    with pytest.raises(IntegrationResponseError) as error:
        await client.add(AddDownload(source=TORRENT_URL, category=CATEGORY))

    assert "indexer-secret" not in str(error.value)
    assert "indexer.test" not in str(error.value)
    assert not fake.calls_to("/api/v2/torrents/add")


@pytest.mark.parametrize("legacy", [False, True])
async def test_add_does_not_take_over_a_foreign_download(
    fake: FakeQBittorrent, legacy: bool
) -> None:
    fake.legacy = legacy
    info_hash = serve_torrent(fake)
    fake.torrents.append({"hash": info_hash, "name": "by hand", "category": "", "progress": 1})

    async with QBittorrentClient(
        QBITTORRENT_URL, username=fake.username, password=fake.password, transport=fake.transport
    ) as qbittorrent_client:
        with pytest.raises(IntegrationResponseError, match="außerhalb der Kategorie"):
            await qbittorrent_client.add(AddDownload(source=TORRENT_URL, category=CATEGORY))
        assert await qbittorrent_client.get(info_hash, category=CATEGORY) is None

    assert fake.torrent(info_hash) == {
        "hash": info_hash,
        "name": "by hand",
        "category": "",
        "progress": 1,
    }


async def test_add_works_with_the_plain_text_answer_of_older_versions(
    fake: FakeQBittorrent, password_client: QBittorrentClient
) -> None:
    fake.legacy = True
    info_hash = serve_torrent(fake)

    assert await password_client.add(AddDownload(source=TORRENT_URL, category=CATEGORY)) == (
        info_hash
    )
    assert fake.torrent(info_hash) is not None


# --- states ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("allocating", DownloadState.DOWNLOADING),
        ("downloading", DownloadState.DOWNLOADING),
        ("forcedDL", DownloadState.DOWNLOADING),
        ("metaDL", DownloadState.DOWNLOADING),
        ("forcedMetaDL", DownloadState.DOWNLOADING),
        ("stalledDL", DownloadState.STALLED),
        ("queuedDL", DownloadState.QUEUED),
        ("stoppedDL", DownloadState.PAUSED),
        ("pausedDL", DownloadState.PAUSED),
        ("checkingDL", DownloadState.CHECKING),
        ("checkingUP", DownloadState.CHECKING),
        ("checkingResumeData", DownloadState.CHECKING),
        ("moving", DownloadState.CHECKING),
        ("uploading", DownloadState.SEEDING),
        ("forcedUP", DownloadState.SEEDING),
        ("stalledUP", DownloadState.SEEDING),
        ("queuedUP", DownloadState.SEEDING),
        ("stoppedUP", DownloadState.COMPLETED),
        ("pausedUP", DownloadState.COMPLETED),
        ("error", DownloadState.ERROR),
        ("missingFiles", DownloadState.ERROR),
        ("unknown", DownloadState.ERROR),
        ("stateOfTheFuture", DownloadState.ERROR),
    ],
)
def test_state_mapping(state: str, expected: DownloadState) -> None:
    assert map_state(state) is expected


@pytest.mark.parametrize(
    ("state", "message"),
    [
        ("error", "steht in qBittorrent"),
        ("missingFiles", "fehlen im Download-Ordner"),
        ("stateOfTheFuture", "stateOfTheFuture"),
    ],
)
async def test_broken_downloads_carry_a_message(
    fake: FakeQBittorrent, client: QBittorrentClient, state: str, message: str
) -> None:
    fake.torrents[0]["state"] = state

    download = await client.get(DOWNLOADING, category=CATEGORY)

    assert download is not None
    assert download.state is DownloadState.ERROR
    assert download.error is not None
    assert message in download.error
    assert download.eta_seconds is None


async def test_odd_numbers_from_the_client_are_tamed(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    fake.torrents[0] |= {"progress": 1.0000001, "eta": 8640000, "size": -1, "seeding_time": -1}

    download = await client.get(DOWNLOADING, category=CATEGORY)

    assert download is not None
    assert download.progress == 1.0
    assert download.eta_seconds is None
    assert download.size_bytes is None
    assert download.seeding_seconds is None


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"not": "a list"}),
        httpx.Response(200, json=[{"name": "no hash"}]),
    ],
)
async def test_unexpected_torrent_list_is_a_response_error(answer: httpx.Response) -> None:
    transport = httpx.MockTransport(lambda request: answer)

    async with QBittorrentClient(QBITTORRENT_URL, transport=transport) as broken:
        with pytest.raises(IntegrationResponseError):
            await broken.list(category=CATEGORY)


@pytest.mark.parametrize(
    ("shown", "expected"),
    [
        ("connected", ConnectionStatus.CONNECTED),
        ("firewalled", ConnectionStatus.FIREWALLED),
        ("disconnected", ConnectionStatus.DISCONNECTED),
        ("something new", ConnectionStatus.UNKNOWN),
    ],
)
async def test_connection_status_is_the_status_bar(
    fake: FakeQBittorrent, client: QBittorrentClient, shown: str, expected: ConnectionStatus
) -> None:
    fake.connection_status = shown

    assert await client.connection_status() is expected


async def test_health_reports_a_network_that_is_down_or_behind_a_firewall(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    assert await client.health() == []

    fake.connection_status = "firewalled"
    firewalled = await client.health()
    assert [m.level for m in firewalled] == ["warning"]
    assert "Firewall" in firewalled[0].message

    fake.connection_status = "disconnected"
    disconnected = await client.health()
    assert [m.level for m in disconnected] == ["error"]
    assert "Keine Verbindung" in disconnected[0].message

    fake.connection_status = "something new"
    assert await client.health() == []


# --- seed protection (UP-21) ----------------------------------------------------------------


async def test_add_takes_a_torrent_file_that_was_fetched_already(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    data, info_hash = make_torrent("Mit Wedge")

    client_id = await client.add(
        AddDownload(source=TORRENT_URL, torrent_file=data, category=CATEGORY)
    )

    assert client_id == info_hash
    assert not [call for call in fake.calls if call.host == "indexer.test"]
    assert fake.calls_to("/api/v2/torrents/add")[0].form["torrents"] == data


async def test_status_carries_the_ratio_limit(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    torrent = fake.torrent(SEEDING)
    assert torrent is not None
    torrent["ratio_limit"] = 1.5
    status = await client.get(SEEDING, category=CATEGORY)
    assert status is not None
    assert status.ratio_limit == 1.5

    for no_limit in (-1, -2):
        torrent["ratio_limit"] = no_limit
        status = await client.get(SEEDING, category=CATEGORY)
        assert status is not None
        assert status.ratio_limit is None


async def test_share_limits_are_set_for_own_downloads_only(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    await client.set_share_limits(
        SEEDING, category=CATEGORY, ratio_limit=None, seed_time_limit_minutes=72 * 60
    )
    await client.set_share_limits(
        FOREIGN, category=CATEGORY, ratio_limit=1.0, seed_time_limit_minutes=None
    )

    calls = fake.calls_to("/api/v2/torrents/setShareLimits")
    assert [call.form for call in calls] == [
        {
            "hashes": SEEDING,
            "ratioLimit": "-1",
            "seedingTimeLimit": str(72 * 60),
            "inactiveSeedingTimeLimit": "-1",
            "shareLimitAction": "Default",
            "shareLimitsMode": "Default",
        }
    ]


async def test_share_limits_keep_what_qbittorrent_does_at_a_limit(
    fake: FakeQBittorrent, client: QBittorrentClient
) -> None:
    """The action and the mode have to be sent along: the ones the torrent already has."""
    torrent = fake.torrent(SEEDING)
    assert torrent is not None
    torrent["share_limit_action"] = "Remove"
    torrent["share_limits_mode"] = "MatchAll"

    await client.set_share_limits(
        SEEDING, category=CATEGORY, ratio_limit=2.0, seed_time_limit_minutes=None
    )

    (call,) = fake.calls_to("/api/v2/torrents/setShareLimits")
    assert call.form["shareLimitAction"] == "Remove"
    assert call.form["shareLimitsMode"] == "MatchAll"


@pytest.mark.parametrize("legacy", [False, True])
async def test_resume_starts_a_stopped_download(fake: FakeQBittorrent, legacy: bool) -> None:
    fake.legacy = legacy
    async with QBittorrentClient(
        QBITTORRENT_URL, username=fake.username, password=fake.password, transport=fake.transport
    ) as qbittorrent_client:
        await qbittorrent_client.resume(STOPPED, category=CATEGORY)
        await qbittorrent_client.resume(FOREIGN, category=CATEGORY)

    started = fake.calls_to("/api/v2/torrents/resume" if legacy else "/api/v2/torrents/start")
    assert [call.form for call in started] == [{"hashes": STOPPED}]
    torrent = fake.torrent(STOPPED)
    assert torrent is not None
    assert torrent["state"] == "uploading"


@pytest.mark.parametrize("legacy", [False, True])
async def test_pause_stops_only_the_own_download(fake: FakeQBittorrent, legacy: bool) -> None:
    fake.legacy = legacy
    async with QBittorrentClient(
        QBITTORRENT_URL, username=fake.username, password=fake.password, transport=fake.transport
    ) as qbittorrent_client:
        await qbittorrent_client.pause(DOWNLOADING, category=CATEGORY)
        await qbittorrent_client.pause(FOREIGN, category=CATEGORY)
        paused = await qbittorrent_client.get(DOWNLOADING, category=CATEGORY)

    stopped = fake.calls_to("/api/v2/torrents/pause" if legacy else "/api/v2/torrents/stop")
    assert [call.form for call in stopped] == [{"hashes": DOWNLOADING}]
    assert paused is not None
    assert paused.state is DownloadState.PAUSED


async def test_find_answers_for_own_downloads_in_any_category(client: QBittorrentClient) -> None:
    found = await client.find([DOWNLOADING, FOREIGN, "6" * 40, "all"])

    assert sorted(found) == sorted([DOWNLOADING, FOREIGN])
    assert found[DOWNLOADING].category == CATEGORY
    assert found[FOREIGN].category == "tv"
