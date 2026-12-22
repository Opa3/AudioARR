"""Corrections by hand in the catalog (used by AP-103): book fields and locked volume numbers."""

from datetime import date

import httpx
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition
from audioarr.db.models import HistoryEvent, SeriesBook

from ..fakes import WOT_DE, FakeMetadata


async def _series(client: httpx.AsyncClient) -> tuple[int, dict[str, int]]:
    """The German series wished as a whole: series id and book ids by title."""
    wish = (await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
    books = {volume["book"]["title"]: volume["book"]["id"] for volume in wish["volumes"]}
    return wish["series"]["id"], books


async def test_book_fields_are_corrected_and_kept_against_a_fetch(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    _series_id, books = await _series(client)
    book_id = books["Die Jagd beginnt"]

    response = await client.patch(
        f"/api/v1/books/{book_id}",
        json={
            "subtitle": "  Das Rad der Zeit 2 ",
            "description": "Rand und seine Freunde jagen das Horn.",
            "release_date": "1993-05-01",
        },
    )

    assert response.status_code == 200
    book = response.json()
    assert book["title"] == "Die Jagd beginnt"
    assert book["subtitle"] == "Das Rad der Zeit 2"
    assert book["description"] == "Rand und seine Freunde jagen das Horn."
    assert book["release_date"] == "1993-05-01"

    edition = metadata.editions["B0RAD00002"].model_copy(
        update={"subtitle": "Anderer Untertitel", "release_date": date(2020, 1, 1)}
    )
    async with app.state.session_factory() as session:
        await add_edition(session, edition)
        await session.commit()
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "book.edited")
        )

    again = (await client.get(f"/api/v1/books/{book_id}")).json()
    assert again["subtitle"] == "Das Rad der Zeit 2"
    assert again["release_date"] == "1993-05-01"
    assert event is not None
    assert event.book_id == book_id
    assert event.data == {"fields": ["subtitle", "description", "release_date"]}


async def test_nothing_sent_changes_nothing_and_null_empties_a_field(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    _series_id, books = await _series(client)
    book_id = books["Die Jagd beginnt"]
    await client.patch(f"/api/v1/books/{book_id}", json={"subtitle": "Teil 2"})

    same = await client.patch(f"/api/v1/books/{book_id}", json={"subtitle": "Teil 2"})
    emptied = await client.patch(f"/api/v1/books/{book_id}", json={"subtitle": None})

    assert same.json()["subtitle"] == "Teil 2"
    assert emptied.json()["subtitle"] is None
    async with app.state.session_factory() as session:
        events = (
            await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "book.edited")
            )
        ).all()
    assert len(events) == 2


async def test_wrong_book_changes_are_refused(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    _series_id, books = await _series(client)
    url = f"/api/v1/books/{books['Die Jagd beginnt']}"

    assert (await client.patch(url, json={"title": "  "})).status_code == 422
    assert (await client.patch(url, json={"title": None})).status_code == 422
    assert (await client.patch(url, json={"language": "en"})).status_code == 422
    assert (await client.patch(url, json={"folder_name": "x"})).status_code == 422
    assert (await client.patch("/api/v1/books/999", json={"subtitle": "x"})).status_code == 404


async def test_a_volume_number_set_by_hand_stays_until_unlocked(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id, books = await _series(client)
    book_id = books["Die Jagd beginnt"]
    url = f"/api/v1/series/{series_id}/books/{book_id}"

    response = await client.patch(url, json={"position": "2,5"})

    assert response.status_code == 200
    volume = next(v for v in response.json()["volumes"] if v["book"]["id"] == book_id)
    assert volume["position"] == "2.5"
    assert volume["position_locked"] is True

    async def fetch_again() -> SeriesBook:
        session: AsyncSession
        async with app.state.session_factory() as session:
            await add_edition(session, metadata.editions["B0RAD00002"].model_copy(deep=True))
            await session.commit()
            return await session.get_one(SeriesBook, {"series_id": series_id, "book_id": book_id})

    kept = await fetch_again()
    assert (kept.position, kept.position_sort, kept.position_locked) == ("2.5", 2.5, True)

    # Locking alone keeps the number; unlocking hands it back to Audible.
    await client.patch(url, json={"locked": True})
    unlocked = await client.patch(url, json={"locked": False})
    volume = next(v for v in unlocked.json()["volumes"] if v["book"]["id"] == book_id)
    assert (volume["position"], volume["position_locked"]) == ("2.5", False)
    back = await fetch_again()
    assert (back.position, back.position_sort, back.position_locked) == ("2", 2.0, False)

    async with app.state.session_factory() as session:
        events = (
            await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "series.position_changed")
            )
        ).all()
    assert [event.data["locked"] for event in events] == [True, False]
    assert events[0].data["before"] == "2"


async def test_wrong_volume_numbers_are_refused(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id, books = await _series(client)
    url = f"/api/v1/series/{series_id}/books/{books['Die Jagd beginnt']}"

    for position in ("Band 2", "2.", "-1", "12345"):
        assert (await client.patch(url, json={"position": position})).status_code == 422
    assert (await client.patch(url, json={"position": "1-3"})).status_code == 200
    assert (
        await client.patch(f"/api/v1/series/999/books/{books['Die Jagd beginnt']}", json={})
    ).status_code == 404
