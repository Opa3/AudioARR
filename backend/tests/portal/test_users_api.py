"""Users of the request portal: recorded at login, limits per user (AP-153)."""

from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from audioarr.db.base import utcnow
from audioarr.db.models import Wish
from tests.fakes import WOT_DE

from .conftest import Login

pytestmark = pytest.mark.usefixtures("metadata")


async def _user(client: httpx.AsyncClient, login: str) -> dict[str, Any]:
    users = (await client.get("/api/v1/users")).json()
    return next(user for user in users if user["login"] == login)


async def test_login_records_the_user(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna"):
        pass
    async with login("alex", groups=("admins",)):
        pass

    users = (await client.get("/api/v1/users")).json()
    by_login = {user["login"]: user for user in users}
    assert by_login["anna"]["email"] == "anna@example.test"
    assert by_login["anna"]["role"] == "user"
    assert by_login["anna"]["last_login_at"] is not None
    assert by_login["anna"]["limits"] == {"max_open_wishes": 20, "max_wishes_per_week": 10}
    assert by_login["alex"]["role"] == "admin"
    assert by_login["alex"]["limits"] == {"max_open_wishes": None, "max_wishes_per_week": None}


async def test_me_shows_limits_and_usage(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})
        me = (await anna.get("/api/v1/users/me")).json()

    assert me == {
        "login": "anna",
        "role": "user",
        "role_id": "user",
        "role_name": "Nutzer",
        "permissions": ["request", "request_series", "report_issues"],
        "display_name": None,
        "picture_url": None,
        "email": "anna@example.test",
        "default_language": "de",
        "own_language": None,
        "fallback_language": None,
        "own_fallback_language": None,
        "requires_approval": True,
        "limits": {"max_open_wishes": 20, "max_wishes_per_week": 10},
        # A series wish counts once per volume.
        "usage": {"open_wishes": 3, "wishes_this_week": 3},
        # The week leaves the least room: 10 - 3 (the open requests: 20 - 3).
        "quota": {"remaining": 7, "limited_by": "week", "next_free_at": None},
        "abs_username": None,
        # Nothing chosen and nothing seen yet.
        "theme": None,
        "palette": None,
        "locale": None,
        "portal_view": None,
        "seen": [],
    }


async def test_the_quota_names_the_limit_that_leaves_the_least_room(
    client: httpx.AsyncClient, login: Login
) -> None:
    await client.patch(
        "/api/v1/settings/portal", json={"max_open_wishes": 2, "max_wishes_per_week": 2}
    )
    async with login("anna") as anna:
        # Both leave the same room: the open requests, which only a finished one frees.
        assert (await anna.get("/api/v1/users/me")).json()["quota"] == {
            "remaining": 2,
            "limited_by": "open",
            "next_free_at": None,
        }
        wish = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
        assert (await anna.get("/api/v1/users/me")).json()["quota"]["remaining"] == 1

        await client.patch("/api/v1/settings/portal", json={"max_open_wishes": 5})
        assert (await anna.get("/api/v1/users/me")).json()["quota"] == {
            "remaining": 1,
            "limited_by": "week",
            "next_free_at": None,
        }

        await client.patch("/api/v1/settings/portal", json={"max_wishes_per_week": 1})
        quota = (await anna.get("/api/v1/users/me")).json()["quota"]
    # No room left in the week: it comes back when the request leaves the 7 days.
    assert (quota["remaining"], quota["limited_by"]) == (0, "week")
    assert datetime.fromisoformat(quota["next_free_at"]) == (
        datetime.fromisoformat(wish["created_at"]) + timedelta(days=7)
    )
    # Admins have no limits.
    assert (await client.get("/api/v1/users/me")).json()["quota"] == {
        "remaining": None,
        "limited_by": None,
        "next_free_at": None,
    }


async def test_room_in_the_week_comes_back_when_enough_requests_left_it(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        asins = ("B0RAD00001", "B0RAD00002", "B0STAND001")
        wishes = [
            (await anna.post("/api/v1/wishes", json={"edition_asin": asin})).json()
            for asin in asins
        ]
        now = utcnow()
        async with app.state.session_factory() as session:
            for days, wish in zip((3, 2, 1), wishes, strict=True):
                row = await session.get_one(Wish, wish["id"])
                row.created_at = now - timedelta(days=days)
            await session.commit()
        # A rejected request does not count in the week.
        rejected = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00003"})).json()
        await client.post(f"/api/v1/wishes/{rejected['id']}/reject")
        # Lowered below what anna already asked for: 3 requests, room for 1.
        await client.patch("/api/v1/settings/portal", json={"max_wishes_per_week": 1})

        quota = (await anna.get("/api/v1/users/me")).json()["quota"]

    assert (quota["remaining"], quota["limited_by"]) == (0, "week")
    # Two leave the 7 days and leave room for none; the third makes room for one.
    assert datetime.fromisoformat(quota["next_free_at"]) == now - timedelta(days=1) + timedelta(
        days=7
    )


async def test_limit_per_week_refuses_more_wishes(client: httpx.AsyncClient, login: Login) -> None:
    await client.patch("/api/v1/settings/portal", json={"max_wishes_per_week": 1})

    async with login("anna") as anna:
        first = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        second = await anna.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})

        assert first.status_code == 201
        assert second.status_code == 409
        assert second.json()["detail"]["limit_reached"] is True
        assert "Höchstens 1 Anfragen in 7 Tagen" in second.json()["detail"]["message"]

        # A rejected wish does not count.
        await client.post(f"/api/v1/wishes/{first.json()['id']}/reject")
        third = await anna.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})
        assert third.status_code == 201


async def test_series_beyond_the_open_limit_creates_nothing(
    client: httpx.AsyncClient, login: Login
) -> None:
    await client.patch("/api/v1/settings/portal", json={"max_open_wishes": 2})

    async with login("anna") as anna:
        refused = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})
        assert refused.status_code == 409
        assert refused.json()["detail"]["message"] == (
            "Höchstens 2 offene Anfragen, du hast schon 0 und diese Serie bräuchte 3 weitere"
        )
        assert (await anna.get("/api/v1/wishes")).json() == []
        # The book alone fits.
        single = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        assert single.status_code == 201


async def test_own_limits_override_the_defaults(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna"):
        pass
    anna_id = (await _user(client, "anna"))["id"]

    changed = await client.patch(
        f"/api/v1/users/{anna_id}",
        json={"max_wishes_per_week": 50, "default_language": "en", "skip_approval": True},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["limits"] == {"max_open_wishes": 20, "max_wishes_per_week": 50}

    async with login("anna") as anna:
        me = (await anna.get("/api/v1/users/me")).json()
        assert me["default_language"] == "en"
        assert me["requires_approval"] is False
        wish = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
        assert wish["status"] == "pending"

    reset = await client.patch(f"/api/v1/users/{anna_id}", json={"max_wishes_per_week": None})
    assert reset.json()["max_wishes_per_week"] is None
    assert reset.json()["limits"]["max_wishes_per_week"] == 10
    assert reset.json()["skip_approval"] is True


async def test_own_languages_are_set_by_oneself(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        # English if need be, though in general wishes stay with their book.
        changed = await anna.patch("/api/v1/users/me", json={"fallback_language": "en"})
        assert changed.status_code == 200, changed.text
        me = changed.json()
        assert (me["default_language"], me["own_language"]) == ("de", None)
        assert (me["fallback_language"], me["own_fallback_language"]) == ("en", "en")

        # English first now: what was the fallback language swaps places with it.
        await anna.patch("/api/v1/users/me", json={"default_language": "en"})
        me = (await anna.get("/api/v1/users/me")).json()
        assert (me["default_language"], me["fallback_language"]) == ("en", "de")
        assert me["own_fallback_language"] == "de"
        # ... and back, by handing the preferred language back to the general setting.
        me = (await anna.patch("/api/v1/users/me", json={"default_language": None})).json()
        assert (me["default_language"], me["fallback_language"]) == ("de", "en")

        # Both sent: taken as they are. The same language twice counts as no fallback.
        both = {"default_language": "en", "fallback_language": "en"}
        me = (await anna.patch("/api/v1/users/me", json=both)).json()
        assert (me["default_language"], me["fallback_language"]) == ("en", None)
        assert me["own_fallback_language"] == "en"

        unknown = await anna.patch("/api/v1/users/me", json={"fallback_language": "fr"})
        assert unknown.status_code == 422

    assert (await _user(client, "anna"))["fallback_language"] == "en"


async def test_the_general_fallback_language_applies_until_one_chooses(
    client: httpx.AsyncClient, login: Login
) -> None:
    await client.patch("/api/v1/settings/general", json={"fallback_language": "en"})

    async with login("anna") as anna:
        me = (await anna.get("/api/v1/users/me")).json()
        assert (me["fallback_language"], me["own_fallback_language"]) == ("en", None)

        # "none" is a choice of its own: never, whatever applies in general.
        me = (await anna.patch("/api/v1/users/me", json={"fallback_language": "none"})).json()
        assert (me["fallback_language"], me["own_fallback_language"]) == (None, "none")

        # null hands it back to the general setting.
        me = (await anna.patch("/api/v1/users/me", json={"fallback_language": None})).json()
        assert (me["fallback_language"], me["own_fallback_language"]) == ("en", None)

        # English preferred, nothing chosen for the fallback: the general "then English" is
        # not turned into "then German" for her.
        me = (await anna.patch("/api/v1/users/me", json={"default_language": "en"})).json()
        assert (me["default_language"], me["fallback_language"]) == ("en", None)
        assert me["own_fallback_language"] is None


async def test_the_look_the_app_language_and_the_seen_introduction_stay_at_the_account(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        me = (await anna.get("/api/v1/users/me")).json()
        assert (me["theme"], me["locale"], me["seen"]) == (None, None, [])

        me = (
            await anna.patch(
                "/api/v1/users/me",
                json={"theme": "light", "locale": "en", "seen": ["tip_news", "intro"]},
            )
        ).json()
        assert (me["theme"], me["locale"]) == ("light", "en")
        # In the order of the introduction, whichever way they came.
        assert me["seen"] == ["intro", "tip_news"]

        # Only what is sent changes; seen parts are added, never taken away.
        me = (await anna.patch("/api/v1/users/me", json={"seen": ["tip_ask", "intro"]})).json()
        assert (me["theme"], me["locale"]) == ("light", "en")
        assert me["seen"] == ["intro", "tip_news", "tip_ask"]
        me = (await anna.patch("/api/v1/users/me", json={"seen": []})).json()
        assert me["seen"] == ["intro", "tip_news", "tip_ask"]

        # null forgets a choice.
        me = (await anna.patch("/api/v1/users/me", json={"theme": None})).json()
        assert (me["theme"], me["locale"]) == (None, "en")

        for body in (
            {"theme": "pink"},
            {"palette": "neon"},
            {"locale": "fr"},
            {"seen": ["everything"]},
        ):
            assert (await anna.patch("/api/v1/users/me", json=body)).status_code == 422

    # It is the account's, not the session's: a new login finds it all.
    async with login("anna") as anna:
        me = (await anna.get("/api/v1/users/me")).json()
        assert (me["theme"], me["locale"]) == (None, "en")
        assert me["seen"] == ["intro", "tip_news", "tip_ask"]
    # And it is each person's own.
    async with login("ben") as ben:
        assert (await ben.get("/api/v1/users/me")).json()["seen"] == []


async def test_an_admin_sets_the_fallback_language_of_someone(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna"):
        pass
    anna_id = (await _user(client, "anna"))["id"]

    changed = await client.patch(f"/api/v1/users/{anna_id}", json={"fallback_language": "en"})

    assert changed.status_code == 200, changed.text
    assert changed.json()["fallback_language"] == "en"
    async with login("anna") as anna:
        assert (await anna.get("/api/v1/users/me")).json()["fallback_language"] == "en"
    reset = await client.patch(f"/api/v1/users/{anna_id}", json={"fallback_language": None})
    assert reset.json()["fallback_language"] is None


async def test_no_limit_when_empty(client: httpx.AsyncClient, login: Login) -> None:
    await client.patch(
        "/api/v1/settings/portal", json={"max_open_wishes": None, "max_wishes_per_week": None}
    )

    async with login("anna") as anna:
        me = (await anna.get("/api/v1/users/me")).json()

    assert me["limits"] == {"max_open_wishes": None, "max_wishes_per_week": None}


async def test_unknown_user_and_invalid_limit(client: httpx.AsyncClient, login: Login) -> None:
    assert (await client.patch("/api/v1/users/999", json={})).status_code == 404
    async with login("anna"):
        pass
    anna_id = (await _user(client, "anna"))["id"]

    invalid = await client.patch(f"/api/v1/users/{anna_id}", json={"max_open_wishes": 0})

    assert invalid.status_code == 422


async def test_the_colour_theme_stays_at_the_account(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        assert (await anna.get("/api/v1/users/me")).json()["palette"] is None

        me = (await anna.patch("/api/v1/users/me", json={"palette": "espresso"})).json()
        assert me["palette"] == "espresso"
        # Light or dark is its own choice, and each leaves the other as it was.
        me = (await anna.patch("/api/v1/users/me", json={"theme": "dark"})).json()
        assert (me["theme"], me["palette"]) == ("dark", "espresso")
        me = (await anna.patch("/api/v1/users/me", json={"palette": "wald"})).json()
        assert (me["theme"], me["palette"]) == ("dark", "wald")

        # Every theme of the app is known; null forgets the choice.
        for palette in ("graphit", "hermes", "nous", "midnight", "ember", "rose"):
            me = (await anna.patch("/api/v1/users/me", json={"palette": palette})).json()
            assert me["palette"] == palette
        me = (await anna.patch("/api/v1/users/me", json={"palette": None})).json()
        assert (me["theme"], me["palette"]) == ("dark", None)

        await anna.patch("/api/v1/users/me", json={"palette": "rose"})
    # It is the account's: a new login finds it, and the other person has their own.
    async with login("anna") as anna:
        assert (await anna.get("/api/v1/users/me")).json()["palette"] == "rose"
    async with login("ben") as ben:
        assert (await ben.get("/api/v1/users/me")).json()["palette"] is None


async def test_who_someone_is_in_the_chat_of_the_agent(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna"), login("bert"):
        pass
    anna, bert = await _user(client, "anna"), await _user(client, "bert")
    assert (anna["chat_name"], anna["hermes_access"]) == (None, "none")

    saved = await client.patch(
        f"/api/v1/users/{anna['id']}",
        json={"chat_name": " @Anna:example.org ", "hermes_access": "request"},
    )
    taken = await client.patch(
        f"/api/v1/users/{bert['id']}", json={"chat_name": "@anna:example.org"}
    )

    assert saved.status_code == 200, saved.text
    assert (saved.json()["chat_name"], saved.json()["hermes_access"]) == (
        "@anna:example.org",
        "request",
    )
    assert taken.status_code == 409
    assert "anna" in taken.json()["detail"]
    # Other changes leave it alone, and empty takes it away.
    await client.patch(f"/api/v1/users/{anna['id']}", json={"max_open_wishes": 3})
    assert (await _user(client, "anna"))["chat_name"] == "@anna:example.org"
    gone = await client.patch(
        f"/api/v1/users/{anna['id']}", json={"chat_name": "  ", "hermes_access": None}
    )
    assert (gone.json()["chat_name"], gone.json()["hermes_access"]) == (None, "none")


async def test_only_admins_decide_who_may_do_everything_through_the_agent(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna"), login("bert"):
        pass
    anna, bert = await _user(client, "anna"), await _user(client, "bert")
    await client.patch(
        f"/api/v1/users/{anna['id']}", json={"permission_overrides": {"manage_users": True}}
    )
    await client.patch(
        f"/api/v1/users/{bert['id']}",
        json={"chat_name": "@bert:example.org", "hermes_access": "admin"},
    )

    async with login("anna") as manager:
        own = f"/api/v1/users/{anna['id']}"
        others = f"/api/v1/users/{bert['id']}"
        everything = await manager.patch(own, json={"hermes_access": "admin"})
        renamed = await manager.patch(others, json={"chat_name": "@anna:example.org"})
        demoted = await manager.patch(others, json={"hermes_access": "none"})
        requests = await manager.patch(
            own, json={"chat_name": "@anna:example.org", "hermes_access": "request"}
        )

    assert [everything.status_code, renamed.status_code, demoted.status_code] == [403, 403, 403]
    assert requests.status_code == 200, requests.text
    assert (await _user(client, "bert"))["hermes_access"] == "admin"
