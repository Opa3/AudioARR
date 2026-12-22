"""The recap "Seit deinem letzten Besuch" of the request app (core/recap.py, api/v1/recap.py)."""

from datetime import date, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select, update

from audioarr.core.catalog import add_edition
from audioarr.core.hermes import NOT_FOUND_EVENT, follow, record_not_found
from audioarr.core.history import record
from audioarr.core.wishes import refresh_parent
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    DismissedRecommendation,
    Edition,
    HistoryEvent,
    SeriesBook,
    SeriesFollow,
    User,
    WatchlistItem,
    Wish,
    WishFollower,
    WishStatus,
)
from tests.fakes import RAD_3, RAD_BOX, WOT_DE

from .conftest import Login
from .test_questions_api import _ask, _wish

pytestmark = pytest.mark.usefixtures("metadata")


async def _start(app: FastAPI, browser: httpx.AsyncClient, login: str) -> None:
    """The person looked yesterday, so everything of the test is new, also a book out today."""
    assert (await browser.get("/api/v1/me/recap")).status_code == 200
    async with app.state.session_factory() as session:
        await session.execute(
            update(User)
            .where(User.login == login)
            .values(recap_seen_at=utcnow() - timedelta(days=1))
        )
        await session.commit()


async def _recap(browser: httpx.AsyncClient) -> dict[str, Any]:
    response = await browser.get("/api/v1/me/recap")
    assert response.status_code == 200, response.text
    recap: dict[str, Any] = response.json()
    return recap


def _kinds(recap: dict[str, Any]) -> list[tuple[str, int | None]]:
    return [
        (item["kind"], item["wish"]["id"] if item["wish"] else item["book"]["id"])
        for item in recap["items"]
    ]


async def _happened(app: FastAPI, event_type: str, wish_id: int, status: WishStatus) -> None:
    async with app.state.session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        wish.status = status
        record(session, event_type, event_type, wish_id=wish_id, book_id=wish.book_id)
        await session.commit()


async def _nothing_found(app: FastAPI, wish_id: int) -> None:
    async with app.state.session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        wish.status = WishStatus.NOT_FOUND
        await session.flush()
        await record_not_found(session, today=utcnow().date(), agent=False)
        await session.commit()


async def _book(app: FastAPI, meta: Any, *, released: date | None) -> int:
    """The catalog knows the book of ``meta``, out on ``released``."""
    async with app.state.session_factory() as session:
        found = await add_edition(session, meta)
        await session.execute(
            update(Book).where(Book.id == found.book_id).values(release_date=released)
        )
        await session.commit()
        return found.book_id


async def test_what_happened_comes_in_order(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        empty = await _recap(anna)
        assert empty["items"] == []
        await _start(app, anna, "anna")
        missing = await _wish(anna, "B0STAND001")
        moving = await _wish(anna, "B0RAD00003")
        asking = await _wish(anna, "B0RAD00002")
        ready = await _wish(anna, "B0RAD00001")
    await _nothing_found(app, missing["id"])
    await _happened(app, "release.grabbed", moving["id"], WishStatus.DOWNLOADING)
    question = await _ask(client, asking["id"], "own_question", text="Hörspiel okay?")
    await _happened(app, "import.completed", ready["id"], WishStatus.FULFILLED)

    async with login("anna") as anna:
        recap = await _recap(anna)

    assert _kinds(recap) == [
        ("ready", ready["id"]),
        ("question", asking["id"]),
        ("progress", moving["id"]),
        ("not_found", missing["id"]),
    ]
    first, second, third, fourth = recap["items"]
    assert (first["title"], first["book"]["asin"], first["wish"]["mine"]) == (
        "Drohende Schatten",
        "B0RAD00001",
        True,
    )
    assert first["step"] == 4
    assert second["key"] == f"question:{question['id']}"
    assert second["question"]["text"] == "Hörspiel okay?"
    assert second["wish"]["asks_you"] is True
    assert (third["step"], third["progress"]["stage"]) == (3, "downloading")
    assert fourth["progress"]["hint"] == "not_found"
    assert len({item["key"] for item in recap["items"]}) == 4


async def test_seen_moves_the_start_but_questions_stay(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        asking = await _wish(anna, "B0RAD00002")
        ready = await _wish(anna, "B0RAD00001")
    await _ask(client, asking["id"], "own_question", text="Hörspiel okay?")
    await _happened(app, "import.completed", ready["id"], WishStatus.FULFILLED)

    async with login("anna") as anna:
        before = await _recap(anna)
        assert [kind for kind, _ in _kinds(before)] == ["ready", "question"]
        seen = await anna.post("/api/v1/me/recap/seen", json={"until": before["until"]})
        assert seen.status_code == 204, seen.text
        after = await _recap(anna)
        # An older point does not take the recap back.
        older = (utcnow() - timedelta(days=3)).isoformat()
        assert (await anna.post("/api/v1/me/recap/seen", json={"until": older})).status_code == 204
        again = await _recap(anna)

    assert _kinds(after) == _kinds(again) == [("question", asking["id"])]
    assert after["since"] == again["since"] == before["until"]


async def test_seen_never_goes_into_the_future(app: FastAPI, login: Login) -> None:
    async with login("anna") as anna:
        later = (utcnow() + timedelta(days=2)).replace(tzinfo=None).isoformat()
        response = await anna.post("/api/v1/me/recap/seen", json={"until": later})
        assert response.status_code == 204, response.text
    async with app.state.session_factory() as session:
        seen = await session.scalar(select(User.recap_seen_at).where(User.login == "anna"))
    assert seen is not None and seen <= utcnow()


async def test_a_followed_request_of_someone_else_is_ready_too(app: FastAPI, login: Login) -> None:
    async with login("anna") as anna:
        await _start(app, anna, "anna")
    async with login("berta") as berta:
        wish = await _wish(berta, "B0RAD00001")
        other = await _wish(berta, "B0RAD00002")
    async with app.state.session_factory() as session:
        anna_id = await session.scalar(select(User.id).where(User.login == "anna"))
        assert anna_id is not None
        session.add(WishFollower(wish_id=wish["id"], user_id=anna_id, notify=True))
        await session.commit()
    await _happened(app, "import.completed", wish["id"], WishStatus.FULFILLED)
    await _happened(app, "import.completed", other["id"], WishStatus.FULFILLED)

    async with login("anna") as anna:
        recap = await _recap(anna)
    async with login("berta") as berta:
        own = await _recap(berta)

    assert _kinds(recap) == [("ready", wish["id"])]
    assert recap["items"][0]["wish"]["mine"] is False
    assert sorted(_kinds(own)) == sorted([("ready", wish["id"]), ("ready", other["id"])])


async def test_withdrawn_and_turned_down_requests_are_left_out(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        withdrawn = await _wish(anna, "B0RAD00001")
        approved = await _wish(anna, "B0RAD00002")
    await _happened(app, "release.grabbed", withdrawn["id"], WishStatus.CANCELLED)
    response = await client.post(f"/api/v1/wishes/{approved['id']}/approve")
    assert response.status_code == 200, response.text

    async with login("anna") as anna:
        recap = await _recap(anna)

    # Approved: the admin moved it on, AudioARR looks for it now.
    assert _kinds(recap) == [("progress", approved["id"])]
    assert recap["items"][0]["step"] == 3


async def test_a_request_turned_down_with_a_reason_waits_as_a_question(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        wish = await _wish(anna, "B0RAD00002")
    response = await client.post(
        f"/api/v1/wishes/{wish['id']}/reject", json={"reason": "Gibt es nur gekürzt"}
    )
    assert response.status_code == 200, response.text

    async with login("anna") as anna:
        recap = await _recap(anna)

    # "Geht gerade nicht" asks to keep it in mind or take note, until the person answers.
    assert _kinds(recap) == [("question", wish["id"])]
    [item] = recap["items"]
    assert (item["wish"]["status"], item["step"]) == ("rejected", None)
    assert item["question"]["reason"] == "not_possible"


async def test_a_series_shows_the_volume_the_item_is_about(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        response = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})
        assert response.status_code in (200, 201), response.text
        series = response.json()
    response = await client.post(f"/api/v1/wishes/{series['id']}/approve")
    assert response.status_code == 200, response.text
    async with app.state.session_factory() as session:
        first, *rest = await session.scalars(
            select(Wish).where(Wish.parent_id == series["id"]).order_by(Wish.id)
        )
        first.status = WishStatus.DOWNLOADING
        record(session, "release.grabbed", "Download", wish_id=first.id, book_id=first.book_id)
        for volume in rest:
            volume.status = WishStatus.NOT_FOUND
        await refresh_parent(session, series["id"])
        await session.flush()
        # "Nothing found" for the missing volumes comes after the download started.
        assert await record_not_found(session, today=utcnow().date(), agent=False) == 1
        await session.commit()
        downloading, missing = first.book_id, rest[0].book_id

    async with login("anna") as anna:
        moving = await _recap(anna)
    [item] = moving["items"]
    assert (item["kind"], item["progress"]["stage"]) == ("progress", "downloading")
    assert item["book"]["id"] == downloading

    # The download turns out wrong: the series waits for its missing volumes.
    await _happened(app, "import.failed", first.id, WishStatus.NEEDS_ATTENTION)
    async with app.state.session_factory() as session:
        await refresh_parent(session, series["id"])
        await session.commit()
    async with login("anna") as anna:
        searching = await _recap(anna)
    [item] = searching["items"]
    assert item["kind"] == "not_found"
    assert item["book"]["id"] == missing


async def test_nothing_found_told_again_for_the_agent_is_not_new_for_the_person(
    app: FastAPI, login: Login
) -> None:
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        wish = await _wish(anna, "B0STAND001")
    await _nothing_found(app, wish["id"])
    async with login("anna") as anna:
        recap = await _recap(anna)
        assert _kinds(recap) == [("not_found", wish["id"])]
        seen = await anna.post("/api/v1/me/recap/seen", json={"until": recap["until"]})
        assert seen.status_code == 204

    # The chat agent is asked about it later and hears "nothing found" in its own event.
    async with app.state.session_factory() as session:
        row = await session.get_one(Wish, wish["id"])
        await follow(session, row, by="hermes", created=False)
        assert await record_not_found(session, today=utcnow().date(), agent=True) == 1
        await session.commit()

    async with login("anna") as anna:
        assert (await _recap(anna))["items"] == []


async def test_a_new_volume_of_a_requested_series_is_offered(app: FastAPI, login: Login) -> None:
    today = utcnow().date()
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        await _wish(anna, "B0RAD00001")
    new = await _book(app, RAD_3, released=today)
    await _book(app, RAD_BOX, released=today)  # an omnibus is no new volume

    async with login("anna") as anna:
        recap = await _recap(anna)
    async with login("berta") as berta:
        other = await _recap(berta)

    assert _kinds(recap) == [("offer", new)]
    [offer] = recap["items"]
    assert offer["key"] == f"offer:{new}"
    assert offer["wish"] is None and offer["step"] is None
    assert (offer["title"], offer["book"]["asin"]) == ("Die Hoffnung des Drachen", "B0RAD00003")
    assert offer["offer"]["series"]["name"] == offer["series"]["name"] == "Das Rad der Zeit"
    assert (offer["offer"]["position"], offer["offer"]["requested"]) == ("3", "Drohende Schatten")
    assert other["items"] == []  # berta requested nothing from the series


async def test_an_old_or_coming_volume_is_no_offer(app: FastAPI, login: Login) -> None:
    today = utcnow().date()
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        await _wish(anna, "B0RAD00001")
    await _book(app, RAD_3, released=today - timedelta(days=2))

    async with login("anna") as anna:
        assert (await _recap(anna))["items"] == []
    await _book(app, RAD_3, released=today + timedelta(days=1))
    async with login("anna") as anna:
        assert (await _recap(anna))["items"] == []


async def test_no_offer_for_a_followed_series_or_a_watched_or_requested_volume(
    app: FastAPI, login: Login
) -> None:
    today = utcnow().date()
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        await _wish(anna, "B0RAD00001")
    new = await _book(app, RAD_3, released=today)
    async with app.state.session_factory() as session:
        anna_id = await session.scalar(select(User.id).where(User.login == "anna"))
        series_id = await session.scalar(
            select(SeriesBook.series_id).where(SeriesBook.book_id == new)
        )
        assert anna_id is not None and series_id is not None
        follow = SeriesFollow(user_id=anna_id, series_id=series_id)
        session.add(follow)
        await session.commit()
    async with login("anna") as anna:
        assert (await _recap(anna))["items"] == []  # following asks for new volumes by itself

    async with app.state.session_factory() as session:
        await session.delete(await session.get(SeriesFollow, follow.id))
        session.add(WatchlistItem(user_id=anna_id, book_id=new))
        await session.commit()
    async with login("anna") as anna:
        assert (await _recap(anna))["items"] == []

    async with app.state.session_factory() as session:
        await session.execute(delete(WatchlistItem))
        await session.commit()
    async with login("berta") as berta:
        await _wish(berta, "B0RAD00003")
    async with login("anna") as anna:
        assert (await _recap(anna))["items"] == []  # someone requested it already


async def test_no_thanks_turns_the_volume_down_for_good(app: FastAPI, login: Login) -> None:
    today = utcnow().date()
    async with login("anna") as anna:
        await _start(app, anna, "anna")
        await _wish(anna, "B0RAD00001")
    new = await _book(app, RAD_3, released=today)

    async with login("anna") as anna:
        assert _kinds(await _recap(anna)) == [("offer", new)]
        response = await anna.post(f"/api/v1/me/recap/offers/{new}/dismiss")
        assert response.status_code == 204, response.text
        assert (await _recap(anna))["items"] == []
        unknown = await anna.post("/api/v1/me/recap/offers/9999/dismiss")
        assert unknown.status_code == 404

    async with app.state.session_factory() as session:
        rows = list(await session.scalars(select(DismissedRecommendation)))
        asin = await session.scalar(select(Edition.asin).where(Edition.book_id == new))
    # Stored like "Nicht interessiert" in the AI row: that row leaves it out too.
    assert [(row.asin, row.title) for row in rows] == [(asin, "Die Hoffnung des Drachen")]


async def test_the_api_key_has_no_recap(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/me/recap")).status_code == 400
    response = await client.post("/api/v1/me/recap/seen", json={"until": utcnow().isoformat()})
    assert response.status_code == 400


async def test_nothing_found_is_written_down_once_for_a_request_of_a_person(
    app: FastAPI, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _wish(anna, "B0STAND001")
    await _nothing_found(app, wish["id"])
    await _nothing_found(app, wish["id"])

    async with app.state.session_factory() as session:
        events = list(
            await session.scalars(
                select(HistoryEvent.wish_id).where(HistoryEvent.event_type == NOT_FOUND_EVENT)
            )
        )
    assert events == [wish["id"]]
