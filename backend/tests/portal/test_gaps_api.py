"""Gaps in the series of the library over HTTP, for admins and for users of the request app."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.catalog import add_edition, add_series
from audioarr.db.base import utcnow
from audioarr.db.models import Edition, LibraryItem
from audioarr.integrations.metadata.base import EditionMetadata
from tests.fakes import (
    EYE,
    RAD_1,
    RAD_2,
    RAD_3,
    RAD_BOX,
    rad_der_zeit,
    rad_der_zeit_series,
)

from .conftest import Login

RAD_4 = rad_der_zeit("4", "Der Schatten erhebt sich", "B0RAD00004")
RAD_5 = rad_der_zeit("5", "Das Feuer des Himmels", "B0RAD00005")


async def _library(
    app: FastAPI, volumes: tuple[EditionMetadata, ...], owned: tuple[str, ...]
) -> int:
    """ "Das Rad der Zeit" with ``volumes``, the ones in ``owned`` (ASINs) in the library."""
    async with app.state.session_factory() as session:
        series = await add_series(session, rad_der_zeit_series(*volumes))
        series.volumes_checked_at = utcnow()
        for asin in owned:
            found = await session.scalar(select(Edition).where(Edition.asin == asin))
            assert found is not None
            session.add(LibraryItem(book_id=found.book_id, edition_id=found.id, path=f"x/{asin}"))
        await session.commit()
        series_id: int = series.id
    return series_id


async def _gaps(client: httpx.AsyncClient, **params: str) -> dict[str, Any]:
    response = await client.get("/api/v1/gaps", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


@pytest.mark.usefixtures("metadata")
async def test_the_series_of_the_library_with_what_they_miss(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    series_id = await _library(
        app, (RAD_1, RAD_2, RAD_3, RAD_4, RAD_5), ("B0RAD00001", "B0RAD00003")
    )
    [before] = (await _gaps(client))["series"]
    fourth_id = next(v["book_id"] for v in before["volumes"] if v["position"] == "4")
    wish = await client.post("/api/v1/wishes", json={"book_id": fourth_id})
    assert wish.status_code == 201, wish.text

    body = await _gaps(client)

    assert (body["missing"], body["holes"], body["unchecked"]) == (2, 1, 0)
    [series] = body["series"]
    assert {key: series[key] for key in ("series_id", "asin", "name", "language", "author")} == {
        "series_id": series_id,
        "asin": "B0WOTDE000",
        "name": "Das Rad der Zeit",
        "language": "de",
        "author": "Robert Jordan",
    }
    counts = ("total", "owned", "wished", "missing", "holes")
    assert [series[key] for key in counts] == [5, 2, 1, 2, 1]
    assert series["wish"] is None and series["skip_asins"] == []
    assert [
        (v["position"], v["state"], v["hole"], v["requestable"]) for v in series["volumes"]
    ] == [
        ("1", "owned", False, False),
        ("2", "missing", True, True),
        ("3", "owned", False, False),
        ("4", "wished", False, False),
        ("5", "missing", False, True),
    ]
    first, second, _third, fourth, _fifth = series["volumes"]
    # Volumes in the library carry no cover: the page only draws their place in the series.
    assert (first["asin"], first["hit"]) == (None, None)
    assert second["asin"] == "B0RAD00002"
    assert second["hit"]["cover_url"] == "https://covers.test/B0RAD00002.jpg"
    assert (second["hit"]["owned"], second["hit"]["wish"]) == (False, None)
    # A requested volume shows where its request stands, as on the discover page.
    assert fourth["hit"]["wish"] == {
        "id": wish.json()["id"],
        "status": "pending",
        "mine": True,
        "asks_you": False,
    }
    assert fourth["hit"]["progress"]["stage"] == "searching"

    assert (await _gaps(client, language="en"))["series"] == []


@pytest.mark.usefixtures("metadata")
async def test_one_click_leaves_out_what_an_owned_omnibus_holds(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    series_id = await _library(app, (RAD_1, RAD_2, RAD_3, RAD_BOX, RAD_4, RAD_5), ("B0RADBOX13",))
    [series] = (await _gaps(client))["series"]
    assert [series[key] for key in ("total", "owned", "missing", "holes")] == [5, 3, 2, 0]
    assert sorted(series["skip_asins"]) == ["B0RAD00001", "B0RAD00002", "B0RAD00003"]
    boxed = [v for v in series["volumes"] if v["owned_as"] == "omnibus"]
    assert [v["position"] for v in boxed] == ["1", "2", "3"]
    # The box itself is drawn nowhere: its three volumes stand for it.
    assert [v["position"] for v in series["volumes"] if not v["counted"]] == ["1-3"]

    wish = await client.post(
        "/api/v1/wishes", json={"series_id": series_id, "skip_asins": series["skip_asins"]}
    )

    assert wish.status_code == 201, wish.text
    [series] = (await _gaps(client))["series"]
    assert [series[key] for key in ("owned", "wished", "missing")] == [3, 2, 0]
    assert series["wish"] == {
        "id": wish.json()["id"],
        "status": "pending",
        "mine": True,
        "asks_you": False,
    }
    wished = [v["position"] for v in series["volumes"] if v["state"] == "wished"]
    assert wished == ["4", "5"]


async def test_series_whose_volumes_were_never_fetched_are_counted(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    async with app.state.session_factory() as session:
        edition = await add_edition(session, EYE)
        session.add(LibraryItem(book_id=edition.book_id, edition_id=edition.id, path="x/eye"))
        await session.commit()

    body = await _gaps(client)

    assert (body["series"], body["unchecked"]) == ([], 1)


@pytest.mark.usefixtures("metadata")
async def test_users_see_the_gaps_and_request_them(
    client: httpx.AsyncClient, app: FastAPI, login: Login
) -> None:
    series_id = await _library(app, (RAD_1, RAD_2, RAD_3), ("B0RAD00001",))

    async with login("anna") as anna:
        [series] = (await _gaps(anna))["series"]
        assert [series[key] for key in ("owned", "missing")] == [1, 2]

        wish = await anna.post(
            "/api/v1/wishes", json={"series_id": series_id, "skip_asins": series["skip_asins"]}
        )

        assert wish.status_code == 201, wish.text
        assert wish.json()["status"] == "awaiting_approval"
        [series] = (await _gaps(anna))["series"]
        assert [series[key] for key in ("wished", "missing")] == [2, 0]
        assert series["wish"] == {
            "id": wish.json()["id"],
            "status": "awaiting_approval",
            "mine": True,
            "asks_you": False,
        }
        states = [v["hit"]["wish"]["status"] for v in series["volumes"] if v["hit"]]
        assert states == ["awaiting_approval", "awaiting_approval"]


async def test_gaps_need_a_login(anonymous_client: httpx.AsyncClient) -> None:
    assert (await anonymous_client.get("/api/v1/gaps")).status_code == 401
