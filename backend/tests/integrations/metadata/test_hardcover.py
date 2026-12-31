"""The Hardcover client against a simulated GraphQL endpoint."""

import json
from typing import Any

import httpx
import pytest

from audioarr.connections import NotConfiguredError, build_hardcover
from audioarr.core.settings.schema import HardcoverSettings
from audioarr.integrations.base import IntegrationAuthError, IntegrationResponseError
from audioarr.integrations.metadata.cache import TTLCache
from audioarr.integrations.metadata.hardcover import HardcoverClient
from audioarr.integrations.metadata.ratelimit import RateLimiter
from audioarr.logging import redact

pytestmark = pytest.mark.integration

TOKEN = "hc-token-0123456789"


class FakeGraphql:
    """Answers each query by the first word of its operation name."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content)
        self.bodies.append(body)
        operation = body["query"].split("query ", 1)[1].split("(", 1)[0].split(" ", 1)[0]
        answer = self.answers[operation.strip()]
        if callable(answer):
            response: httpx.Response = answer(body)
            return response
        return httpx.Response(200, json={"data": answer})


def client(api: FakeGraphql, token: str = TOKEN) -> HardcoverClient:
    return HardcoverClient(
        token,
        limiter=RateLimiter(100, 1.0),
        cache=TTLCache(),
        transport=httpx.MockTransport(api),
    )


EDITIONS = {
    "editions": [
        {"asin": "B0RAD00001", "isbn_13": None, "book_id": 11},
        {"asin": None, "isbn_13": "9783492280013", "book_id": 12},
        {"asin": "b0rad00009", "isbn_13": None, "book_id": 13},
    ]
}
BOOK_SERIES = {
    "book_series": [
        {
            "book_id": 11,
            "position": 1.0,
            "compilation": False,
            "series": {"id": 77, "name": "Das Rad der Zeit"},
            "book": {"title": "Drohende Schatten"},
        },
        {
            "book_id": 12,
            "position": 2.5,
            "compilation": None,
            "series": {"id": 77, "name": "Das Rad der Zeit"},
            "book": {"title": "Zwischenspiel"},
        },
        {"book_id": 13, "position": None, "series": None, "book": None},
    ]
}


async def test_positions_go_from_editions_to_series() -> None:
    api = FakeGraphql(Editions=EDITIONS, BookSeries=BOOK_SERIES)
    async with client(api) as hardcover:
        found = await hardcover.positions(["b0rad00001", " B0RAD00009 ", ""], ["9783492280013"])

    assert [(hit.book_id, hit.position, hit.asins, hit.isbns) for hit in found] == [
        (11, "1", ("B0RAD00001",), ()),
        (12, "2.5", (), ("9783492280013",)),
    ]
    assert found[0].series_name == "Das Rad der Zeit" and found[0].compilation is False
    assert api.bodies[0]["variables"] == {
        "asins": ["B0RAD00001", "B0RAD00009"],
        "isbns": ["9783492280013"],
    }
    assert api.bodies[1]["variables"] == {"books": [11, 12, 13]}
    request = api.requests[0]
    assert str(request.url) == "https://api.hardcover.app/v1/graphql"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


async def test_answers_are_cached_and_nothing_is_asked_without_ids() -> None:
    api = FakeGraphql(Editions=EDITIONS, BookSeries=BOOK_SERIES)
    hardcover = client(api)
    assert await hardcover.positions([], []) == []
    first = await hardcover.positions(["B0RAD00001"])
    second = await hardcover.positions(["b0rad00001"])
    assert first == second and len(api.requests) == 2
    await hardcover.aclose()


async def test_no_edition_means_one_request() -> None:
    api = FakeGraphql(Editions={"editions": []})
    async with client(api) as hardcover:
        assert await hardcover.positions(["B0RAD00001"]) == []
    assert len(api.requests) == 1


async def test_the_books_of_a_series() -> None:
    api = FakeGraphql(
        SeriesBooks={
            "book_series": [
                {"book_id": 1, "position": 1, "book": {"title": " Drohende Schatten "}},
                {
                    "book_id": 4,
                    "position": 4,
                    "book": {"title": "Der Wiedergeborene Drache", "release_year": 1993},
                },
                {"book_id": 5, "position": 5, "book": {"title": ""}},
            ]
        }
    )
    async with client(api) as hardcover:
        books = await hardcover.series_books(77)
    assert [(b.book_id, b.title, b.position, b.release_year) for b in books] == [
        (1, "Drohende Schatten", "1", None),
        (4, "Der Wiedergeborene Drache", "4", 1993),
    ]
    assert api.bodies[0]["variables"] == {"id": 77}


async def test_graphql_errors_and_odd_answers_raise() -> None:
    def failing(_: dict[str, Any]) -> httpx.Response:
        return httpx.Response(200, json={"errors": [{"message": "field 'asin' not found"}]})

    async with client(FakeGraphql(Editions=failing)) as hardcover:
        with pytest.raises(IntegrationResponseError, match="field 'asin' not found"):
            await hardcover.positions(["B0RAD00001"])

    async with client(FakeGraphql(Editions={"editions": [{"asin": "B0RAD00001"}]})) as hardcover:
        with pytest.raises(IntegrationResponseError, match="book_id"):
            await hardcover.positions(["B0RAD00001"])

    async with client(FakeGraphql(SeriesBooks={"book_series": None})) as hardcover:
        with pytest.raises(IntegrationResponseError, match="book_series"):
            await hardcover.series_books(1)


async def test_the_connection_test_names_the_user() -> None:
    as_list = FakeGraphql(Me={"me": [{"username": "alex"}]})
    async with client(as_list) as hardcover:
        result = await hardcover.test()
    assert result.ok and result.message == "Hardcover: verbunden als alex"

    as_object = FakeGraphql(Me={"me": {"username": "alex"}})
    async with client(as_object) as hardcover:
        assert (await hardcover.test()).ok

    nobody = FakeGraphql(Me={"me": []})
    async with client(nobody) as hardcover:
        assert not (await hardcover.test()).ok


async def test_an_expired_token_fails_the_test_and_queries() -> None:
    def denied(_: dict[str, Any]) -> httpx.Response:
        return httpx.Response(401, json={"error": "Unable to verify token"})

    async with client(FakeGraphql(Me=denied, Editions=denied)) as hardcover:
        result = await hardcover.test()
        assert not result.ok
        with pytest.raises(IntegrationAuthError):
            await hardcover.positions(["B0RAD00001"])


async def test_a_pasted_bearer_prefix_is_dropped_and_the_token_hidden() -> None:
    api = FakeGraphql(Me={"me": [{"username": "alex"}]})
    async with client(api, token=f"  Bearer {TOKEN}\n") as hardcover:
        await hardcover.test()
    assert api.requests[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in redact(f"token={TOKEN}")


def test_without_a_token_hardcover_is_not_configured() -> None:
    with pytest.raises(NotConfiguredError):
        build_hardcover(HardcoverSettings())
    with pytest.raises(NotConfiguredError):
        build_hardcover(HardcoverSettings.model_validate({"token": "  "}))


SEARCH = {
    "search": {
        "results": {
            "found": 3,
            "hits": [
                {
                    "document": {
                        "title": "Harbor Voyage II",
                        "subtitle": "Return",
                        "author_names": ["Sam Ortega", "Kim Muster"],
                        "contributions": [
                            {"author": {"name": "Sam Ortega"}, "contribution": None},
                            {"author": {"name": "Kim Muster"}, "contribution": "Translator"},
                        ],
                        "featured_series": {"position": 2, "series": {"name": "Harbor Voyage"}},
                        "series_names": ["Harbor Voyage"],
                        "isbns": ["0000000000", "9780000000033"],
                        "image": {"url": "https://assets.example.com/voyage.jpg"},
                        "release_year": 1987,
                    }
                },
                {
                    "document": {
                        "title": "Harbor Voyage Box",
                        "author_names": ["Sam Ortega"],
                        "compilation": True,
                    }
                },
                {"document": {"title": "Harbor Nights", "author_names": [], "image": {}}},
            ],
        }
    }
}


async def test_the_search_describes_books() -> None:
    api = FakeGraphql(Search=SEARCH)
    async with client(api) as hardcover:
        [hit] = await hardcover.search_books("Harbor Voyage II")

    assert api.bodies[0]["variables"] == {"query": "Harbor Voyage II", "perPage": 10}
    assert hit.source == "hardcover"
    assert (hit.title, hit.subtitle, hit.authors) == ("Harbor Voyage II", "Return", ["Sam Ortega"])
    assert (hit.series, hit.position, hit.year) == ("Harbor Voyage", "2", 1987)
    assert (hit.isbn, hit.language) == ("9780000000033", None)
    assert hit.cover_url == "https://assets.example.com/voyage.jpg"


@pytest.mark.parametrize("results", [None, {}, {"hits": []}, []])
async def test_a_search_without_hits(results: Any) -> None:
    api = FakeGraphql(Search={"search": {"results": results}})
    async with client(api) as hardcover:
        assert await hardcover.search_books("nothing") == []
