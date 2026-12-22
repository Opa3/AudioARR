"""Lists from Goodreads, Hardcover and Audible that wish their books (UP-20)."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.core.catalog import add_edition
from audioarr.db.base import utcnow
from audioarr.db.models import (
    BookUnlock,
    HistoryEvent,
    ImportList,
    Job,
    LibraryItem,
    User,
    WatchlistItem,
    Wish,
)
from audioarr.integrations.base import IntegrationAuthError
from audioarr.integrations.lists.audible import AudibleDevice, AudibleLogin, Marketplace
from audioarr.integrations.lists.base import ListEdition, ListEntry
from audioarr.jobs.kinds import LIBRARY_TAG_REQUESTERS
from audioarr.jobs.lists import LISTS_SYNC, ListRunner, is_due
from audioarr.jobs.pipeline import SEARCH_WISH
from tests.fakes import EYE, RAD_1, FakeMetadata, edition

from .conftest import Login

TODAY = utcnow().date()
NEW = edition("B0NEW00001", "Das neue Buch", authors=("Anna Autorin",)).model_copy(
    update={"release_date": TODAY + timedelta(days=30)}
)
GOODREADS = {"link": "https://www.goodreads.com/review/list/42-anna?shelf=to-read"}

RAD_1_ENTRY = ListEntry(
    external_id="1", title="Drohende Schatten (Das Rad der Zeit, #1)", authors=("Robert Jordan",)
)
EYE_ENTRY = ListEntry(external_id="2", title="The Eye of the World", authors=("Robert Jordan",))
NEW_ENTRY = ListEntry(external_id="3", title="Das neue Buch", authors=("Anna Autorin",))
NOTHING_ENTRY = ListEntry(external_id="4", title="Gibt es nicht", authors=("Niemand",))
STAND_ENTRY = ListEntry(external_id="5", title="Ein Einzelband", authors=("Anna Autorin",))


class FakeList:
    """What the source of every list answers in these tests."""

    def __init__(self) -> None:
        self.entries: list[ListEntry] = []
        self.error: Exception | None = None
        self.reads = 0

    async def read(self) -> list[ListEntry]:
        self.reads += 1
        if self.error is not None:
            raise self.error
        return list(self.entries)


class FakeSource:
    name = "Fake"

    def __init__(self, fake: FakeList) -> None:
        self._fake = fake

    async def entries(self) -> list[ListEntry]:
        return await self._fake.read()

    async def aclose(self) -> None:
        return None


@pytest.fixture
def source(app: FastAPI, metadata: FakeMetadata) -> FakeList:
    fake = FakeList()
    runner: ListRunner = app.state.lists
    runner.build_source = lambda import_list, **_: FakeSource(fake)
    metadata.editions[NEW.provider_id] = NEW
    app.state.metadata = metadata
    return fake


async def _sync(app: FastAPI, list_id: int, *, fetch: bool = True) -> dict[str, Any]:
    runner: ListRunner = app.state.lists
    result = await runner.sync_list(list_id, fetch=fetch)
    assert result is not None
    return dict(result)


async def _due(runner: ListRunner) -> list[int]:
    result = await runner.check(None)  # type: ignore[arg-type]
    assert result is not None
    due: list[int] = result["due"]
    return due


async def _items(client: httpx.AsyncClient, list_id: int, **params: Any) -> dict[str, Any]:
    response = await client.get(f"/api/v1/lists/{list_id}/items", params=params)
    assert response.status_code == 200, response.text
    return {item["external_id"]: item for item in response.json()["items"]}


async def _user_id(app: FastAPI, login: str) -> int:
    async with app.state.session_factory() as session:
        user_id: int | None = await session.scalar(select(User.id).where(User.login == login))
    assert user_id is not None
    return user_id


async def _create(client: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/lists", json={"name": "Want to Read", "source": "goodreads", **body}
    )
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


async def test_admin_connects_a_list_that_requests_in_the_persons_name(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    created = await _create(client, owner="anna", goodreads=GOODREADS)
    assert created["owner"] == "anna"
    assert created["goodreads"] == {
        "user_id": "42",
        "shelf": "to-read",
        "has_key": False,
        "url": "https://www.goodreads.com/review/list/42?shelf=to-read",
    }
    assert created["effective_language"] == "de"
    assert created["syncing"] is True
    async with app.state.session_factory() as session:
        jobs = list(await session.scalars(select(Job).where(Job.kind == LISTS_SYNC)))
        assert [job.payload for job in jobs] == [{"list_id": created["id"], "fetch": True}]

    source.entries = [RAD_1_ENTRY, EYE_ENTRY, NEW_ENTRY, NOTHING_ENTRY]
    result = await _sync(app, created["id"])
    assert result["added"] == 4
    assert result["states"] == {"requested": 1, "unmatched": 2, "watched": 1}

    items = await _items(client, created["id"])
    assert items["1"]["state"] == "requested"
    assert items["1"]["matched_by"] == "search"
    assert items["1"]["edition_asin"] == "B0RAD00001"
    assert items["1"]["wish_status"] == "awaiting_approval"
    assert items["2"]["state"] == "unmatched"
    assert items["2"]["detail"] == "Nur in einer anderen Sprache gefunden"
    assert [hit["asin"] for hit in items["2"]["candidates"]] == ["B0EYE00001"]
    assert items["3"]["state"] == "watched"
    assert items["3"]["detail"] == "Erscheint später, wird dann angefragt"
    assert items["4"]["detail"] == "Kein Treffer bei Audible"

    async with app.state.session_factory() as session:
        wish = await session.get(Wish, items["1"]["wish_id"])
        assert wish is not None
        assert wish.requested_by == "anna"
        watched = list(await session.scalars(select(WatchlistItem)))
        assert [item.book_id for item in watched] == [items["3"]["book_id"]]
        events = await session.scalars(
            select(HistoryEvent.message).where(HistoryEvent.event_type == "wish.created")
        )
        assert list(events) == ["Gewünscht: Drohende Schatten (aus der Liste „Want to Read“)"]
        # Waiting for approval: no search yet.
        assert not list(await session.scalars(select(Job).where(Job.kind == SEARCH_WISH)))

    # By hand: the English edition is fine.
    matched = await client.post(
        f"/api/v1/lists/{created['id']}/items/{items['2']['id']}/match",
        json={"asin": "B0EYE00001"},
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["state"] == "requested"
    assert matched.json()["matched_by"] == "manual"
    assert matched.json()["candidates"] == []

    # The book leaves the list: its wish stays, nothing is looked up again.
    source.entries = [EYE_ENTRY, NEW_ENTRY, NOTHING_ENTRY]
    again = await _sync(app, created["id"])
    assert (again["added"], again["removed"], again["states"]) == (0, 1, {})
    gone = await _items(client, created["id"], removed="true")
    assert list(gone) == ["1"]
    assert gone["1"]["wish_status"] == "awaiting_approval"

    shown = (await client.get(f"/api/v1/lists/{created['id']}")).json()
    assert shown["counts"] == {"requested": 1, "unmatched": 1, "watched": 1}
    assert shown["removed"] == 1
    assert shown["sync_error"] is None
    assert shown["synced_at"] is not None


async def test_admin_lists_search_at_once(
    app: FastAPI, client: httpx.AsyncClient, source: FakeList
) -> None:
    """Lists of an admin need no approval: the search is queued with the wish."""
    async with app.state.session_factory() as session:
        session.add(User(login="admin", role="admin"))
        await session.commit()
    created = await _create(client, owner="admin", goodreads=GOODREADS)
    source.entries = [RAD_1_ENTRY]
    await _sync(app, created["id"])
    async with app.state.session_factory() as session:
        wish = await session.scalar(select(Wish))
        assert wish is not None
        assert wish.status == "pending"
        jobs = await session.scalars(select(Job).where(Job.kind == SEARCH_WISH))
        assert [job.payload["wish_id"] for job in jobs] == [wish.id]


async def test_only_new_entries_and_limits(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    created = await _create(client, owner="anna", goodreads=GOODREADS, only_new=True)
    source.entries = [RAD_1_ENTRY, NOTHING_ENTRY]
    first = await _sync(app, created["id"])
    assert (first["added"], first["states"]) == (2, {})
    items = await _items(client, created["id"])
    assert {item["state"] for item in items.values()} == {"skipped"}

    anna_id = await _user_id(app, "anna")
    limited = await client.patch(f"/api/v1/users/{anna_id}", json={"max_open_wishes": 1})
    assert limited.status_code == 200, limited.text

    second_book = ListEntry(external_id="6", title="Die Jagd beginnt", authors=("Robert Jordan",))
    source.entries = [RAD_1_ENTRY, NOTHING_ENTRY, STAND_ENTRY, second_book]
    second = await _sync(app, created["id"])
    assert second["states"] == {"limit": 1, "requested": 1}
    items = await _items(client, created["id"])
    assert items["5"]["state"] == "requested"
    assert items["6"]["state"] == "limit"
    assert items["6"]["detail"].startswith("Höchstens 1 offene Anfragen")

    # The limit is higher now: the next sync requests it.
    await client.patch(f"/api/v1/users/{anna_id}", json={"max_open_wishes": 5})
    third = await _sync(app, created["id"])
    assert third["states"] == {"requested": 1}
    async with app.state.session_factory() as session:
        wishes = list(await session.scalars(select(Wish).order_by(Wish.id)))
        assert [wish.requested_by for wish in wishes] == ["anna", "anna"]


async def test_watch_only_list_and_wishes_of_others(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    async with login("ben") as ben:
        wished = await ben.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})
        assert wished.status_code == 201, wished.text
    watching = await _create(client, owner="anna", goodreads=GOODREADS, action="watch")
    requesting = await _create(client, owner="anna", goodreads=GOODREADS, name="Zweite")
    source.entries = [RAD_1_ENTRY]
    await _sync(app, watching["id"])
    assert (await _items(client, watching["id"]))["1"]["state"] == "watched"

    source.entries = [STAND_ENTRY]
    await _sync(app, requesting["id"])
    item = (await _items(client, requesting["id"]))["5"]
    assert item["state"] == "wished"
    assert item["wish_id"] == wished.json()["id"]


async def test_books_of_a_list_that_are_there_or_wished_are_unlocked(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    async with login("ben") as ben:
        wished = await ben.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})
        assert wished.status_code == 201, wished.text
    async with app.state.session_factory() as session:
        there = (await add_edition(session, RAD_1)).book_id
        session.add(LibraryItem(book_id=there, path="Robert Jordan/Drohende Schatten"))
        await session.commit()
    requesting = await _create(client, owner="anna", goodreads=GOODREADS)
    source.entries = [RAD_1_ENTRY, STAND_ENTRY]

    await _sync(app, requesting["id"])

    items = await _items(client, requesting["id"])
    assert (items["1"]["state"], items["5"]["state"]) == ("owned", "wished")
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
            ("anna", there, "list"),
            ("anna", wished.json()["book"]["id"], "list"),
        }
        assert list(tags) == [{"book_ids": [there]}]


async def test_a_book_there_as_another_audible_edition_is_not_requested(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    """An Audible library holds the ASIN that was bought, the folder may carry another
    release of the same book. Requesting it again only gives a download nobody can import."""
    async with login("anna"):
        pass
    async with app.state.session_factory() as session:
        old = await add_edition(session, edition("B0OLDRAD01", "Drohende Schatten (Ungekürzt)"))
        session.add(LibraryItem(book_id=old.book_id, path="Robert Jordan/Drohende Schatten"))
        await session.commit()
    requesting = await _create(client, owner="anna", goodreads=GOODREADS)
    source.entries = [RAD_1_ENTRY]

    await _sync(app, requesting["id"])

    items = await _items(client, requesting["id"])
    assert items["1"]["state"] == "owned"
    async with app.state.session_factory() as session:
        assert await session.scalar(select(Wish.id)) is None
        unlocked = set(await session.scalars(select(BookUnlock.book_id)))
    # The book of the list and the one in the folder, for Audiobookshelf's tag.
    assert old.book_id in unlocked
    assert len(unlocked) == 2


async def test_failing_source(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    created = await _create(client, owner="anna", goodreads=GOODREADS)
    source.error = IntegrationAuthError("Goodreads: Das Regal ist nicht lesbar")
    assert (await _sync(app, created["id"]))["error"] == "Goodreads: Das Regal ist nicht lesbar"
    await _sync(app, created["id"])
    shown = (await client.get(f"/api/v1/lists/{created['id']}")).json()
    assert shown["sync_error"] == "Goodreads: Das Regal ist nicht lesbar"
    assert shown["synced_at"] is None
    async with app.state.session_factory() as session:
        failures = list(
            await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "list.failed")
            )
        )
        assert len(failures) == 1

    source.error = None
    source.entries = [RAD_1_ENTRY]
    await _sync(app, created["id"])
    shown = (await client.get(f"/api/v1/lists/{created['id']}")).json()
    assert shown["sync_error"] is None


async def test_lookup_budget_continues_later(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    created = await _create(client, owner="anna", goodreads=GOODREADS)
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()
    source.entries = [
        ListEntry(external_id=str(100 + index), title=f"Unbekannt {index}", authors=("X",))
        for index in range(30)
    ]
    result = await _sync(app, created["id"])
    # Each entry without a hit in German costs two searches: 25 entries, 5 wait.
    assert result["states"] == {"unmatched": 25}
    assert result["waiting"] == 5
    async with app.state.session_factory() as session:
        job = await session.scalar(select(Job).where(Job.kind == LISTS_SYNC))
        assert job is not None
        assert job.payload == {"list_id": created["id"], "fetch": False}
        assert job.run_at > utcnow() + timedelta(minutes=2)
    rest = await _sync(app, created["id"], fetch=False)
    assert rest["states"] == {"unmatched": 5}
    assert source.reads == 1


async def test_source_editions_and_asins_come_first(
    app: FastAPI, client: httpx.AsyncClient, login: Login, metadata: FakeMetadata, source: FakeList
) -> None:
    async with login("anna"):
        pass
    created = await _create(client, owner="anna", goodreads=GOODREADS)
    source.entries = [
        ListEntry(
            external_id="hc-1",
            title="Ganz anderer Titel",
            editions=(
                ListEdition(asin="B0EYE00001", language=None),
                ListEdition(asin="B0RAD00002"),
            ),
        ),
        ListEntry(external_id="au-1", title="Egal", asin="B0RAD00003"),
    ]
    metadata.calls.clear()
    await _sync(app, created["id"])
    items = await _items(client, created["id"])
    assert items["hc-1"]["edition_asin"] == "B0RAD00002"  # B0EYE00001 is English.
    assert items["hc-1"]["matched_by"] == "source"
    assert items["au-1"]["edition_asin"] == "B0RAD00003"
    assert not [call for call in metadata.calls if call.startswith("search:")]


async def test_ignore_and_retry(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    created = await _create(client, owner="anna", goodreads=GOODREADS)
    source.entries = [NOTHING_ENTRY, RAD_1_ENTRY]
    await _sync(app, created["id"])
    items = await _items(client, created["id"])
    url = f"/api/v1/lists/{created['id']}/items"

    ignored = await client.post(f"{url}/{items['4']['id']}/ignore")
    assert ignored.json()["state"] == "ignored"
    assert (await client.post(f"{url}/{items['1']['id']}/ignore")).status_code == 409
    await _sync(app, created["id"])
    assert (await _items(client, created["id"]))["4"]["state"] == "ignored"

    retried = await client.post(f"{url}/{items['4']['id']}/retry")
    assert retried.json()["state"] == "pending"
    assert (await client.post(f"{url}/{items['1']['id']}/retry")).status_code == 409
    other = await _create(client, owner="anna", goodreads=GOODREADS, name="Andere")
    assert (
        await client.post(f"/api/v1/lists/{other['id']}/items/{items['4']['id']}/ignore")
    ).status_code == 404


async def test_own_lists_in_the_request_app(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("ben"):
        pass
    bens = await _create(client, owner="ben", goodreads=GOODREADS)
    async with login("anna") as anna:
        assert (await anna.get("/api/v1/lists")).status_code == 403
        anna_id = await _user_id(app, "anna")
        granted = await client.patch(
            f"/api/v1/users/{anna_id}", json={"permission_overrides": {"request_advanced": True}}
        )
        assert granted.status_code == 200, granted.text

        assert (await anna.get("/api/v1/lists")).json() == []
        own = await anna.post(
            "/api/v1/lists",
            json={"name": "Meine", "source": "goodreads", "goodreads": GOODREADS},
        )
        assert own.status_code == 201, own.text
        assert own.json()["owner"] == "anna"
        for_ben = await anna.post(
            "/api/v1/lists",
            json={"name": "Bens", "source": "goodreads", "owner": "ben", "goodreads": GOODREADS},
        )
        assert for_ben.status_code == 403
        assert [found["id"] for found in (await anna.get("/api/v1/lists")).json()] == [
            own.json()["id"]
        ]
        assert (await anna.get(f"/api/v1/lists/{bens['id']}")).status_code == 404
        assert (await anna.delete(f"/api/v1/lists/{bens['id']}")).status_code == 404
        assert (await anna.post(f"/api/v1/lists/{own.json()['id']}/sync")).status_code == 202
        assert (await anna.delete(f"/api/v1/lists/{own.json()['id']}")).status_code == 204

    everything = (await client.get("/api/v1/lists")).json()
    assert [found["owner"] for found in everything] == ["ben"]
    assert (await client.get("/api/v1/lists", params={"mine": "true"})).json() == []


async def test_list_settings_and_secrets(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    missing = await client.post(
        "/api/v1/lists", json={"name": "X", "source": "goodreads", "owner": "anna"}
    )
    assert missing.status_code == 422
    nobody = await client.post(
        "/api/v1/lists", json={"name": "X", "source": "goodreads", "goodreads": GOODREADS}
    )
    assert nobody.status_code == 422
    stranger = await client.post(
        "/api/v1/lists",
        json={"name": "X", "source": "goodreads", "owner": "zoe", "goodreads": GOODREADS},
    )
    assert stranger.status_code == 422

    private = await _create(
        client,
        owner="anna",
        goodreads={
            "link": "https://www.goodreads.com/review/list_rss/42?key=geheimer-schluessel-42&shelf=x"
        },
    )
    assert private["goodreads"]["has_key"] is True
    assert private["goodreads"]["shelf"] == "x"
    async with app.state.session_factory() as session:
        row = await session.get(ImportList, private["id"])
        assert row is not None
        assert "geheimer-schluessel-42" not in str(row.config)
        assert row.secret and "geheimer-schluessel-42" not in row.secret

    changed = await client.patch(
        f"/api/v1/lists/{private['id']}",
        json={"interval_hours": 24, "language": "en", "goodreads": {"link": "42", "shelf": "y"}},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["interval_hours"] == 24
    assert changed.json()["effective_language"] == "en"
    assert changed.json()["goodreads"]["shelf"] == "y"
    assert changed.json()["goodreads"]["has_key"] is True

    hardcover = await _create(
        client,
        owner="anna",
        source="hardcover",
        name="Hardcover",
        hardcover={"status": 2, "token": "eigenes-hardcover-token-123"},
    )
    assert hardcover["hardcover"] == {
        "status": 2,
        "list_id": None,
        "list_name": None,
        "has_token": True,
    }
    audible = await client.post(
        "/api/v1/lists", json={"name": "A", "source": "audible", "owner": "anna"}
    )
    assert audible.status_code == 201, audible.text
    assert audible.json()["audible"]["marketplace"] == "de"
    elsewhere = await client.post(
        "/api/v1/lists",
        json={"name": "A", "source": "audible", "owner": "anna", "audible": {"marketplace": "fr"}},
    )
    assert elsewhere.status_code == 422

    source.entries = [RAD_1_ENTRY, EYE_ENTRY]
    tested = await client.post("/api/v1/lists", json={})
    assert tested.status_code == 422
    probe = await client.post(
        "/api/v1/lists/test",
        json={"name": "Probe", "source": "goodreads", "goodreads": GOODREADS},
    )
    assert probe.json() == {
        "ok": True,
        "message": "2 Einträge gefunden",
        "entries": 2,
        "sample": ["Drohende Schatten (Das Rad der Zeit, #1)", "The Eye of the World"],
    }
    source.error = IntegrationAuthError("Goodreads: privat")
    failed = await client.post(
        "/api/v1/lists/test",
        json={"name": "Probe", "source": "goodreads", "goodreads": GOODREADS},
    )
    assert failed.json()["ok"] is False


EXPORT = (
    "Book Id,Title,Author,Additional Authors,ISBN,ISBN13,Date Added,Bookshelves,Exclusive Shelf\n"
    '1,"Drohende Schatten (Das Rad der Zeit, #1)",Robert Jordan,,="",="",2025/11/13,,to-read\n'
    '2,"Die Jagd beginnt",Robert Jordan,,="",="",2025/11/12,,read\n'
)


async def test_goodreads_export_upload(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    created = await _create(client, owner="anna", source="goodreads_export", name="Export")
    assert created["syncing"] is False
    assert created["next_sync_at"] is None
    assert created["export"]["shelf"] == "to-read"
    uploaded = await client.post(
        f"/api/v1/lists/{created['id']}/import",
        params={"file_name": "goodreads_library_export.csv"},
        content=EXPORT.encode(),
        headers={"Content-Type": "text/csv"},
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json() == {"entries": 1, "added": 1, "removed": 0}
    broken = await client.post(f"/api/v1/lists/{created['id']}/import", content=b"nope")
    assert broken.status_code == 422
    huge = await client.post(
        f"/api/v1/lists/{created['id']}/import", content=b"x" * (10 * 1024 * 1024 + 1)
    )
    assert huge.status_code == 413

    async with app.state.session_factory() as session:
        job = await session.scalar(select(Job).where(Job.kind == LISTS_SYNC))
        assert job is not None
        assert job.payload == {"list_id": created["id"], "fetch": False}
        row = await session.get(ImportList, created["id"])
        assert row is not None
        assert not is_due(row, utcnow() + timedelta(days=30))
    await _sync(app, created["id"], fetch=False)
    assert source.reads == 0
    shown = (await client.get(f"/api/v1/lists/{created['id']}")).json()
    assert shown["counts"] == {"requested": 1}
    assert shown["export"]["file_name"] == "goodreads_library_export.csv"

    other = await _create(client, owner="anna", goodreads=GOODREADS, name="Regal")
    refused = await client.post(f"/api/v1/lists/{other['id']}/import", content=EXPORT.encode())
    assert refused.status_code == 422


async def test_due_lists(
    app: FastAPI, client: httpx.AsyncClient, login: Login, source: FakeList
) -> None:
    async with login("anna"):
        pass
    created = await _create(client, owner="anna", goodreads=GOODREADS, interval_hours=2)
    paused = await _create(client, owner="anna", goodreads=GOODREADS, enabled=False, name="Aus")
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()
    runner: ListRunner = app.state.lists
    assert await _due(runner) == [created["id"]]
    await _sync(app, created["id"])
    async with app.state.session_factory() as session:
        await session.execute(delete(Job))
        await session.commit()
        row = await session.get(ImportList, created["id"])
        assert row is not None
        assert not is_due(row, utcnow() + timedelta(hours=1))
        assert is_due(row, utcnow() + timedelta(hours=2, minutes=1))
    assert await _due(runner) == []
    assert paused["next_sync_at"] is None
    assert EYE.language == "en"


async def test_audible_wishlist_connects_through_the_amazon_login(
    app: FastAPI,
    client: httpx.AsyncClient,
    login: Login,
    source: FakeList,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import audioarr.api.v1.lists as api

    device = AudibleDevice(
        serial="S" * 40,
        adp_token="ADP-SECRET",
        private_key="KEY-SECRET",
        refresh_token="REFRESH-SECRET",
        device_name="Annas Audible for iPhone",
        customer_name="Anna",
    )
    registered: list[tuple[str, str, str]] = []
    removed: list[str] = []

    async def fake_register(
        marketplace: Marketplace, started: AudibleLogin, code: str
    ) -> AudibleDevice:
        registered.append((marketplace.domain, started.serial, code))
        return AudibleDevice(**{**device.to_secret(), "serial": started.serial})

    async def fake_deregister(marketplace: Marketplace, old: AudibleDevice) -> None:
        removed.append(old.serial)

    monkeypatch.setattr(api, "register_device", fake_register)
    monkeypatch.setattr(api, "deregister_device", fake_deregister)
    async with login("anna"):
        pass
    created = await _create(
        client, owner="anna", source="audible", name="Merkzettel", audible={"marketplace": "uk"}
    )
    assert created["audible"] == {
        "marketplace": "uk",
        "connected": False,
        "customer_name": None,
        "device_name": None,
        "connected_at": None,
    }
    assert created["next_sync_at"] is None
    async with app.state.session_factory() as session:
        assert await session.scalar(select(Job).where(Job.kind == LISTS_SYNC)) is None
        row = await session.get(ImportList, created["id"])
        assert row is not None
        assert not is_due(row, utcnow())

    early = await client.post(
        f"/api/v1/lists/{created['id']}/audible/connect", json={"url": "https://x"}
    )
    assert early.status_code == 409
    started = await client.post(f"/api/v1/lists/{created['id']}/audible/login")
    assert started.status_code == 200, started.text
    assert started.json()["url"].startswith("https://www.amazon.co.uk/ap/signin?")
    wrong = await client.post(
        f"/api/v1/lists/{created['id']}/audible/connect", json={"url": "https://x"}
    )
    assert wrong.status_code == 422
    assert "fehlt der Code" in wrong.json()["detail"]

    pasted = "https://www.amazon.co.uk/ap/maplanding?openid.oa2.authorization_code=ANcode"
    connected = await client.post(
        f"/api/v1/lists/{created['id']}/audible/connect", json={"url": pasted}
    )
    assert connected.status_code == 200, connected.text
    body = connected.json()
    assert body["audible"]["connected"] is True
    assert body["audible"]["customer_name"] == "Anna"
    assert "SECRET" not in connected.text
    assert registered[0][0] == "co.uk"
    assert registered[0][2] == "ANcode"
    async with app.state.session_factory() as session:
        job = await session.scalar(select(Job).where(Job.kind == LISTS_SYNC))
        assert job is not None
        assert job.payload["list_id"] == created["id"]
        row = await session.get(ImportList, created["id"])
        assert row is not None
        assert "SECRET" not in str(row.config)
        assert "SECRET" not in (row.secret or "")
        assert is_due(row, utcnow())

    source.entries = [
        ListEntry(
            external_id=EYE.provider_id,
            title=EYE.title,
            asin=EYE.provider_id,
            editions=(ListEdition(asin=EYE.provider_id, language=EYE.language),),
        )
    ]
    await _sync(app, created["id"])
    items = await _items(client, created["id"])
    assert items[EYE.provider_id]["matched_by"] == "source"

    # Logging in again replaces the device, the old one leaves the Amazon account.
    await client.post(f"/api/v1/lists/{created['id']}/audible/login")
    again = await client.post(
        f"/api/v1/lists/{created['id']}/audible/connect", json={"url": pasted}
    )
    assert again.status_code == 200, again.text
    assert removed == [registered[0][1]]

    deleted = await client.delete(f"/api/v1/lists/{created['id']}")
    assert deleted.status_code == 204
    assert removed == [registered[0][1], registered[1][1]]

    other = await _create(client, owner="anna", goodreads=GOODREADS, name="Regal")
    refused = await client.post(f"/api/v1/lists/{other['id']}/audible/login")
    assert refused.status_code == 422
