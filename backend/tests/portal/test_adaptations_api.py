"""``GET /api/v1/discover/books/{asin}/adaptations``: the films behind a book."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from audioarr.core.adaptation_links import TITLES_PATH
from audioarr.core.adaptations import Adaptations
from audioarr.integrations.knowledge.base import Adaptation
from tests.core.test_adaptations import DUNE_FILM, Knowledge
from tests.fakes import FakeAdapters, FakeMetadata, edition
from tests.integrations.fake_filmarr import (
    FILMARR_KEY,
    FILMARR_PUBLIC_URL,
    FILMARR_URL,
    FakeFilmarr,
)

from .conftest import Login

DUNE_DE = edition("B0DUNEDE01", "Dune", authors=("Frank Herbert", "Jane Doe - translator"))
URL = "/api/v1/discover/books/B0DUNEDE01/adaptations"
PART_TWO = Adaptation(
    id="Q2",
    kind="movie",
    tmdb_id=693134,
    names={"de": "Dune: Teil Zwei", "en": "Dune: Part Two"},
    year=2024,
    via="work",
)


@pytest.fixture
def knowledge(app: FastAPI, metadata: FakeMetadata) -> Knowledge:
    metadata.editions[DUNE_DE.provider_id] = DUNE_DE
    fake = Knowledge(DUNE_FILM, PART_TWO)
    app.state.adaptations = Adaptations(fake)
    return fake


async def switch(app: FastAPI, *, on: bool) -> None:
    await app.state.settings_store.update("adaptations", {"enabled": on})


async def test_off_by_default_and_nobody_is_asked(
    client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    response = await client.get(URL)

    assert response.status_code == 200
    assert response.json() == {"state": "off", "items": []}
    assert knowledge.asked == []


async def test_on_the_films_come_with_their_facts(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    await switch(app, on=True)

    response = await client.get(URL)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "found"
    assert body["items"][1] == {
        "id": "Q2",
        "url": "https://www.wikidata.org/wiki/Q2",
        "kind": "movie",
        "tmdb_id": 693134,
        "names": {"de": "Dune: Teil Zwei", "en": "Dune: Part Two"},
        "year": 2024,
        "via": "work",
        "links": None,
    }
    assert [item["tmdb_id"] for item in body["items"]] == [438631, 693134]
    # The title and the authors of the edition, the translator left out, in its language.
    assert knowledge.asked == [("Dune", ("Frank Herbert",), "de")]


async def test_no_film_and_no_answer_are_told_apart(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    await switch(app, on=True)

    knowledge.found = []
    assert (await client.get(URL)).json() == {"state": "none", "items": []}

    app.state.adaptations = Adaptations(Knowledge(fail=True))
    assert (await client.get(URL)).json() == {"state": "unavailable", "items": []}


async def test_an_unknown_book_is_not_found(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    await switch(app, on=True)

    assert (await client.get("/api/v1/discover/books/B0NOSUCH01/adaptations")).status_code == 404


async def test_a_user_may_ask_too(app: FastAPI, login: Login, knowledge: Knowledge) -> None:
    await switch(app, on=True)

    async with login("anna") as browser:
        response = await browser.get(URL)

    assert response.status_code == 200, response.text
    assert response.json()["state"] == "found"


async def test_it_needs_a_login(anonymous_client: httpx.AsyncClient) -> None:
    assert (await anonymous_client.get(URL)).status_code == 401


# ------------------------------------------------------------------------- links from Filmarr


def title(key: str, **values: Any) -> dict[str, Any]:
    return {
        "key": key,
        "kind": "movie",
        "tmdb_id": int(key.split(":")[1]),
        "known": False,
        "title_id": None,
        "name": None,
        "status": None,
        "available": False,
        "path": None,
        "watch_url": None,
        "request_url": f"https://seerr.test/{key.replace(':', '/')}",
        **values,
    }


DUNE_ANSWER = {
    "titles": [
        title(
            "movie:438631",
            known=True,
            available=True,
            path="/titles/12",
            watch_url="https://jf.test/web/#/details?id=dune",
        ),
        title("movie:693134"),
    ]
}


async def connect(app: FastAPI, filmarr: FakeFilmarr) -> None:
    adapters = FakeAdapters()
    adapters.fake_filmarr = filmarr
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "filmarr",
        {"url": FILMARR_URL, "api_key": FILMARR_KEY, "public_url": FILMARR_PUBLIC_URL},
    )


async def links_of(client: httpx.AsyncClient) -> list[dict[str, Any] | None]:
    response = await client.get(URL)
    assert response.status_code == 200, response.text
    return [item["links"] for item in response.json()["items"]]


async def test_with_filmarr_each_film_says_where_to_watch_or_ask_for_it(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    await switch(app, on=True)
    filmarr = FakeFilmarr(routes={TITLES_PATH: DUNE_ANSWER})
    await connect(app, filmarr)

    first, second = await links_of(client)

    assert first == {
        "known": True,
        "available": True,
        "watch_url": "https://jf.test/web/#/details?id=dune",
        "request_url": "https://seerr.test/movie/438631",
        "filmarr_url": f"{FILMARR_PUBLIC_URL}/titles/12",
    }
    assert second == {
        "known": False,
        "available": False,
        "watch_url": None,
        "request_url": "https://seerr.test/movie/693134",
        "filmarr_url": None,
    }
    asked = filmarr.requests[-1]
    assert asked.url.path == TITLES_PATH
    assert asked.url.params.get_list("tmdb") == ["movie:438631", "movie:693134"]
    assert asked.headers["x-api-key"] == FILMARR_KEY


async def test_only_an_admin_gets_the_page_in_filmarr(
    app: FastAPI, login: Login, knowledge: Knowledge
) -> None:
    await switch(app, on=True)
    await connect(app, FakeFilmarr(routes={TITLES_PATH: DUNE_ANSWER}))

    async with login("anna") as browser:
        first, _ = await links_of(browser)

    assert first is not None
    assert first["filmarr_url"] is None
    assert first["watch_url"] == "https://jf.test/web/#/details?id=dune"
    assert first["request_url"] == "https://seerr.test/movie/438631"


async def test_without_filmarr_the_films_come_without_links_and_nobody_is_asked(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    await switch(app, on=True)
    filmarr = FakeFilmarr(routes={TITLES_PATH: DUNE_ANSWER})
    adapters = FakeAdapters()
    adapters.fake_filmarr = filmarr
    app.state.adapters = adapters  # but no address and key in the settings

    assert await links_of(client) == [None, None]
    assert filmarr.requests == []


async def test_nothing_asks_filmarr_while_the_switch_is_off(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    filmarr = FakeFilmarr(routes={TITLES_PATH: DUNE_ANSWER})
    await connect(app, filmarr)

    assert (await client.get(URL)).json() == {"state": "off", "items": []}
    assert filmarr.requests == []


@pytest.mark.parametrize("trouble", ["down", "refused", "outdated", "nonsense", "no-list"])
async def test_whatever_goes_wrong_with_filmarr_the_films_stay(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge, trouble: str
) -> None:
    await switch(app, on=True)
    filmarr = FakeFilmarr(routes={TITLES_PATH: DUNE_ANSWER})
    await connect(app, filmarr)
    match trouble:
        case "down":
            filmarr.down = True
        case "refused":
            await app.state.settings_store.update(
                "filmarr", {"api_key": "wrong-key-0123456789abcdef"}
            )
        case "outdated":  # a Filmarr from before the route
            filmarr.routes.clear()
        case "nonsense":
            filmarr.routes[TITLES_PATH] = {"hello": "world"}
        case _:
            filmarr.routes[TITLES_PATH] = {"titles": "none"}

    response = await client.get(URL)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "found"
    assert [item["links"] for item in body["items"]] == [None, None]


async def test_an_address_that_is_no_web_page_is_not_passed_on(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    await switch(app, on=True)
    evil = {
        "titles": [
            title(
                "movie:438631",
                known=True,
                available=True,
                path="https://evil.test",
                watch_url="javascript:alert(1)",
                request_url="data:text/html,x",
            ),
            title("movie:1", request_url="https://seerr.test/movie/1"),  # not asked for
        ]
    }
    await connect(app, FakeFilmarr(routes={TITLES_PATH: evil}))

    first, second = await links_of(client)

    assert first == {
        "known": True,
        "available": True,
        "watch_url": None,
        "request_url": None,
        "filmarr_url": None,
    }
    assert second is None


async def test_a_book_without_films_asks_filmarr_nothing(
    app: FastAPI, client: httpx.AsyncClient, knowledge: Knowledge
) -> None:
    await switch(app, on=True)
    knowledge.found = []
    filmarr = FakeFilmarr(routes={TITLES_PATH: DUNE_ANSWER})
    await connect(app, filmarr)

    assert (await client.get(URL)).json() == {"state": "none", "items": []}
    assert filmarr.requests == []
