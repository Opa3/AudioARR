"""Taking requests back (``core/undo.py``, ``docs/portal.md``): undo right after a request,
withdraw as long as nothing is downloaded, and take a withdrawal back."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from audioarr.core.undo import UNDO_GRACE, UNDO_WINDOW
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Download,
    Edition,
    HistoryEvent,
    Job,
    JobStatus,
    LibraryItem,
    Release,
    SeriesFollow,
    WatchlistItem,
    Wish,
    WishQuestion,
    WishStatus,
)
from audioarr.jobs.kinds import search_key
from tests.fakes import WOT_DE, FakeMetadata, rad_der_zeit, rad_der_zeit_series

from .conftest import Login

pytestmark = pytest.mark.usefixtures("metadata")

JAGD = "B0RAD00002"
TOO_LATE = "Das lässt sich nicht mehr rückgängig machen"
RAD_14 = rad_der_zeit("14", "Das Vermächtnis", "B0RAD00014").model_copy(
    update={"release_date": utcnow().date() + timedelta(days=60)}
)


async def _request(browser: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    response = await browser.post("/api/v1/wishes", json={"edition_asin": JAGD, **body})
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _searches(app: FastAPI, wish_id: int) -> list[Job]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.dedupe_key == search_key(wish_id)))
        return list(jobs)


async def _history(app: FastAPI, *event_types: str) -> list[HistoryEvent]:
    async with app.state.session_factory() as session:
        events = await session.scalars(
            select(HistoryEvent)
            .where(HistoryEvent.event_type.in_(event_types))
            .order_by(HistoryEvent.id)
        )
        return list(events)


async def _count(app: FastAPI, model: type[Any]) -> int:
    async with app.state.session_factory() as session:
        return await session.scalar(select(func.count()).select_from(model)) or 0


async def _set_status(app: FastAPI, wish_id: int, status: WishStatus) -> None:
    async with app.state.session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        wish.status = status
        await session.commit()


async def _made_earlier(app: FastAPI, wish_id: int, span: timedelta) -> None:
    """The request was made ``span`` before now."""
    async with app.state.session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        wish.created_at -= span
        await session.commit()


async def _no_approval(client: httpx.AsyncClient, **portal: Any) -> None:
    changed = await client.patch(
        "/api/v1/settings/portal", json={"require_approval": False, **portal}
    )
    assert changed.status_code == 200, changed.text


# --- Undo -------------------------------------------------------------------------------


async def test_a_request_is_taken_back_right_after_it(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    await _no_approval(client, max_wishes_per_week=1)
    async with login("anna") as anna:
        wish = await _request(anna, undoable=True)
        [search] = await _searches(app, wish["id"])
        # The search waits until "Rückgängig" is over.
        assert search.run_at > utcnow() + UNDO_WINDOW
        assert (await anna.get("/api/v1/users/me")).json()["quota"]["remaining"] == 0

        undone = await anna.post(f"/api/v1/wishes/{wish['id']}/undo")

        assert undone.status_code == 204, undone.text
        assert (await anna.get(f"/api/v1/wishes/{wish['id']}")).status_code == 404
        [cancelled] = await _searches(app, wish["id"])
        assert cancelled.status is JobStatus.CANCELLED
        # No trace in the history: the waiting messages find nothing to send.
        assert await _history(app, "wish.created") == []
        # It counts no more: the room of the week is back.
        assert (await anna.get("/api/v1/users/me")).json()["quota"]["remaining"] == 1
        assert (await anna.post("/api/v1/wishes", json={"edition_asin": JAGD})).status_code == 201


async def test_only_an_undoable_request_waits_for_its_search(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    await _no_approval(client, auto_approve_sure_match=True)
    async with login("anna") as anna:
        right_away = await _request(anna, edition_asin="B0STAND001")
        undoable = await _request(anna, undoable=True)
    # The API key and requests on behalf of someone cannot take anything back.
    for_anna = await _request(
        client, edition_asin="B0RAD00001", requested_for="anna", undoable=True
    )
    by_key = await _request(client, edition_asin="B0RAD00003", undoable=True)

    now = utcnow()
    for wish in (right_away, for_anna, by_key):
        [search] = await _searches(app, wish["id"])
        assert search.run_at <= now
    [waiting] = await _searches(app, undoable["id"])
    assert now + UNDO_WINDOW < waiting.run_at <= now + UNDO_GRACE
    created = {event.wish_id: event.data for event in await _history(app, "wish.created")}
    assert created[undoable["id"]].get("undoable") is True
    assert "undoable" not in created[right_away["id"]]
    assert "undoable" not in created[for_anna["id"]]


async def test_a_waiting_request_is_presearched_after_the_grace_too(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    await client.patch("/api/v1/settings/portal", json={"auto_approve_sure_match": True})
    async with login("anna") as anna:
        wish = await _request(anna, undoable=True)
        assert wish["status"] == "awaiting_approval"
        [presearch] = await _searches(app, wish["id"])
        assert presearch.run_at > utcnow() + UNDO_WINDOW

        assert (await anna.post(f"/api/v1/wishes/{wish['id']}/undo")).status_code == 204
    [cancelled] = await _searches(app, wish["id"])
    assert cancelled.status is JobStatus.CANCELLED


async def test_undo_is_refused_when_it_is_too_late(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    await _no_approval(client)
    async with login("anna") as anna:
        late = await _request(anna, undoable=True)
        await _made_earlier(app, late["id"], UNDO_WINDOW + timedelta(seconds=1))
        searching = await _request(anna, edition_asin="B0STAND001", undoable=True)
        await _set_status(app, searching["id"], WishStatus.SEARCHING)
        grabbed = await _request(anna, edition_asin="B0RAD00001", undoable=True)
        release_grabbed = await _request(anna, edition_asin="B0RAD00003", undoable=True)
        async with app.state.session_factory() as session:
            session.add(Download(wish_id=grabbed["id"], name="Drohende Schatten"))
            release = Release(
                wish_id=release_grabbed["id"],
                indexer_id="1",
                indexer_name="Indexer",
                guid="hoffnung",
                title="Die Hoffnung des Drachen",
            )
            # A download that names only a release of the wish.
            session.add(Download(release=release, name="Die Hoffnung des Drachen"))
            await session.commit()

        for wish in (late, searching, grabbed, release_grabbed):
            refused = await anna.post(f"/api/v1/wishes/{wish['id']}/undo")
            assert refused.status_code == 409, refused.text
            assert refused.json()["detail"]["message"] == TOO_LATE
            assert (await anna.get(f"/api/v1/wishes/{wish['id']}")).status_code == 200


async def test_undo_is_refused_while_the_search_runs(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    """A running search may still grab a release for the wish and hand it to the download
    client: the request stays, with its search and its history."""
    await _no_approval(client)
    async with login("anna") as anna:
        # Without ``undoable`` the search starts at once.
        wish = await _request(anna)
        [search] = await _searches(app, wish["id"])
        async with app.state.session_factory() as session:
            job = await session.get_one(Job, search.id)
            job.status = JobStatus.RUNNING
            await session.commit()

        refused = await anna.post(f"/api/v1/wishes/{wish['id']}/undo")

        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["message"] == TOO_LATE
        assert (await anna.get(f"/api/v1/wishes/{wish['id']}")).json()["status"] == "pending"
    [running] = await _searches(app, wish["id"])
    assert running.status is JobStatus.RUNNING
    assert [event.wish_id for event in await _history(app, "wish.created")] == [wish["id"]]


async def test_undo_takes_an_open_question_with_it(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _request(anna, undoable=True)
    asked = await client.post(
        "/api/v1/questions",
        json={"wish_id": wish["id"], "reason": "own_question", "text": "Welche Lesung?"},
    )
    assert asked.status_code == 201, asked.text

    async with login("anna") as anna:
        assert (await anna.post(f"/api/v1/wishes/{wish['id']}/undo")).status_code == 204
        assert (await anna.get("/api/v1/questions", params={"state": "all"})).json() == []
    assert await _count(app, WishQuestion) == 0
    assert await _history(app, "wish.asked") == []


async def test_only_the_person_who_asked_takes_a_request_back(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _request(anna, undoable=True)
    async with login("bert") as bert:
        # Someone else's request is not there for a portal user, as with GET.
        hidden = await bert.post(f"/api/v1/wishes/{wish['id']}/undo")
        assert hidden.status_code == 404
        assert hidden.json()["detail"] == f"Anfrage {wish['id']} gibt es nicht"
    refused = await client.post(f"/api/v1/wishes/{wish['id']}/undo")
    assert refused.status_code == 409
    assert refused.json()["detail"]["message"] == "Rückgängig machen kann nur, wer angefragt hat"
    assert (await client.get(f"/api/v1/wishes/{wish['id']}")).json()["status"] == (
        "awaiting_approval"
    )
    # Asked on anna's behalf: it is hers, but she did not ask; she can withdraw it.
    for_anna = await _request(client, edition_asin="B0STAND001", requested_for="anna")
    async with login("anna") as anna:
        not_hers = await anna.post(f"/api/v1/wishes/{for_anna['id']}/undo")
        assert not_hers.status_code == 409
        assert not_hers.json()["detail"]["message"] == (
            "Rückgängig machen kann nur, wer angefragt hat"
        )
        assert (await anna.get(f"/api/v1/wishes/{for_anna['id']}")).json()["actions"] == ["cancel"]


async def test_undo_takes_the_volumes_and_a_new_follow_with_it(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    metadata.editions[RAD_14.provider_id] = RAD_14
    metadata.series[WOT_DE] = rad_der_zeit_series(*metadata.series[WOT_DE].editions, RAD_14)
    await _no_approval(client)
    async with login("anna") as anna:
        series = await _request(
            anna, edition_asin=None, series_asin=WOT_DE, follow=True, undoable=True
        )
        volumes = [volume["id"] for volume in series["volumes"]]
        assert len(volumes) > 1
        assert len((await anna.get("/api/v1/watchlist/series")).json()) == 1
        # The follow put the announced volume on the list.
        assert len((await anna.get("/api/v1/watchlist")).json()) == 1

        assert (await anna.post(f"/api/v1/wishes/{series['id']}/undo")).status_code == 204

        assert (await anna.get("/api/v1/watchlist/series")).json() == []
        assert (await anna.get("/api/v1/watchlist")).json() == []
    assert await _count(app, Wish) == 0
    assert await _count(app, SeriesFollow) == 0
    assert await _count(app, WatchlistItem) == 0
    assert await _history(app, "wish.created") == []
    for volume in volumes:
        [search] = await _searches(app, volume)
        assert search.status is JobStatus.CANCELLED


async def test_undo_keeps_a_volume_kept_in_mind_before(
    login: Login, metadata: FakeMetadata
) -> None:
    metadata.editions[RAD_14.provider_id] = RAD_14
    metadata.series[WOT_DE] = rad_der_zeit_series(*metadata.series[WOT_DE].editions, RAD_14)
    async with login("anna") as anna:
        kept = await anna.post(
            "/api/v1/watchlist",
            json={"edition_asin": RAD_14.provider_id, "request_on_release": False},
        )
        assert kept.status_code == 201, kept.text
        series = await _request(
            anna, edition_asin=None, series_asin=WOT_DE, follow=True, undoable=True
        )
        # The follow asks for the volume on its release day now.
        [adopted] = (await anna.get("/api/v1/watchlist")).json()
        assert adopted["request_on_release"] is True

        assert (await anna.post(f"/api/v1/wishes/{series['id']}/undo")).status_code == 204

        [item] = (await anna.get("/api/v1/watchlist")).json()
    assert (item["id"], item["from_series"], item["request_on_release"]) == (
        kept.json()["id"],
        None,
        False,
    )


async def test_undo_keeps_a_follow_that_was_there_before(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        followed = await anna.post("/api/v1/watchlist/series", json={"series_asin": WOT_DE})
        assert followed.status_code == 201, followed.text
        series = await _request(
            anna, edition_asin=None, series_asin=WOT_DE, follow=True, undoable=True
        )
        [created] = await _history(app, "wish.created")
        assert created.data["follow_created"] is False

        assert (await anna.post(f"/api/v1/wishes/{series['id']}/undo")).status_code == 204

        assert [f["id"] for f in (await anna.get("/api/v1/watchlist/series")).json()] == [
            followed.json()["id"]
        ]


# --- Withdraw ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status",
    [WishStatus.AWAITING_APPROVAL, WishStatus.PENDING, WishStatus.SEARCHING, WishStatus.NOT_FOUND],
)
async def test_a_request_is_withdrawn_while_nothing_is_downloaded(
    app: FastAPI, login: Login, status: WishStatus
) -> None:
    async with login("anna") as anna:
        wish = await _request(anna)
        await _set_status(app, wish["id"], status)
        assert (await anna.get(f"/api/v1/wishes/{wish['id']}")).json()["actions"] == ["cancel"]

        withdrawn = await anna.delete(f"/api/v1/wishes/{wish['id']}")

    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "cancelled"
    [event] = await _history(app, "wish.cancelled")
    # Where it stood, for taking the withdrawal back.
    assert (event.actor, event.data) == ("user:anna", {"from": status.value})


@pytest.mark.parametrize(
    "status",
    [
        WishStatus.DOWNLOADING,
        WishStatus.IMPORTING,
        WishStatus.CONVERTING,
        WishStatus.NEEDS_ATTENTION,
        WishStatus.FULFILLED,
        WishStatus.FAILED,
        WishStatus.REJECTED,
    ],
)
async def test_a_request_is_not_withdrawn_once_something_is_downloaded(
    app: FastAPI, login: Login, status: WishStatus
) -> None:
    async with login("anna") as anna:
        wish = await _request(anna)
        await _set_status(app, wish["id"], status)
        assert (await anna.get(f"/api/v1/wishes/{wish['id']}")).json()["actions"] == []

        refused = await anna.delete(f"/api/v1/wishes/{wish['id']}")

    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["message"] == (
        "Diese Anfrage lässt sich nicht mehr zurückziehen"
    )


async def test_a_series_is_withdrawn_only_while_every_volume_waits(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    await _no_approval(client)
    async with login("anna") as anna:
        series = await _request(anna, edition_asin=None, series_asin=WOT_DE)
        first, second = (volume["id"] for volume in series["volumes"][:2])
        await _set_status(app, first, WishStatus.NOT_FOUND)
        assert (await anna.get(f"/api/v1/wishes/{series['id']}")).json()["actions"] == ["cancel"]
        await _set_status(app, second, WishStatus.DOWNLOADING)
        assert (await anna.get(f"/api/v1/wishes/{series['id']}")).json()["actions"] == []
        assert (await anna.delete(f"/api/v1/wishes/{series['id']}")).status_code == 409
        # A volume alone is withdrawn with its series only.
        assert (await anna.delete(f"/api/v1/wishes/{first}")).status_code == 409

        await _set_status(app, second, WishStatus.PENDING)
        withdrawn = await anna.delete(f"/api/v1/wishes/{series['id']}")
    assert withdrawn.status_code == 200, withdrawn.text
    [event] = await _history(app, "wish.cancelled")
    assert event.data["from"] == "pending"
    assert event.data["volumes_from"][str(first)] == "not_found"
    assert event.data["volumes_from"][str(second)] == "pending"


async def test_someone_elses_request_is_not_withdrawn(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _request(anna)
    async with login("bert") as bert:
        assert (await bert.delete(f"/api/v1/wishes/{wish['id']}")).status_code == 404
    # With ``view_requests`` bert sees the requests of everyone, but withdraws only his own.
    [row] = [user for user in (await client.get("/api/v1/users")).json() if user["login"] == "bert"]
    granted = await client.patch(
        f"/api/v1/users/{row['id']}", json={"permission_overrides": {"view_requests": True}}
    )
    assert granted.status_code == 200, granted.text
    async with login("bert") as bert:
        own = await _request(bert, edition_asin="B0STAND001")
        seen = await bert.get(f"/api/v1/wishes/{wish['id']}")
        listed = {
            entry["id"]: entry["actions"] for entry in (await bert.get("/api/v1/wishes")).json()
        }
        refused = await bert.delete(f"/api/v1/wishes/{wish['id']}")

    assert (seen.status_code, seen.json()["actions"]) == (200, [])
    assert listed == {wish["id"]: [], own["id"]: ["cancel"]}
    assert refused.status_code == 403
    assert refused.json()["detail"] == "Nur eigene Anfragen lassen sich zurückziehen"


# --- Restore ----------------------------------------------------------------------------


async def test_a_withdrawal_is_taken_back_right_after_it(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    await _no_approval(client)
    async with login("anna") as anna:
        wish = await _request(anna)
        await _set_status(app, wish["id"], WishStatus.NOT_FOUND)
        [first_search] = await _searches(app, wish["id"])
        async with app.state.session_factory() as session:
            job = await session.get_one(Job, first_search.id)
            job.status = JobStatus.SUCCEEDED
            await session.commit()
        assert (await anna.delete(f"/api/v1/wishes/{wish['id']}")).status_code == 200

        restored = await anna.post(f"/api/v1/wishes/{wish['id']}/restore")

        assert restored.status_code == 200, restored.text
        assert restored.json()["status"] == "pending"
        assert restored.json()["actions"] == ["cancel"]
    # Not found before: searched again.
    searches = await _searches(app, wish["id"])
    assert [job.status for job in searches] == [JobStatus.SUCCEEDED, JobStatus.QUEUED]
    [event] = await _history(app, "wish.restored")
    assert (event.actor, event.wish_id) == ("user:anna", wish["id"])


async def test_a_waiting_series_waits_again_after_taking_back_the_withdrawal(
    app: FastAPI, login: Login
) -> None:
    async with login("anna") as anna:
        series = await _request(anna, edition_asin=None, series_asin=WOT_DE)
        assert (await anna.delete(f"/api/v1/wishes/{series['id']}")).status_code == 200

        restored = (await anna.post(f"/api/v1/wishes/{series['id']}/restore")).json()

    assert restored["status"] == "awaiting_approval"
    assert restored["status_message"] == "Wartet auf Freigabe durch einen Admin"
    assert {volume["status"] for volume in restored["volumes"]} == {"awaiting_approval"}
    for volume in restored["volumes"]:
        # Waiting for approval: nothing is searched.
        assert await _searches(app, volume["id"]) == []


async def test_a_withdrawal_is_not_taken_back_late_or_by_others(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        late = await _request(anna)
        assert (await anna.delete(f"/api/v1/wishes/{late['id']}")).status_code == 200
        async with app.state.session_factory() as session:
            event = await session.scalar(
                select(HistoryEvent).where(HistoryEvent.event_type == "wish.cancelled")
            )
            assert event is not None
            event.occurred_at -= UNDO_WINDOW + timedelta(seconds=1)
            await session.commit()
        by_admin = await _request(anna, edition_asin="B0STAND001")
        assert (await client.delete(f"/api/v1/wishes/{by_admin['id']}")).status_code == 200
        still_open = await _request(anna, edition_asin="B0RAD00001")

        for wish in (late, by_admin, still_open):
            refused = await anna.post(f"/api/v1/wishes/{wish['id']}/restore")
            assert refused.status_code == 409, refused.text
            assert refused.json()["detail"]["message"] == TOO_LATE

        assert (await anna.delete(f"/api/v1/wishes/{still_open['id']}")).status_code == 200
    async with login("bert") as bert:
        assert (await bert.post(f"/api/v1/wishes/{still_open['id']}/restore")).status_code == 404
        # Meanwhile someone else asked for the book.
        await _request(bert, edition_asin="B0RAD00001")
    async with login("anna") as anna:
        refused = await anna.post(f"/api/v1/wishes/{still_open['id']}/restore")
    assert refused.status_code == 409
    assert refused.json()["detail"]["message"] == "Das ist inzwischen schon angefragt"


async def test_a_withdrawal_is_not_taken_back_once_the_book_is_in_the_library(
    app: FastAPI, login: Login
) -> None:
    async with login("anna") as anna:
        wish = await _request(anna)
        assert (await anna.delete(f"/api/v1/wishes/{wish['id']}")).status_code == 200
        async with app.state.session_factory() as session:
            edition = await session.scalar(select(Edition).where(Edition.asin == JAGD))
            assert edition is not None
            session.add(LibraryItem(book_id=edition.book_id, edition_id=edition.id, path="Rad/02"))
            await session.commit()

        refused = await anna.post(f"/api/v1/wishes/{wish['id']}/restore")

        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["message"] == "Das Hörbuch ist inzwischen in der Bibliothek"
        assert (await anna.get(f"/api/v1/wishes/{wish['id']}")).json()["status"] == "cancelled"


async def test_a_withdrawn_series_is_not_taken_back_once_it_is_asked_for_again(
    login: Login,
) -> None:
    """One open wish per series, also when the new one asks for other volumes."""
    async with login("anna") as anna:
        series = await _request(
            anna, edition_asin=None, series_asin=WOT_DE, skip_asins=["B0RAD00002", "B0RAD00003"]
        )
        assert [volume["book"]["asin"] for volume in series["volumes"]] == ["B0RAD00001"]
        assert (await anna.delete(f"/api/v1/wishes/{series['id']}")).status_code == 200
    async with login("bert") as bert:
        others = await _request(
            bert, edition_asin=None, series_asin=WOT_DE, skip_asins=["B0RAD00001"]
        )
        assert len(others["volumes"]) == 2

    async with login("anna") as anna:
        refused = await anna.post(f"/api/v1/wishes/{series['id']}/restore")

        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["message"] == "Das ist inzwischen schon angefragt"
        assert (await anna.get(f"/api/v1/wishes/{series['id']}")).json()["status"] == "cancelled"


async def test_taking_back_a_withdrawal_keeps_to_the_limits(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    """The withdrawal freed the room: what took it meanwhile wins, the limits stay."""
    await _no_approval(client, max_wishes_per_week=1, max_open_wishes=1)
    async with login("anna") as anna:
        fits = await _request(anna)
        assert (await anna.delete(f"/api/v1/wishes/{fits['id']}")).status_code == 200
        # Nothing took the room: it is the request's again.
        assert (await anna.post(f"/api/v1/wishes/{fits['id']}/restore")).status_code == 200
        assert (await anna.delete(f"/api/v1/wishes/{fits['id']}")).status_code == 200
        await _request(anna, edition_asin="B0STAND001")

        refused = await anna.post(f"/api/v1/wishes/{fits['id']}/restore")

        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["limit_reached"] is True
        assert refused.json()["detail"]["message"] == "Höchstens 1 offene Anfragen, du hast schon 1"
        assert (await anna.get(f"/api/v1/wishes/{fits['id']}")).json()["status"] == "cancelled"
        me = (await anna.get("/api/v1/users/me")).json()
    assert me["usage"] == {"open_wishes": 1, "wishes_this_week": 1}
    assert [event.wish_id for event in await _history(app, "wish.restored")] == [fits["id"]]


async def test_a_withdrawal_after_the_download_started_is_not_taken_back(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    """Whoever manages requests may cancel at any time, but "Rückgängig" only puts back what
    nothing was downloaded for yet: the download goes on otherwise."""
    downloading = await _request(client)
    await _set_status(app, downloading["id"], WishStatus.DOWNLOADING)
    # Handed to qBittorrent just before the withdrawal: the wish was still searching.
    handed_over = await _request(client, edition_asin="B0STAND001")
    await _set_status(app, handed_over["id"], WishStatus.SEARCHING)
    async with app.state.session_factory() as session:
        for wish in (downloading, handed_over):
            session.add(Download(wish_id=wish["id"], name="Die Jagd beginnt"))
        await session.commit()

    for wish in (downloading, handed_over):
        assert (await client.delete(f"/api/v1/wishes/{wish['id']}")).status_code == 200
        refused = await client.post(f"/api/v1/wishes/{wish['id']}/restore")

        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["message"] == TOO_LATE
        assert (await client.get(f"/api/v1/wishes/{wish['id']}")).json()["status"] == "cancelled"
        assert [job.status for job in await _searches(app, wish["id"])] == [JobStatus.QUEUED]
    assert await _history(app, "wish.restored") == []


async def test_the_new_routes_answer_for_unknown_requests(login: Login) -> None:
    async with login("anna") as anna:
        for path in ("/api/v1/wishes/999999/undo", "/api/v1/wishes/999999/restore"):
            response = await anna.post(path, json={})
            assert response.status_code == 404, response.text
            assert response.json()["detail"] == "Anfrage 999999 gibt es nicht"
        assert (await anna.post("/api/v1/wishes/mine/seen", json={})).status_code == 204
