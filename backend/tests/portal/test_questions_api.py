"""Questions instead of rejections: an admin asks, the person answers in the request app."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.db.models import HistoryEvent, Job, Wish, WishStatus
from audioarr.jobs.pipeline import SEARCH_WISH
from tests.fakes import WOT_DE, FakeMetadata

from .conftest import Login
from .test_portal_api import _shown_wishes
from .test_watchlist import RAD_14, _check, _release

pytestmark = pytest.mark.usefixtures("metadata")


async def _wish(browser: httpx.AsyncClient, asin: str = "B0RAD00002") -> dict[str, Any]:
    response = await browser.post("/api/v1/wishes", json={"edition_asin": asin})
    assert response.status_code == 201, response.text
    wish: dict[str, Any] = response.json()
    return wish


async def _ask(client: httpx.AsyncClient, wish_id: int, reason: str, **body: Any) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/questions", json={"wish_id": wish_id, "reason": reason, **body}
    )
    assert response.status_code == 201, response.text
    question: dict[str, Any] = response.json()
    return question


async def _searches(app: FastAPI) -> list[int]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH))
        return sorted(job.payload["wish_id"] for job in jobs)


async def test_an_admin_asks_and_the_person_answers(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
    asked = await _ask(client, wish["id"], "other_narrator", text="Nur Helmut Krauss?")
    assert asked["asked_by_login"] is not None

    async with login("anna") as anna:
        [question] = (await anna.get("/api/v1/questions")).json()
        assert question["id"] == asked["id"]
        assert (question["asked_by"], question["asked_by_login"]) == ("admin", None)
        assert question["text"] == "Nur Helmut Krauss?"
        assert question["book"]["title"] == "Die Jagd beginnt"
        assert question["request_id"] == wish["id"]
        assert question["can_change"] is False

        url = f"/api/v1/questions/{asked['id']}/answer"
        response = await anna.post(url, json={"answer": "yes"})

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["question"]["state"] == "answered"
        assert body["question"]["can_change"] is True
        assert body["question"]["undo_until"] is not None
        assert body["wish"]["status"] == "pending"
        assert await _searches(app) == [wish["id"]]
        assert (await anna.get("/api/v1/questions")).json() == []

        undone = await anna.delete(url)

        assert undone.status_code == 200, undone.text
        assert undone.json()["wish"]["status"] == "awaiting_approval"
        assert undone.json()["question"]["state"] == "open"
        again = await anna.put(url, json={"answer": "no"})
        assert again.json()["question"]["answer"] == "no"
        answered = (await anna.get("/api/v1/questions", params={"state": "answered"})).json()
        assert [item["id"] for item in answered] == [asked["id"]]

    async with app.state.session_factory() as session:
        kinds = list(
            await session.scalars(
                select(HistoryEvent.event_type)
                .where(HistoryEvent.wish_id == wish["id"])
                .order_by(HistoryEvent.id)
            )
        )
    assert kinds[-6:] == [
        "wish.asked",
        "wish.approved",
        "wish.answered",
        "wish.answer_undone",
        "wish.approved",
        "wish.answered",
    ]


async def test_a_question_names_the_pinned_edition_for_its_book_page(
    client: httpx.AsyncClient, login: Login
) -> None:
    # Both editions of volume 2 are known: the unabridged one is the better.
    earlier = await _wish(client)
    await client.delete(f"/api/v1/wishes/{earlier['id']}")
    async with login("anna") as anna:
        pinned = await anna.post(
            "/api/v1/wishes", json={"edition_asin": "B0RAD0002K", "pin_edition": True}
        )
        assert pinned.status_code == 201, pinned.text
    asked = await _ask(client, pinned.json()["id"], "own_question", text="Gekürzt, sicher?")
    assert asked["book"]["asin"] == "B0RAD0002K"

    async with login("anna") as anna:
        [question] = (await anna.get("/api/v1/questions")).json()
        wish = (await anna.get(f"/api/v1/wishes/{pinned.json()['id']}")).json()
    # The same book page as the request's.
    assert question["book"]["asin"] == wish["book"]["asin"] == "B0RAD0002K"


async def test_others_neither_see_nor_answer(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
    asked = await _ask(client, wish["id"], "own_question", text="Hörspiel okay?")

    async with login("berta") as berta:
        assert (await berta.get("/api/v1/questions")).json() == []
        response = await berta.post(
            f"/api/v1/questions/{asked['id']}/answer", json={"answer": "no"}
        )
        assert response.status_code == 404
        assert (await berta.get(f"/api/v1/questions/{asked['id']}")).status_code == 404
        refused = await berta.post("/api/v1/questions", json={"wish_id": wish["id"], "reason": "x"})
        assert refused.status_code == 403

    by_admin = await client.post(f"/api/v1/questions/{asked['id']}/answer", json={"answer": "no"})
    assert by_admin.status_code == 403
    everyone = (await client.get("/api/v1/questions")).json()
    assert [item["id"] for item in everyone] == [asked["id"]]


async def test_own_words_need_an_answer_in_words(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
    asked = await _ask(client, wish["id"], "own_question", text="Hörspiel okay?")

    async with login("anna") as anna:
        url = f"/api/v1/questions/{asked['id']}/answer"
        missing = await anna.post(url, json={"answer": "yes"})
        assert missing.status_code == 422
        response = await anna.post(url, json={"answer": "yes", "text": "Ja, gern"})
        assert response.status_code == 200, response.text
        assert response.json()["question"]["answer_text"] == "Ja, gern"
        # The admin decides after reading it.
        assert response.json()["wish"]["status"] == "awaiting_approval"


async def test_not_possible_and_withdrawing_it(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
    asked = await _ask(client, wish["id"], "not_possible", text="Gibt es nirgends")
    assert (await client.get(f"/api/v1/wishes/{wish['id']}")).json()["status"] == "rejected"

    async with login("anna") as anna:
        url = f"/api/v1/questions/{asked['id']}/answer"
        response = await anna.post(url, json={"answer": "yes"})
        assert response.status_code == 200, response.text
        [item] = (await anna.get("/api/v1/watchlist")).json()
        assert item["book"]["title"] == "Die Jagd beginnt"
        await anna.delete(url)
        assert (await anna.get("/api/v1/watchlist")).json() == []

    edited = await client.patch(f"/api/v1/questions/{asked['id']}", json={"text": "Nicht bei MAM"})
    assert edited.json()["text"] == "Nicht bei MAM"
    withdrawn = await client.delete(f"/api/v1/questions/{asked['id']}")
    assert withdrawn.json()["state"] == "withdrawn"
    assert (await client.get(f"/api/v1/wishes/{wish['id']}")).json()["status"] == (
        "awaiting_approval"
    )
    closed = await client.delete(f"/api/v1/questions/{asked['id']}")
    assert closed.status_code == 409


async def test_the_admin_area_counts_what_waits_for_people_and_for_admins(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        first = await _wish(anna)
        second = await _wish(anna, "B0STAND001")
        third = await _wish(anna, "B0RAD00003")
    await _ask(client, first["id"], "other_narrator", text="Nur Helmut Krauss?")
    own = await _ask(client, second["id"], "own_question", text="Hörspiel okay?")
    await _ask(client, third["id"], "not_possible", text="Gibt es nirgends")

    # "Geht gerade nicht" waits for nobody, and both waiting wishes wait for anna.
    summary = (await client.get("/api/v1/wishes/summary")).json()
    assert summary == {"awaiting_approval": 2, "asked": 2, "answered": 0, "to_decide": 0}

    async with login("anna") as anna:
        url = f"/api/v1/questions/{own['id']}/answer"
        response = await anna.post(url, json={"answer": "yes", "text": "Ja, gern"})
        assert response.status_code == 200, response.text

    # Answered in own words: an admin decides now.
    summary = (await client.get("/api/v1/wishes/summary")).json()
    assert summary == {"awaiting_approval": 2, "asked": 1, "answered": 1, "to_decide": 1}
    approved = await client.post(f"/api/v1/wishes/{second['id']}/approve")
    assert approved.status_code == 200, approved.text
    summary = (await client.get("/api/v1/wishes/summary")).json()
    assert summary == {"awaiting_approval": 1, "asked": 1, "answered": 0, "to_decide": 0}


async def test_kept_in_mind_after_not_possible_is_not_requested_on_its_release_day(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    """ "Für später merken" is the bookmark of the request app: the release day does not
    request again what an admin just turned down."""
    metadata.editions[RAD_14.provider_id] = RAD_14
    async with login("anna") as anna:
        wish = await _wish(anna, "B0RAD00014")
    asked = await _ask(client, wish["id"], "not_possible", text="Gibt es nicht bei MAM")

    async with login("anna") as anna:
        response = await anna.post(
            f"/api/v1/questions/{asked['id']}/answer", json={"answer": "yes"}
        )
        assert response.status_code == 200, response.text
        [item] = (await anna.get("/api/v1/watchlist")).json()
    assert (item["book"]["title"], item["state"], item["request_on_release"]) == (
        "Das Vermächtnis",
        "upcoming",
        False,
    )

    await _release(app, "B0RAD00014")

    assert (await _check(app))["released"] == []
    async with app.state.session_factory() as session:
        assert list(await session.scalars(select(Wish.status))) == [WishStatus.REJECTED]


async def test_asking_needs_a_waiting_wish(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
        other = await _wish(anna, "B0STAND001")
    assert (await client.post(f"/api/v1/wishes/{wish['id']}/approve")).status_code == 200

    late = await client.post(
        "/api/v1/questions", json={"wish_id": wish["id"], "reason": "own_question", "text": "?"}
    )
    assert late.status_code == 409
    automatic = await client.post(
        "/api/v1/questions", json={"wish_id": other["id"], "reason": "abridged_only"}
    )
    assert automatic.status_code == 422
    bulk = await client.post(
        "/api/v1/questions/bulk",
        json={"ids": [wish["id"], other["id"]], "reason": "not_possible", "text": "Leider nein"},
    )
    assert bulk.json()["done"] == [other["id"]]
    assert bulk.json()["failed"][0]["wish_id"] == wish["id"]


async def test_the_collection_comes_from_the_catalog_search(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
    asked = await _ask(client, wish["id"], "collection_only", offer_edition_asin="B0RADBOX13")
    assert asked["offer"]["title"] == "Das Rad der Zeit: Band 1 bis 3"
    assert asked["params"]["title"] == "Das Rad der Zeit: Band 1 bis 3"

    async with login("anna") as anna:
        response = await anna.post(
            f"/api/v1/questions/{asked['id']}/answer", json={"answer": "yes"}
        )
    assert response.json()["wish"]["book"]["title"] == "Das Rad der Zeit: Band 1 bis 3"
    assert response.json()["wish"]["status"] == "pending"


async def test_an_offer_in_a_language_audioarr_does_not_keep_is_refused(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)

    response = await client.post(
        "/api/v1/questions",
        json={
            "wish_id": wish["id"],
            "reason": "collection_only",
            "offer_edition_asin": "B0FOREIGN1",
        },
    )

    assert response.status_code == 422, response.text


# --- The question with the request (Q1b) ---------------------------------------------------


async def test_a_request_carries_its_question(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
        assert (await anna.get("/api/v1/wishes/mine")).json()["questions"] == 0
    asked = await _ask(client, wish["id"], "other_narrator", text="Nur Helmut Krauss?")

    seen_by_admin = (await client.get(f"/api/v1/wishes/{wish['id']}")).json()
    assert seen_by_admin["question"]["id"] == asked["id"]
    assert seen_by_admin["question"]["asked_by_login"] == asked["asked_by_login"] is not None

    async with login("anna") as anna:
        own = (await anna.get(f"/api/v1/wishes/{wish['id']}")).json()
        assert own["question"]["id"] == asked["id"]
        assert (own["question"]["state"], own["question"]["asked_by"]) == ("open", "admin")
        assert own["question"]["asked_by_login"] is None
        [listed] = (await anna.get("/api/v1/wishes")).json()
        assert listed["question"]["id"] == asked["id"]
        assert (await anna.get("/api/v1/wishes/mine")).json()["questions"] == 1

        url = f"/api/v1/questions/{asked['id']}/answer"
        answered = (await anna.post(url, json={"answer": "yes"})).json()

        # The answer stays with the request while it can be changed.
        assert answered["wish"]["status"] == "pending"
        assert answered["wish"]["question"]["state"] == "answered"
        assert answered["wish"]["question"]["can_change"] is True
        assert (await anna.get("/api/v1/wishes/mine")).json()["questions"] == 0
        undone = (await anna.delete(url)).json()
        assert undone["wish"]["question"]["state"] == "open"


async def test_an_answer_no_longer_changeable_leaves_the_request(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
    asked = await _ask(client, wish["id"], "other_narrator", text="Nur Helmut Krauss?")
    async with login("anna") as anna:
        url = f"/api/v1/questions/{asked['id']}/answer"
        assert (await anna.post(url, json={"answer": "yes"})).status_code == 200
    async with app.state.session_factory() as session:
        row = await session.get(Wish, wish["id"])
        assert row is not None
        row.status = WishStatus.DOWNLOADING  # a release is on its way
        await session.commit()

    async with login("anna") as anna:
        assert (await anna.get(f"/api/v1/wishes/{wish['id']}")).json()["question"] is None


async def test_hits_say_that_a_question_waits(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        book = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})).json()
        series = (await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
    await _ask(client, book["id"], "own_question", text="Hörspiel okay?")
    await _ask(client, series["id"], "own_question", text="Alle Bände?")

    async with login("anna") as anna:
        own = await _shown_wishes(anna)
        series_out = (await anna.get(f"/api/v1/wishes/{series['id']}")).json()
    async with login("bert") as bert:
        others = await _shown_wishes(bert)
    admin = await _shown_wishes(client)

    # Book hits and pages, the volumes of the series in each of their editions, the series.
    for key in ("B0STAND001", "page:B0STAND001", "B0RAD00002", "B0RAD0002K", "series"):
        assert own[key]["asks_you"] is True, key
        assert others[key]["asks_you"] is False, key
        assert admin[key]["asks_you"] is False, key
    # The question is the series' own; its volumes carry none.
    assert series_out["question"]["wish_id"] == series["id"]
    assert {volume["question"] for volume in series_out["volumes"]} == {None}


async def test_rejecting_asks_not_possible(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna)
        other = await _wish(anna, "B0STAND001")

    rejected = await client.post(
        f"/api/v1/wishes/{wish['id']}/reject", json={"reason": "Gibt es nirgends"}
    )
    bulk = await client.post("/api/v1/wishes/reject", json={"ids": [other["id"]]})

    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["status_message"] == "Abgelehnt: Gibt es nirgends"
    assert rejected.json()["question"]["reason"] == "not_possible"
    assert bulk.json()["done"] == [other["id"]]
    async with login("anna") as anna:
        questions = (await anna.get("/api/v1/questions")).json()
        assert (await anna.get("/api/v1/wishes/mine")).json()["questions"] == 2
    assert [(item["wish_id"], item["reason"], item["text"]) for item in questions] == [
        (other["id"], "not_possible", None),
        (wish["id"], "not_possible", "Gibt es nirgends"),
    ]
    async with app.state.session_factory() as session:
        rejection = await session.scalar(
            select(HistoryEvent).where(
                HistoryEvent.wish_id == wish["id"], HistoryEvent.event_type == "wish.rejected"
            )
        )
    # One push, worded as the question: the rejection names it.
    assert rejection is not None
    assert rejection.data["question_id"] == questions[1]["id"]
    # Still only while it waits for approval.
    again = await client.post(f"/api/v1/wishes/{wish['id']}/reject")
    assert again.status_code == 409
    assert again.json()["detail"]["message"] == "Der Wunsch wartet nicht auf eine Freigabe"
