"""Watchlist with a wish on the release day, and following a series (AP-182)."""

from datetime import timedelta
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    BookUnlock,
    Edition,
    HistoryEvent,
    Job,
    LibraryItem,
    Series,
    SeriesFollow,
    User,
    Wish,
    WishFollower,
)
from audioarr.jobs.kinds import LIBRARY_TAG_REQUESTERS
from audioarr.jobs.monitoring import Monitor
from audioarr.jobs.pipeline import SEARCH_WISH
from audioarr.jobs.watchlist import WATCHLIST_CHECK, WatchlistRunner
from tests.fakes import WOT_DE, FakeMetadata, edition, rad_der_zeit, rad_der_zeit_series

from .conftest import Login
from .test_roles_api import save_roles

TODAY = utcnow().date()
NEW = edition("B0NEW00001", "Das neue Buch", authors=("Anna Autorin",)).model_copy(
    update={"release_date": TODAY + timedelta(days=30)}
)
OLD = edition("B0OLD00001", "Das alte Buch", authors=("Anna Autorin",)).model_copy(
    update={"release_date": TODAY - timedelta(days=300)}
)
RAD_14 = rad_der_zeit("14", "Das Vermächtnis", "B0RAD00014").model_copy(
    update={"release_date": TODAY + timedelta(days=60)}
)
RAD_15 = rad_der_zeit("15", "Ein neuer Anfang", "B0RAD00015").model_copy(
    update={"release_date": TODAY + timedelta(days=200)}
)
RAD_BOX_NEW = rad_der_zeit("13-15", "Das Rad der Zeit: Band 13 bis 15", "B0RADBOX15").model_copy(
    update={"release_date": TODAY + timedelta(days=220)}
)
RAD_16 = rad_der_zeit("16", "Das letzte Kapitel", "B0RAD00016").model_copy(
    update={"release_date": TODAY + timedelta(days=300)}
)
RAD_16_OLD = edition("B0OLDRAD16", "Das letzte Kapitel (Ungekürzt)").model_copy(
    update={"release_date": TODAY + timedelta(days=300)}
)


@pytest.fixture
def catalog(metadata: FakeMetadata) -> FakeMetadata:
    for item in (NEW, OLD, RAD_14):
        metadata.editions[item.provider_id] = item
    metadata.series[WOT_DE] = rad_der_zeit_series(*metadata.series[WOT_DE].editions, RAD_14)
    return metadata


async def _release(app: FastAPI, asin: str) -> None:
    """Time passes: the book of ``asin`` comes out today."""
    # Today as of now, not ``TODAY``: that one is from the start of the test run, and a run
    # that crosses midnight (UTC) would release the book the day before it was watched.
    today = utcnow().date()
    async with app.state.session_factory() as session:
        book_id = await session.scalar(select(Edition.book_id).where(Edition.asin == asin))
        await session.execute(update(Book).where(Book.id == book_id).values(release_date=today))
        await session.commit()


async def _check(app: FastAPI) -> dict[str, Any]:
    runner: WatchlistRunner = app.state.watchlists
    return cast(dict[str, Any], await runner.run(cast(Any, None)))


async def _searches(app: FastAPI) -> list[int]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH))
        return sorted(job.payload["wish_id"] for job in jobs)


async def test_watch_and_unwatch(
    app: FastAPI,
    client: httpx.AsyncClient,
    signed_in: httpx.AsyncClient,
    login: Login,
    catalog: FakeMetadata,
) -> None:
    async with login("anna") as anna:
        added = await anna.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})
        assert added.status_code == 201, added.text
        item = added.json()
        assert item["state"] == "upcoming"
        assert item["book"]["title"] == "Das neue Buch"
        assert item["book"]["release_date"] == str(TODAY + timedelta(days=30))
        assert item["book"]["cover_url"] == "https://covers.test/B0NEW00001.jpg"
        again = await anna.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})
        assert again.json()["id"] == item["id"]
        await anna.post("/api/v1/watchlist", json={"edition_asin": "B0OLD00001"})

        listed = (await anna.get("/api/v1/watchlist")).json()
        assert [(i["book"]["title"], i["state"]) for i in listed] == [
            ("Das alte Buch", "released"),
            ("Das neue Buch", "upcoming"),
        ]
        keys = (await anna.get("/api/v1/watchlist/keys")).json()
        assert keys == {
            "items": {"B0NEW00001": item["id"], "B0OLD00001": listed[0]["id"]},
            "series": {},
        }
        unknown = await anna.post("/api/v1/watchlist", json={"edition_asin": "B0NOTHERE0"})
        assert unknown.status_code == 404

    async with login("ben") as ben:
        assert (await ben.get("/api/v1/watchlist")).json() == []
        assert (await ben.delete(f"/api/v1/watchlist/{item['id']}")).status_code == 404
    async with login("gast", groups=()) as gast:
        await save_roles(signed_in, default_role="guest")
        refused = await gast.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})
        assert refused.status_code == 403

    assert (await client.get("/api/v1/watchlist")).json() == []
    no_list = await client.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})
    assert no_list.status_code == 400

    async with login("anna") as anna:
        assert (await anna.delete(f"/api/v1/watchlist/{item['id']}")).status_code == 204
        assert [i["book"]["title"] for i in (await anna.get("/api/v1/watchlist")).json()] == [
            "Das alte Buch"
        ]


async def test_release_day_wishes_in_the_persons_name(
    app: FastAPI, client: httpx.AsyncClient, login: Login, catalog: FakeMetadata
) -> None:
    async with login("anna") as anna:
        new = (await anna.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})).json()
        await anna.post("/api/v1/watchlist", json={"edition_asin": "B0OLD00001"})
    assert (await _check(app))["released"] == []

    await _release(app, "B0NEW00001")
    result = await _check(app)

    assert result["released"] == [
        {"login": "anna", "book_id": new["book"]["id"], "outcome": "requested"}
    ]
    async with app.state.session_factory() as session:
        wish = await session.scalar(select(Wish).where(Wish.book_id == new["book"]["id"]))
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "watchlist.released")
        )
        created = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.created")
        )
    assert wish is not None
    assert wish.requested_by == "anna"
    # anna's permissions decide: a user's wish waits for approval, nothing is searched yet.
    assert wish.status == "awaiting_approval"
    assert await _searches(app) == []
    assert event is not None
    assert event.data == {"logins": ["anna"], "outcome": "requested"}
    assert event.wish_id == wish.id
    assert created is not None
    assert created.message == "Gewünscht: Das neue Buch (von der Merkliste)"
    assert created.actor == "user:anna"

    async with login("anna") as anna:
        listed = {i["book"]["title"]: i for i in (await anna.get("/api/v1/watchlist")).json()}
        me = (await anna.get("/api/v1/users/me")).json()
    assert (listed["Das neue Buch"]["state"], listed["Das neue Buch"]["wish_id"]) == (
        "requested",
        wish.id,
    )
    assert listed["Das neue Buch"]["outcome"] == "requested"
    # Out before it was put on the list: it stays until anna requests it.
    assert (listed["Das alte Buch"]["state"], listed["Das alte Buch"]["outcome"]) == (
        "released",
        None,
    )
    assert me["usage"]["open_wishes"] == 1
    # Handled once only.
    assert (await _check(app))["released"] == []


async def test_on_the_release_day_a_book_that_is_there_or_wished_is_unlocked(
    app: FastAPI, client: httpx.AsyncClient, login: Login, catalog: FakeMetadata
) -> None:
    async with login("anna") as anna:
        new = (await anna.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})).json()
    async with login("ben") as ben:
        rad = (await ben.post("/api/v1/watchlist", json={"edition_asin": "B0RAD00014"})).json()
    async with login("carl") as carl:
        wished = await carl.post("/api/v1/wishes", json={"edition_asin": "B0RAD00014"})
        assert wished.status_code == 201, wished.text
    # The new book came into the library before its release day.
    async with app.state.session_factory() as session:
        session.add(LibraryItem(book_id=new["book"]["id"], path="Anna Autorin/Das neue Buch"))
        await session.commit()
    await _release(app, "B0NEW00001")
    await _release(app, "B0RAD00014")

    result = await _check(app)

    assert {(entry["login"], entry["outcome"]) for entry in result["released"]} == {
        ("anna", "owned"),
        ("ben", "wished"),
    }
    async with app.state.session_factory() as session:
        unlocks = await session.execute(
            select(User.login, BookUnlock.book_id, BookUnlock.reason).join(
                User, User.id == BookUnlock.user_id
            )
        )
        tags = await session.scalars(
            select(Job.payload).where(Job.kind == LIBRARY_TAG_REQUESTERS, Job.dedupe_key.is_(None))
        )
        assert {tuple(row) for row in unlocks} == {
            ("anna", new["book"]["id"], "watchlist"),
            ("ben", rad["book"]["id"], "watchlist"),
        }
        # The book that is there gets its tag at once; Carl's one once it arrives.
        assert list(tags) == [{"book_ids": [new["book"]["id"]]}]


async def test_without_approval_the_search_starts(
    app: FastAPI, client: httpx.AsyncClient, login: Login, catalog: FakeMetadata
) -> None:
    await client.patch("/api/v1/settings/portal", json={"require_approval": False})
    async with login("anna") as anna:
        await anna.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})
    await _release(app, "B0NEW00001")

    await _check(app)

    async with app.state.session_factory() as session:
        wish = await session.scalar(select(Wish).where(Wish.requested_by == "anna"))
    assert wish is not None
    assert wish.status == "pending"
    assert await _searches(app) == [wish.id]


async def test_a_book_kept_in_mind_is_not_requested_on_its_release_day(
    app: FastAPI, login: Login, catalog: FakeMetadata
) -> None:
    async with login("anna") as anna:
        kept = await anna.post(
            "/api/v1/watchlist", json={"edition_asin": "B0NEW00001", "request_on_release": False}
        )
        assert kept.status_code == 201, kept.text
        assert (kept.json()["state"], kept.json()["request_on_release"]) == ("upcoming", False)
        # Without the flag the release day asks for the book, as before.
        asked = (await anna.post("/api/v1/watchlist", json={"edition_asin": "B0RAD00014"})).json()
        assert asked["request_on_release"] is True
    await _release(app, "B0NEW00001")
    await _release(app, "B0RAD00014")

    result = await _check(app)

    assert result["released"] == [
        {"login": "anna", "book_id": asked["book"]["id"], "outcome": "requested"}
    ]
    async with app.state.session_factory() as session:
        assert list(await session.scalars(select(Wish.book_id))) == [asked["book"]["id"]]
    async with login("anna") as anna:
        listed = {i["book"]["title"]: i for i in (await anna.get("/api/v1/watchlist")).json()}
    # Out now, and it stays on the list until anna asks for it herself.
    kept_now = listed["Das neue Buch"]
    assert (kept_now["state"], kept_now["request_on_release"]) == ("released", False)
    assert (await _check(app))["released"] == []


async def test_following_asks_for_a_volume_kept_in_mind_before(
    app: FastAPI, login: Login, catalog: FakeMetadata
) -> None:
    """Following asks for every new volume on its release day, also one the person only kept
    in mind. Once the follow ends, it is kept in mind only again."""
    async with login("anna") as anna:
        kept = await anna.post(
            "/api/v1/watchlist", json={"edition_asin": "B0RAD00014", "request_on_release": False}
        )
        assert kept.status_code == 201, kept.text
        followed = await anna.post("/api/v1/watchlist/series", json={"series_asin": WOT_DE})
        assert followed.status_code == 201, followed.text
        [item] = (await anna.get("/api/v1/watchlist")).json()
        assert (item["id"], item["from_series"], item["request_on_release"]) == (
            kept.json()["id"],
            "Das Rad der Zeit",
            True,
        )

        gone = await anna.delete(f"/api/v1/watchlist/series/{followed.json()['id']}")
        assert gone.status_code == 204
        [item] = (await anna.get("/api/v1/watchlist")).json()
        assert (item["id"], item["from_series"], item["request_on_release"]) == (
            kept.json()["id"],
            None,
            False,
        )

        again = await anna.post("/api/v1/watchlist/series", json={"series_asin": WOT_DE})
        assert again.status_code == 201, again.text
    await _release(app, "B0RAD00014")

    result = await _check(app)

    assert result["released"] == [
        {"login": "anna", "book_id": kept.json()["book"]["id"], "outcome": "requested"}
    ]


async def test_a_wish_that_is_there_is_followed(
    app: FastAPI, client: httpx.AsyncClient, login: Login, catalog: FakeMetadata
) -> None:
    async with login("anna") as anna:
        await anna.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})
    async with login("ben") as ben:
        await ben.post("/api/v1/watchlist", json={"edition_asin": "B0NEW00001"})
    await _release(app, "B0NEW00001")
    # ben wished it himself before the release day.
    async with app.state.session_factory() as session:
        book_id = await session.scalar(select(Edition.book_id).where(Edition.asin == "B0NEW00001"))
    async with login("ben") as ben:
        own = await ben.post("/api/v1/wishes", json={"book_id": book_id})
        assert own.status_code == 201, own.text

    result = await _check(app)

    assert [(r["login"], r["outcome"]) for r in result["released"]] == [
        ("anna", "wished"),
        ("ben", "requested"),
    ]
    async with app.state.session_factory() as session:
        followers = list(await session.scalars(select(WishFollower)))
    assert [(f.wish_id, f.notify) for f in followers] == [(own.json()["id"], True)]


async def test_follow_a_series(
    app: FastAPI, signed_in: httpx.AsyncClient, login: Login, catalog: FakeMetadata
) -> None:
    await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "helpers", "role": "approver"},
            {"source": "group", "value": "guests", "role": "guest"},
        ],
    )
    # Who may not ask for a whole series may not follow one either.
    async with login("gast", groups=("guests",)) as gast:
        refused = await gast.post("/api/v1/watchlist/series", json={"series_asin": WOT_DE})
        assert refused.status_code == 403

    async with login("ben", groups=("helpers",)) as ben:
        followed = await ben.post("/api/v1/watchlist/series", json={"series_asin": WOT_DE})
        assert followed.status_code == 201, followed.text
        follow = followed.json()
        assert follow["name"] == "Das Rad der Zeit"
        # Only volumes that come out from now on: the announced volume 14.
        listed = (await ben.get("/api/v1/watchlist")).json()
        assert [(i["book"]["title"], i["from_series"]) for i in listed] == [
            ("Das Vermächtnis", "Das Rad der Zeit")
        ]
        assert listed[0]["book"]["position"] == "14"
        # Following asks for each new volume on its release day.
        assert listed[0]["request_on_release"] is True
        keys = (await ben.get("/api/v1/watchlist/keys")).json()
        assert keys["series"] == {WOT_DE: follow["id"]}
        assert (await ben.get("/api/v1/watchlist/series")).json() == [follow]

    # The monitoring job finds volume 15; the next check puts it on the list.
    catalog.series[WOT_DE] = rad_der_zeit_series(*catalog.series[WOT_DE].editions, RAD_15)
    catalog.calls.clear()
    monitor = Monitor(
        session_factory=app.state.session_factory, metadata=catalog, queue=app.state.jobs
    )
    await monitor.run(cast(Any, None))
    assert f"series:{WOT_DE}" in catalog.calls
    assert (await _check(app))["added"] == 1

    async with login("ben", groups=("helpers",)) as ben:
        titles = [i["book"]["title"] for i in (await ben.get("/api/v1/watchlist")).json()]
        assert titles == ["Das Vermächtnis", "Ein neuer Anfang"]
        gone = await ben.delete(f"/api/v1/watchlist/series/{follow['id']}")
        assert gone.status_code == 204
        assert (await ben.get("/api/v1/watchlist")).json() == []
        assert (await ben.get("/api/v1/watchlist/series")).json() == []


async def _monitor(app: FastAPI, catalog: FakeMetadata) -> None:
    """The monitoring job fetches the volumes of followed series again."""
    async with app.state.session_factory() as session:
        await session.execute(update(Series).values(volumes_checked_at=None))
        await session.commit()
    monitor = Monitor(
        session_factory=app.state.session_factory, metadata=catalog, queue=app.state.jobs
    )
    await monitor.run(cast(Any, None))


async def test_a_series_wish_follows_in_the_same_step(
    app: FastAPI, client: httpx.AsyncClient, login: Login, catalog: FakeMetadata
) -> None:
    """ "Ganze Serie anfragen": every missing volume now, the later ones by themselves."""
    async with login("anna") as anna:
        created = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE, "follow": True})
        assert created.status_code == 201, created.text
        series_wish = created.json()
        # A series wish of a user waits for an admin, with or without following.
        assert series_wish["status"] == "awaiting_approval"
        keys = (await anna.get("/api/v1/watchlist/keys")).json()
        assert list(keys["series"]) == [WOT_DE]
        # The announced volume is part of the series wish and on the watchlist.
        listed = (await anna.get("/api/v1/watchlist")).json()
        assert [(i["book"]["title"], i["from_series"], i["state"]) for i in listed] == [
            ("Das Vermächtnis", "Das Rad der Zeit", "requested")
        ]

    # Later Audible lists volume 15 and a box with volumes 13 to 15.
    catalog.series[WOT_DE] = rad_der_zeit_series(
        *catalog.series[WOT_DE].editions, RAD_15, RAD_BOX_NEW
    )
    await _monitor(app, catalog)
    assert (await _check(app))["added"] == 1
    async with login("anna") as anna:
        titles = [i["book"]["title"] for i in (await anna.get("/api/v1/watchlist")).json()]
    # The box repeats volumes: it is never asked for.
    assert titles == ["Das Vermächtnis", "Ein neuer Anfang"]

    await _release(app, "B0RAD00015")
    result = await _check(app)

    assert [(r["login"], r["outcome"]) for r in result["released"]] == [("anna", "requested")]
    async with app.state.session_factory() as session:
        book_id = await session.scalar(select(Edition.book_id).where(Edition.asin == "B0RAD00015"))
        wish = await session.scalar(select(Wish).where(Wish.book_id == book_id))
    assert wish is not None
    # A wish of its own in anna's name, decided by her permissions like any single book.
    assert (wish.requested_by, wish.parent_id, wish.status) == ("anna", None, "awaiting_approval")


async def test_following_with_a_series_wish_needs_a_series_and_a_person(
    app: FastAPI,
    client: httpx.AsyncClient,
    signed_in: httpx.AsyncClient,
    login: Login,
    catalog: FakeMetadata,
) -> None:
    await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "helpers", "role": "approver"},
        ],
    )
    async with login("anna") as anna:
        book = await anna.post(
            "/api/v1/wishes", json={"edition_asin": "B0RAD00001", "follow": True}
        )
        assert book.status_code == 422

    # The API key is nobody who could follow: nothing is saved, not the wish either.
    nobody = await client.post("/api/v1/wishes", json={"series_asin": WOT_DE, "follow": True})
    assert nobody.status_code == 400, nobody.text
    async with app.state.session_factory() as session:
        assert list(await session.scalars(select(Wish))) == []
        assert list(await session.scalars(select(SeriesFollow))) == []

    # On behalf of anna it is anna who follows.
    async with login("ben", groups=("helpers",)) as ben:
        created = await ben.post(
            "/api/v1/wishes",
            json={"series_asin": WOT_DE, "follow": True, "requested_for": "anna"},
        )
        assert created.status_code == 201, created.text
        assert (await ben.get("/api/v1/watchlist/keys")).json()["series"] == {}
    async with login("anna") as anna:
        assert list((await anna.get("/api/v1/watchlist/keys")).json()["series"]) == [WOT_DE]


async def test_a_volume_owned_as_another_release_is_not_put_on_the_list(
    app: FastAPI, client: httpx.AsyncClient, login: Login, catalog: FakeMetadata
) -> None:
    """The library holds volume 16 as a release with its own ASIN and no series entry."""
    catalog.editions[RAD_16_OLD.provider_id] = RAD_16_OLD
    async with login("anna") as anna:
        old = await anna.post("/api/v1/watchlist", json={"edition_asin": "B0OLDRAD16"})
        assert old.status_code == 201, old.text
        await anna.delete(f"/api/v1/watchlist/{old.json()['id']}")
    async with app.state.session_factory() as session:
        session.add(
            LibraryItem(path="Robert Jordan/Das letzte Kapitel", book_id=old.json()["book"]["id"])
        )
        await session.commit()
    catalog.series[WOT_DE] = rad_der_zeit_series(*catalog.series[WOT_DE].editions, RAD_16)

    async with login("anna") as anna:
        followed = await anna.post("/api/v1/watchlist/series", json={"series_asin": WOT_DE})
        assert followed.status_code == 201, followed.text
        titles = [i["book"]["title"] for i in (await anna.get("/api/v1/watchlist")).json()]
    assert titles == ["Das Vermächtnis"]


async def test_the_job_is_registered(app: FastAPI) -> None:
    assert app.state.job_registry.get(WATCHLIST_CHECK) is not None
