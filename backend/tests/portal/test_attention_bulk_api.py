"""Several wishes that need attention at once: the cause filter, "Erneut versuchen" and
"Abbrechen" for a selection (core/attention.py, POST /wishes/retry and /wishes/cancel)."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.attention import Cause, wish_causes
from audioarr.core.hermes.decisions import Option, import_options
from audioarr.db.models import (
    Download,
    ImportJob,
    ImportStatus,
    Job,
    Wish,
    WishStatus,
)
from audioarr.jobs.importing import IMPORT_RUN
from audioarr.jobs.pipeline import SEARCH_WISH
from tests.fakes import WOT_DE

from .conftest import Login
from .test_roles_api import save_roles

pytestmark = pytest.mark.usefixtures("metadata")

RUNTIME = {"code": "runtime_mismatch", "detail": "10 statt 900 Minuten", "rel_path": ""}
ARCHIVE = {"code": "archive", "detail": "", "rel_path": "extras.zip"}

ASINS = {
    "decide": "B0RAD00001",
    "again": "B0RAD00002",
    "download": "B0RAD00003",
    "failed": "B0STAND001",
    "pending": "B0EYE00001",
}


async def _wish(client: httpx.AsyncClient, **body: object) -> dict[str, Any]:
    response = await client.post("/api/v1/wishes", json=body)
    assert response.status_code == 201, response.text
    wish: dict[str, Any] = response.json()
    return wish


async def _set(app: FastAPI, wish_id: int, status: WishStatus) -> None:
    async with app.state.session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        wish.status = status
        await session.commit()


async def _stuck_import(app: FastAPI, wish_id: int, *problems: dict[str, Any]) -> int:
    """An import of the wish that stopped at ``problems``, as the importer leaves it."""
    async with app.state.session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        job = ImportJob(
            source_path="/data/downloads/Buch",
            status=ImportStatus.NEEDS_ATTENTION,
            wish_id=wish.id,
            book_id=wish.book_id,
            result={"plan": {"folders": ["Autor", "Buch"], "problems": list(problems)}},
        )
        session.add(job)
        wish.status = WishStatus.NEEDS_ATTENTION
        await session.commit()
        return job.id


async def _queued(app: FastAPI, kind: str) -> list[dict[str, Any]]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == kind).order_by(Job.id))
        return [dict(job.payload) for job in jobs]


async def _forget_searches(app: FastAPI) -> None:
    """A search queued when a wish was made is not queued twice: empty the queue first."""
    async with app.state.session_factory() as session:
        for job in await session.scalars(select(Job).where(Job.kind == SEARCH_WISH)):
            await session.delete(job)
        await session.commit()


async def _status(client: httpx.AsyncClient, wish_id: int) -> str:
    status: str = (await client.get(f"/api/v1/wishes/{wish_id}")).json()["status"]
    return status


@dataclass(frozen=True)
class Shelf:
    """Five wishes in the states a person is asked about, by what each one waits for."""

    ids: dict[str, int]
    imports: dict[str, int]
    """The stopped imports, by the name of their wish."""


@pytest.fixture
async def shelf(app: FastAPI, client: httpx.AsyncClient) -> Shelf:
    ids = {name: (await _wish(client, edition_asin=asin))["id"] for name, asin in ASINS.items()}
    await _forget_searches(app)
    imports = {
        # Confirming the problem is a decision of a person.
        "decide": await _stuck_import(app, ids["decide"], RUNTIME),
        # A problem nobody can confirm: running again is all there is.
        "again": await _stuck_import(app, ids["again"], RUNTIME, ARCHIVE),
    }
    await _set(app, ids["download"], WishStatus.NEEDS_ATTENTION)
    await _set(app, ids["failed"], WishStatus.FAILED)
    return Shelf(ids, imports)


async def test_the_cause_says_why_a_wish_needs_attention(
    client: httpx.AsyncClient, shelf: Shelf
) -> None:
    ids = shelf.ids

    counts = await client.get("/api/v1/wishes/causes")
    assert counts.json() == {"by_cause": {"import": 2, "download": 1, "failed": 1}}

    def listed(**params: str) -> Any:
        return client.get("/api/v1/wishes", params={"sort": "urgency", **params})

    for cause, expected in (
        ("import", [ids["decide"], ids["again"]]),
        ("download", [ids["download"]]),
        ("failed", [ids["failed"]]),
    ):
        found = (await listed(cause=cause)).json()
        assert sorted(item["id"] for item in found) == sorted(expected), cause
    both = await listed(cause="import", status="failed")
    assert both.json() == []
    assert (await listed(cause="nonsense")).status_code == 422


async def test_a_newer_download_is_what_the_wish_waits_for(
    app: FastAPI, client: httpx.AsyncClient, shelf: Shelf
) -> None:
    async with app.state.session_factory() as session:
        job = await session.get_one(ImportJob, shelf.imports["decide"])
        session.add(
            Download(
                wish_id=job.wish_id,
                name="Buch",
                created_at=job.created_at + timedelta(minutes=5),
            )
        )
        await session.commit()

    counts = await client.get("/api/v1/wishes/causes")

    assert counts.json() == {"by_cause": {"import": 1, "download": 2, "failed": 1}}


async def test_a_series_wish_has_the_causes_of_its_volumes(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    series = await _wish(client, series_asin=WOT_DE)
    first, second = series["volumes"][0]["id"], series["volumes"][1]["id"]
    await _set(app, first, WishStatus.FAILED)
    await _set(app, second, WishStatus.NEEDS_ATTENTION)
    await _set(app, series["id"], WishStatus.NEEDS_ATTENTION)

    counts = await client.get("/api/v1/wishes/causes")
    failed = await client.get("/api/v1/wishes", params={"cause": "failed"})
    imports = await client.get("/api/v1/wishes", params={"cause": "import"})

    assert counts.json() == {"by_cause": {"import": 0, "download": 1, "failed": 1}}
    assert [item["id"] for item in failed.json()] == [series["id"]]
    assert imports.json() == []
    async with app.state.session_factory() as session:
        wish = await session.get_one(Wish, series["id"])
        assert await wish_causes(session, wish) == {Cause.DOWNLOAD, Cause.FAILED}


async def test_the_page_and_the_agent_agree_about_what_helps(app: FastAPI, shelf: Shelf) -> None:
    """Running again is offered for the same imports as for the chat agent."""
    async with app.state.session_factory() as session:
        decide = await session.get_one(ImportJob, shelf.imports["decide"])
        again = await session.get_one(ImportJob, shelf.imports["again"])
        assert Option.RUN_AGAIN not in import_options(decide)
        assert Option.RUN_AGAIN in import_options(again)


async def test_several_wishes_are_tried_again_at_once(
    app: FastAPI, client: httpx.AsyncClient, shelf: Shelf
) -> None:
    ids = shelf.ids
    series = await _wish(client, series_asin=WOT_DE)
    await _forget_searches(app)

    result = await client.post(
        "/api/v1/wishes/retry",
        json={
            "ids": [
                ids["again"],
                ids["failed"],
                ids["decide"],
                ids["download"],
                ids["pending"],
                series["id"],
                9999,
                ids["failed"],
            ]
        },
    )

    assert result.status_code == 200, result.text
    body = result.json()
    assert body["done"] == [ids["again"], ids["failed"]]
    reasons = {failure["wish_id"]: failure["message"] for failure in body["failed"]}
    assert reasons == {
        ids["decide"]: "Der Import braucht eine Entscheidung auf der Wunschseite",
        ids["download"]: "Der Download braucht eine Entscheidung auf der Wunschseite",
        ids["pending"]: "Nur fehlgeschlagene und abgebrochene Wünsche und angehaltene Importe",
        series["id"]: "Bei einer Serie die Bände einzeln erneut versuchen",
        9999: "Wunsch 9999 gibt es nicht",
    }
    assert [failure["wish_id"] for failure in body["failed"]] == [
        ids["decide"],
        ids["download"],
        ids["pending"],
        series["id"],
        9999,
    ]
    # The failed wish is searched again, the import that cannot be decided runs again.
    assert await _status(client, ids["failed"]) == "pending"
    assert [job["wish_id"] for job in await _queued(app, SEARCH_WISH)] == [ids["failed"]]
    assert await _queued(app, IMPORT_RUN) == [{"import_job_id": shelf.imports["again"]}]
    async with app.state.session_factory() as session:
        again = await session.get_one(ImportJob, shelf.imports["again"])
        decide = await session.get_one(ImportJob, shelf.imports["decide"])
        assert (again.status, decide.status) == (
            ImportStatus.PENDING,
            ImportStatus.NEEDS_ATTENTION,
        )
        assert again.result is not None and again.result["accept"] == []


async def test_a_cancelled_wish_is_tried_again_too(
    app: FastAPI, client: httpx.AsyncClient, shelf: Shelf
) -> None:
    assert (await client.delete(f"/api/v1/wishes/{shelf.ids['pending']}")).status_code == 200
    await _forget_searches(app)

    result = await client.post("/api/v1/wishes/retry", json={"ids": [shelf.ids["pending"]]})

    assert result.json() == {"done": [shelf.ids["pending"]], "failed": []}
    assert await _status(client, shelf.ids["pending"]) == "pending"


async def test_another_open_wish_for_the_book_stops_the_retry(
    client: httpx.AsyncClient, shelf: Shelf
) -> None:
    book = (await client.get(f"/api/v1/wishes/{shelf.ids['failed']}")).json()["book"]["id"]
    opened = await client.post("/api/v1/wishes", json={"book_id": book})
    assert opened.status_code == 201, opened.text

    result = await client.post("/api/v1/wishes/retry", json={"ids": [shelf.ids["failed"]]})

    body = result.json()
    assert body["done"] == []
    assert body["failed"][0]["message"] == "Für das Buch ist schon ein anderer Wunsch offen"
    assert await _status(client, shelf.ids["failed"]) == "failed"


async def test_approvers_try_failed_wishes_again_but_do_not_restart_imports(
    app: FastAPI, signed_in: httpx.AsyncClient, login: Login, shelf: Shelf
) -> None:
    await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "helpers", "role": "approver"},
        ],
    )
    async with login("ben", groups=("helpers",)) as ben:
        result = await ben.post(
            "/api/v1/wishes/retry", json={"ids": [shelf.ids["again"], shelf.ids["failed"]]}
        )

    body = result.json()
    assert body["done"] == [shelf.ids["failed"]]
    assert body["failed"] == [
        {"wish_id": shelf.ids["again"], "message": "Einen Import starten nur Admins neu"}
    ]


async def test_cancelling_several_wishes_needs_the_confirmation(
    client: httpx.AsyncClient, shelf: Shelf
) -> None:
    ids = [shelf.ids["decide"], shelf.ids["download"]]

    unasked = await client.post("/api/v1/wishes/cancel", json={"ids": ids})
    denied = await client.post("/api/v1/wishes/cancel", json={"ids": ids, "confirm": False})

    assert (unasked.status_code, denied.status_code) == (422, 422)
    assert await _status(client, shelf.ids["decide"]) == "needs_attention"
    assert await _status(client, shelf.ids["download"]) == "needs_attention"


async def test_several_wishes_are_cancelled_at_once(
    app: FastAPI, client: httpx.AsyncClient, shelf: Shelf
) -> None:
    ids = shelf.ids
    await _set(app, ids["pending"], WishStatus.AWAITING_APPROVAL)

    result = await client.post(
        "/api/v1/wishes/cancel",
        json={
            "ids": [ids["decide"], ids["download"], ids["pending"], ids["failed"], 9999],
            "confirm": True,
        },
    )

    assert result.status_code == 200, result.text
    body = result.json()
    assert body["done"] == [ids["decide"], ids["download"]]
    reasons = {failure["wish_id"]: failure["message"] for failure in body["failed"]}
    assert reasons == {
        ids[
            "pending"
        ]: "Wartet auf Freigabe: freigeben oder absagen, damit die Person Bescheid weiß",
        ids["failed"]: "Der Wunsch ist nicht offen, es gibt nichts abzubrechen",
        9999: "Wunsch 9999 gibt es nicht",
    }
    assert await _status(client, ids["decide"]) == "cancelled"
    assert await _status(client, ids["download"]) == "cancelled"
    assert await _status(client, ids["pending"]) == "awaiting_approval"
    # Nobody decides about the import of a cancelled wish any more.
    async with app.state.session_factory() as session:
        job = await session.get_one(ImportJob, shelf.imports["decide"])
        assert job.status is ImportStatus.CANCELLED


async def test_only_those_who_manage_requests_decide_in_bulk(login: Login, shelf: Shelf) -> None:
    async with login("anna") as anna:
        for path in ("retry", "cancel"):
            response = await anna.post(
                f"/api/v1/wishes/{path}", json={"ids": [shelf.ids["failed"]], "confirm": True}
            )
            assert response.status_code == 403, path
        assert (await anna.get("/api/v1/wishes/causes")).status_code == 403
