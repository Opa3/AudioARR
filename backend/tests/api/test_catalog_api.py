import httpx
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.api.deps import get_metadata
from audioarr.api.v1 import catalog
from audioarr.db.models import Edition, LibraryItem, Series
from audioarr.integrations.library.base import LibrarySearchHit
from audioarr.integrations.metadata.fallback import WithLibraryFallback

from ..fakes import WOT_DE, WOT_EN, DownMetadata, FakeLibraryTarget, FakeMetadata, edition


async def test_search_marks_known_and_wished_books(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00001"})).json()

    response = await client.get("/api/v1/catalog/search", params={"q": "Robert Jordan"})

    assert response.status_code == 200
    hits = {hit["asin"]: hit for hit in response.json()}
    assert hits["B0RAD00001"]["wish"] == {
        "id": wish["id"],
        "status": "pending",
        "mine": True,
        "asks_you": False,
    }
    assert hits["B0RAD00001"]["book_id"] == wish["book"]["id"]
    assert hits["B0RAD00002"]["book_id"] is None
    assert hits["B0RAD00002"]["series"] == [
        {"name": "Das Rad der Zeit", "position": "2", "asin": WOT_DE}
    ]
    assert not any(hit["owned"] for hit in hits.values())


async def test_other_production_of_an_owned_book_counts_as_owned(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    """The library holds the unabridged volume 2. The abridged production has another ASIN
    that AudioARR has never seen: it is the same book, so it is in the library too, and
    asking for it is refused with exactly that."""
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
    await client.delete(f"/api/v1/wishes/{wish['id']}")
    async with app.state.session_factory() as session:
        owned = await session.scalar(select(Edition).where(Edition.asin == "B0RAD00002"))
        assert owned is not None
        session.add(LibraryItem(book_id=owned.book_id, edition_id=owned.id, path="Rad/02"))
        await session.commit()

    hits = {
        hit["asin"]: hit
        for hit in (
            await client.get("/api/v1/catalog/search", params={"q": "Robert Jordan"})
        ).json()
    }
    refused = await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD0002K"})

    assert hits["B0RAD00002"]["owned"] is True
    assert hits["B0RAD0002K"]["owned"] is True
    assert hits["B0RAD0002K"]["book_id"] == owned.book_id
    assert hits["B0RAD00003"]["owned"] is False
    assert refused.status_code == 409
    assert refused.json()["detail"]["library_item_id"] is not None


async def test_other_production_of_a_wished_book_shows_the_wish(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()

    hits = {
        hit["asin"]: hit
        for hit in (
            await client.get("/api/v1/catalog/search", params={"q": "Robert Jordan"})
        ).json()
    }

    assert hits["B0RAD0002K"]["wish"] == {
        "id": wish["id"],
        "status": "pending",
        "mine": True,
        "asks_you": False,
    }
    assert hits["B0RAD00001"]["wish"] is None


async def test_search_by_language(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    response = await client.get(
        "/api/v1/catalog/search", params={"q": "Robert Jordan", "language": "en"}
    )

    assert [hit["asin"] for hit in response.json()] == ["B0EYE00001"]


async def test_series_preview_counts_missing_volumes(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00003"})

    response = await client.get(f"/api/v1/catalog/series/{WOT_DE}")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Das Rad der Zeit"
    assert body["series_id"] is not None
    assert body["wish"] is None
    # Volume 3 is wished, the omnibus is never counted.
    assert body["missing"] == 2
    assert len(body["volumes"]) == 4


async def test_series_preview_saves_nothing(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    body = (await client.get(f"/api/v1/catalog/series/{WOT_DE}")).json()

    assert body["series_id"] is None
    assert (await client.get("/api/v1/catalog/series/B0UNKNOWN0")).status_code == 404


async def test_book_and_series_detail(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    wish = (await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
    book_id = wish["volumes"][1]["book"]["id"]
    series_id = wish["series"]["id"]
    await client.post("/api/v1/wishes", json={"book_id": book_id})  # conflict, ignored

    book = (await client.get(f"/api/v1/books/{book_id}")).json()
    assert book["title"] == "Die Jagd beginnt"
    assert [edition["asin"] for edition in book["editions"]] == ["B0RAD00002"]
    assert book["wishes"][0]["status"] == "pending"
    assert book["library_items"] == []

    series = (await client.get(f"/api/v1/series/{series_id}")).json()
    assert [volume["position"] for volume in series["volumes"]] == ["1", "1-3", "2", "3"]
    assert series["wish"]["id"] == wish["id"]
    assert series["volumes"][1]["wish"] is None
    assert series["volumes"][2]["wish"] is not None

    assert (await client.get("/api/v1/books/999")).status_code == 404
    assert (await client.get("/api/v1/series/999")).status_code == 404


async def test_series_search_groups_the_books_by_series(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    response = await client.get("/api/v1/catalog/series-search", params={"q": "Robert Jordan"})

    assert response.status_code == 200
    body = response.json()
    assert [hit["asin"] for hit in body] == [WOT_DE, WOT_EN]
    german = body[0]
    assert german["name"] == "Das Rad der Zeit"
    assert german["language"] == "de"
    assert german["authors"] == ["Robert Jordan"]
    # Volumes 1, 2, 3, the omnibus and the abridged volume 2 are hits.
    assert german["matches"] == 5
    assert german["volumes"] == 4
    assert german["series_id"] is None
    assert german["wish"] is None
    assert body[1]["language"] == "en"


async def test_series_search_by_language(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    response = await client.get(
        "/api/v1/catalog/series-search", params={"q": "Jordan", "language": "en"}
    )

    assert [(hit["name"], hit["language"]) for hit in response.json()] == [
        ("The Wheel of Time", "en")
    ]


def test_series_with_the_words_in_the_name_come_first() -> None:
    other = edition("B0OTHER001", "Rad", series=(("Andere Reihe", "1", "B0OTHER000"),))
    lots = [
        edition(f"B0OTHER00{n}", "Rad", series=(("Andere Reihe", str(n), "B0OTHER000"),))
        for n in range(2, 5)
    ]
    named = edition("B0NAMED001", "Rad", series=(("Das Rad der Zeit", "2.5", WOT_DE),))

    groups = catalog._rank(catalog._group_by_series([other, *lots, named]), "rad der zeit")

    assert [group.name for group in groups] == ["Das Rad der Zeit", "Andere Reihe"]
    assert groups[1].cover_url() == "https://covers.test/B0OTHER001.jpg"
    assert catalog._position_key("2,5") == 2.5
    assert catalog._position_key("1-3") == 1.0
    assert catalog._position_key("Sonderband") == float("inf")


async def test_series_search_shows_a_series_wish(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    wish = (await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()

    body = (await client.get("/api/v1/catalog/series-search", params={"q": "Rad der Zeit"})).json()

    assert body[0]["series_id"] is not None
    assert body[0]["wish"] == {
        "id": wish["id"],
        "status": wish["status"],
        "mine": True,
        "asks_you": False,
    }


async def test_series_search_without_series_is_empty(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    response = await client.get("/api/v1/catalog/series-search", params={"q": "Einzelband"})

    assert response.json() == []


async def test_without_audible_hits_come_from_audiobookshelf_and_can_be_wished(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    library = FakeLibraryTarget()
    library.search_hits["audible.de"] = [
        LibrarySearchHit(
            title="Die Jagd beginnt",
            author="Robert Jordan",
            asin="B0RAD00002",
            series=[("Das Rad der Zeit", "2")],
            language="German",
            abridged=False,
        )
    ]
    provider = WithLibraryFallback(DownMetadata(), lambda: library)
    app.dependency_overrides[get_metadata] = lambda: provider

    response = await client.get(
        "/api/v1/catalog/search", params={"q": "Die Jagd beginnt", "language": "de"}
    )

    assert response.status_code == 200, response.text
    [hit] = response.json()
    assert (hit["asin"], hit["source"]) == ("B0RAD00002", "audiobookshelf")
    assert hit["series"] == [{"name": "Das Rad der Zeit", "position": "2", "asin": None}]

    wished = await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})

    assert wished.status_code == 201, wished.text
    async with app.state.session_factory() as session:
        edition = await session.scalar(select(Edition).where(Edition.asin == "B0RAD00002"))
        series = await session.scalar(select(Series))
    assert edition is not None and edition.metadata_source == "audiobookshelf"
    assert series is not None and (series.name, series.audible_id) == ("Das Rad der Zeit", None)
