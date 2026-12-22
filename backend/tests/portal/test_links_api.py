"""``GET /api/v1/links/audiobook``: the audiobook of a book, for Filmarr to link to."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.types import Language
from audioarr.db.models import Edition, LibraryItem
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.metadata.base import EditionMetadata
from tests.fakes import FakeMetadata, edition

from .conftest import Login

URL = "/api/v1/links/audiobook"
DUNE_DE = edition(
    "B0DUNEDE01",
    "Der Wüstenplanet",
    authors=("Frank Herbert",),
    narrators=("Reinhard Kuhnert",),
    language=Language.DE,
)
DUNE_EN = edition("B0DUNEEN01", "Dune", authors=("Frank Herbert",), language=Language.EN)
ASK = {"title": ["Der Wüstenplanet", "Dune"], "author": ["Frank Herbert"]}


@pytest.fixture
def catalogue(metadata: FakeMetadata) -> FakeMetadata:
    for one in (DUNE_DE, DUNE_EN):
        metadata.editions[one.provider_id] = one
    return metadata


async def test_the_audiobook_comes_with_where_to_open_it(
    client: httpx.AsyncClient, catalogue: FakeMetadata
) -> None:
    response = await client.get(URL, params=ASK)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "state": "found",
        "audiobook": {
            "asin": "B0DUNEDE01",
            "title": "Der Wüstenplanet",
            "authors": ["Frank Herbert"],
            "narrators": ["Reinhard Kuhnert"],
            "language": "de",
            "path": "/app/books/B0DUNEDE01",
            "owned": False,
            "requested": False,
        },
    }


async def test_the_preferred_language_decides_between_productions(
    client: httpx.AsyncClient, catalogue: FakeMetadata
) -> None:
    await client.patch("/api/v1/settings/general", json={"default_language": "en"})

    response = await client.get(URL, params=ASK)

    assert response.json()["audiobook"]["asin"] == "B0DUNEEN01"


async def test_a_book_that_is_not_there_is_none(
    client: httpx.AsyncClient, catalogue: FakeMetadata
) -> None:
    response = await client.get(
        URL, params={"title": ["Dune Messiah"], "author": ["Frank Herbert"]}
    )

    assert response.status_code == 200
    assert response.json() == {"state": "none", "audiobook": None}


async def test_a_wish_and_the_library_show(
    app: FastAPI, client: httpx.AsyncClient, catalogue: FakeMetadata
) -> None:
    wish = await client.post("/api/v1/wishes", json={"edition_asin": "B0DUNEDE01"})
    assert wish.status_code == 201, wish.text
    assert (await client.get(URL, params=ASK)).json()["audiobook"]["requested"] is True

    async with app.state.session_factory() as session:
        found = await session.scalar(select(Edition).where(Edition.asin == "B0DUNEDE01"))
        assert found is not None
        session.add(LibraryItem(book_id=found.book_id, edition_id=found.id, path="/books/Dune"))
        await session.commit()

    assert (await client.get(URL, params=ASK)).json()["audiobook"]["owned"] is True


async def test_a_title_and_an_author_are_needed(client: httpx.AsyncClient) -> None:
    assert (await client.get(URL, params={"title": ["Dune"]})).status_code == 422
    assert (await client.get(URL, params={"author": ["Frank Herbert"]})).status_code == 422


async def test_audible_failing_is_a_bad_gateway(
    app: FastAPI, client: httpx.AsyncClient, catalogue: FakeMetadata
) -> None:
    async def down(
        query: str, *, language: Language | None = None, limit: int = 20
    ) -> list[EditionMetadata]:
        raise IntegrationUnavailableError("Audible is down")

    catalogue.search = down  # type: ignore[method-assign]

    assert (await client.get(URL, params=ASK)).status_code == 502


async def test_only_admins_and_the_api_key_may_ask(
    login: Login, catalogue: FakeMetadata, anonymous_client: httpx.AsyncClient
) -> None:
    async with login("anna") as browser:
        assert (await browser.get(URL, params=ASK)).status_code == 403
    assert (await anonymous_client.get(URL, params=ASK)).status_code == 401
