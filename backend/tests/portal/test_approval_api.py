"""Approving quickly in the admin area (AP-181): several at once, change before approval,
wish on behalf of someone, the number of wishes that wait."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.db.models import HistoryEvent, Job
from audioarr.jobs.pipeline import SEARCH_WISH
from tests.fakes import WOT_DE

from .conftest import Login
from .test_roles_api import save_roles

pytestmark = pytest.mark.usefixtures("metadata")


async def _queued_searches(app: FastAPI) -> list[Any]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH))
        return sorted(job.payload["wish_id"] for job in jobs)


async def _wish(browser: httpx.AsyncClient, **body: object) -> dict[str, Any]:
    response = await browser.post("/api/v1/wishes", json=body)
    assert response.status_code == 201, response.text
    wish: dict[str, Any] = response.json()
    return wish


async def test_several_wishes_are_approved_at_once(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        first = await _wish(anna, edition_asin="B0RAD00002")
        second = await _wish(anna, edition_asin="B0STAND001")
        series = await _wish(anna, series_asin=WOT_DE)
        assert (await anna.get("/api/v1/wishes/summary")).status_code == 403
        refused = await anna.post("/api/v1/wishes/approve", json={"ids": [first["id"]]})
        assert refused.status_code == 403

    assert (await client.get("/api/v1/wishes/summary")).json() == {
        "awaiting_approval": 3,
        "asked": 0,
        "answered": 0,
        "to_decide": 3,
    }
    volume = series["volumes"][0]["id"]

    result = await client.post(
        "/api/v1/wishes/approve",
        json={"ids": [first["id"], second["id"], series["id"], volume, 9999, first["id"]]},
    )

    assert result.status_code == 200, result.text
    body = result.json()
    assert body["done"] == [first["id"], second["id"], series["id"]]
    assert [failure["wish_id"] for failure in body["failed"]] == [volume, 9999]
    assert body["failed"][1]["message"] == "Wunsch 9999 gibt es nicht"
    volumes = [item["id"] for item in series["volumes"]]
    assert await _queued_searches(app) == sorted([first["id"], second["id"], *volumes])
    assert (await client.get("/api/v1/wishes/summary")).json() == {
        "awaiting_approval": 0,
        "asked": 0,
        "answered": 0,
        "to_decide": 0,
    }


async def test_several_wishes_are_rejected_with_one_reason(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        first = await _wish(anna, edition_asin="B0RAD00002")
        second = await _wish(anna, edition_asin="B0STAND001")
    approved = await client.post(f"/api/v1/wishes/{second['id']}/approve")
    assert approved.status_code == 200

    result = await client.post(
        "/api/v1/wishes/reject",
        json={"ids": [first["id"], second["id"]], "reason": " Gibt es schon als Hörspiel "},
    )

    body = result.json()
    assert body["done"] == [first["id"]]
    assert body["failed"] == [
        {"wish_id": second["id"], "message": "Der Wunsch wartet nicht auf eine Freigabe"}
    ]
    rejected = (await client.get(f"/api/v1/wishes/{first['id']}")).json()
    assert rejected["status"] == "rejected"
    assert rejected["status_message"] == "Abgelehnt: Gibt es schon als Hörspiel"


async def test_approvers_decide_several_at_once(signed_in: httpx.AsyncClient, login: Login) -> None:
    await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "helpers", "role": "approver"},
        ],
    )
    async with login("anna") as anna:
        wish = await _wish(anna, edition_asin="B0RAD00002")
    async with login("ben", groups=("helpers",)) as ben:
        assert (await ben.get("/api/v1/wishes/summary")).json() == {
            "awaiting_approval": 1,
            "asked": 0,
            "answered": 0,
            "to_decide": 1,
        }
        result = await ben.post("/api/v1/wishes/approve", json={"ids": [wish["id"]]})
        assert result.json()["done"] == [wish["id"]]


async def test_change_edition_and_profile_before_approval(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna, edition_asin="B0RAD00002")
        assert (await anna.get(f"/api/v1/wishes/{wish['id']}/choices")).status_code == 403
        refused = await anna.patch(f"/api/v1/wishes/{wish['id']}", json={"edition_id": None})
        assert refused.status_code == 403

    choices = (await client.get(f"/api/v1/wishes/{wish['id']}/choices")).json()
    assert {edition["asin"] for edition in choices["editions"]} == {"B0RAD00002"}
    assert choices["quality_profiles"][0]["is_default"] is True

    # Another edition Audible knows, pinned; it is the same book.
    pinned = await client.patch(
        f"/api/v1/wishes/{wish['id']}", json={"edition_asin": "B0RAD0002K", "pin_edition": True}
    )
    assert pinned.status_code == 200, pinned.text
    assert pinned.json()["book"]["id"] == wish["book"]["id"]
    choices = (await client.get(f"/api/v1/wishes/{wish['id']}/choices")).json()
    abridged = next(item for item in choices["editions"] if item["asin"] == "B0RAD0002K")
    assert pinned.json()["edition_id"] == abridged["id"]

    profile = choices["quality_profiles"][0]["id"]
    changed = await client.patch(
        f"/api/v1/wishes/{wish['id']}", json={"edition_id": None, "quality_profile_id": profile}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["edition_id"] is None
    assert changed.json()["quality_profile_id"] == profile
    assert changed.json()["status"] == "awaiting_approval"

    async with app.state.session_factory() as session:
        events = list(
            await session.scalars(
                select(HistoryEvent)
                .where(
                    HistoryEvent.wish_id == wish["id"], HistoryEvent.event_type == "wish.changed"
                )
                .order_by(HistoryEvent.id)
            )
        )
    assert [event.message for event in events] == [
        "Vor der Freigabe geändert: nur die Ausgabe „Die Jagd beginnt“",
        "Vor der Freigabe geändert: jede passende Ausgabe, "
        f"Qualitätsprofil „{choices['quality_profiles'][0]['name']}“",
    ]
    assert events[0].actor == "user:api"

    unknown = await client.patch(f"/api/v1/wishes/{wish['id']}", json={"edition_id": 9999})
    assert unknown.status_code == 422
    assert (
        await client.patch(f"/api/v1/wishes/{wish['id']}", json={"quality_profile_id": 9999})
    ).status_code == 422

    await client.post(f"/api/v1/wishes/{wish['id']}/approve")
    late = await client.patch(f"/api/v1/wishes/{wish['id']}", json={"edition_id": None})
    assert late.status_code == 409


async def test_change_to_the_book_in_the_other_language(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna, edition_asin="B0RAD00001")
        other = await _wish(anna, edition_asin="B0STAND001")

    moved = await client.patch(f"/api/v1/wishes/{wish['id']}", json={"edition_asin": "B0EYE00001"})

    assert moved.status_code == 200, moved.text
    assert moved.json()["language"] == "en"
    assert moved.json()["book"]["title"] == "The Eye of the World"
    assert moved.json()["edition_id"] is None
    # The other wish's book: that one is wished already.
    taken = await client.patch(f"/api/v1/wishes/{wish['id']}", json={"edition_asin": "B0STAND001"})
    assert taken.status_code == 409
    assert taken.json()["detail"]["wish_id"] == other["id"]
    gone = await client.patch(f"/api/v1/wishes/{wish['id']}", json={"edition_asin": "B0NOTHERE0"})
    assert gone.status_code == 404


async def test_a_series_wish_changes_its_profile_only(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        series = await _wish(anna, series_asin=WOT_DE)
    choices = (await client.get(f"/api/v1/wishes/{series['id']}/choices")).json()
    assert choices["editions"] == []
    profile = choices["quality_profiles"][0]["id"]

    changed = await client.patch(
        f"/api/v1/wishes/{series['id']}", json={"quality_profile_id": profile}
    )

    assert changed.status_code == 200, changed.text
    assert {volume["quality_profile_id"] for volume in changed.json()["volumes"]} == {profile}
    refused = await client.patch(
        f"/api/v1/wishes/{series['id']}", json={"edition_asin": "B0RAD00002"}
    )
    assert refused.status_code == 422


async def test_wish_on_behalf_of_someone(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        refused = await anna.post(
            "/api/v1/wishes", json={"edition_asin": "B0RAD00002", "requested_for": "ben"}
        )
        assert refused.status_code == 403

        wish = await _wish(client, edition_asin="B0RAD00002", requested_for="anna")

        assert wish["requested_by"] == "anna"
        assert wish["status"] == "pending"
        assert await _queued_searches(app) == [wish["id"]]
        # It counts for anna, and she sees it as her own.
        me = (await anna.get("/api/v1/users/me")).json()
        assert me["usage"]["open_wishes"] == 1
        mine = (await anna.get("/api/v1/wishes")).json()
        assert [item["id"] for item in mine] == [wish["id"]]

    async with app.state.session_factory() as session:
        created = await session.scalar(
            select(HistoryEvent).where(
                HistoryEvent.wish_id == wish["id"], HistoryEvent.event_type == "wish.created"
            )
        )
    assert created is not None
    assert created.actor == "user:api"
    assert created.message == "Gewünscht: Die Jagd beginnt, im Namen von anna"
    assert created.data == {"requested_for": "anna"}

    unknown = await client.post(
        "/api/v1/wishes", json={"edition_asin": "B0STAND001", "requested_for": "niemand"}
    )
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "niemand hat sich noch nie bei AudioARR angemeldet"


async def test_a_request_is_searched_at_once_to_approve_it_by_itself(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    """With ``portal.auto_approve_sure_match`` (core.auto_approval). Series always wait."""
    response = await client.patch(
        "/api/v1/settings/portal",
        json={"auto_approve_sure_match": True, "auto_approve_min_match": 95},
    )
    assert response.status_code == 200, response.text
    assert response.json()["auto_approve_min_match"] == 95
    too_low = await client.patch("/api/v1/settings/portal", json={"auto_approve_min_match": 40})
    assert too_low.status_code == 422

    async with login("anna") as anna:
        book = await _wish(anna, edition_asin="B0RAD00002")
        series = await _wish(anna, series_asin=WOT_DE)

    assert book["status"] == "awaiting_approval"
    assert series["status"] == "awaiting_approval"
    assert await _queued_searches(app) == [book["id"]]


async def test_version_and_narrator_change_before_approval(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(
            anna,
            edition_asin="B0RAD00002",
            note="Die gekürzte reicht mir.",
            wanted_version="abridged",
            wanted_narrator="Helmut Krauss",
        )
        # The person who asked sees what they chose.
        own = (await anna.get(f"/api/v1/wishes/{wish['id']}")).json()
        assert (own["note"], own["wanted_version"]) == ("Die gekürzte reicht mir.", "abridged")
        refused = await anna.patch(f"/api/v1/wishes/{wish['id']}", json={"wanted_version": None})
        assert refused.status_code == 403

    changed = await client.patch(
        f"/api/v1/wishes/{wish['id']}",
        json={"wanted_version": "unabridged", "wanted_narrator": None},
    )

    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert (body["wanted_version"], body["wanted_narrator"]) == ("unabridged", None)
    assert body["note"] == "Die gekürzte reicht mir."
    untouched = await client.patch(f"/api/v1/wishes/{wish['id']}", json={"edition_id": None})
    assert untouched.json()["wanted_version"] == "unabridged"
    async with app.state.session_factory() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.changed")
        )
        assert event is not None
        assert event.message == (
            "Vor der Freigabe geändert: Fassung: nur ungekürzt, Sprecher: keine Vorgabe"
        )
