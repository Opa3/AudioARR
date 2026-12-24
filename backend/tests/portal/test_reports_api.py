"""Problem reports in the API (AP-174): own reports for users, all of them with manage_issues."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.catalog import add_edition
from audioarr.core.types import Language
from audioarr.db.models import AudioFormat, Book, HistoryEvent, Job, LibraryItem, Wish
from audioarr.jobs.kinds import SEARCH_WISH

from ..fakes import RAD_2
from .conftest import Login
from .test_roles_api import save_roles

pytestmark = pytest.mark.usefixtures("metadata")


async def _owned_book(app: FastAPI) -> int:
    sessions: async_sessionmaker[AsyncSession] = app.state.session_factory
    async with sessions() as session:
        edition = await add_edition(session, RAD_2)
        book = await session.get_one(Book, edition.book_id)
        session.add(
            LibraryItem(
                path="Robert Jordan/Das Rad der Zeit/02 - Die Jagd beginnt",
                book_id=book.id,
                edition_id=edition.id,
                audio_format=AudioFormat.M4B,
            )
        )
        await session.commit()
        return book.id


async def test_report_talk_and_resolve(
    app: FastAPI, login: Login, client: httpx.AsyncClient
) -> None:
    book_id = await _owned_book(app)
    async with login("anna") as anna:
        created = await anna.post(
            "/api/v1/reports",
            json={"book_id": book_id, "reason": "chapters", "text": "Kapitel 3 fehlt"},
        )
        assert created.status_code == 201, created.text
        report = created.json()
        assert report["status"] == "open"
        assert report["reported_by"] == "anna"
        assert report["title"] == "Die Jagd beginnt"
        assert report["book"]["title"] == "Die Jagd beginnt"
        assert report["messages"] == []
        report_id = report["id"]

    answered = await client.post(
        f"/api/v1/reports/{report_id}/messages", json={"text": "Schaue ich mir an."}
    )
    assert answered.status_code == 201, answered.text
    [message] = answered.json()["messages"]
    assert message["from_admin"] is True

    async with login("anna") as anna:
        own = (await anna.get("/api/v1/reports")).json()
        assert [entry["id"] for entry in own] == [report_id]
        assert own[0]["message_count"] == 1
        assert own[0]["messages"] is None  # only in the answer for one report
        counts = (await anna.get("/api/v1/reports/counts")).json()
        assert counts == {"open": 1, "resolved": 0}
        resolved = await anna.post(f"/api/v1/reports/{report_id}/resolve", json={"text": "Danke"})
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()["status"] == "resolved"
        assert resolved.json()["messages"][-1]["text"] == "Danke"
        reopened = await anna.post(f"/api/v1/reports/{report_id}/reopen")
        assert reopened.json()["status"] == "open"

    async with app.state.session_factory() as session:
        types = list(
            await session.scalars(
                select(HistoryEvent.event_type)
                .where(HistoryEvent.event_type.startswith("report."))
                .order_by(HistoryEvent.id)
            )
        )
    assert types == ["report.created", "report.replied", "report.reopened"]


async def test_users_see_only_their_own_reports(
    app: FastAPI, login: Login, client: httpx.AsyncClient
) -> None:
    book_id = await _owned_book(app)
    async with login("anna") as anna:
        report_id = (
            await anna.post("/api/v1/reports", json={"book_id": book_id, "reason": "quality"})
        ).json()["id"]
    async with login("bernd") as bernd:
        assert (await bernd.get("/api/v1/reports")).json() == []
        assert (await bernd.get(f"/api/v1/reports/{report_id}")).status_code == 404
        talk = await bernd.post(f"/api/v1/reports/{report_id}/messages", json={"text": "Hallo"})
        assert talk.status_code == 404
        closed = await bernd.post(f"/api/v1/reports/{report_id}/resolve", json={})
        assert closed.status_code == 404
        # Their own report, from somebody else's request: the request is left out.
        async with app.state.session_factory() as session:
            wish = Wish(book_id=book_id, language=Language.DE, requested_by="anna")
            session.add(wish)
            await session.commit()
            wish_id = wish.id
        made = await bernd.post(
            "/api/v1/reports", json={"book_id": book_id, "wish_id": wish_id, "reason": "other"}
        )
        assert made.status_code == 201, made.text
        assert made.json()["wish_id"] is None
        missing = await bernd.post("/api/v1/reports", json={"book_id": 999, "reason": "other"})
        assert missing.status_code == 404

    every = (await client.get("/api/v1/reports")).json()
    assert len(every) == 2
    assert (await client.get("/api/v1/reports/counts")).json() == {"open": 2, "resolved": 0}
    mine = (await client.get("/api/v1/reports", params={"mine": True})).json()
    assert mine == []


async def test_only_people_who_manage_issues_search_again(
    app: FastAPI, login: Login, client: httpx.AsyncClient
) -> None:
    book_id = await _owned_book(app)
    async with login("anna") as anna:
        report_id = (
            await anna.post("/api/v1/reports", json={"book_id": book_id, "reason": "broken_file"})
        ).json()["id"]
        refused = await anna.post(f"/api/v1/reports/{report_id}/search-again")
        assert refused.status_code == 403

    searched = await client.post(f"/api/v1/reports/{report_id}/search-again")
    assert searched.status_code == 200, searched.text
    body = searched.json()
    wish_id = body["replacement_wish_id"]
    assert wish_id is not None
    assert body["messages"][-1]["author"] == "system"
    async with app.state.session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        assert wish.replaces_item_id is not None
        queued = list(await session.scalars(select(Job.payload).where(Job.kind == SEARCH_WISH)))
    assert {"wish_id": wish_id} in queued

    again = await client.post(f"/api/v1/reports/{report_id}/search-again")
    assert again.status_code == 409
    assert "schon gewünscht" in again.json()["detail"]


async def test_approvers_handle_the_reports_of_everyone(
    app: FastAPI, login: Login, signed_in: httpx.AsyncClient
) -> None:
    await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "helpers", "role": "approver"},
        ],
    )
    book_id = await _owned_book(app)
    async with login("anna") as anna:
        report_id = (
            await anna.post("/api/v1/reports", json={"book_id": book_id, "reason": "broken_file"})
        ).json()["id"]
    async with login("ben", groups=("helpers",)) as ben:
        assert [entry["id"] for entry in (await ben.get("/api/v1/reports")).json()] == [report_id]
        assert (await ben.get("/api/v1/reports/counts")).json() == {"open": 1, "resolved": 0}
        answered = await ben.post(
            f"/api/v1/reports/{report_id}/messages", json={"text": "Wird neu gesucht."}
        )
        assert answered.status_code == 201, answered.text
        assert answered.json()["messages"][-1]["from_admin"] is True
        searched = await ben.post(f"/api/v1/reports/{report_id}/search-again")
        assert searched.status_code == 200, searched.text
        assert searched.json()["replacement_wish_id"] is not None


async def test_reporting_needs_report_issues(
    app: FastAPI, login: Login, signed_in: httpx.AsyncClient
) -> None:
    await save_roles(signed_in, default_role="guest")
    book_id = await _owned_book(app)
    async with login("gast") as guest:
        refused = await guest.post("/api/v1/reports", json={"book_id": book_id, "reason": "other"})
        assert refused.status_code == 403
        assert (await guest.get("/api/v1/reports")).json() == []
