from typing import Any

import httpx

from ..fakes import FakeIndexer, FakeMetadata, mam_hit

GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)


async def _searched(client: httpx.AsyncClient, prowlarr: FakeIndexer) -> tuple[int, Any]:
    prowlarr.hits["Die Jagd beginnt Robert Jordan"] = [GOOD]
    wish_id: int = (
        await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
    ).json()["id"]
    [release] = (await client.post(f"/api/v1/wishes/{wish_id}/search")).json()
    return wish_id, release


async def test_block_a_release_by_hand_and_allow_it_again(
    client: httpx.AsyncClient, metadata: FakeMetadata, prowlarr: FakeIndexer
) -> None:
    wish_id, release = await _searched(client, prowlarr)
    assert release["rejections"] == []

    response = await client.post(
        "/api/v1/blocklist", json={"release_id": release["id"], "reason": "Fälschung"}
    )

    assert response.status_code == 201, response.text
    block = response.json()
    assert (block["title"], block["reason"], block["created_by"]) == (
        GOOD.title,
        "Fälschung",
        "user:api",
    )
    assert block["book_title"] == "Die Jagd beginnt"
    assert block["wish_id"] == wish_id
    again = await client.post("/api/v1/blocklist", json={"release_id": release["id"]})
    assert again.json()["id"] == block["id"]
    listed = (await client.get("/api/v1/blocklist", params={"wish_id": wish_id})).json()
    assert [entry["id"] for entry in listed] == [block["id"]]
    [stored] = (await client.get(f"/api/v1/wishes/{wish_id}/releases")).json()
    assert "Gesperrt nach einem Fehlversuch" in stored["rejections"]
    # A new search keeps the block.
    [searched] = (await client.post(f"/api/v1/wishes/{wish_id}/search")).json()
    assert "Gesperrt nach einem Fehlversuch" in searched["rejections"]

    removed = await client.delete(f"/api/v1/blocklist/{block['id']}")

    assert removed.status_code == 204
    assert (await client.get("/api/v1/blocklist")).json() == []
    [stored] = (await client.get(f"/api/v1/wishes/{wish_id}/releases")).json()
    assert stored["rejections"] == []
    history = (await client.get("/api/v1/history", params={"event_type": "release."})).json()
    assert [event["event_type"] for event in history] == ["release.unblocked", "release.blocked"]


async def test_unknown_blocks_and_releases(client: httpx.AsyncClient) -> None:
    assert (await client.delete("/api/v1/blocklist/999")).status_code == 404
    assert (await client.post("/api/v1/blocklist", json={"release_id": 999})).status_code == 404
