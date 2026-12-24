"""Request portal over HTTP: what portal users may do, and how admins approve (UP-15)."""

import re
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.api.security import PUBLIC_API_PATHS
from audioarr.core.catalog import add_edition
from audioarr.core.history import record
from audioarr.core.upgrades import wish_upgrade
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Download,
    DownloadStage,
    HistoryEvent,
    Job,
    LibraryItem,
    Wish,
    WishStatus,
)
from audioarr.jobs.pipeline import SEARCH_WISH
from tests.auth.rights import USER_RIGHTS
from tests.fakes import STANDALONE, WOT_DE, FakeMetadata

from .conftest import Login

pytestmark = pytest.mark.usefixtures("metadata")


async def _queued_searches(app: FastAPI) -> list[Any]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH))
        return sorted(job.payload["wish_id"] for job in jobs)


async def test_role_follows_the_admin_groups(login: Login) -> None:
    async with login("anna") as anna:
        assert (await anna.get("/api/v1/auth/me")).json()["role"] == "user"
        status = (await anna.get("/api/v1/auth/status")).json()
        assert status["user"] == {
            "name": "anna",
            "method": "oidc",
            "role": "user",
            "area": "app",
            **USER_RIGHTS,
        }
    async with login("alex", groups=("admins",)) as alex:
        assert (await alex.get("/api/v1/auth/me")).json()["role"] == "admin"


async def test_without_admin_groups_everyone_is_admin(
    signed_in: httpx.AsyncClient, login: Login
) -> None:
    await signed_in.patch("/api/v1/auth/oidc", json={"admin_groups": []})

    async with login("anna") as anna:
        assert (await anna.get("/api/v1/auth/me")).json()["role"] == "admin"


async def test_role_changes_with_the_settings_without_a_new_login(
    signed_in: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna", groups=("family", "readers")) as anna:
        assert (await anna.get("/api/v1/auth/me")).json()["role"] == "user"

        await signed_in.patch("/api/v1/auth/oidc", json={"admin_groups": ["admins", "readers"]})
        assert (await anna.get("/api/v1/auth/me")).json()["role"] == "admin"

        await signed_in.patch("/api/v1/auth/oidc", json={"admin_groups": ["admins"]})
        assert (await anna.get("/api/v1/auth/me")).json()["role"] == "user"

        # Not allowed in any more: the session ends at once.
        await signed_in.patch("/api/v1/auth/oidc", json={"allowed_groups": ["audioarr"]})
        assert (await anna.get("/api/v1/auth/me")).status_code == 401


async def test_admin_group_members_may_always_log_in(
    signed_in: httpx.AsyncClient, login: Login
) -> None:
    await signed_in.patch("/api/v1/auth/oidc", json={"allowed_groups": ["audioarr"]})

    async with login("alex", groups=("admins",)) as alex:
        assert (await alex.get("/api/v1/auth/me")).json()["role"] == "admin"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/settings/general"),
        ("PATCH", "/api/v1/settings/portal"),
        ("GET", "/api/v1/auth/settings"),
        ("POST", "/api/v1/auth/api-key"),
        ("GET", "/api/v1/history"),
        ("GET", "/api/v1/imports"),
        ("GET", "/api/v1/downloads"),
        ("GET", "/api/v1/library/authors"),
        ("GET", "/api/v1/quality-profiles"),
        ("GET", "/api/v1/system/status"),
        ("GET", "/api/v1/system/setup-check"),
        ("POST", "/api/v1/system/setup-check"),
        ("GET", "/api/v1/books/1"),
        ("GET", "/api/v1/users"),
        ("PATCH", "/api/v1/users/1"),
        ("GET", "/api/v1/stats"),
        ("GET", "/api/v1/stats/listening"),
        ("GET", "/api/docs"),
        ("GET", "/api/openapi.json"),
    ],
)
async def test_portal_users_stay_out_of_admin_routes(login: Login, method: str, path: str) -> None:
    async with login("anna") as anna:
        response = await anna.request(method, path, json={} if method != "GET" else None)

    assert response.status_code == 403, response.text


async def test_only_the_portal_routes_are_open_to_users(app: FastAPI, login: Login) -> None:
    """Calls every route of the API as a portal user. Extend the list on purpose only."""
    open_routes = set()
    async with login("anna") as anna:
        for path, operations in app.openapi()["paths"].items():
            if path in PUBLIC_API_PATHS or not path.startswith("/api/"):
                continue
            url = re.sub(r"\{[^}]+\}", "999999", path)
            for method in operations:
                response = await anna.request(method.upper(), url, json={})
                if response.status_code != 403:
                    open_routes.add((method.upper(), path))

    assert open_routes == {
        ("GET", "/api/v1/auth/me"),
        ("GET", "/api/v1/catalog/search"),
        ("GET", "/api/v1/catalog/series-search"),
        ("GET", "/api/v1/catalog/series/{asin}"),
        # "Meintest du …?" for a search without hits.
        ("GET", "/api/v1/catalog/suggest"),
        ("GET", "/api/v1/wishes"),
        ("POST", "/api/v1/wishes"),
        ("GET", "/api/v1/wishes/mine"),
        # E-book requests: everyone who may request sees and withdraws their own.
        ("GET", "/api/v1/ebooks/config"),
        ("GET", "/api/v1/ebooks/mine"),
        # Upright covers for the e-books on the search page and the shelf.
        ("POST", "/api/v1/ebooks/covers"),
        ("POST", "/api/v1/ebooks"),
        ("DELETE", "/api/v1/ebooks/{request_id}"),
        # The badge of the own requests counts what arrived since the person last looked.
        ("POST", "/api/v1/wishes/mine/seen"),
        ("GET", "/api/v1/wishes/{wish_id}"),
        ("DELETE", "/api/v1/wishes/{wish_id}"),
        # Taking back an own request right after it, or an own withdrawal.
        ("POST", "/api/v1/wishes/{wish_id}/undo"),
        ("POST", "/api/v1/wishes/{wish_id}/restore"),
        ("GET", "/api/v1/users/me"),
        ("PATCH", "/api/v1/users/me"),
        # Gaps in the series of the library, shown in the request app too.
        ("GET", "/api/v1/gaps"),
        ("GET", "/api/v1/discover/rows"),
        ("GET", "/api/v1/discover/rows/{row}"),
        ("GET", "/api/v1/discover/narrator"),
        ("GET", "/api/v1/discover/books/{asin}"),
        # The sample of an edition, passed on from Audible.
        ("GET", "/api/v1/discover/books/{asin}/sample"),
        # The same book in the other language, for the request dialog.
        ("GET", "/api/v1/discover/books/{asin}/other-language"),
        # The films and series based on the book.
        ("GET", "/api/v1/discover/books/{asin}/adaptations"),
        ("GET", "/api/v1/discover/author"),
        ("GET", "/api/v1/discover/people"),
        ("GET", "/api/v1/discover/calendar"),
        ("GET", "/api/v1/discover/favorite-narrators"),
        ("POST", "/api/v1/discover/favorite-narrators"),
        ("DELETE", "/api/v1/discover/favorite-narrators"),
        # Own suggestions of the language model (UP-27).
        ("POST", "/api/v1/discover/ai-recommendations"),
        ("POST", "/api/v1/discover/ai-recommendations/dismissed"),
        ("DELETE", "/api/v1/discover/ai-recommendations/dismissed/{asin}"),
        # Own notifications and "notify me" (AP-192).
        ("GET", "/api/v1/me/notifications"),
        ("PUT", "/api/v1/me/notifications"),
        ("POST", "/api/v1/me/push-subscriptions"),
        ("POST", "/api/v1/me/push-subscriptions/remove"),
        ("DELETE", "/api/v1/me/push-subscriptions/{device_id}"),
        ("POST", "/api/v1/me/push-subscriptions/test"),
        # The own weekly summary, sent at once to try it out.
        ("POST", "/api/v1/me/notifications/summary"),
        # The recap "Seit deinem letzten Besuch" and "Nein, danke" to a new volume.
        ("GET", "/api/v1/me/recap"),
        ("POST", "/api/v1/me/recap/seen"),
        ("POST", "/api/v1/me/recap/offers/{book_id}/dismiss"),
        ("PUT", "/api/v1/wishes/{wish_id}/notify"),
        # Problem reports (AP-174); searching again needs manage_issues.
        ("GET", "/api/v1/reports"),
        ("POST", "/api/v1/reports"),
        ("GET", "/api/v1/reports/counts"),
        ("GET", "/api/v1/reports/{report_id}"),
        ("POST", "/api/v1/reports/{report_id}/messages"),
        ("POST", "/api/v1/reports/{report_id}/resolve"),
        ("POST", "/api/v1/reports/{report_id}/reopen"),
        # Own watchlist and followed series (AP-182).
        ("GET", "/api/v1/watchlist"),
        ("POST", "/api/v1/watchlist"),
        ("GET", "/api/v1/watchlist/keys"),
        ("DELETE", "/api/v1/watchlist/{item_id}"),
        ("GET", "/api/v1/watchlist/series"),
        ("POST", "/api/v1/watchlist/series"),
        ("DELETE", "/api/v1/watchlist/series/{follow_id}"),
        # Unlock a book of the library for the own account in Audiobookshelf.
        ("POST", "/api/v1/unlocks"),
        # Questions about the own requests: list, answer, change, take back.
        ("GET", "/api/v1/questions"),
        ("GET", "/api/v1/questions/{question_id}"),
        ("POST", "/api/v1/questions/{question_id}/answer"),
        ("PUT", "/api/v1/questions/{question_id}/answer"),
        ("DELETE", "/api/v1/questions/{question_id}/answer"),
    }


async def test_portal_wish_waits_for_approval(app: FastAPI, login: Login) -> None:
    async with login("anna") as anna:
        hits = (await anna.get("/api/v1/catalog/search", params={"q": "Jagd"})).json()
        assert hits and hits[0]["wish"] is None
        response = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})

        assert response.status_code == 201, response.text
        wish = response.json()
        assert wish["status"] == "awaiting_approval"
        assert wish["status_message"] == "Wartet auf Freigabe durch einen Admin"
        assert wish["requested_by"] == "anna"
        assert wish["actions"] == ["cancel"]
        assert await _queued_searches(app) == []

        # Others see the book as wished.
        hits = (await anna.get("/api/v1/catalog/search", params={"q": "Jagd"})).json()
        jagd = next(hit for hit in hits if hit["asin"] == "B0RAD00002")
        assert jagd["wish"] == {
            "id": wish["id"],
            "status": "awaiting_approval",
            "mine": True,
            "asks_you": False,
        }


async def _shown_wishes(browser: httpx.AsyncClient) -> dict[str, Any]:
    """The open wish the search hits and the book pages show, by ASIN (book pages as
    ``page:ASIN``), and that of the series in the series search."""
    shown: dict[str, Any] = {}
    for q in ("Einzelband", "Jagd"):
        for hit in (await browser.get("/api/v1/catalog/search", params={"q": q})).json():
            shown[hit["asin"]] = hit["wish"]
    for asin in ("B0STAND001", "B0RAD00002"):
        page = await browser.get(f"/api/v1/discover/books/{asin}")
        assert page.status_code == 200, page.text
        shown[f"page:{asin}"] = page.json()["book"]["wish"]
    series = await browser.get("/api/v1/catalog/series-search", params={"q": "Rad der Zeit"})
    shown["series"] = series.json()[0]["wish"]
    return shown


async def test_own_requests_are_marked_as_mine(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        book = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})).json()
        series = (await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
        own = await _shown_wishes(anna)
    async with login("bert") as bert:
        others = await _shown_wishes(bert)
    admin = await _shown_wishes(client)

    volume = next(v for v in series["volumes"] if v["book"]["title"] == "Die Jagd beginnt")
    expected = {
        "B0STAND001": book["id"],
        "page:B0STAND001": book["id"],
        # The volume of anna's series is hers, in each of its editions.
        "B0RAD00002": volume["id"],
        "B0RAD0002K": volume["id"],
        "page:B0RAD00002": volume["id"],
        "series": series["id"],
    }
    for key, wish_id in expected.items():
        assert own[key] == {
            "id": wish_id,
            "status": "awaiting_approval",
            "mine": True,
            "asks_you": False,
        }, key
        # The others see that it was asked for, not by whom.
        assert others[key] == {
            "id": wish_id,
            "status": "awaiting_approval",
            "mine": False,
            "asks_you": False,
        }, key
        assert admin[key] == others[key], key


async def test_a_request_names_the_edition_for_its_book_page(
    client: httpx.AsyncClient, login: Login
) -> None:
    # Both editions of volume 2 are known: the unabridged one is the better.
    earlier = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    await client.delete(f"/api/v1/wishes/{earlier['id']}")
    async with login("anna") as anna:
        any_edition = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD0002K"})
        assert any_edition.json()["book"]["asin"] == "B0RAD00002"
        await anna.delete(f"/api/v1/wishes/{any_edition.json()['id']}")
        # Only this edition: its page is the one to show.
        pinned = await anna.post(
            "/api/v1/wishes", json={"edition_asin": "B0RAD0002K", "pin_edition": True}
        )
        assert pinned.json()["book"]["asin"] == "B0RAD0002K"

        series = (await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
    assert series["book"] is None
    assert {volume["book"]["asin"] for volume in series["volumes"]} == {
        "B0RAD00001",
        "B0RAD00003",
    }


async def test_admin_approves_and_the_search_starts(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish_id = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()[
            "id"
        ]
        assert (await anna.post(f"/api/v1/wishes/{wish_id}/approve")).status_code == 403

        waiting = (
            await client.get("/api/v1/wishes", params={"status": "awaiting_approval"})
        ).json()
        assert [wish["id"] for wish in waiting] == [wish_id]
        assert waiting[0]["actions"] == ["approve", "reject", "cancel"]

        approved = await client.post(f"/api/v1/wishes/{wish_id}/approve")
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "pending"
        assert await _queued_searches(app) == [wish_id]

        mine = (await anna.get(f"/api/v1/wishes/{wish_id}")).json()
        assert mine["status"] == "pending"
        # Until something is downloaded the person who asked can still withdraw it.
        assert mine["actions"] == ["cancel"]

    again = await client.post(f"/api/v1/wishes/{wish_id}/approve")
    assert again.status_code == 409
    async with app.state.session_factory() as session:
        query = select(HistoryEvent).where(HistoryEvent.wish_id == wish_id)
        events = list(await session.scalars(query.order_by(HistoryEvent.id)))
    assert [event.event_type for event in events] == ["wish.created", "wish.approved"]
    assert events[0].actor == "user:anna"
    assert events[1].actor == "user:api"


async def test_admin_rejects_with_a_reason(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wish_id = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()[
            "id"
        ]
        rejected = await client.post(
            f"/api/v1/wishes/{wish_id}/reject", json={"reason": "  Haben wir als Hörspiel  "}
        )
        assert rejected.status_code == 200, rejected.text

        mine = (await anna.get(f"/api/v1/wishes/{wish_id}")).json()
        assert mine["status"] == "rejected"
        assert mine["status_message"] == "Abgelehnt: Haben wir als Hörspiel"
        assert mine["actions"] == []
        # Rejected is closed: the book can be wished again.
        again = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        assert again.status_code == 201
    assert await _queued_searches(app) == []


async def test_reject_without_a_reason(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        wish_id = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()[
            "id"
        ]

    rejected = await client.post(f"/api/v1/wishes/{wish_id}/reject")

    assert rejected.json()["status_message"] == "Abgelehnt"


async def test_series_wish_is_approved_as_a_whole(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        series = (await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
    volumes = [volume["id"] for volume in series["volumes"]]
    assert series["status"] == "awaiting_approval"
    assert {volume["status"] for volume in series["volumes"]} == {"awaiting_approval"}

    volume = await client.post(f"/api/v1/wishes/{volumes[0]}/approve")
    assert volume.status_code == 409
    assert volume.json()["detail"]["wish_id"] == series["id"]

    approved = (await client.post(f"/api/v1/wishes/{series['id']}/approve")).json()
    assert approved["status"] == "pending"
    assert {volume["status"] for volume in approved["volumes"]} == {"pending"}
    assert await _queued_searches(app) == sorted(volumes)


async def test_series_wish_rejected_as_a_whole(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        series = (await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
        # Her own volumes open as well, but cannot be withdrawn one by one.
        volume = (await anna.get(f"/api/v1/wishes/{series['volumes'][0]['id']}")).json()
        assert volume["status"] == "awaiting_approval"
        assert volume["actions"] == []

    rejected = (await client.post(f"/api/v1/wishes/{series['id']}/reject")).json()

    assert rejected["status"] == "rejected"
    assert {volume["status"] for volume in rejected["volumes"]} == {"rejected"}


async def test_a_request_asked_for_before_says_so_in_portal_words(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        assert (await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})).status_code == 201
        again = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})
        volume = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
    assert again.status_code == 409
    assert again.json()["detail"]["message"] == "Die Serie „Das Rad der Zeit“ ist schon angefragt"
    assert volume.json()["detail"]["message"] == "„Die Jagd beginnt“ ist schon angefragt"
    # The admin area keeps its words.
    admin = await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})
    assert admin.json()["detail"]["message"] == "Die Serie „Das Rad der Zeit“ ist schon gewünscht"


async def test_users_see_only_their_own_wishes(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        own = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    admin_wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})).json()
    assert admin_wish["status"] == "pending"

    async with login("bert") as bert:
        assert (await bert.get("/api/v1/wishes")).json() == []
        assert (await bert.get(f"/api/v1/wishes/{own['id']}")).status_code == 404
        assert (await bert.delete(f"/api/v1/wishes/{own['id']}")).status_code == 404
        # Already wished by someone else: a conflict, without saying by whom.
        taken = await bert.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        assert taken.status_code == 409
        assert "anna" not in taken.text
        # In the words of the request portal.
        assert taken.json()["detail"]["message"] == "„Die Jagd beginnt“ ist schon angefragt"

    async with login("anna") as anna:
        assert [wish["id"] for wish in (await anna.get("/api/v1/wishes")).json()] == [own["id"]]
        # Searching by text stays within the own wishes; the counts are not for users.
        assert (await anna.get("/api/v1/wishes", params={"q": "einzelband"})).json() == []
        assert (await anna.get("/api/v1/wishes/counts")).status_code == 403

    everyone = (await client.get("/api/v1/wishes")).json()
    assert [wish["id"] for wish in everyone] == [admin_wish["id"], own["id"]]
    annas = (await client.get("/api/v1/wishes", params={"requested_by": "anna"})).json()
    assert [wish["id"] for wish in annas] == [own["id"]]


async def test_the_request_app_counts_the_own_open_wishes(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        assert (await anna.get("/api/v1/wishes/mine")).json() == {
            "open": 0,
            "fresh": 0,
            "questions": 0,
        }
        book = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})).json()
        series = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})
        assert series.status_code == 201, series.text
        # A series counts once, however many volumes it has.
        assert len(series.json()["volumes"]) > 1
        assert (await anna.get("/api/v1/wishes/mine")).json()["open"] == 2

        assert (await anna.delete(f"/api/v1/wishes/{book['id']}")).status_code == 200
        assert (await anna.get("/api/v1/wishes/mine")).json()["open"] == 1

    async with login("bert") as bert:
        assert (await bert.get("/api/v1/wishes/mine")).json()["open"] == 0
    # Admins see every wish in the list, but count only their own here.
    assert len((await client.get("/api/v1/wishes")).json()) == 2
    assert (await client.get("/api/v1/wishes/mine")).json()["open"] == 0


async def _arrived(
    app: FastAPI,
    wish_id: int,
    event_type: str = "import.completed",
    *,
    ago: int = 0,
    fulfilled: bool = True,
) -> None:
    """The book of the wish arrived ``ago`` minutes ago. ``fulfilled=False``: and the wish
    is open again, as after "Ja, jetzt hören" taken back."""
    async with app.state.session_factory() as session:
        event = record(session, event_type, "Angekommen", wish_id=wish_id)
        event.occurred_at = utcnow() - timedelta(minutes=ago)
        if fulfilled:
            wish = await session.get_one(Wish, wish_id)
            wish.status = WishStatus.FULFILLED
        await session.commit()


async def test_the_badge_counts_what_arrived_since_the_last_look(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("bert") as bert:
        others = (await bert.post("/api/v1/wishes", json={"edition_asin": "B0RAD00003"})).json()
    async with login("anna") as anna:
        book = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})).json()
        series = (await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
        first, second = (volume["id"] for volume in series["volumes"][:2])
        await _arrived(app, book["id"], ago=5)
        # Never looked: everything that arrived is new.
        assert (await anna.get("/api/v1/wishes/mine")).json()["fresh"] == 1

        assert (await anna.post("/api/v1/wishes/mine/seen")).status_code == 204
        assert (await anna.get("/api/v1/wishes/mine")).json()["fresh"] == 0

        await _arrived(app, first)
        await _arrived(app, second, "wish.found_in_library")
        await _arrived(app, others["id"])
        # Two volumes, one series; bert's book is his.
        assert (await anna.get("/api/v1/wishes/mine")).json() == {
            "open": 1,
            "fresh": 1,
            "questions": 0,
        }
        assert (await anna.post("/api/v1/wishes/mine/seen")).status_code == 204
        assert (await anna.get("/api/v1/wishes/mine")).json()["fresh"] == 0
        # Found in the library and taken back: nothing arrived.
        eye = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0EYE00001"})).json()
        await _arrived(app, eye["id"], "wish.found_in_library", fulfilled=False)
        assert (await anna.get("/api/v1/wishes/mine")).json()["fresh"] == 0
    async with login("bert") as bert:
        assert (await bert.get("/api/v1/wishes/mine")).json()["fresh"] == 1
    # The API key has no requests of its own to look at.
    refused = await client.post("/api/v1/wishes/mine/seen")
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Das gibt es nur für angemeldete Personen"


async def test_the_badge_leaves_out_upgrades(app: FastAPI, login: Login) -> None:
    """A better release of a book that is in the library already is no news, as in the
    weekly summary."""
    async with login("anna") as anna:
        book = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    async with app.state.session_factory() as session:
        edition = await add_edition(session, STANDALONE)
        owned = await session.get_one(Book, edition.book_id)
        session.add(LibraryItem(book_id=owned.id, edition_id=edition.id, path="Ein Einzelband"))
        await session.flush()
        upgrade = await wish_upgrade(session, owned, requested_by="anna", check_quality=False)
        await session.commit()
        upgrade_id = upgrade.id
    await _arrived(app, book["id"])
    await _arrived(app, upgrade_id)

    async with login("anna") as anna:
        assert (await anna.get("/api/v1/wishes/mine")).json()["fresh"] == 1


async def test_user_withdraws_a_waiting_wish(login: Login) -> None:
    async with login("anna") as anna:
        wish_id = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()[
            "id"
        ]
        withdrawn = await anna.delete(f"/api/v1/wishes/{wish_id}")

    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "cancelled"


async def test_users_cannot_choose_a_quality_profile(login: Login) -> None:
    async with login("anna") as anna:
        response = await anna.post(
            "/api/v1/wishes", json={"edition_asin": "B0RAD00002", "quality_profile_id": 1}
        )

    assert response.status_code == 403


async def test_users_cannot_monitor_a_series(login: Login) -> None:
    async with login("anna") as anna:
        response = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE, "monitor": True})

    assert response.status_code == 403


async def test_users_cannot_wish_upgrades(login: Login) -> None:
    async with login("anna") as anna:
        response = await anna.post("/api/v1/wishes", json={"book_id": 1, "upgrade": True})

    assert response.status_code == 403


async def test_without_approval_portal_wishes_start_at_once(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    switched = await client.patch("/api/v1/settings/portal", json={"require_approval": False})
    assert switched.status_code == 200, switched.text

    async with login("anna") as anna:
        wish = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()

    assert wish["status"] == "pending"
    # Withdrawing it is possible until something is downloaded.
    assert wish["actions"] == ["cancel"]
    assert await _queued_searches(app) == [wish["id"]]


async def test_api_key_and_admin_wishes_do_not_wait(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    async with login("alex", groups=("admins",)) as alex:
        wish = (await alex.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()

    assert wish["status"] == "pending"
    assert wish["actions"] == ["search", "cancel"]
    assert await _queued_searches(app) == [wish["id"]]


async def test_portal_users_see_the_stage_but_no_release(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    """AP-190: stage, percent and remaining time, but no release name in the status."""
    await app.state.settings_store.update(
        "audiobookshelf", {"url": "http://abs:13378", "public_url": "https://abs.example.org"}
    )
    async with login("anna") as anna:
        wish_id = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()[
            "id"
        ]
        waiting = (await anna.get(f"/api/v1/wishes/{wish_id}")).json()
        assert waiting["progress"]["stage"] == "awaiting_approval"

        async with app.state.session_factory() as session:
            wish = await session.get_one(Wish, wish_id)
            wish.status = WishStatus.DOWNLOADING
            wish.status_message = "Lädt (42 %): Robert Jordan - Die Jagd beginnt [MAM]"
            session.add(
                Download(
                    wish_id=wish_id,
                    name="Robert Jordan - Die Jagd beginnt [MAM]",
                    stage=DownloadStage.DOWNLOADING,
                    progress=0.42,
                    eta_seconds=90,
                    progress_changed_at=utcnow(),
                )
            )
            await session.commit()

        mine = (await anna.get(f"/api/v1/wishes/{wish_id}")).json()
        assert mine["status_message"] is None
        assert mine["progress"] == {
            "stage": "downloading",
            "hint": None,
            "percent": 42,
            "eta_seconds": 90,
            "next_search_at": None,
            "release_date": None,
            "library_url": None,
            "volumes": None,
        }
        listed = (await anna.get("/api/v1/wishes")).json()
        assert listed[0]["progress"]["percent"] == 42
        # Admins keep the full message.
        admin_view = (await client.get(f"/api/v1/wishes/{wish_id}")).json()
        assert "[MAM]" in admin_view["status_message"]

        async with app.state.session_factory() as session:
            wish = await session.get_one(Wish, wish_id)
            wish.status = WishStatus.FULFILLED
            session.add(LibraryItem(book_id=wish.book_id, path="x", abs_item_id="li-jagd"))
            await session.commit()

        done = (await anna.get(f"/api/v1/wishes/{wish_id}")).json()
        assert done["progress"]["stage"] == "available"
        assert done["progress"]["library_url"] == (
            "https://abs.example.org/audiobookshelf/item/li-jagd"
        )
        hits = (await anna.get("/api/v1/catalog/search", params={"q": "Jagd"})).json()
        jagd = next(hit for hit in hits if hit["asin"] == "B0RAD00002")
        assert jagd["owned"] is True
        assert jagd["library_url"] == "https://abs.example.org/audiobookshelf/item/li-jagd"
