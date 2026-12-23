from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AudioFormat,
    Author,
    Book,
    BookAuthor,
    LibraryItem,
    Wish,
    WishStatus,
)

from ..fakes import WOT_DE, FakeMetadata


async def _own(
    app: FastAPI, book_id: int, *, missing: bool = False, abs_item_id: str | None = None
) -> int:
    async with app.state.session_factory() as session:
        item = LibraryItem(
            book_id=book_id,
            path=f"Robert Jordan/{book_id}",
            is_missing=missing,
            abs_item_id=abs_item_id,
        )
        session.add(item)
        await session.commit()
        return item.id


async def _series_wish(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})
    assert response.status_code == 201
    wish: dict[str, Any] = response.json()
    return wish


async def test_books_carry_their_state(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _series_wish(client)
    first, second, third = (volume["book"]["id"] for volume in wish["volumes"])
    item_id = await _own(app, first)
    await client.delete(f"/api/v1/wishes/{wish['volumes'][2]['id']}")

    response = await client.get("/api/v1/library/books")

    assert response.status_code == 200
    books = {book["id"]: book for book in response.json()}
    assert books[first]["state"] == "owned"
    assert books[first]["library_item_id"] == item_id
    # An open wish stays visible next to an owned item, but owned wins.
    assert books[first]["wish"] is not None
    assert books[second]["state"] == "wished"
    assert books[second]["wish"]["id"] == wish["volumes"][1]["id"]
    assert books[third]["state"] == "missing"
    assert books[third]["wish"] is None
    assert books[second]["authors"][0]["name"] == "Robert Jordan"
    assert books[second]["series"][0]["position"] == "2"


async def test_books_filter_by_state_text_and_language(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _series_wish(client)
    first = wish["volumes"][0]["book"]["id"]
    await _own(app, first)
    await client.post("/api/v1/wishes", json={"edition_asin": "B0EYE00001"})

    async def titles(**params: str) -> list[str]:
        response = await client.get("/api/v1/library/books", params=params)
        assert response.status_code == 200
        return [book["title"] for book in response.json()]

    assert await titles(state="owned") == ["Drohende Schatten"]
    assert await titles(state="wished", language="de") == [
        "Die Hoffnung des Drachen",
        "Die Jagd beginnt",
    ]
    # A series wish takes all volumes into the catalog, the omnibus too.
    assert await titles(state="missing") == ["Das Rad der Zeit: Band 1 bis 3"]
    assert await titles(q="eye") == ["The Eye of the World"]
    assert "Drohende Schatten" in await titles(q="jordan", language="de")
    assert (await client.get("/api/v1/library/books", params={"state": "lost"})).status_code == 422


async def _catalog(app: FastAPI, *books: tuple[str, str, date | None]) -> dict[str, int]:
    """Books given as title, author and release day; the id of each by its title."""
    async with app.state.session_factory() as session:
        authors: dict[str, Author] = {}
        rows = []
        for title, name, day in books:
            author = authors.setdefault(name, Author(name=name))
            book = Book(title=title, language=Language.DE, release_date=day)
            book.author_links.append(BookAuthor(author=author, position=0))
            rows.append(book)
        session.add_all(rows)
        await session.commit()
        return {book.title: book.id for book in rows}


async def _added(app: FastAPI, book_id: int, day: int, *, missing: bool = False) -> None:
    async with app.state.session_factory() as session:
        session.add(
            LibraryItem(
                book_id=book_id,
                path=f"{book_id}/{day}",
                is_missing=missing,
                created_at=datetime(2026, 12, day, 8, tzinfo=UTC),
            )
        )
        await session.commit()


async def test_books_sort_by_title_author_and_release(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await _catalog(
        app,
        ("Zorn", "Berta Özil", date(2020, 5, 1)),
        ("Ärger", "Zoe Adam", date(2024, 5, 1)),
        ("Offen", "Özlem Berg", None),
        ("angst", "Berta Özil", date(2200, 1, 1)),
        ("Morgen", "Paul Zander", date(2099, 1, 1)),
    )

    async def titles(**params: str) -> list[str]:
        response = await client.get("/api/v1/library/books", params=params)
        assert response.status_code == 200
        return [book["title"] for book in response.json()]

    by_title = ["angst", "Ärger", "Morgen", "Offen", "Zorn"]
    assert await titles() == by_title
    assert await titles(sort="title") == by_title
    assert await titles(sort="author") == ["angst", "Zorn", "Offen", "Morgen", "Ärger"]
    # Announced without a day (2200 at Audible) counts as no day.
    assert await titles(sort="released") == ["Morgen", "Ärger", "Zorn", "angst", "Offen"]
    assert (await client.get("/api/v1/library/books", params={"sort": "size"})).status_code == 422

    books = (await client.get("/api/v1/library/books", params={"sort": "released"})).json()
    assert [book["release_date"] for book in books] == [
        "2099-01-01",
        "2024-05-01",
        "2020-05-01",
        None,
        None,
    ]


async def test_books_sort_by_when_they_came(app: FastAPI, client: httpx.AsyncClient) -> None:
    ids = await _catalog(
        app,
        ("Alt", "Anna", None),
        ("Neu", "Anna", None),
        ("Wieder da", "Berta", None),
        ("Weg", "Berta", None),
        ("Nie da", "Clara", None),
    )
    await _added(app, ids["Alt"], 1)
    await _added(app, ids["Neu"], 20)
    # A second folder counts from its own day, one that is gone does not count.
    await _added(app, ids["Wieder da"], 2)
    await _added(app, ids["Wieder da"], 10)
    await _added(app, ids["Wieder da"], 22, missing=True)
    await _added(app, ids["Weg"], 21, missing=True)

    books = (await client.get("/api/v1/library/books", params={"sort": "added"})).json()

    assert [(book["title"], (book["added_at"] or "")[:10]) for book in books] == [
        ("Neu", "2026-12-20"),
        ("Wieder da", "2026-12-10"),
        ("Alt", "2026-12-01"),
        ("Nie da", ""),
        ("Weg", ""),
    ]
    # Page by page the order stays.
    paged = []
    for offset in range(5):
        params = {"sort": "added", "limit": "1", "offset": str(offset)}
        [book] = (await client.get("/api/v1/library/books", params=params)).json()
        paged.append(book["title"])
    assert paged == [book["title"] for book in books]

    authors = (await client.get("/api/v1/library/authors")).json()
    assert [(author["name"], (author["added_at"] or "")[:10]) for author in authors] == [
        ("Anna", "2026-12-20"),
        ("Berta", "2026-12-10"),
        ("Clara", ""),
    ]


async def test_search_ignores_capitals_and_umlauts(app: FastAPI, client: httpx.AsyncClient) -> None:
    await _catalog(app, ("Über 100% Größe", "Özlem Berg", None), ("Anderes", "Paul", None))

    for q in ("über", "ÜBER", "uber", "grösse", "100%", "özlem", "OZLEM"):
        books = (await client.get("/api/v1/library/books", params={"q": q})).json()
        assert [book["title"] for book in books] == ["Über 100% Größe"], q
    # A percent sign is a letter like any other.
    assert (await client.get("/api/v1/library/books", params={"q": "1%0"})).json() == []
    authors = (await client.get("/api/v1/library/authors", params={"q": "ozl"})).json()
    assert [author["name"] for author in authors] == ["Özlem Berg"]


async def test_missing_item_does_not_count_as_owned(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _series_wish(client)
    first = wish["volumes"][0]["book"]["id"]
    await client.delete(f"/api/v1/wishes/{wish['id']}")
    await _own(app, first, missing=True)

    books = (await client.get("/api/v1/library/books", params={"state": "missing"})).json()

    assert first in [book["id"] for book in books]


async def test_authors_with_counts(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _series_wish(client)
    await _own(app, wish["volumes"][0]["book"]["id"])
    await client.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})

    response = await client.get("/api/v1/library/authors")

    assert response.status_code == 200
    authors = {author["name"]: author for author in response.json()}
    assert list(authors) == ["Anna Autorin", "Robert Jordan"]
    jordan = authors["Robert Jordan"]
    # Three volumes and the omnibus.
    assert (jordan["books"], jordan["owned"], jordan["wished"], jordan["missing"]) == (4, 1, 2, 1)
    assert jordan["series"] == 1
    assert authors["Anna Autorin"]["wished"] == 1

    found = (await client.get("/api/v1/library/authors", params={"q": "anna"})).json()
    assert [author["name"] for author in found] == ["Anna Autorin"]


async def test_author_detail_lists_series_and_standalone_books(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _series_wish(client)
    await _own(app, wish["volumes"][0]["book"]["id"])
    await client.delete(f"/api/v1/wishes/{wish['volumes'][2]['id']}")
    authors = (await client.get("/api/v1/library/authors")).json()
    author_id = authors[0]["id"]

    response = await client.get(f"/api/v1/library/authors/{author_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Robert Jordan"
    [series] = body["series_list"]
    assert series["name"] == "Das Rad der Zeit"
    assert series["wish"]["id"] == wish["id"]
    # Volume 3 and the omnibus are missing, only volume 3 is a gap.
    assert (series["books"], series["owned"], series["wished"], series["missing"]) == (4, 1, 1, 2)
    assert series["gaps"] == 1
    assert body["standalone"] == []

    assert (await client.get("/api/v1/library/authors/999")).status_code == 404


async def test_standalone_books_of_an_author(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    await client.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})
    [author] = (await client.get("/api/v1/library/authors", params={"q": "anna"})).json()

    body = (await client.get(f"/api/v1/library/authors/{author['id']}")).json()

    assert body["series_list"] == []
    assert [book["title"] for book in body["standalone"]] == ["Ein Einzelband"]
    assert body["standalone"][0]["state"] == "wished"


async def test_library_needs_login(anonymous_client: httpx.AsyncClient) -> None:
    assert (await anonymous_client.get("/api/v1/library/books")).status_code == 401


async def _release(app: FastAPI, book_id: int, day: date | None) -> None:
    async with app.state.session_factory() as session:
        book = await session.get(Book, book_id)
        assert book is not None
        book.release_date = day
        await session.commit()


async def test_calendar_lists_recent_and_announced_books(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _series_wish(client)
    first, second, third = (volume["book"]["id"] for volume in wish["volumes"])
    today = utcnow().date()
    await _release(app, first, today - timedelta(days=400))  # too old
    await _release(app, second, today + timedelta(days=20))
    await _release(app, third, today - timedelta(days=3))
    await _own(app, third)
    series_id = wish["series"]["id"]
    await client.put(f"/api/v1/series/{series_id}/monitoring", json={"monitored": True})

    response = await client.get("/api/v1/library/calendar")

    assert response.status_code == 200
    entries = response.json()
    assert [(entry["id"], entry["state"]) for entry in entries] == [
        (third, "owned"),
        (second, "wished"),
    ]
    assert entries[1]["release_date"] == (today + timedelta(days=20)).isoformat()
    assert all(entry["monitored"] for entry in entries)

    narrow = await client.get("/api/v1/library/calendar?days_back=0&days_ahead=10")
    assert narrow.json() == []


async def test_wanted_lists_waiting_wishes_announced_ones_last(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _series_wish(client)
    first, second, third = wish["volumes"]
    today = utcnow().date()
    await _release(app, first["book"]["id"], today + timedelta(days=5))
    searched = utcnow() - timedelta(hours=1)
    async with app.state.session_factory() as session:
        row = await session.get(Wish, second["id"])
        assert row is not None
        row.status = WishStatus.NOT_FOUND
        row.last_searched_at = searched
        await session.commit()
    await client.delete(f"/api/v1/wishes/{third['id']}")

    response = await client.get("/api/v1/library/wanted")

    assert response.status_code == 200
    entries = response.json()
    assert [entry["wish_id"] for entry in entries] == [second["id"], first["id"]]
    assert entries[0]["waiting_for_release"] is False
    assert entries[0]["next_search_at"] is not None  # after the search interval
    assert entries[1]["waiting_for_release"] is True
    assert entries[1]["next_search_at"] is None


async def test_an_owned_book_below_its_profile_can_be_upgraded(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = await _series_wish(client)
    first, second, _ = (volume["book"]["id"] for volume in wish["volumes"])
    for volume in wish["volumes"]:
        await client.delete(f"/api/v1/wishes/{volume['id']}")
    item_id = await _own(app, first)
    await _own(app, second)
    async with app.state.session_factory() as session:
        item = await session.get(LibraryItem, item_id)
        assert item is not None
        item.audio_format = AudioFormat.MP3
        second_item = await session.scalar(select(LibraryItem).where(LibraryItem.book_id == second))
        assert second_item is not None
        second_item.audio_format = AudioFormat.M4B
        await session.commit()

    books = {book["id"]: book for book in (await client.get("/api/v1/library/books")).json()}
    assert (books[first]["upgradable"], books[second]["upgradable"]) == (True, False)
    series = (await client.get(f"/api/v1/series/{wish['series']['id']}")).json()
    assert [volume["upgradable"] for volume in series["volumes"]] == [True, False, False, False]

    response = await client.post("/api/v1/wishes", json={"book_id": first, "upgrade": True})
    assert response.status_code == 201, response.text
    upgrade = response.json()
    assert upgrade["replaces"] == {
        "library_item_id": item_id,
        "path": f"Robert Jordan/{first}",
        "quality": "MP3",
    }
    # With an open upgrade wish the book is not offered again.
    books = {book["id"]: book for book in (await client.get("/api/v1/library/books")).json()}
    assert books[first]["upgradable"] is False
    assert books[first]["wish"]["id"] == upgrade["id"]

    not_needed = await client.post("/api/v1/wishes", json={"book_id": second, "upgrade": True})
    assert not_needed.status_code == 409
    assert "erfüllt das Profil" in not_needed.json()["detail"]["message"]
    assert (
        await client.post(
            "/api/v1/wishes", json={"series_id": wish["series"]["id"], "upgrade": True}
        )
    ).status_code == 422


async def test_owned_books_link_to_the_public_address_of_audiobookshelf(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    """The links open Audiobookshelf under its public address, never the internal one."""
    await app.state.settings_store.update(
        "audiobookshelf",
        {"url": "http://10.0.0.5:13378", "public_url": "https://abs.example.org"},
    )
    wish = await _series_wish(client)
    first, second, _ = (volume["book"]["id"] for volume in wish["volumes"])
    await _own(app, first, abs_item_id="li-first")
    await _own(app, second)  # not in Audiobookshelf yet: no identifier, no link
    await client.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})
    standalone = (await client.get("/api/v1/library/books", params={"q": "Einzelband"})).json()[0][
        "id"
    ]
    await _own(app, standalone, abs_item_id="li-alone")

    books = {book["id"]: book for book in (await client.get("/api/v1/library/books")).json()}
    assert books[first]["library_url"] == "https://abs.example.org/audiobookshelf/item/li-first"
    assert books[second]["library_url"] is None
    series = (await client.get(f"/api/v1/series/{wish['series']['id']}")).json()
    assert series["volumes"][0]["library_url"] == books[first]["library_url"]
    [anna] = (await client.get("/api/v1/library/authors", params={"q": "anna"})).json()
    author = (await client.get(f"/api/v1/library/authors/{anna['id']}")).json()
    assert author["standalone"][0]["library_url"] == (
        "https://abs.example.org/audiobookshelf/item/li-alone"
    )

    # Without a public address the links use the connection address.
    await app.state.settings_store.update("audiobookshelf", {"public_url": ""})
    books = {book["id"]: book for book in (await client.get("/api/v1/library/books")).json()}
    assert books[first]["library_url"] == "http://10.0.0.5:13378/audiobookshelf/item/li-first"
