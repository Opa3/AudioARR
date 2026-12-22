from datetime import timedelta

import httpx
from fastapi import FastAPI

from audioarr.integrations.base import IntegrationRateLimitError

from ..fakes import FakeIndexer, FakeMetadata, mam_hit

GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)
ABRIDGED = mam_hit("Die Jagd beginnt (gekürzt) by Robert Jordan [GER / M4B]")


async def _wish(client: httpx.AsyncClient) -> int:
    response = await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
    wish_id: int = response.json()["id"]
    return wish_id


async def test_interactive_search(
    client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    prowlarr.hits["Die Jagd beginnt Robert Jordan"] = [ABRIDGED, GOOD]
    wish_id = await _wish(client)

    response = await client.post(f"/api/v1/wishes/{wish_id}/search")

    assert response.status_code == 200, response.text
    good, abridged = response.json()
    assert good["title"] == GOOD.title
    assert good["accepted"] is True
    assert good["confidence"] == 1.0
    assert {"points": 15, "reason": "Freeleech"} in good["reasons"]
    assert good["downloaded"] is False
    assert abridged["accepted"] is False
    assert abridged["rejections"] == ["Gekürzte Fassung, das Profil verlangt ungekürzt"]
    assert "secret-key" not in response.text
    assert not any(key.startswith("download_url") for key in good)
    assert prowlarr.closed

    stored = (await client.get(f"/api/v1/wishes/{wish_id}/releases")).json()
    assert [release["id"] for release in stored] == [good["id"], abridged["id"]]

    wish = (await client.get(f"/api/v1/wishes/{wish_id}")).json()
    assert wish["last_searched_at"] is not None


async def test_own_search_terms(
    client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    wish_id = await _wish(client)

    response = await client.post(f"/api/v1/wishes/{wish_id}/search", json={"query": "Jordan"})

    assert response.status_code == 200
    assert prowlarr.queries == ["Jordan"]


async def test_search_needs_prowlarr(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    wish_id = await _wish(client)
    await app.state.settings_store.update("prowlarr", {"url": ""})

    response = await client.post(f"/api/v1/wishes/{wish_id}/search")

    assert response.status_code == 409
    assert "Prowlarr" in response.json()["detail"]


async def test_search_limit(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    wish_id = await _wish(client)
    await app.state.settings_store.update("search", {"max_searches_per_hour": 1})

    first = await client.post(f"/api/v1/wishes/{wish_id}/search", json={"query": "eins"})
    second = await client.post(f"/api/v1/wishes/{wish_id}/search", json={"query": "zwei"})

    assert first.status_code == 200
    assert second.status_code == 429
    assert int(second.headers["Retry-After"]) > 0


async def test_a_blocked_indexer_is_a_503_with_retry_after(
    client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    wish_id = await _wish(client)
    prowlarr.error = IntegrationRateLimitError(
        "Prowlarr: too many requests or temporarily blocked (HTTP 429, retry in 5 min)",
        status_code=429,
        retry_after=timedelta(minutes=5),
    )

    response = await client.post(f"/api/v1/wishes/{wish_id}/search")

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "301"
    assert "HTTP 429" in response.json()["detail"]


async def test_search_now_asks_again_while_jobs_respect_the_block(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    """Someone may have lifted the block in Prowlarr: "search now" does not wait for it."""
    wish_id = await _wish(client)
    prowlarr.error = IntegrationRateLimitError(
        "Prowlarr hat MyAnonamouse gesperrt", status_code=429, retry_after=timedelta(hours=5)
    )

    refused = await client.post(f"/api/v1/wishes/{wish_id}/search")
    assert app.state.search_budget.blocked() is not None
    prowlarr.error = None
    answered = await client.post(f"/api/v1/wishes/{wish_id}/search")

    assert refused.status_code == 503
    assert refused.json()["detail"] == "Prowlarr hat MyAnonamouse gesperrt"
    assert answered.status_code == 200
    assert app.state.search_budget.blocked() is None


async def test_closed_and_series_wishes_are_not_searched(
    client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    wish_id = await _wish(client)
    await client.delete(f"/api/v1/wishes/{wish_id}")
    series = (await client.post("/api/v1/wishes", json={"series_asin": "B0WOTDE000"})).json()

    closed = await client.post(f"/api/v1/wishes/{wish_id}/search")
    whole_series = await client.post(f"/api/v1/wishes/{series['id']}/search")

    assert closed.status_code == 409
    assert whole_series.status_code == 422
    assert (await client.get("/api/v1/wishes/999/releases")).status_code == 404
