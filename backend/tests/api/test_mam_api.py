"""MyAnonamouse protection over the API (UP-21): account, settings test, downloads."""

from datetime import timedelta

import httpx
from fastapi import FastAPI

from audioarr.db.models import Download, DownloadStage
from audioarr.integrations.trackers.myanonamouse import MamAccount

from ..fakes import FakeAdapters, FakeDownloadClient, FakeIndexer, FakeMetadata, mam_hit

ACCOUNT = MamAccount(
    username="lesemaus",
    class_name="Power User",
    ratio=1.2,
    uploaded_bytes=1_200,
    downloaded_bytes=1_000,
    bonus_points=41_250,
    wedges=4,
    unsatisfied=12,
    unsatisfied_limit=100,
    hit_and_runs=0,
)
LARGE = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", size_bytes=900 * 1024 * 1024)


def _fakes(app: FastAPI) -> FakeAdapters:
    adapters: FakeAdapters = app.state.adapters
    return adapters


async def _with_session(app: FastAPI, account: MamAccount = ACCOUNT) -> FakeAdapters:
    await app.state.settings_store.update("myanonamouse", {"session_id": "mam-session-0001"})
    adapters = _fakes(app)
    adapters.fake_mam.fake_account = account
    return adapters


async def test_without_a_session_audioarr_counts_its_own_downloads(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/api/v1/mam")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "configured": False,
        "checked_at": None,
        "error": None,
        "account": None,
        "unsatisfied": {
            "count": 0,
            "limit": 50,
            "reserve": 5,
            "from_account": False,
            "paused": False,
        },
        "min_ratio": 1.5,
        "ratio_low": False,
        "at_risk": [],
    }


async def test_refresh_reads_the_account(
    app: FastAPI, client: httpx.AsyncClient, prowlarr: FakeIndexer
) -> None:
    await _with_session(app)

    response = await client.post("/api/v1/mam/refresh")

    body = response.json()
    assert body["configured"] is True
    assert body["account"]["username"] == "lesemaus"
    assert body["account"]["bonus_cap"] == 99_999
    assert body["unsatisfied"] == {
        "count": 12,
        "limit": 100,
        "reserve": 5,
        "from_account": True,
        "paused": False,
    }
    assert body["ratio_low"] is True
    assert (await client.get("/api/v1/mam")).json()["checked_at"] == body["checked_at"]


async def test_the_settings_test_reads_the_account_and_keeps_a_new_session(
    app: FastAPI, client: httpx.AsyncClient, prowlarr: FakeIndexer
) -> None:
    missing = await client.post("/api/v1/settings/myanonamouse/test")
    adapters = await _with_session(app)
    adapters.fake_mam.renew_to = "mam-session-0002"

    response = await client.post("/api/v1/settings/myanonamouse/test")

    assert missing.json()["missing"] == ["session_id"]
    assert response.json()["ok"] is True
    assert response.json()["message"] == "MyAnonamouse: lesemaus"
    stored = app.state.settings_store.current.myanonamouse.session_id
    assert stored.get_secret_value() == "mam-session-0002"
    shown = (await client.get("/api/v1/settings")).json()["myanonamouse"]
    assert "mam-session" not in str(shown)


async def test_a_large_pick_by_hand_uses_a_wedge(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    qbittorrent: FakeDownloadClient,
) -> None:
    adapters = await _with_session(app, ACCOUNT.model_copy(update={"ratio": 3.0}))
    await app.state.settings_store.update("myanonamouse", {"wedge_min_size_mb": 500})
    await client.post("/api/v1/mam/refresh")
    prowlarr.hits["Die Jagd beginnt Robert Jordan"] = [
        LARGE.model_copy(update={"attributes": {**LARGE.attributes, "torrent_id": "424242"}})
    ]
    wish_id = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()[
        "id"
    ]
    releases = (await client.post(f"/api/v1/wishes/{wish_id}/search")).json()

    response = await client.post(f"/api/v1/releases/{releases[0]['id']}/grab")

    assert response.status_code == 201, response.text
    download = response.json()
    assert download["freeleech_wedge"] is True
    assert download["min_seed_seconds"] == 72 * 3600
    assert download["seed_warning"] is None
    assert adapters.fake_mam.downloads == [("424242", True)]
    assert qbittorrent.added[0].torrent_file is not None
    listed = (await client.get("/api/v1/downloads")).json()
    assert listed[0]["seed_deadline"] is not None
    assert (await client.get("/api/v1/mam")).json()["account"]["wedges"] == 3


async def test_endangered_downloads_are_listed(app: FastAPI, client: httpx.AsyncClient) -> None:
    async with app.state.session_factory() as session:
        download = Download(
            client="qbittorrent",
            client_id="abc",
            name="Die Jagd beginnt",
            stage=DownloadStage.COMPLETED,
            seeding_seconds=20 * 3600,
            min_seed_seconds=72 * 3600,
            seed_warning="In qBittorrent angehalten, 20 von 72 Stunden geseedet.",
        )
        session.add(download)
        await session.commit()
        created = download.created_at

    response = await client.get("/api/v1/mam")

    [risk] = response.json()["at_risk"]
    assert risk["name"] == "Die Jagd beginnt"
    assert risk["warning"].startswith("In qBittorrent angehalten")
    assert risk["deadline"].startswith((created + timedelta(days=30)).date().isoformat())
