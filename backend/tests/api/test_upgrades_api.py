"""Page "Qualität nachrüsten": books below the cutoff of their profile, taking one out, a run
by hand."""

from datetime import timedelta
from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.upgrades import CheckOutcome, upgrade_check
from audioarr.db.base import utcnow
from audioarr.db.models import AudioFormat, Job, LibraryItem
from audioarr.jobs.kinds import UPGRADES_SCAN

from ..fakes import WOT_DE, FakeMetadata


async def _volumes(client: httpx.AsyncClient) -> list[int]:
    """The three volumes of the series in the catalog, without their wishes."""
    response = await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})
    assert response.status_code == 201
    wish = response.json()
    for volume in wish["volumes"]:
        await client.delete(f"/api/v1/wishes/{volume['id']}")
    return [volume["book"]["id"] for volume in wish["volumes"]]


async def _own(
    app: FastAPI, book_id: int, audio_format: AudioFormat | None, *, bitrate: int | None = None
) -> int:
    """A folder of the book. ``bitrate``: its size over one hour gives this many kbit/s."""
    async with app.state.session_factory() as session:
        item = LibraryItem(
            book_id=book_id,
            path=f"Robert Jordan/{book_id}",
            audio_format=audio_format,
            size_bytes=bitrate * 1000 * 3600 // 8 if bitrate else None,
            duration_seconds=3600.0 if bitrate else None,
        )
        session.add(item)
        await session.commit()
        return item.id


async def _listed(client: httpx.AsyncClient, **params: str) -> dict[str, Any]:
    response = await client.get("/api/v1/upgrades", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_books_below_the_cutoff_are_listed_with_what_is_missing(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    first, second, third = await _volumes(client)
    mp3 = await _own(app, first, AudioFormat.MP3, bitrate=64)
    await _own(app, second, AudioFormat.M4B)  # good enough
    unknown = await _own(app, third, None)

    body = await _listed(client)

    assert body["total"] == 2
    assert [entry["library_item_id"] for entry in body["items"]] == [unknown, mp3]
    entry = body["items"][1]
    assert entry["book"]["title"] == "Drohende Schatten"
    assert entry["path"] == f"Robert Jordan/{first}"
    assert (entry["audio_format"], entry["bitrate_kbps"], entry["abridged"]) == ("mp3", 64, None)
    assert entry["reasons"] == ["format"]
    assert (entry["target_format"], entry["target_bitrate_kbps"]) == ("m4b", None)
    assert entry["target_unabridged"] is True
    assert entry["profile"] == "Standard"
    assert (entry["state"], entry["obstacle"], entry["skip"]) == ("waiting", None, False)
    assert (entry["checked_at"], entry["outcome"], entry["hits"], entry["wish"]) == (
        None,
        None,
        0,
        None,
    )
    # A folder whose format nobody knows cannot be judged: the automatic leaves it alone.
    assert body["items"][0]["state"] == "blocked"
    assert body["items"][0]["obstacle"] == "format_unknown"
    assert body["counts"] == {"running": 0, "skipped": 0, "blocked": 1, "waiting": 1, "checked": 0}
    assert (body["automatic"], body["books_per_day"], body["checked_today"]) == (False, 5, 0)
    assert (body["recheck_days"], body["only_free"]) == (30, True)


async def test_the_cutoff_of_the_profile_decides_what_is_listed(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    first, second, _ = await _volumes(client)
    await _own(app, first, AudioFormat.MP3, bitrate=128)
    low = await _own(app, second, AudioFormat.MP3, bitrate=48)
    profile = (await client.get("/api/v1/quality-profiles")).json()[0]

    changed = await client.patch(
        f"/api/v1/quality-profiles/{profile['id']}",
        json={"upgrade_until_format": "mp3", "upgrade_until_bitrate_kbps": 96},
    )
    assert changed.status_code == 200, changed.text

    body = await _listed(client)
    assert [entry["library_item_id"] for entry in body["items"]] == [low]
    assert body["items"][0]["reasons"] == ["bitrate"]
    assert body["items"][0]["target_format"] == "mp3"
    assert body["items"][0]["target_bitrate_kbps"] == 96


async def test_state_reason_and_text_narrow_the_list(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    first, second, third = await _volumes(client)
    looked = await _own(app, first, AudioFormat.MP3)
    wished = await _own(app, second, AudioFormat.MP3)
    old = await _own(app, third, AudioFormat.M4B, bitrate=32)
    profile = (await client.get("/api/v1/quality-profiles")).json()[0]
    await client.patch(f"/api/v1/quality-profiles/{profile['id']}", json={"min_bitrate_kbps": 64})
    async with app.state.session_factory() as session:
        check = await upgrade_check(session, looked)
        check.checked_at = utcnow() - timedelta(hours=2)
        check.outcome = CheckOutcome.NOTHING
        check.hits = 2
        stale = await upgrade_check(session, old)
        stale.checked_at = utcnow() - timedelta(days=31)
        stale.outcome = CheckOutcome.NOTHING
        await session.commit()
    upgrade = await client.post("/api/v1/wishes", json={"book_id": second, "upgrade": True})
    assert upgrade.status_code == 201, upgrade.text

    async def ids(**params: str) -> list[int]:
        return [entry["library_item_id"] for entry in (await _listed(client, **params))["items"]]

    everything = await _listed(client)
    assert everything["counts"] == {
        "running": 1,
        "skipped": 0,
        "blocked": 0,
        "waiting": 1,
        "checked": 1,
    }
    assert everything["checked_today"] == 1
    assert await ids(state="checked") == [looked]
    assert await ids(state="running") == [wished]
    # Looked up longer ago than recheck_days: due again.
    assert await ids(state="waiting") == [old]
    assert await ids(reason="bitrate") == [old]
    assert await ids(reason="format") == [wished, looked]  # by title
    assert await ids(q="jagd jordan") == [wished]
    assert await ids(q="rad der zeit", limit="1", offset="1") == [wished]
    by_id = {entry["library_item_id"]: entry for entry in everything["items"]}
    assert (by_id[looked]["outcome"], by_id[looked]["hits"]) == ("nothing", 2)
    # ``mine`` is filled only where the request portal shows hits.
    assert by_id[wished]["wish"] == {
        "id": upgrade.json()["id"],
        "status": "pending",
        "mine": False,
        "asks_you": False,
    }


async def test_a_folder_is_taken_out_and_back_in(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    first, _, _ = await _volumes(client)
    item_id = await _own(app, first, AudioFormat.MP3)

    out = await client.put(f"/api/v1/upgrades/{item_id}/skip", json={"skip": True})
    assert out.status_code == 204
    entry = (await _listed(client))["items"][0]
    assert (entry["state"], entry["skip"]) == ("skipped", True)
    assert (await _listed(client, state="waiting"))["items"] == []

    # Taken out only stops the automatic: a person can still ask for an upgrade.
    by_hand = await client.post("/api/v1/wishes", json={"book_id": first, "upgrade": True})
    assert by_hand.status_code == 201, by_hand.text
    assert (await _listed(client))["items"][0]["state"] == "running"
    await client.delete(f"/api/v1/wishes/{by_hand.json()['id']}")

    back = await client.put(f"/api/v1/upgrades/{item_id}/skip", json={"skip": False})
    assert back.status_code == 204
    assert (await _listed(client))["items"][0]["state"] == "waiting"

    unknown = await client.put("/api/v1/upgrades/9999/skip", json={"skip": True})
    assert unknown.status_code == 404


async def test_a_run_by_hand_is_queued_once(app: FastAPI, client: httpx.AsyncClient) -> None:
    first = await client.post("/api/v1/upgrades/scan")
    again = await client.post("/api/v1/upgrades/scan")

    assert first.status_code == 202, first.text
    assert again.status_code == 202
    assert again.json()["job_id"] == first.json()["job_id"]
    async with app.state.session_factory() as session:
        jobs = list(
            await session.scalars(
                select(Job).where(Job.kind == UPGRADES_SCAN, Job.payload["manual"].as_boolean())
            )
        )
    assert [job.id for job in jobs] == [first.json()["job_id"]]


async def test_the_settings_of_the_automatic(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/settings/upgrades")).json() == {
        "automatic": False,
        "books_per_day": 5,
        "recheck_days": 30,
        "only_free": True,
    }

    changed = await client.patch(
        "/api/v1/settings/upgrades", json={"automatic": True, "books_per_day": 12}
    )
    too_many = await client.patch("/api/v1/settings/upgrades", json={"books_per_day": 500})
    too_often = await client.patch("/api/v1/settings/upgrades", json={"recheck_days": 1})

    assert changed.status_code == 200, changed.text
    assert changed.json()["books_per_day"] == 12
    assert (too_many.status_code, too_often.status_code) == (422, 422)
    assert (await _listed(client))["automatic"] is True
