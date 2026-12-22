import httpx
from fastapi import FastAPI

from audioarr.db.models import LibraryItem, Wish, WishStatus

from ..fakes import WOT_DE, FakeMetadata


async def test_wish_for_an_audible_edition(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    response = await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "pending"
    assert body["language"] == "de"
    assert body["book"]["title"] == "Die Jagd beginnt"
    assert body["book"]["authors"] == [{"id": 1, "name": "Robert Jordan"}]
    assert body["book"]["series"][0]["name"] == "Das Rad der Zeit"
    assert body["book"]["series"][0]["position"] == "2"
    assert body["edition_id"] is None
    assert body["actions"] == ["search", "cancel"]
    # The test client signs in with the API key, which acts as "api".
    assert body["requested_by"] == "api"


async def test_pinned_edition(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    response = await client.post(
        "/api/v1/wishes", json={"edition_asin": "B0RAD0002K", "pin_edition": True}
    )

    assert response.status_code == 201
    assert response.json()["edition_id"] is not None


async def test_second_wish_is_a_conflict(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    first = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()

    # The abridged edition is the same book.
    response = await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD0002K"})

    assert response.status_code == 409
    assert response.json()["detail"]["wish_id"] == first["id"]


async def test_owned_book_is_a_conflict(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    created = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00001"})).json()
    await client.delete(f"/api/v1/wishes/{created['id']}")
    async with app.state.session_factory() as session:
        session.add(LibraryItem(book_id=created["book"]["id"], path="Robert Jordan/x"))
        await session.commit()

    response = await client.post("/api/v1/wishes", json={"book_id": created["book"]["id"]})

    assert response.status_code == 409
    assert response.json()["detail"]["library_item_id"] is not None


async def test_unknown_asin_and_foreign_language(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    unknown = await client.post("/api/v1/wishes", json={"edition_asin": "B0NOTHERE0"})
    foreign = await client.post("/api/v1/wishes", json={"edition_asin": "B0FOREIGN1"})

    assert unknown.status_code == 404
    assert foreign.status_code == 422
    assert "Un libro" in foreign.json()["detail"]


async def test_exactly_one_target(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    none = await client.post("/api/v1/wishes", json={})
    two = await client.post("/api/v1/wishes", json={"book_id": 1, "series_id": 1})
    pin = await client.post("/api/v1/wishes", json={"book_id": 1, "pin_edition": True})

    assert [none.status_code, two.status_code, pin.status_code] == [422, 422, 422]


async def test_series_wish_lists_volumes_in_reading_order(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    response = await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["series"]["name"] == "Das Rad der Zeit"
    assert body["book"] is None
    assert [volume["book"]["title"] for volume in body["volumes"]] == [
        "Drohende Schatten",
        "Die Jagd beginnt",
        "Die Hoffnung des Drachen",
    ]
    assert all(volume["parent_id"] == body["id"] for volume in body["volumes"])
    assert body["actions"] == ["cancel"]


async def test_list_and_cancel(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    series = (await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
    single = (await client.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})).json()

    listed = (await client.get("/api/v1/wishes")).json()
    assert [wish["id"] for wish in listed] == [single["id"], series["id"]]

    cancelled = await client.delete(f"/api/v1/wishes/{series['id']}")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert {volume["status"] for volume in cancelled.json()["volumes"]} == {"cancelled"}

    pending = (await client.get("/api/v1/wishes", params={"status": "pending"})).json()
    assert [wish["id"] for wish in pending] == [single["id"]]


async def test_list_by_text(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    series = (await client.post("/api/v1/wishes", json={"series_asin": WOT_DE})).json()
    single = (await client.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})).json()

    async def found(text: str) -> list[int]:
        listed = await client.get("/api/v1/wishes", params={"q": text})
        assert listed.status_code == 200, listed.text
        return [wish["id"] for wish in listed.json()]

    assert await found("einzel") == [single["id"]]  # title
    assert await found("ANNA") == [single["id"]]  # author
    assert await found("rad der") == [series["id"]]  # series
    assert await found("jagd") == [series["id"]]  # a volume of the series wish
    assert await found("api") == [single["id"], series["id"]]  # who asked
    assert await found("  ") == [single["id"], series["id"]]
    assert await found("100%") == []
    assert await found("_") == []


async def _statuses(app: FastAPI, statuses: dict[int, WishStatus]) -> None:
    async with app.state.session_factory() as session:
        for wish_id, status in statuses.items():
            wish = await session.get(Wish, wish_id)
            assert wish is not None
            wish.status = status
        await session.commit()


async def test_list_by_urgency_and_counts(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    asins = ["B0RAD00001", "B0RAD00002", "B0RAD00003", "B0STAND001"]
    done, attention, waiting, running = [
        (await client.post("/api/v1/wishes", json={"edition_asin": asin})).json()["id"]
        for asin in asins
    ]
    await _statuses(
        app,
        {
            done: WishStatus.FULFILLED,
            attention: WishStatus.NEEDS_ATTENTION,
            waiting: WishStatus.AWAITING_APPROVAL,
        },
    )

    newest = (await client.get("/api/v1/wishes")).json()
    assert [wish["id"] for wish in newest] == [running, waiting, attention, done]
    urgent = (await client.get("/api/v1/wishes", params={"sort": "urgency"})).json()
    assert [wish["id"] for wish in urgent] == [waiting, attention, running, done]

    counted = (await client.get("/api/v1/wishes/counts")).json()
    assert counted["total"] == 4
    assert counted["by_status"] == {
        "awaiting_approval": 1,
        "pending": 1,
        "searching": 0,
        "not_found": 0,
        "downloading": 0,
        "importing": 0,
        "needs_attention": 1,
        "converting": 0,
        "fulfilled": 1,
        "failed": 0,
        "cancelled": 0,
        "rejected": 0,
    }
    # The same text as the list: three of the four are volumes of "Das Rad der Zeit".
    narrowed = (await client.get("/api/v1/wishes/counts", params={"q": "rad der zeit"})).json()
    assert narrowed["total"] == 3
    assert narrowed["by_status"]["pending"] == 0
    nobody = (await client.get("/api/v1/wishes/counts", params={"requested_by": "anna"})).json()
    assert nobody["total"] == 0


async def test_unknown_wish(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    assert (await client.get("/api/v1/wishes/99")).status_code == 404
    assert (await client.delete("/api/v1/wishes/99")).status_code == 404


async def test_a_wish_carries_what_was_chosen_with_it(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    response = await client.post(
        "/api/v1/wishes",
        json={
            "edition_asin": "B0RAD00002",
            "note": "  Bitte die Lesung von 2019.\nDanke!  ",
            "wanted_version": "unabridged",
            "wanted_narrator": "  Helmut   Krauss ",
            "fallback_language": "en",
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["note"] == "Bitte die Lesung von 2019.\nDanke!"
    assert body["wanted_version"] == "unabridged"
    assert body["wanted_narrator"] == "Helmut Krauss"
    assert body["fallback_language"] == "en"
    shown = (await client.get(f"/api/v1/wishes/{body['id']}")).json()
    assert (shown["note"], shown["wanted_narrator"]) == (body["note"], "Helmut Krauss")


async def test_a_wish_without_choices_leaves_them_open(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    body = (
        await client.post(
            "/api/v1/wishes",
            json={"edition_asin": "B0RAD00002", "note": "   ", "wanted_narrator": ""},
        )
    ).json()

    assert body["note"] is None
    assert body["wanted_version"] is None
    assert body["wanted_narrator"] is None
    assert body["fallback_language"] is None


async def test_choices_are_checked(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    async def refused(**extra: object) -> int:
        response = await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002", **extra})
        return response.status_code

    assert await refused(note="x" * 501) == 422
    assert await refused(wanted_version="directors_cut") == 422
    assert await refused(wanted_narrator="x" * 201) == 422
    assert await refused(fallback_language="fr") == 422
    # An upgrade looks for a better release of what is there: nothing to choose.
    response = await client.post(
        "/api/v1/wishes", json={"book_id": 1, "upgrade": True, "wanted_version": "abridged"}
    )
    assert response.status_code == 422


async def test_a_series_wish_passes_its_rules_to_the_volumes(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    response = await client.post(
        "/api/v1/wishes",
        json={
            "series_asin": WOT_DE,
            "note": "Alles mit demselben Sprecher, bitte.",
            "wanted_narrator": "Helmut Krauss",
            "fallback_language": "none",
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["note"] == "Alles mit demselben Sprecher, bitte."
    assert body["volumes"]
    for volume in body["volumes"]:
        assert volume["note"] is None
        assert volume["wanted_narrator"] == "Helmut Krauss"
        assert volume["fallback_language"] == "none"
