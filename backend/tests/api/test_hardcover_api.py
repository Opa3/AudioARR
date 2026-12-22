import httpx
from fastapi import FastAPI

from audioarr.integrations.base import IntegrationAuthError
from audioarr.integrations.metadata.hardcover import HardcoverBook, HardcoverPosition

from ..fakes import WOT_DE, FakeAdapters, FakeHardcover, FakeMetadata

TOKEN = "hardcover-token-0123456789"


async def _series_id(client: httpx.AsyncClient) -> int:
    response = await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})
    assert response.status_code == 201, response.text
    series_id: int = response.json()["series"]["id"]
    return series_id


def _hit(asin: str, position: str) -> HardcoverPosition:
    return HardcoverPosition(
        asins=(asin,),
        book_id=int(asin[-1]),
        book_title=asin,
        series_id=77,
        series_name="Das Rad der Zeit",
        position=position,
    )


async def _hardcover(app: FastAPI, *, token: str | None = TOKEN) -> None:
    await app.state.settings_store.update("hardcover", {"enabled": True, "token": token})


async def test_a_series_is_compared_with_hardcover(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id = await _series_id(client)
    adapters = FakeAdapters()
    adapters.fake_hardcover = FakeHardcover(
        [_hit("B0RAD00001", "1"), _hit("B0RAD00002", "2.5")],
        [HardcoverBook(book_id=4, title="Der Wiedergeborene Drache", position="4")],
    )
    app.state.adapters = adapters
    await _hardcover(app)

    response = await client.post(f"/api/v1/series/{series_id}/hardcover")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["hardcover_id"], body["hardcover_name"]) == (77, "Das Rad der Zeit")
    assert body["filled"] == []
    assert [(item["title"], item["ours"], item["theirs"]) for item in body["different"]] == [
        ("Die Jagd beginnt", "2", "2.5")
    ]
    assert body["missing"] == [
        {"title": "Der Wiedergeborene Drache", "position": "4", "release_year": None}
    ]


async def test_hardcover_must_be_switched_on_and_have_a_token(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id = await _series_id(client)
    app.state.adapters = FakeAdapters()

    off = await client.post(f"/api/v1/series/{series_id}/hardcover")
    await _hardcover(app, token=None)
    no_token = await client.post(f"/api/v1/series/{series_id}/hardcover")
    unknown = await client.post("/api/v1/series/9999/hardcover")

    assert (off.status_code, no_token.status_code, unknown.status_code) == (409, 409, 404)
    assert "ausgeschaltet" in off.json()["detail"]
    assert "Token" in no_token.json()["detail"]


async def test_a_refused_token_is_a_bad_gateway(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    series_id = await _series_id(client)
    adapters = FakeAdapters()
    adapters.fake_hardcover.error = IntegrationAuthError("Hardcover: token refused")
    app.state.adapters = adapters
    await _hardcover(app)

    response = await client.post(f"/api/v1/series/{series_id}/hardcover")

    assert response.status_code == 502
    assert response.json()["detail"] == "Hardcover: token refused"
