import time
from collections.abc import AsyncIterator

import pytest

from audioarr.integrations.base import IntegrationAuthError, IntegrationResponseError
from audioarr.integrations.download_clients.base import (
    AddDownload,
    ConnectionStatus,
    DownloadClient,
    DownloadState,
    InvalidDownloadIdError,
)
from audioarr.integrations.download_clients.sabnzbd import SabnzbdClient, job_name
from audioarr.logging import redact

from .fake_sabnzbd import (
    API_KEY,
    INDEXER_URL,
    NZB,
    NZB_KEY,
    SABNZBD_URL,
    FakeSabnzbd,
    history_slot,
    queue_slot,
)

pytestmark = pytest.mark.integration

CATEGORY = "audioarr"
NZB_PATH = "/2/download"
NZB_URL = f"{INDEXER_URL}{NZB_PATH}?apikey=indexer-secret&file=book"
TITLE = "Die Jagd beginnt by Robert Jordan [GER / M4B]"

QUEUED = "SABnzbd_nzo_queued01"
DONE = "SABnzbd_nzo_done0001"
FAILED = "SABnzbd_nzo_failed01"
FOREIGN = "SABnzbd_nzo_foreign1"


@pytest.fixture
def fake() -> FakeSabnzbd:
    sab = FakeSabnzbd()
    sab.nzbs[NZB_PATH] = NZB
    return sab


@pytest.fixture
async def client(fake: FakeSabnzbd) -> AsyncIterator[SabnzbdClient]:
    async with SabnzbdClient(SABNZBD_URL, API_KEY, transport=fake.transport) as sabnzbd:
        yield sabnzbd


def _add(source: str = NZB_URL, **values: object) -> AddDownload:
    return AddDownload.model_validate(
        {"source": source, "category": "AudioARR", "name": TITLE} | values
    )


# --- test ----------------------------------------------------------------------------------


async def test_the_test_shows_the_version(client: SabnzbdClient) -> None:
    result = await client.test()

    assert (result.ok, result.version) == (True, "4.5.1")


@pytest.mark.parametrize("key", ["wrong", NZB_KEY])
async def test_the_test_asks_for_the_api_key_and_not_the_nzb_key(
    fake: FakeSabnzbd, key: str
) -> None:
    async with SabnzbdClient(SABNZBD_URL, key, transport=fake.transport) as sabnzbd:
        result = await sabnzbd.test()

    assert result.ok is False
    assert result.message is not None
    assert "Zugriff verweigert" in result.message
    assert "Config → General" in result.message
    assert key not in result.message
    assert result.refused


async def test_older_versions_answer_a_wrong_key_with_text(fake: FakeSabnzbd) -> None:
    fake.plain_text_auth = True

    async with SabnzbdClient(SABNZBD_URL, "wrong", transport=fake.transport) as sabnzbd:
        with pytest.raises(IntegrationAuthError):
            await sabnzbd.list(category=CATEGORY)


def test_the_api_key_never_reaches_the_logs(client: SabnzbdClient) -> None:
    assert API_KEY not in redact(f"GET {SABNZBD_URL}/api?apikey={API_KEY}")


def test_it_is_a_download_client(client: SabnzbdClient) -> None:
    typed: DownloadClient = client
    assert typed.name == "SABnzbd"


# --- category ------------------------------------------------------------------------------


async def test_the_category_is_created_in_lower_case(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    await client.ensure_category("AudioARR")
    await client.ensure_category("audioarr", "/data/usenet/books")

    assert fake.categories["audioarr"]["dir"] == "/data/usenet/books"


async def test_an_existing_category_keeps_its_folder(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.categories["audioarr"] = {"name": "audioarr", "dir": "/data/books/"}

    await client.ensure_category("audioarr")
    await client.ensure_category("audioarr", "/data/books")

    assert fake.categories["audioarr"]["dir"] == "/data/books/"
    modes = {request.url.params["mode"] for request in fake.requests}
    assert "set_config" not in modes


# --- add -----------------------------------------------------------------------------------


async def test_add_uploads_the_nzb_under_the_release_title(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    nzo_id = await client.add(_add())

    assert nzo_id == "SABnzbd_nzo_fake0001"
    (added,) = fake.added
    assert added["params"]["cat"] == "audioarr"
    assert added["params"]["nzbname"] == "Die Jagd beginnt by Robert Jordan [GER M4B]"
    assert NZB in added["body"]
    assert "priority" not in added["params"]


async def test_no_key_reaches_the_other_system(client: SabnzbdClient, fake: FakeSabnzbd) -> None:
    await client.add(_add())

    for request in fake.requests:
        if request.url.host == "indexer.test":
            assert API_KEY not in str(request.url)
            assert API_KEY not in str(request.headers)
        else:
            assert "indexer-secret" not in str(request.url)
            assert b"indexer-secret" not in request.read()


async def test_add_follows_redirects_of_the_indexer(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.redirects["/2/go"] = f"{INDEXER_URL}{NZB_PATH}"

    await client.add(_add(f"{INDEXER_URL}/2/go", paused=True))

    assert fake.added[0]["params"]["priority"] == "-2"
    assert fake.queue[0]["status"] == "Paused"


async def test_add_refuses_what_is_not_an_nzb(client: SabnzbdClient, fake: FakeSabnzbd) -> None:
    fake.nzbs[NZB_PATH] = b"<html>Login</html>"

    with pytest.raises(IntegrationResponseError, match="keine NZB-Datei geliefert"):
        await client.add(_add())
    with pytest.raises(IntegrationResponseError, match="diese Art Link wird nicht unterstützt"):
        await client.add(_add("magnet:?xt=urn:btih:abc"))

    assert fake.added == []


async def test_adding_the_same_release_again_keeps_the_first_job(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    first = await client.add(_add())
    fetched = len([request for request in fake.requests if request.url.host == "indexer.test"])

    again = await client.add(_add())

    assert again == first
    assert len(fake.added) == 1
    assert fetched == 1
    assert len([r for r in fake.requests if r.url.host == "indexer.test"]) == 1


async def test_a_failed_job_of_the_same_name_does_not_count(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.history.append(history_slot(FAILED, job_name(TITLE), status="Failed"))

    nzo_id = await client.add(_add())

    assert nzo_id != FAILED
    assert len(fake.added) == 1


async def test_list_categories_says_each_name_with_its_folder_and_leaves_out_the_default(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.categories["*"] = {"name": "*", "dir": ""}
    fake.categories["movies"] = {"name": "movies", "dir": "/data/usenet/movies"}
    fake.categories["tv"] = {"name": "tv", "dir": ""}

    categories = await client.list_categories()

    assert [(c.name, c.save_path) for c in categories] == [
        ("movies", "/data/usenet/movies"),
        ("tv", None),
    ]


async def test_categories_of_names_where_a_job_is_in_queue_or_history(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.queue += [queue_slot(QUEUED, "Book One", cat="movies"), queue_slot(FOREIGN, "Show")]
    fake.history += [history_slot(DONE, "Book Two", category="Books")]

    found = await client.categories_of([QUEUED, DONE, "SABnzbd_nzo_unknown01"])

    assert found == {QUEUED: "movies", DONE: "books"}


async def test_categories_of_never_passes_on_something_that_is_no_job_id(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.history.append(history_slot(DONE, "Book Two"))

    assert await client.categories_of(["all", "a,b", "", f"{DONE},{QUEUED}"]) == {}


# --- status --------------------------------------------------------------------------------


async def test_list_reads_queue_and_history_of_the_category(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.queue += [
        queue_slot(QUEUED, "Book One"),
        queue_slot(FOREIGN, "Some Show", cat="tv"),
        # Moving to post-processing: in both lists for a moment.
        queue_slot(DONE, "Book Two", status="Downloading"),
    ]
    fake.history += [
        history_slot(DONE, "Book Two"),
        history_slot(FAILED, "Book Three", status="Failed", fail_message="Out of retention"),
        history_slot("SABnzbd_nzo_unpack01", "Book Four", status="Extracting"),
    ]

    statuses = {status.client_id: status for status in await client.list(category="AudioARR")}

    assert set(statuses) == {QUEUED, DONE, FAILED, "SABnzbd_nzo_unpack01"}
    queued = statuses[QUEUED]
    assert (queued.state, queued.progress, queued.eta_seconds) == (
        DownloadState.DOWNLOADING,
        0.75,
        100,
    )
    assert queued.size_bytes == 400 * 1024 * 1024
    assert (queued.downloaded_bytes, queued.uploaded_bytes) == (300 * 1024 * 1024, None)
    done = statuses[DONE]
    assert done.state is DownloadState.COMPLETED
    assert done.content_path == "/data/downloads/usenet/audioarr/Book Two"
    assert done.save_path == "/data/downloads/usenet/audioarr"
    # What SABnzbd says it downloaded, for the finished and the failed job alike.
    assert done.downloaded_bytes == done.size_bytes
    failed = statuses[FAILED]
    assert (failed.state, failed.error, failed.progress) == (
        DownloadState.ERROR,
        "Out of retention",
        0.0,
    )
    assert statuses["SABnzbd_nzo_unpack01"].state is DownloadState.CHECKING


@pytest.mark.parametrize(
    ("status", "state"),
    [
        ("Queued", DownloadState.QUEUED),
        ("Propagating", DownloadState.QUEUED),
        ("Paused", DownloadState.PAUSED),
        ("Fetching", DownloadState.DOWNLOADING),
        ("Checking", DownloadState.CHECKING),
        ("Something new", DownloadState.QUEUED),
    ],
)
async def test_queue_states(
    client: SabnzbdClient, fake: FakeSabnzbd, status: str, state: DownloadState
) -> None:
    fake.queue.append(queue_slot(QUEUED, "Book", status=status, timeleft="0:00:00"))

    found = await client.get(QUEUED, category=CATEGORY)

    assert found is not None
    assert (found.state, found.eta_seconds) == (state, None)


UUID_ID = "3f2a1c0e-5b7d-4e8a-9c1f-0a2b3c4d5e6f"


@pytest.mark.parametrize("nzo_id", ["SABnzbd_nzo_a1b2c3d4", UUID_ID])
async def test_both_job_id_formats_are_followed_and_removed(
    client: SabnzbdClient, fake: FakeSabnzbd, nzo_id: str
) -> None:
    """Older SABnzbd versions hand out ``SABnzbd_nzo_…``, newer ones a UUID."""
    fake.history.append(history_slot(nzo_id, "Book Two"))

    found = await client.get(nzo_id, category=CATEGORY)
    await client.remove(nzo_id, category=CATEGORY, delete_files=True)

    assert found is not None and found.client_id == nzo_id
    assert fake.deleted[0][:2] == ("history", nzo_id)


@pytest.mark.parametrize(
    "bad_id",
    ["", "all", "failed", "completed", f"{UUID_ID},{UUID_ID}", f"{UUID_ID}x", UUID_ID[:-1]],
)
async def test_a_value_that_is_no_job_id_is_never_sent(
    client: SabnzbdClient, fake: FakeSabnzbd, bad_id: str
) -> None:
    with pytest.raises(InvalidDownloadIdError, match="job id"):
        await client.remove(bad_id, category=CATEGORY, delete_files=True)

    assert fake.deleted == []


async def test_get_ignores_jobs_of_other_categories(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.queue.append(queue_slot(FOREIGN, "Some Show", cat="tv"))

    assert await client.get(FOREIGN, category=CATEGORY) is None
    assert await client.get("SABnzbd_nzo_missing1", category=CATEGORY) is None
    with pytest.raises(ValueError, match="job id"):
        await client.get("all", category=CATEGORY)


# --- remove --------------------------------------------------------------------------------


async def test_remove_deletes_from_queue_or_history(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.queue.append(queue_slot(QUEUED, "Book One"))
    fake.history.append(history_slot(DONE, "Book Two"))

    await client.remove(QUEUED, category=CATEGORY, delete_files=True)
    await client.remove(DONE, category=CATEGORY, delete_files=False)

    (queue_delete, history_delete) = fake.deleted
    assert queue_delete[:2] == ("queue", QUEUED)
    assert queue_delete[2]["del_files"] == "1"
    assert history_delete[:2] == ("history", DONE)
    assert (history_delete[2]["del_files"], history_delete[2]["archive"]) == ("0", "0")


async def test_remove_leaves_foreign_and_missing_jobs_alone(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.queue.append(queue_slot(FOREIGN, "Some Show", cat="tv"))

    await client.remove(FOREIGN, category=CATEGORY, delete_files=True)
    await client.remove("SABnzbd_nzo_missing1", category=CATEGORY, delete_files=True)

    assert fake.deleted == []
    assert len(fake.queue) == 1


# --- pause and resume ----------------------------------------------------------------------


async def test_a_job_is_paused_and_goes_on(client: SabnzbdClient, fake: FakeSabnzbd) -> None:
    fake.queue.append(queue_slot(QUEUED, "Book One"))

    await client.pause(QUEUED, category=CATEGORY)
    paused = await client.get(QUEUED, category=CATEGORY)
    await client.resume(QUEUED, category=CATEGORY)

    assert paused is not None
    assert paused.state is DownloadState.PAUSED
    assert fake.switched == [("pause", QUEUED), ("resume", QUEUED)]


async def test_only_own_jobs_of_the_queue_are_paused(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.queue.append(queue_slot(FOREIGN, "Some Show", cat="tv"))
    fake.history.append(history_slot(DONE, "Book Two"))

    await client.pause(FOREIGN, category=CATEGORY)
    await client.pause(DONE, category=CATEGORY)

    assert fake.switched == []


# --- news servers --------------------------------------------------------------------------


async def test_connection_follows_the_news_servers(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    assert await client.connection_status() is ConnectionStatus.CONNECTED

    fake.servers = [
        {"servername": "a", "serveractive": True, "servererror": "Connection refused"},
        {"servername": "b", "serveractive": False},
    ]
    assert await client.connection_status() is ConnectionStatus.DISCONNECTED

    fake.servers.append({"servername": "c", "serveractive": True, "servererror": ""})
    assert await client.connection_status() is ConnectionStatus.CONNECTED

    fake.servers = [{"servername": "a", "serveractive": False}]
    assert await client.connection_status() is ConnectionStatus.UNKNOWN


# --- what SABnzbd reports -------------------------------------------------------------------


async def test_health_is_empty_when_sabnzbd_has_nothing_to_say(client: SabnzbdClient) -> None:
    assert await client.health() == []


async def test_health_lists_servers_in_trouble_and_the_warnings_newest_first(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    now = time.time()
    fake.servers = [
        {"servername": "news.a", "serveractive": True, "servererror": "Connection refused"},
        {"servername": "news.b", "serveractive": True, "serverwarning": "Slow  answers"},
        {"servername": "news.c", "serveractive": False, "servererror": "off, so not asked"},
        {"servername": "news.d", "serveractive": True},
    ]
    fake.warnings = [
        {"type": "WARNING", "text": "Disk full on /downloads", "time": now - 7200},
        {"type": "ERROR", "text": "Cannot write\nto   the folder", "time": now - 60},
        {"type": "WARNING", "text": "From before last week", "time": now - 9 * 86400},
        {"type": "WARNING", "text": "", "time": now},
    ]

    messages = await client.health()

    assert [(m.level, m.message) for m in messages] == [
        ("error", "Newsserver news.a: Connection refused"),
        ("warning", "Newsserver news.b: Slow answers"),
        ("error", "Cannot write to the folder"),
        ("warning", "Disk full on /downloads"),
    ]
    assert messages[2].at is not None
    assert abs(messages[2].at.timestamp() - (now - 60)) < 1


async def test_health_shows_only_the_newest_five_warnings(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    now = time.time()
    fake.warnings = [
        {"type": "WARNING", "text": f"Warning {number}", "time": now - number}
        for number in range(8)
    ]

    messages = await client.health()

    assert [m.message for m in messages] == [f"Warning {number}" for number in range(5)]


async def test_health_hides_the_api_key(client: SabnzbdClient, fake: FakeSabnzbd) -> None:
    fake.warnings = [{"type": "WARNING", "text": f"Bad call with {API_KEY}", "time": time.time()}]

    messages = await client.health()

    assert API_KEY not in messages[0].message


def test_job_names_lose_path_characters() -> None:
    assert job_name("Autor / Titel: Teil 1? ") == "Autor Titel Teil 1"
    assert job_name("..") == ""


async def test_find_answers_for_own_jobs_in_queue_and_history(
    client: SabnzbdClient, fake: FakeSabnzbd
) -> None:
    fake.queue += [queue_slot(QUEUED, "Book One", cat="movies")]
    fake.history += [history_slot(DONE, "Book Two", category="Books")]

    found = await client.find([QUEUED, DONE, "SABnzbd_nzo_unknown01", "all"])

    assert sorted(found) == sorted([QUEUED, DONE])
    assert found[QUEUED].category == "movies"
    assert found[DONE].progress == 1.0
