"""E-book requests over the API: who may do what."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.ebooks.covers import EbookCovers
from audioarr.core.types import Language
from audioarr.db.models import EbookRequest, EbookStatus, Job, JobStatus
from audioarr.integrations.metadata.apple_books import StoreEbook
from audioarr.jobs.ebooks import EBOOK_SEARCH
from audioarr.jobs.kinds import EBOOK_LINKS, LIBRARY_TAG_REQUESTERS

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
    assert (await client.get("/api/v1/ebooks/config")).json() == {
        "enabled": False,
        "portrait_covers": False,
    }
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


async def test_a_second_person_joins_and_leaves(
    app: FastAPI, client: httpx.AsyncClient, login: Login, tmp_path: Path
) -> None:
    await _enable(client, tmp_path)
    await client.patch("/api/v1/settings/portal", json={"max_open_wishes": 1})
    async with login("alex") as alex:
        request = await _ask(alex)
    async with login("sam") as sam:
        await _ask(sam, title="Silmarillion", author="J. R. R. Tolkien", language="de")
        joined = await _ask(sam)  # beyond the limit of their own, but nothing new to fetch
        assert joined["id"] == request["id"]
        assert joined["requested_by"] is None, "who asked first is nobody else's business"
        assert joined["followers"] == []
        assert joined["actions"] == ["cancel"]
        mine = (await sam.get("/api/v1/ebooks/mine")).json()
        assert request["id"] in [row["id"] for row in mine]
        assert (await sam.post("/api/v1/ebooks", json=BY_HAND)).status_code == 409

        [row] = [r for r in (await client.get("/api/v1/ebooks")).json() if r["id"] == joined["id"]]
        assert (row["requested_by"], row["followers"]) == ("alex", ["sam"])

        left = await sam.delete(f"/api/v1/ebooks/{request['id']}")
        assert left.status_code == 200
        assert left.json() is None
        assert (await sam.delete(f"/api/v1/ebooks/{request['id']}")).status_code == 404
    async with login("alex") as alex:
        [own] = (await alex.get("/api/v1/ebooks/mine")).json()
        assert own["status"] == "awaiting_approval"


async def test_an_admin_ends_a_request_for_everyone_or_leaves_it(
    client: httpx.AsyncClient, login: Login, tmp_path: Path
) -> None:
    await _enable(client, tmp_path)
    request = await _ask(client)
    async with login("alex") as alex:
        await _ask(alex)

        left = await client.delete(f"/api/v1/ebooks/{request['id']}", params={"only_me": True})
        assert left.json() is None
        [own] = (await alex.get("/api/v1/ebooks/mine")).json()
        assert own["requested_by"] == "alex"

        ended = await client.delete(f"/api/v1/ebooks/{request['id']}")
        assert ended.json()["status"] == "cancelled"
        [own] = (await alex.get("/api/v1/ebooks/mine")).json()
        assert own["status"] == "cancelled"


async def test_a_finished_ebook_links_to_audiobookshelf(
    app: FastAPI, client: httpx.AsyncClient, login: Login, tmp_path: Path
) -> None:
    await _enable(client, tmp_path)
    await client.patch(
        "/api/v1/settings/audiobookshelf",
        json={"url": "http://abs.test", "token": "t", "public_url": "https://books.example.org"},
    )
    async with login("alex") as alex:
        request = await _ask(alex)
        assert (request["library_url"], request["portrait_url"]) == (None, None)
        async with app.state.session_factory() as session:
            row = await session.get(EbookRequest, request["id"])
            row.status = EbookStatus.DONE
            row.abs_item_id = "li-1"
            await session.commit()

        [own] = (await alex.get("/api/v1/ebooks/mine")).json()
        base = "https://books.example.org/audiobookshelf"
        assert own["library_url"] == f"{base}/item/li-1"
        assert own["portrait_url"] == f"{base}/api/items/li-1/cover"
    async with login("sam") as sam:
        joined = await _ask(sam)
        assert joined["status"] == "done"
        assert joined["library_url"] == own["library_url"]
    async with app.state.session_factory() as session:
        kinds = set(await session.scalars(select(Job.kind)))
    assert LIBRARY_TAG_REQUESTERS in kinds, "so it shows up in the account of the second person"


async def test_choosing_the_library_looks_the_ebooks_up(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    async def lookups() -> int:
        async with app.state.session_factory() as session:
            rows = await session.scalars(
                select(Job).where(Job.kind == EBOOK_LINKS, Job.status == JobStatus.QUEUED)
            )
            return len(list(rows))

    await _enable(client, tmp_path)
    before = await lookups()
    await client.patch("/api/v1/settings/ebooks", json={"portrait_covers": False})
    assert await lookups() == before
    changed = await client.patch("/api/v1/settings/ebooks", json={"abs_library_id": "lib-2"})
    assert changed.json()["abs_library_id"] == "lib-2"
    assert await lookups() == before + 1


async def test_upright_covers_only_while_they_are_on(
    app: FastAPI, client: httpx.AsyncClient, login: Login, tmp_path: Path
) -> None:
    class Shop:
        terms: list[str] = []  # noqa: RUF012

        async def search(self, term: str, language: Language, *, limit: int) -> list[StoreEbook]:
            self.terms.append(term)
            return [
                StoreEbook(
                    title="Der kleine Hobbit",
                    authors="J.R.R. Tolkien",
                    cover_url="https://is1-ssl.mzstatic.com/h/600x600bb.jpg",
                )
            ]

        async def aclose(self) -> None: ...

    shop = Shop()
    app.state.ebook_covers = EbookCovers(shop, app.state.session_factory)
    body = {
        "language": "de",
        "query": "hobbit",
        "books": [
            {"title": "Der kleine Hobbit", "authors": ["J. R. R. Tolkien"]},
            {"title": "Dune", "authors": ["Frank Herbert"]},
        ],
    }
    async with login("alex") as alex:
        off = await alex.post("/api/v1/ebooks/covers", json=body)
        assert off.json() == {"covers": [None, None], "pending": False}
        assert shop.terms == []

        await _enable(client, tmp_path)
        assert (await alex.get("/api/v1/ebooks/config")).json()["portrait_covers"] is True
        found = await alex.post("/api/v1/ebooks/covers", json=body)
        assert found.json() == {
            "covers": ["https://is1-ssl.mzstatic.com/h/600x600bb.jpg", None],
            "pending": False,
        }
        assert shop.terms == ["hobbit", "Dune Frank Herbert"]


async def test_the_look_of_the_request_app_is_kept(login: Login) -> None:
    async with login("alex") as alex:
        assert (await alex.get("/api/v1/users/me")).json()["portal_view"] is None
        changed = await alex.patch("/api/v1/users/me", json={"portal_view": "shelf"})
        assert changed.json()["portal_view"] == "shelf"
        assert (await alex.patch("/api/v1/users/me", json={"portal_view": "x"})).status_code == 422
