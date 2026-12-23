"""E-book requests over the API: who may do what."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.db.models import Job
from audioarr.jobs.ebooks import EBOOK_SEARCH

from .conftest import Login

pytestmark = pytest.mark.usefixtures("metadata")

BY_HAND = {"title": "Der kleine Hobbit", "author": "J. R. R. Tolkien", "language": "de"}


async def _enable(client: httpx.AsyncClient, tmp_path: Path) -> None:
    folder = tmp_path / "ebooks"
    folder.mkdir(exist_ok=True)
    response = await client.patch(
        "/api/v1/settings/ebooks", json={"enabled": True, "folder": str(folder)}
    )
    assert response.status_code == 200, response.text


async def _queued(app: FastAPI) -> list[int]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == EBOOK_SEARCH))
        return sorted(job.payload["request_id"] for job in jobs)


async def _ask(browser: httpx.AsyncClient, **body: object) -> dict[str, Any]:
    response = await browser.post("/api/v1/ebooks", json=body or BY_HAND)
    assert response.status_code == 201, response.text
    request: dict[str, Any] = response.json()
    return request


async def test_ebooks_are_off_until_a_folder_is_set(
    client: httpx.AsyncClient, login: Login, tmp_path: Path
) -> None:
    assert (await client.get("/api/v1/ebooks/config")).json() == {"enabled": False}
    refused = await client.patch("/api/v1/settings/ebooks", json={"enabled": True})
    assert refused.status_code == 422
    missing = await client.patch(
        "/api/v1/settings/ebooks",
        json={"enabled": True, "folder": str(tmp_path / "nowhere")},
    )
    assert missing.status_code == 422
    async with login("alex") as alex:
        assert (await alex.post("/api/v1/ebooks", json=BY_HAND)).status_code == 409


async def test_a_request_waits_for_approval_and_is_then_searched(
    app: FastAPI, client: httpx.AsyncClient, login: Login, tmp_path: Path
) -> None:
    await _enable(client, tmp_path)
    async with login("alex") as alex:
        request = await _ask(alex, asin="B0STAND001")
        assert request["status"] == "awaiting_approval"
        assert request["status_message"] is None
        assert request["actions"] == ["cancel"]
        assert request["title"]
        assert await _queued(app) == []
        assert (await alex.post(f"/api/v1/ebooks/{request['id']}/approve")).status_code == 403
        assert (await alex.get("/api/v1/ebooks")).status_code == 403

    approved = await client.post(f"/api/v1/ebooks/{request['id']}/approve")

    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "searching"
    assert await _queued(app) == [request["id"]]
    assert [row["id"] for row in (await client.get("/api/v1/ebooks")).json()] == [request["id"]]


async def test_other_people_see_and_withdraw_nothing(
    client: httpx.AsyncClient, login: Login, tmp_path: Path
) -> None:
    await _enable(client, tmp_path)
    async with login("alex") as alex:
        request = await _ask(alex)
        twice = await alex.post("/api/v1/ebooks", json=BY_HAND)
        assert twice.status_code == 409
    async with login("sam") as sam:
        assert (await sam.get("/api/v1/ebooks/mine")).json() == []
        assert (await sam.delete(f"/api/v1/ebooks/{request['id']}")).status_code == 404
    async with login("alex") as alex:
        withdrawn = await alex.delete(f"/api/v1/ebooks/{request['id']}")
        assert withdrawn.json()["status"] == "cancelled"
        assert withdrawn.json()["actions"] == []


async def test_ebooks_count_against_the_limits(
    client: httpx.AsyncClient, login: Login, tmp_path: Path
) -> None:
    await _enable(client, tmp_path)
    response = await client.patch("/api/v1/settings/portal", json={"max_open_wishes": 1})
    assert response.status_code == 200, response.text
    async with login("alex") as alex:
        await _ask(alex)
        refused = await alex.post("/api/v1/ebooks", json={**BY_HAND, "title": "Silmarillion"})
        assert refused.status_code == 409
        assert refused.json()["detail"]["limit_reached"] is True
        assert (await alex.get("/api/v1/users/me")).json()["usage"]["open_wishes"] == 1
        audio = await alex.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})
        assert audio.status_code == 409


async def test_the_look_of_the_request_app_is_kept(login: Login) -> None:
    async with login("alex") as alex:
        assert (await alex.get("/api/v1/users/me")).json()["portal_view"] is None
        changed = await alex.patch("/api/v1/users/me", json={"portal_view": "shelf"})
        assert changed.json()["portal_view"] == "shelf"
        assert (await alex.patch("/api/v1/users/me", json={"portal_view": "x"})).status_code == 422
