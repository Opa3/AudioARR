from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.wishes import cancel_wish
from audioarr.db.base import utcnow
from audioarr.db.models import Download, DownloadStage, Job, Wish
from audioarr.integrations.download_clients.base import AddDownload
from audioarr.jobs.pipeline import SEARCH_WISH, ClientHealth

from ..fakes import WOT_DE, FakeDownloadClient, FakeIndexer, FakeMetadata, mam_hit

GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)
OTHER = mam_hit("Die Jagd beginnt by Robert Jordan [GER / MP3]", filetypes=("mp3",))


async def _queued_searches(app: FastAPI) -> list[Any]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH))
        return sorted(job.payload["wish_id"] for job in jobs)


async def _searched_wish(client: httpx.AsyncClient, prowlarr: FakeIndexer) -> tuple[int, list[Any]]:
    prowlarr.hits["Die Jagd beginnt Robert Jordan"] = [GOOD, OTHER]
    wish_id: int = (
        await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
    ).json()["id"]
    releases = (await client.post(f"/api/v1/wishes/{wish_id}/search")).json()
    return wish_id, releases


async def test_a_new_wish_queues_its_search(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    book = await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
    series = await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})

    volumes = [volume["id"] for volume in series.json()["volumes"]]
    assert volumes
    assert await _queued_searches(app) == sorted([book.json()["id"], *volumes])


async def test_a_cancelled_wish_can_be_retried(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish_id = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()[
        "id"
    ]
    refused = await client.post(f"/api/v1/wishes/{wish_id}/retry")
    await client.delete(f"/api/v1/wishes/{wish_id}")

    response = await client.post(f"/api/v1/wishes/{wish_id}/retry")

    assert refused.status_code == 409
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "pending"
    assert wish_id in await _queued_searches(app)


async def test_retry_is_refused_while_another_wish_is_open(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    first = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    await client.delete(f"/api/v1/wishes/{first['id']}")
    second = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()

    response = await client.post(f"/api/v1/wishes/{first['id']}/retry")

    assert response.status_code == 409
    assert response.json()["detail"]["wish_id"] == second["id"]


async def test_pick_a_release_by_hand(
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    qbittorrent: FakeDownloadClient,
) -> None:
    wish_id, releases = await _searched_wish(client, prowlarr)
    mp3 = next(release for release in releases if release["title"] == OTHER.title)

    response = await client.post(f"/api/v1/releases/{mp3['id']}/grab")

    assert response.status_code == 201, response.text
    download = response.json()
    assert download["stage"] == "queued"
    assert download["wish_status"] == "downloading"
    assert download["book_title"] == "Die Jagd beginnt"
    assert download["client"] == "qbittorrent"
    assert qbittorrent.added[0].source == OTHER.download_url
    assert "secret-key" not in response.text

    again = await client.post(f"/api/v1/releases/{releases[0]['id']}/grab")
    assert again.status_code == 409
    assert "läuft schon" in again.json()["detail"]

    listed = (await client.get("/api/v1/downloads")).json()
    assert [entry["id"] for entry in listed] == [download["id"]]
    stored = (await client.get(f"/api/v1/wishes/{wish_id}/releases")).json()
    assert [release["downloaded"] for release in stored if release["id"] == mp3["id"]] == [True]

    history = (await client.get("/api/v1/history", params={"wish_id": wish_id})).json()
    assert [event["event_type"] for event in history] == ["release.grabbed", "wish.created"]
    assert {event["actor"] for event in history} == {"user:api"}
    grabbed = (await client.get("/api/v1/history", params={"event_type": "release."})).json()
    assert grabbed[0]["data"]["automatic"] is False


async def test_a_finished_download_is_replaced_by_a_pick_with_replace(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    qbittorrent: FakeDownloadClient,
) -> None:
    wish_id, releases = await _searched_wish(client, prowlarr)
    first, second = releases
    old = (await client.post(f"/api/v1/releases/{first['id']}/grab")).json()
    async with app.state.session_factory() as session:
        row = await session.get(Download, old["id"])
        assert row is not None
        row.stage = DownloadStage.SEEDING
        row.min_seed_seconds = 0
        await session.commit()

    same = await client.post(f"/api/v1/releases/{first['id']}/grab", json={"replace": True})
    plain = await client.post(f"/api/v1/releases/{second['id']}/grab")
    replaced = await client.post(f"/api/v1/releases/{second['id']}/grab", json={"replace": True})

    assert same.status_code == 409
    assert "schon geladen" in same.json()["detail"]
    assert plain.status_code == 409
    assert "fertiger Download" in plain.json()["detail"]
    assert replaced.status_code == 201, replaced.text
    assert replaced.json()["stage"] == "queued"
    assert (old["id"], "removed") in [
        (entry["id"], entry["stage"])
        for entry in (
            await client.get("/api/v1/downloads", params={"include_removed": True})
        ).json()
    ]
    stored = (await client.get(f"/api/v1/wishes/{wish_id}/releases")).json()
    assert {release["id"]: release["accepted"] for release in stored}[first["id"]] is False


async def test_a_pick_by_hand_for_a_wish_cancelled_meanwhile_is_refused(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    prowlarr: FakeIndexer,
    qbittorrent: FakeDownloadClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wish_id, releases = await _searched_wish(client, prowlarr)
    add = qbittorrent.add

    async def cancelled_while_adding(download: AddDownload) -> str:
        async with app.state.session_factory() as other:
            wish = await other.get(Wish, wish_id)
            assert wish is not None
            await cancel_wish(other, wish, by="anna")
            await other.commit()
        return await add(download)

    monkeypatch.setattr(qbittorrent, "add", cancelled_while_adding)

    response = await client.post(f"/api/v1/releases/{releases[0]['id']}/grab")

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Der Wunsch wurde inzwischen abgeschlossen"
    assert (await client.get(f"/api/v1/wishes/{wish_id}")).json()["status"] == "cancelled"
    # Still tracked: the download poll removes it from qBittorrent again.
    async with app.state.session_factory() as session:
        tracked = await session.scalars(select(Download.wish_id))
        assert list(tracked) == [wish_id]


async def test_grab_needs_qbittorrent(
    client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    _, releases = await _searched_wish(client, prowlarr)

    response = await client.post(f"/api/v1/releases/{releases[0]['id']}/grab")
    missing = await client.post("/api/v1/releases/999/grab")

    assert response.status_code == 409
    assert "qBittorrent" in response.json()["detail"]
    assert missing.status_code == 404


async def test_history_of_a_series_wish_includes_its_volumes(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series = (await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
    volume = series["volumes"][0]["id"]
    await client.delete(f"/api/v1/wishes/{volume}")

    history = (await client.get("/api/v1/history", params={"wish_id": series["id"]})).json()
    of_volume = (await client.get("/api/v1/history", params={"wish_id": volume})).json()

    assert (history[0]["event_type"], history[0]["wish_id"]) == ("wish.cancelled", volume)
    assert series["id"] in {event["wish_id"] for event in history}
    assert {event["wish_id"] for event in of_volume} == {volume}


async def test_the_health_of_qbittorrent_comes_from_the_last_poll(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    before = (await client.get("/api/v1/downloads/client")).json()
    assert (before["reachable"], before["connection"], before["checked_at"]) == (
        True,
        "unknown",
        None,
    )
    since = utcnow()
    app.state.pipeline.client_healths["qbittorrent"] = ClientHealth(
        reachable=False, error="connection refused", unreachable_since=since, checked_at=since
    )

    health = (await client.get("/api/v1/downloads/client")).json()

    assert (health["reachable"], health["error"]) == (False, "connection refused")
    assert health["unreachable_since"] is not None


async def test_the_health_of_every_followed_client(app: FastAPI, client: httpx.AsyncClient) -> None:
    before = (await client.get("/api/v1/downloads/clients")).json()
    assert [entry["client"] for entry in before] == ["qbittorrent"]
    since = utcnow()
    healths = app.state.pipeline.client_healths
    healths["sabnzbd"] = ClientHealth(
        client="sabnzbd", reachable=False, error="connection refused", checked_at=since
    )
    healths["qbittorrent"] = ClientHealth(checked_at=since)

    listed = (await client.get("/api/v1/downloads/clients")).json()

    assert [(entry["client"], entry["name"], entry["reachable"]) for entry in listed] == [
        ("qbittorrent", "qBittorrent", True),
        ("sabnzbd", "SABnzbd", False),
    ]
