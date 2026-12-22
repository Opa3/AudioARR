from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.db.models import Author, HistoryEvent, Job, QualityProfile
from audioarr.jobs.kinds import MONITOR_CHECK

from ..fakes import WOT_DE, FakeMetadata


async def _series_id(client: httpx.AsyncClient, **extra: Any) -> int:
    response = await client.post("/api/v1/wishes", json={"series_asin": WOT_DE, **extra})
    assert response.status_code == 201, response.text
    series_id: int = response.json()["series"]["id"]
    return series_id


async def _author_id(app: FastAPI, name: str = "Robert Jordan") -> int:
    async with app.state.session_factory() as session:
        author_id = await session.scalar(select(Author.id).where(Author.name == name))
        assert author_id is not None
        return int(author_id)


async def _profile(app: FastAPI) -> int:
    async with app.state.session_factory() as session:
        profile = QualityProfile(name="Hörspiel")
        session.add(profile)
        await session.commit()
        return profile.id


async def _checks_asked_for(app: FastAPI) -> int:
    """Checks queued through the API (the recurring check is queued at start as well)."""
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == MONITOR_CHECK))
        return sum(1 for job in jobs if job.payload.get("manual"))


async def test_series_is_monitored_with_a_profile(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id = await _series_id(client)
    profile_id = await _profile(app)

    response = await client.put(
        f"/api/v1/series/{series_id}/monitoring",
        json={"monitored": True, "quality_profile_id": profile_id},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["monitored"] is True
    assert body["since"] is not None
    assert (body["language"], body["quality_profile_id"]) == ("de", profile_id)
    # Switching it on checks soon (at most one queued check).
    assert await _checks_asked_for(app) == 1

    detail = (await client.get(f"/api/v1/series/{series_id}")).json()
    assert detail["monitored"] is True
    assert detail["monitoring"]["quality_profile_id"] == profile_id

    off = await client.put(f"/api/v1/series/{series_id}/monitoring", json={"monitored": False})
    assert off.json()["monitored"] is False
    assert off.json()["since"] is None


async def test_monitoring_history_names_the_user(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id = await _series_id(client)

    await client.put(f"/api/v1/series/{series_id}/monitoring", json={"monitored": True})

    async with app.state.session_factory() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "series.monitored")
        )
    assert event is not None
    assert event.actor.startswith("user:")


async def test_unknown_series_author_or_profile(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id = await _series_id(client)

    assert (
        await client.put("/api/v1/series/999/monitoring", json={"monitored": True})
    ).status_code == 404
    assert (
        await client.put(
            "/api/v1/authors/999/monitoring", json={"monitored": True, "language": "de"}
        )
    ).status_code == 404
    response = await client.put(
        f"/api/v1/series/{series_id}/monitoring",
        json={"monitored": True, "quality_profile_id": 999},
    )
    assert response.status_code == 422


async def test_author_is_monitored_in_one_language(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    await _series_id(client)
    author_id = await _author_id(app)

    without_language = await client.put(
        f"/api/v1/authors/{author_id}/monitoring", json={"monitored": True}
    )
    assert without_language.status_code == 422

    response = await client.put(
        f"/api/v1/authors/{author_id}/monitoring", json={"monitored": True, "language": "de"}
    )
    assert response.status_code == 200
    assert (response.json()["monitored"], response.json()["language"]) == (True, "de")

    detail = (await client.get(f"/api/v1/library/authors/{author_id}")).json()
    assert detail["monitored"] is True
    assert detail["monitoring"]["language"] == "de"
    authors = (await client.get("/api/v1/library/authors")).json()
    assert [author["monitored"] for author in authors if author["id"] == author_id] == [True]


async def test_author_never_monitored_has_no_monitoring(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    await _series_id(client)
    author_id = await _author_id(app)

    detail = (await client.get(f"/api/v1/library/authors/{author_id}")).json()

    assert (detail["monitored"], detail["monitoring"]) == (False, None)


async def test_series_wish_can_switch_on_monitoring(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id = await _series_id(client, monitor=True)

    detail = (await client.get(f"/api/v1/series/{series_id}")).json()

    assert detail["monitoring"]["monitored"] is True


async def test_monitor_flag_needs_a_series(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    response = await client.post(
        "/api/v1/wishes", json={"edition_asin": "B0RAD00001", "monitor": True}
    )

    assert response.status_code == 422


async def test_check_now_queues_one_check(app: FastAPI, client: httpx.AsyncClient) -> None:
    first = await client.post("/api/v1/monitoring/check")
    second = await client.post("/api/v1/monitoring/check")

    assert first.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]
    assert first.json()["status"] == "queued"
