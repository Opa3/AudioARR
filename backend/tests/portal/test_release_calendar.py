"""The release calendar of the request app over HTTP (``core/discover/calendar.py``)."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from audioarr.api.deps import get_metadata
from audioarr.core.catalog import add_series
from audioarr.core.monitoring import set_series_monitoring
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import Book, Edition, LibraryItem, Series
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.metadata.base import BrowseOrder, EditionMetadata
from tests.fakes import (
    RAD_1,
    RAD_2,
    RAD_3,
    RAD_BOX,
    FakeMetadata,
    edition,
    rad_der_zeit_series,
)

from .conftest import Login

TODAY = utcnow().date()


def _in(meta: EditionMetadata, days: int) -> EditionMetadata:
    return meta.model_copy(update={"release_date": TODAY + timedelta(days=days)})


OUT = _in(edition("B0OUT00001", "Schon da", narrators=("David Nathan",)), -10)
SOON = _in(edition("B0SOON0001", "Bald da", narrators=("David Nathan",)), 30)
LATER = _in(edition("B0LATER001", "Viel später", authors=("Anna Autorin",)), 200)
FAR = _in(edition("B0FAR00001", "In zwei Jahren"), 700)
ENGLISH = _in(edition("B0ENG00001", "Coming soon", language=Language.EN), 14)
RAD = (_in(RAD_1, -3000), _in(RAD_2, -20), _in(RAD_3, 60), _in(RAD_BOX, 90))
"""Volume 3 and the box of 1 to 3 are announced."""


class Shop(FakeMetadata):
    """Audible where the single books sell well, in the order OUT, SOON, LATER, FAR, ENGLISH,
    and the series does not."""

    down = False

    def __init__(self) -> None:
        super().__init__(
            editions=[OUT, SOON, LATER, FAR, ENGLISH, *RAD], series=[rad_der_zeit_series(*RAD)]
        )

    async def browse(
        self, *, language: Language, order: BrowseOrder, page: int = 0, limit: int = 50
    ) -> list[EditionMetadata]:
        if self.down:
            raise IntegrationUnavailableError("Audible: no answer")
        found = await super().browse(language=language, order=order, page=page, limit=limit)
        return [item for item in found if not item.series]


@pytest.fixture
def metadata(app: FastAPI) -> Shop:
    fake = Shop()
    app.dependency_overrides[get_metadata] = lambda: fake
    return fake


async def _calendar(client: httpx.AsyncClient, **params: str) -> dict[str, Any]:
    response = await client.get("/api/v1/discover/calendar", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _listed(body: dict[str, Any]) -> list[tuple[str, list[str]]]:
    return [(item["asin"], item["reasons"]) for item in body["items"]]


async def _series_in_library(app: FastAPI) -> None:
    """Volume 1 of the series is in the library, and the catalog knows all its volumes."""
    async with app.state.session_factory() as session:
        await add_series(session, rad_der_zeit_series(*RAD))
        owned = await session.scalar(select(Edition).where(Edition.asin == "B0RAD00001"))
        assert owned is not None
        session.add(LibraryItem(book_id=owned.book_id, edition_id=owned.id, path="Jordan/1"))
        await session.commit()


@pytest.mark.usefixtures("metadata")
async def test_announced_best_sellers_by_release_day(client: httpx.AsyncClient) -> None:
    body = await _calendar(client)

    assert body["language"] == "de"
    assert body["today"] == str(utcnow().date())
    assert body["incomplete"] is False
    # What is out, another language or more than a year away is not in the calendar.
    assert _listed(body) == [("B0SOON0001", ["bestseller"]), ("B0LATER001", ["bestseller"])]
    assert [item["release_date"] for item in body["items"]] == [
        str(TODAY + timedelta(days=30)),
        str(TODAY + timedelta(days=200)),
    ]
    assert body["items"][0]["wish"] is None
    assert body["items"][0]["monitored"] is False

    assert _listed(await _calendar(client, language="en")) == [("B0ENG00001", ["bestseller"])]
    far = await _calendar(client, days_ahead="730")
    assert [item["asin"] for item in far["items"]][-1] == "B0FAR00001"


@pytest.mark.usefixtures("metadata")
async def test_own_requests_and_watchlist(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        wished = await anna.post("/api/v1/wishes", json={"edition_asin": "B0LATER001"})
        assert wished.status_code == 201, wished.text
        watched = await anna.post("/api/v1/watchlist", json={"edition_asin": "B0RAD00003"})
        assert watched.status_code == 201, watched.text

        body = await _calendar(anna)

    assert _listed(body) == [
        ("B0SOON0001", ["bestseller"]),
        ("B0RAD00003", ["watchlist"]),
        ("B0LATER001", ["requested", "bestseller"]),
    ]
    later = body["items"][2]
    assert later["wish"]["status"] == "awaiting_approval"
    assert later["book_id"] is not None

    # Someone else sees the book as what it is for them, with the mark that it is requested.
    async with login("bert") as bert:
        other = await _calendar(bert)
    assert _listed(other) == [("B0SOON0001", ["bestseller"]), ("B0LATER001", ["bestseller"])]
    assert other["items"][1]["wish"] is not None
    # Admins see everyone's requests, as on the other pages.
    assert ("B0LATER001", ["requested", "bestseller"]) in _listed(await _calendar(client))


@pytest.mark.usefixtures("metadata")
async def test_a_waiting_request_says_when_its_search_starts(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    created = await client.post("/api/v1/wishes", json={"edition_asin": "B0SOON0001"})
    assert created.status_code == 201, created.text

    [soon, _later] = (await _calendar(client))["items"]

    assert soon["reasons"] == ["requested", "bestseller"]
    assert soon["progress"]["hint"] == "waiting_for_release"
    assert soon["progress"]["release_date"] == str(TODAY + timedelta(days=30))


@pytest.mark.usefixtures("metadata")
async def test_next_volumes_of_series_in_the_library(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    await _series_in_library(app)

    async with login("anna") as anna:
        body = await _calendar(anna)

    # The box of volumes 1 to 3 is no next volume.
    assert _listed(body) == [
        ("B0SOON0001", ["bestseller"]),
        ("B0RAD00003", ["series"]),
        ("B0LATER001", ["bestseller"]),
    ]
    volume = body["items"][1]
    assert volume["series"][0]["name"] == "Das Rad der Zeit"
    assert volume["series"][0]["position"] == "3"
    assert volume["monitored"] is False

    async with app.state.session_factory() as session:
        series = await session.scalar(select(Series))
        assert series is not None
        await set_series_monitoring(session, series, monitored=True, now=utcnow())
        await session.commit()
    assert (await _calendar(client))["items"][1]["monitored"] is True


@pytest.mark.usefixtures("metadata")
async def test_series_someone_asked_for_show_their_next_volumes(
    app: FastAPI, client: httpx.AsyncClient, login: Login
) -> None:
    async with app.state.session_factory() as session:
        await add_series(session, rad_der_zeit_series(*RAD))
        await session.commit()
    async with login("anna") as anna:
        wished = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        assert wished.status_code == 201, wished.text

        assert ("B0RAD00003", ["series"]) in _listed(await _calendar(anna))

    async with login("bert") as bert:
        assert "B0RAD00003" not in [asin for asin, _ in _listed(await _calendar(bert))]


@pytest.mark.usefixtures("metadata")
async def test_a_request_alone_does_not_make_a_book_the_next_volume(
    client: httpx.AsyncClient, login: Login
) -> None:
    async with login("anna") as anna:
        wished = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00003"})
        assert wished.status_code == 201, wished.text

        assert ("B0RAD00003", ["requested"]) in _listed(await _calendar(anna))


@pytest.mark.usefixtures("metadata")
async def test_favourite_narrators(client: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        await anna.post("/api/v1/discover/favorite-narrators", json={"name": "David Nathan"})

        body = await _calendar(anna)

    assert _listed(body)[0] == ("B0SOON0001", ["narrator", "bestseller"])
    assert body["items"][0]["narrator"] == "David Nathan"
    assert body["items"][1]["narrator"] is None


@pytest.mark.usefixtures("metadata")
async def test_the_calendar_shows_the_day_audioarr_acts_on(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await client.post("/api/v1/wishes", json={"edition_asin": "B0SOON0001"})
    async with app.state.session_factory() as session:
        book_id = await session.scalar(select(Edition.book_id).where(Edition.asin == "B0SOON0001"))
        # Corrected by hand: this is the day the search starts.
        await session.execute(
            update(Book).where(Book.id == book_id).values(release_date=TODAY + timedelta(days=45))
        )
        await session.commit()

    [soon, _later] = (await _calendar(client))["items"]

    assert soon["asin"] == "B0SOON0001"
    assert soon["release_date"] == str(TODAY + timedelta(days=45))


@pytest.mark.usefixtures("metadata")
async def test_books_in_the_library_are_left_out(app: FastAPI, client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/wishes", json={"edition_asin": "B0SOON0001"})
    async with app.state.session_factory() as session:
        found = await session.scalar(select(Edition).where(Edition.asin == "B0SOON0001"))
        assert found is not None
        session.add(LibraryItem(book_id=found.book_id, edition_id=found.id, path="Jordan/Bald"))
        await session.commit()

    assert [asin for asin, _ in _listed(await _calendar(client))] == ["B0LATER001"]


async def test_without_the_provider_the_calendar_shows_what_audioarr_knows(
    app: FastAPI, client: httpx.AsyncClient, metadata: Shop
) -> None:
    await _series_in_library(app)
    metadata.down = True

    body = await _calendar(client)

    assert body["incomplete"] is True
    assert _listed(body) == [("B0RAD00003", ["series"])]
