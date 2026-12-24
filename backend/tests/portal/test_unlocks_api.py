"""Unlock a book of the library for the own account in Audiobookshelf (``POST /unlocks``), and
which books the request app shows as locked (``audiobookshelf.only_own_books``)."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from audioarr.api.v1.discover import DiscoverHit, _same_book
from audioarr.core.catalog import add_edition
from audioarr.core.questions import ask_question
from audioarr.core.undo import UNDO_WINDOW
from audioarr.core.wishes import wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    BookUnlock,
    Job,
    LibraryItem,
    QuestionReason,
    User,
    Wish,
    WishStatus,
)
from audioarr.jobs.kinds import LIBRARY_TAG_REQUESTERS
from tests.fakes import RAD_1, RAD_2, RAD_3, WOT_DE

from .conftest import Login
from .test_roles_api import save_roles

pytestmark = pytest.mark.usefixtures("metadata")


async def _library(app: FastAPI) -> dict[str, int]:
    """Volume 1 came for Anna, volume 2 is there without her, volume 3 is not there. Returns
    the books by ASIN."""
    async with app.state.session_factory() as session:
        books = {
            metadata.provider_id: (await add_edition(session, metadata)).book_id
            for metadata in (RAD_1, RAD_2, RAD_3)
        }
        wish = await wish_book(
            session, await session.get_one(Book, books["B0RAD00001"]), requested_by="anna"
        )
        wish.status = WishStatus.FULFILLED
        for asin in ("B0RAD00001", "B0RAD00002"):
            session.add(LibraryItem(book_id=books[asin], path=asin, abs_item_id=f"li-{asin}"))
        await session.commit()
        return books


async def _limit(app: FastAPI, login: str) -> None:
    """AudioARR limited the account of ``login`` in Audiobookshelf to their books."""
    async with app.state.session_factory() as session:
        await session.execute(
            update(User).where(User.login == login).values(abs_limited_tag=f"Angefragt von {login}")
        )
        await session.commit()


async def _shown(browser: httpx.AsyncClient) -> dict[str, tuple[bool, bool]]:
    """(owned, locked) of the volumes the search shows, by ASIN. A locked book has no link
    into Audiobookshelf: the account could not open it."""
    hits = (await browser.get("/api/v1/catalog/search", params={"q": "Jordan"})).json()
    for hit in hits:
        assert not hit["locked"] or hit["library_url"] is None, hit
    return {hit["asin"]: (hit["owned"], hit["locked"]) for hit in hits if hit["asin"] in VOLUMES}


async def _link(browser: httpx.AsyncClient, asin: str) -> str | None:
    hits = (await browser.get("/api/v1/catalog/search", params={"q": "Jordan"})).json()
    link: str | None = next(hit["library_url"] for hit in hits if hit["asin"] == asin)
    return link


LINK = "https://abs.example.org/audiobookshelf/item/li-B0RAD00002"


VOLUMES = ("B0RAD00001", "B0RAD00002", "B0RAD00003")


async def _tag_jobs(app: FastAPI) -> list[Job]:
    """The tag runs queued for some books (``library.tag_requesters`` with ``book_ids``)."""
    async with app.state.session_factory() as session:
        jobs = await session.scalars(
            select(Job)
            .where(Job.kind == LIBRARY_TAG_REQUESTERS, Job.dedupe_key.is_(None))
            .order_by(Job.id)
        )
        return list(jobs)


async def _tag_runs(app: FastAPI) -> list[dict[str, Any]]:
    return [dict(job.payload) for job in await _tag_jobs(app)]


async def test_a_book_of_the_library_is_unlocked_for_oneself(
    app: FastAPI, client: httpx.AsyncClient, signed_in: httpx.AsyncClient, login: Login
) -> None:
    books = await _library(app)
    await app.state.settings_store.update(
        "audiobookshelf", {"url": "http://abs:13378", "public_url": "https://abs.example.org"}
    )
    async with login("anna") as anna:
        # Not limited (yet): nothing is locked.
        assert await _shown(anna) == {
            "B0RAD00001": (True, False),
            "B0RAD00002": (True, False),
            "B0RAD00003": (False, False),
        }
        assert await _link(anna, "B0RAD00002") == LINK
        await _limit(app, "anna")
        assert await _shown(anna) == {
            "B0RAD00001": (True, False),
            "B0RAD00002": (True, True),
            "B0RAD00003": (False, False),
        }
        assert await _link(anna, "B0RAD00002") is None
        before = await _tag_runs(app)

        response = await anna.post("/api/v1/unlocks", json={"book_id": books["B0RAD00002"]})
        assert response.status_code == 201, response.text
        assert response.json() == {"book_id": books["B0RAD00002"], "new": True, "library_url": LINK}
        assert await _tag_runs(app) == [*before, {"book_ids": [books["B0RAD00002"]]}]
        assert (await _shown(anna))["B0RAD00002"] == (True, False)
        assert await _link(anna, "B0RAD00002") == LINK

        again = await anna.post("/api/v1/unlocks", json={"book_id": books["B0RAD00002"]})
        assert again.status_code == 200
        assert again.json() == {"book_id": books["B0RAD00002"], "new": False, "library_url": LINK}
        assert len(await _tag_runs(app)) == len(before) + 1

        missing = await anna.post("/api/v1/unlocks", json={"book_id": books["B0RAD00003"]})
        assert missing.status_code == 409
        assert missing.json()["detail"] == "Das Buch ist nicht in der Bibliothek, frag es an"
        unknown = await anna.post("/api/v1/unlocks", json={"book_id": 999})
        assert unknown.status_code == 404

    # Ben's account is not limited, and Anna's unlock is hers alone.
    async with login("ben") as ben:
        assert (await _shown(ben))["B0RAD00002"] == (True, False)
        await _limit(app, "ben")
        assert (await _shown(ben))["B0RAD00002"] == (True, True)

    # The API key is nobody.
    refused = await client.post("/api/v1/unlocks", json={"book_id": books["B0RAD00002"]})
    assert refused.status_code == 400

    async with login("gast", groups=()) as gast:
        await save_roles(signed_in, default_role="guest")
        forbidden = await gast.post("/api/v1/unlocks", json={"book_id": books["B0RAD00002"]})
        assert forbidden.status_code == 403


async def _unlocks(app: FastAPI) -> set[tuple[str, int, str]]:
    """(login, book, reason) of every unlock."""
    async with app.state.session_factory() as session:
        rows = await session.execute(
            select(User.login, BookUnlock.book_id, BookUnlock.reason).join(
                User, User.id == BookUnlock.user_id
            )
        )
        return {(login, book_id, reason) for login, book_id, reason in rows}


async def test_a_series_request_unlocks_the_volumes_that_are_there(
    app: FastAPI, signed_in: httpx.AsyncClient, login: Login
) -> None:
    async with app.state.session_factory() as session:
        there = (await add_edition(session, RAD_2)).book_id
        session.add(LibraryItem(book_id=there, path="B0RAD00002", abs_item_id="li-2"))
        await session.commit()
    await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "helpers", "role": "approver"},
        ],
    )
    async with login("anna") as anna:
        await _limit(app, "anna")
        assert (await _shown(anna))["B0RAD00002"] == (True, True)
        before = await _tag_runs(app)
        created = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})
        assert created.status_code == 201, created.text
        assert await _unlocks(app) == {("anna", there, "series")}
        assert await _tag_runs(app) == [*before, {"book_ids": [there]}]
        assert (await _shown(anna))["B0RAD00002"] == (True, False)
        volume = created.json()["volumes"][0]

    # Someone who sees every request asks to be told about one volume: that unlocks nothing,
    # "Benachrichtige mich" needs no right to ask for books.
    async with login("ben", groups=("helpers",)) as ben:
        before = await _tag_runs(app)
        followed = await ben.put(f"/api/v1/wishes/{volume['id']}/notify", json={"notify": True})
        assert followed.status_code == 200, followed.text
        assert await _unlocks(app) == {("anna", there, "series")}
        assert await _tag_runs(app) == before


async def test_taking_a_series_request_back_locks_its_volumes_again(
    app: FastAPI, login: Login
) -> None:
    async with app.state.session_factory() as session:
        there = (await add_edition(session, RAD_2)).book_id
        session.add(LibraryItem(book_id=there, path="B0RAD00002", abs_item_id="li-2"))
        await session.commit()
    async with login("anna") as anna:
        await _limit(app, "anna")
        before = len(await _tag_jobs(app))
        created = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE, "undoable": True})
        assert created.status_code == 201, created.text
        assert await _unlocks(app) == {("anna", there, "series")}
        assert (await _shown(anna))["B0RAD00002"] == (True, False)
        # The tag waits until "Rückgängig" is over: nothing has happened in Audiobookshelf by
        # then.
        [run] = (await _tag_jobs(app))[before:]
        assert run.payload == {"book_ids": [there]}
        assert run.run_at > utcnow() + UNDO_WINDOW

        undone = await anna.post(f"/api/v1/wishes/{created.json()['id']}/undo")

        assert undone.status_code == 204, undone.text
        assert await _unlocks(app) == set()
        assert (await _shown(anna))["B0RAD00002"] == (True, True)


async def test_who_sees_the_requests_of_others_gets_no_link_to_a_locked_book(
    app: FastAPI, signed_in: httpx.AsyncClient, login: Login
) -> None:
    books = await _library(app)
    await app.state.settings_store.update(
        "audiobookshelf", {"url": "http://abs:13378", "public_url": "https://abs.example.org"}
    )
    await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "helpers", "role": "approver"},
        ],
    )
    hers = "https://abs.example.org/audiobookshelf/item/li-B0RAD00001"
    async with login("anna") as anna:
        await _limit(app, "anna")
        [mine] = (await anna.get("/api/v1/wishes")).json()
        assert mine["progress"]["library_url"] == hers

    async with login("ben", groups=("helpers",)) as ben:
        await _limit(app, "ben")
        [request] = (await ben.get("/api/v1/wishes")).json()
        assert request["requested_by"] == "anna"
        assert request["progress"]["library_url"] is None
        page = (await ben.get("/api/v1/discover/books/B0RAD00001")).json()["book"]
        assert (page["locked"], page["library_url"]) == (True, None)
        report = await ben.post(
            "/api/v1/reports", json={"book_id": books["B0RAD00002"], "reason": "other"}
        )
        assert report.status_code == 201, report.text
        assert report.json()["library_url"] is None

        # Unlocked for ben, his account shows them: the links are back.
        for asin in ("B0RAD00001", "B0RAD00002"):
            unlocked = await ben.post("/api/v1/unlocks", json={"book_id": books[asin]})
            assert unlocked.status_code == 201, unlocked.text
        [request] = (await ben.get("/api/v1/wishes")).json()
        assert request["progress"]["library_url"] == hers
        page = (await ben.get("/api/v1/discover/books/B0RAD00001")).json()["book"]
        assert (page["locked"], page["library_url"]) == (False, hers)
        shown = await ben.get(f"/api/v1/reports/{report.json()['id']}")
        assert shown.json()["library_url"] == LINK


async def test_listening_now_to_the_book_in_the_library_tags_it_at_once(
    app: FastAPI, login: Login
) -> None:
    async with login("anna") as anna:
        wish = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    async with app.state.session_factory() as session:
        there = await session.get_one(Book, (await add_edition(session, RAD_1)).book_id)
        session.add(LibraryItem(book_id=there.id, path="Robert Jordan/Drohende Schatten"))
        searching = await session.get_one(Wish, wish["id"])
        searching.status = WishStatus.PENDING  # approved, AudioARR searches
        question = await ask_question(
            session,
            searching,
            QuestionReason.IN_LIBRARY,
            by=None,
            offer_book=there,
        )
        await session.commit()

    async with login("anna") as anna:
        before = await _tag_runs(app)
        # "Ja, jetzt hören".
        answered = await anna.post(
            f"/api/v1/questions/{question.id}/answer", json={"answer": "yes"}
        )
        assert answered.status_code == 200, answered.text
        assert await _tag_runs(app) == [*before, {"book_ids": [there.id]}]
        undone = await anna.delete(f"/api/v1/questions/{question.id}/answer")
        assert undone.status_code == 200, undone.text
        assert len(await _tag_runs(app)) == len(before) + 1


def test_another_production_of_a_locked_book_is_locked_too() -> None:
    known = DiscoverHit(
        asin="B0RAD00001",
        title="Drohende Schatten",
        subtitle=None,
        authors=["Robert Jordan"],
        narrators=[],
        series=[],
        language="de",
        abridged=None,
        kind=None,
        runtime_minutes=None,
        release_date=None,
        cover_url=None,
        book_id=1,
        wish=None,
        owned=True,
        locked=True,
    )
    unseen = known.model_copy(update={"asin": "B0RAD0000X", "book_id": None, "owned": False})
    unseen = unseen.model_copy(update={"locked": False})
    _, other = _same_book([known, unseen])
    assert (other.book_id, other.owned, other.locked, other.library_url) == (1, True, True, None)
