"""Books Audible does not sell: created from what the folder says (``core/library/own_book.py``)."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.db.models import Edition, LibraryCheck, LibraryItem
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.metadata.books import BookHit

from ..fakes import FakeAdapters
from ..importer.conftest import make_files

AUDIO = b"ID3" + b"\x01" * 100

ASH_CYCLE = "Tamsin Vale/The Ash Cycle/01 - Aschenklingen"
VOYAGE = "Sam Ortega/Harbor Voyage II Return"

ASH_BLADES = {
    "title": "Aschenklingen",
    "authors": ["Tamsin Vale"],
    "series": "The Ash Cycle",
    "position": "1",
    "language": "de",
}


async def _folder(app: FastAPI, tmp_path: Path, path: str) -> int:
    """A folder of the library that no catalog knows."""
    make_files(tmp_path / "books" / path, {"a.mp3": AUDIO})
    await app.state.settings_store.update("library", {"root": str(tmp_path / "books")})
    async with app.state.session_factory() as session:
        item = LibraryItem(path=path, managed=False, files=[], detected={})
        session.add(item)
        await session.commit()
        return item.id


async def _create(client: httpx.AsyncClient, item_id: int, **data: Any) -> httpx.Response:
    return await client.post(f"/api/v1/inventory/items/{item_id}/own-book", json=data)


async def test_a_book_is_created_from_the_folder(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    item_id = await _folder(app, tmp_path, ASH_CYCLE)

    response = await _create(client, item_id, **ASH_BLADES)

    assert response.status_code == 200, response.text
    created = response.json()
    assert (created["title"], created["created"]) == ("Aschenklingen", True)
    book = (await client.get(f"/api/v1/books/{created['book_id']}")).json()
    assert (book["title"], book["language"]) == ("Aschenklingen", "de")
    assert [author["name"] for author in book["authors"]] == ["Tamsin Vale"]
    assert [(entry["name"], entry["position"]) for entry in book["series"]] == [
        ("The Ash Cycle", "1")
    ]
    assert [item["path"] for item in book["library_items"]] == [ASH_CYCLE]
    assert (await client.get("/api/v1/inventory/unmatched")).json() == []
    # Sorted like any book: the templates only add the language to the series folder.
    async with app.state.session_factory() as session:
        check = await session.scalar(
            select(LibraryCheck).where(LibraryCheck.library_item_id == item_id)
        )
    assert check is not None
    assert check.expected_path == "Tamsin Vale/The Ash Cycle (DE)/01 - Aschenklingen"
    assert check.sure is True


async def test_a_book_without_series_and_without_audible(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    item_id = await _folder(app, tmp_path, VOYAGE)

    response = await _create(
        client,
        item_id,
        title="Harbor Voyage II Return",
        authors=["Sam Ortega"],
        language="en",
    )

    assert response.status_code == 200, response.text
    book = (await client.get(f"/api/v1/books/{response.json()['book_id']}")).json()
    assert (book["series"], book["editions"], book["cover_url"]) == ([], [], None)


async def test_the_same_volume_is_the_same_book(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    first = await _folder(app, tmp_path, ASH_CYCLE)
    second = await _folder(app, tmp_path, "Tamsin Vale/The Ash Cycle (DE)/01 - Aschenklingen")
    one = (await _create(client, first, **ASH_BLADES)).json()

    two = (await _create(client, second, **{**ASH_BLADES, "title": "Andere Schreibweise"})).json()

    assert (two["book_id"], two["title"], two["created"]) == (
        one["book_id"],
        "Aschenklingen",
        False,
    )


async def test_the_same_standalone_title_is_the_same_book(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    first = await _folder(app, tmp_path, VOYAGE)
    second = await _folder(app, tmp_path, "Sam Ortega/Harbor Voyage II")
    data = {"title": "Harbor Voyage II", "authors": ["Sam Ortega"], "language": "en"}

    one = (await _create(client, first, **data)).json()
    two = (await _create(client, second, **data)).json()

    assert two["book_id"] == one["book_id"]


async def test_what_a_book_database_knows_is_kept(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    item_id = await _folder(app, tmp_path, ASH_CYCLE)

    created = await _create(
        client,
        item_id,
        **ASH_BLADES,
        isbn="9780000000002",
        publisher="Nordlicht",
        year=2020,
        cover_url="https://covers.example.com/aschenklingen.jpg",
        source="dnb",
    )

    assert created.status_code == 200, created.text
    book = (await client.get(f"/api/v1/books/{created.json()['book_id']}")).json()
    assert book["cover_url"] == "https://covers.example.com/aschenklingen.jpg"
    assert book["asin"] is None
    async with app.state.session_factory() as session:
        [edition] = (await session.scalars(select(Edition))).all()
    assert (edition.asin, edition.isbn, edition.publisher, edition.metadata_source) == (
        None,
        "9780000000002",
        "Nordlicht",
        "dnb",
    )


async def test_refusals(client: httpx.AsyncClient, app: FastAPI, tmp_path: Path) -> None:
    item_id = await _folder(app, tmp_path, ASH_CYCLE)

    refused: tuple[dict[str, Any], ...] = (
        {"title": " "},
        {"authors": []},
        {"authors": [" "]},
        {"language": None},
        {"position": "eins"},
        {"cover_url": "http://covers.example.com/a.jpg"},
    )
    for wrong in refused:
        response = await _create(client, item_id, **{**ASH_BLADES, **wrong})
        assert response.status_code == 422, (wrong, response.text)
    assert (await _create(client, 999, **ASH_BLADES)).status_code == 404

    assert (await _create(client, item_id, **ASH_BLADES)).status_code == 200
    # The folder has its book now.
    assert (await _create(client, item_id, **ASH_BLADES)).status_code == 409


async def test_only_for_admins(anonymous_client: httpx.AsyncClient) -> None:
    response = await anonymous_client.post("/api/v1/inventory/items/1/own-book", json=ASH_BLADES)
    assert response.status_code == 401


# --- the other sources -----------------------------------------------------------------------

FROM_DNB = BookHit(source="dnb", title="Aschenklingen", authors=["Tamsin Vale"], language="de")
FROM_HARDCOVER = BookHit(
    source="hardcover", title="The Ash Blade", authors=["Tamsin Vale"], series="The Ash Cycle"
)


@pytest.fixture
def adapters(app: FastAPI) -> FakeAdapters:
    fake = FakeAdapters()
    fake.fake_dnb.found = [FROM_DNB]
    fake.fake_hardcover.books_db.found = [FROM_HARDCOVER]
    app.state.adapters = fake
    return fake


async def _others(client: httpx.AsyncClient, **params: str) -> dict[str, Any]:
    response = await client.get("/api/v1/inventory/other-sources", params=params)
    assert response.status_code == 200, response.text
    answer: dict[str, Any] = response.json()
    return answer


async def test_the_national_library_is_asked(
    client: httpx.AsyncClient, adapters: FakeAdapters
) -> None:
    found = await _others(client, query="Aschenklingen Tamsin Vale", language="de")

    assert [hit["source"] for hit in found["hits"]] == ["dnb"]
    assert found["hits"][0]["title"] == "Aschenklingen"
    assert found["problems"] == []
    assert adapters.fake_dnb.queries == [("Aschenklingen Tamsin Vale", "de")]
    assert adapters.fake_hardcover.books_db.queries == []


@pytest.mark.parametrize(
    ("language", "order"), [("de", ["dnb", "hardcover"]), ("en", ["hardcover", "dnb"])]
)
async def test_hardcover_is_asked_too_when_it_is_on(
    client: httpx.AsyncClient,
    app: FastAPI,
    adapters: FakeAdapters,
    language: str,
    order: list[str],
) -> None:
    await app.state.settings_store.update("hardcover", {"enabled": True, "token": "hc-token-1234"})

    found = await _others(client, query="Aschen", language=language)

    assert [hit["source"] for hit in found["hits"]] == order


async def test_a_source_that_fails_does_not_hide_the_other(
    client: httpx.AsyncClient, app: FastAPI, adapters: FakeAdapters
) -> None:
    await app.state.settings_store.update("hardcover", {"enabled": True, "token": "hc-token-1234"})
    adapters.fake_dnb.error = IntegrationUnavailableError("Nationalbibliothek: nicht erreichbar")

    found = await _others(client, query="Aschen")

    assert [hit["source"] for hit in found["hits"]] == ["hardcover"]
    assert found["problems"] == ["Nationalbibliothek: nicht erreichbar"]


async def test_the_query_needs_two_characters(
    client: httpx.AsyncClient, adapters: FakeAdapters
) -> None:
    response = await client.get("/api/v1/inventory/other-sources", params={"query": "a"})
    assert response.status_code == 422
