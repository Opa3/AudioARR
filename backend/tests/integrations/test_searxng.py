"""SearXNG adapter against simulated answers (https://docs.searxng.org/dev/search_api.html)."""

from collections.abc import Callable

import httpx
import pytest

from audioarr.connections import NotConfiguredError, build_web_search
from audioarr.core.settings import SearxngSettings
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.websearch.base import WebSearch
from audioarr.integrations.websearch.searxng import SearxngClient
from audioarr.logging import redact

pytestmark = pytest.mark.integration

URL = "http://searxng.test:8080"
KEY = "proxy-token-0123456789abcdef"
RESULTS = {
    "query": "Die Chroniken von Narnia Hörbuch Reihenfolge",
    "results": [
        {
            "url": "https://de.wikipedia.org/wiki/Die_Chroniken_von_Narnia",
            "title": "Die Chroniken von Narnia - Wikipedia",
            "content": "Die Chroniken von Narnia ist eine Serie von   sieben\n Kinderbüchern.",
            "engines": ["wikipedia", "duckduckgo"],
            "publishedDate": None,
        },
        {
            "url": "https://de.wikipedia.org/wiki/Die_Chroniken_von_Narnia",
            "title": "Doppelt",
            "content": "",
            "engines": ["google"],
        },
        {"url": "javascript:alert(1)", "title": "Kein Link"},
        {"url": "ftp://files.test/narnia", "title": "Kein Web"},
        "kaputt",
        {
            "url": "https://www.audible.de/series/Narnia",
            "title": "",
            "content": "Hörbuch-Reihe",
            "engines": "google",
            "publishedDate": "2024-05-01T00:00:00",
        },
    ],
}

Handler = Callable[[httpx.Request], httpx.Response]


def client(handler: Handler, *, api_key: str | None = None) -> SearxngClient:
    return SearxngClient(URL, api_key=api_key, transport=httpx.MockTransport(handler))


def answering(response: httpx.Response, seen: list[httpx.Request]) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return response

    return handle


async def test_search_returns_http_results_once_each_in_order() -> None:
    seen: list[httpx.Request] = []
    async with client(answering(httpx.Response(200, json=RESULTS), seen)) as search:
        results = await search.search("Narnia Reihenfolge", language="de")

    assert isinstance(search, WebSearch)
    assert [r.url for r in results] == [
        "https://de.wikipedia.org/wiki/Die_Chroniken_von_Narnia",
        "https://www.audible.de/series/Narnia",
    ]
    first, second = results
    assert first.title == "Die Chroniken von Narnia - Wikipedia"
    assert first.snippet == "Die Chroniken von Narnia ist eine Serie von sieben Kinderbüchern."
    assert first.engines == ["wikipedia", "duckduckgo"]
    assert first.published is None
    assert second.title == second.url
    assert second.engines == []
    assert second.published == "2024-05-01T00:00:00"

    request = seen[0]
    assert request.url.path == "/search"
    assert dict(request.url.params) == {
        "q": "Narnia Reihenfolge",
        "format": "json",
        "safesearch": "0",
        "language": "de",
    }
    assert "Authorization" not in request.headers


async def test_search_stops_at_the_limit() -> None:
    many = {"results": [{"url": f"https://site.test/{n}", "title": str(n)} for n in range(30)]}
    async with client(answering(httpx.Response(200, json=many), [])) as search:
        results = await search.search("x", limit=3)

    assert [r.title for r in results] == ["0", "1", "2"]


async def test_the_key_goes_to_a_proxy_as_bearer_and_never_into_logs() -> None:
    seen: list[httpx.Request] = []
    async with client(answering(httpx.Response(200, json=RESULTS), seen), api_key=KEY) as search:
        await search.search("x")

    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert KEY not in redact(f"token {KEY}")


async def test_json_switched_off_is_explained() -> None:
    async with client(answering(httpx.Response(403, text="Forbidden"), [])) as search:
        with pytest.raises(IntegrationAuthError, match=r"search\.formats") as error:
            await search.search("x")
        result = await search.test()

    assert error.value.status_code == 403
    assert result.ok is False
    assert "search.formats" in result.message


async def test_with_a_key_a_403_may_also_be_the_proxy() -> None:
    async with client(answering(httpx.Response(403), []), api_key=KEY) as search:
        with pytest.raises(IntegrationAuthError, match="Proxy hat den Schlüssel abgelehnt"):
            await search.search("x")


async def test_the_limiter_is_named_on_429() -> None:
    response = httpx.Response(429, headers={"Retry-After": "120"})
    async with client(answering(response, [])) as search:
        with pytest.raises(IntegrationRateLimitError, match=r"server\.limiter") as error:
            await search.search("x")

    assert error.value.retry_after is not None
    assert error.value.retry_after.total_seconds() == 120


@pytest.mark.parametrize("payload", [{"answers": []}, ["results"], {"results": "none"}])
async def test_an_unexpected_answer_is_an_error(payload: object) -> None:
    async with client(answering(httpx.Response(200, json=payload), [])) as search:
        with pytest.raises(IntegrationResponseError, match="unerwartete Antwort"):
            await search.search("x")


async def test_connection_test_counts_results_and_warns_without_any() -> None:
    async with client(answering(httpx.Response(200, json=RESULTS), [])) as search:
        found = await search.test()
    async with client(answering(httpx.Response(200, json={"results": []}), [])) as search:
        empty = await search.test()

    assert found.ok is True
    assert "2 Treffer" in found.message
    assert empty.ok is True
    assert "findet nichts" in empty.message


async def test_unreachable_server() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with client(refuse) as search:
        with pytest.raises(IntegrationUnavailableError, match="nicht erreichbar"):
            await search.search("x")


async def test_a_test_without_results_names_the_engines_that_did_not_answer() -> None:
    payload = {
        "results": [],
        "unresponsive_engines": [
            ["brave", "HTTP connection error"],
            ["duckduckgo", "Suspended: CAPTCHA"],
            ["google", ""],
            ["a"],
            ["b", "timeout"],
            ["c", "timeout"],
            ["d", "timeout"],
        ],
    }
    async with client(answering(httpx.Response(200, json=payload), [])) as search:
        result = await search.test()

    assert result.ok is True
    assert result.message == (
        "SearXNG: erreichbar, JSON an, aber die Testsuche findet nichts (keine Antwort von: "
        "brave (HTTP connection error), duckduckgo (Suspended: CAPTCHA), google, a, "
        "b (timeout) and 2 more)"
    )


async def test_ping_asks_no_engine_and_reads_400_as_json_switched_on() -> None:
    # A real SearXNG (2026.11.19) answers a search without q like this, before any engine runs.
    seen: list[httpx.Request] = []
    no_query = httpx.Response(400, json={"error": "No query"})
    async with client(answering(no_query, seen)) as search:
        result = await search.ping()

    assert result.ok is True
    assert result.message == "SearXNG: erreichbar, JSON an"
    assert seen[0].url.path == "/search"
    assert "q" not in seen[0].url.params
    assert seen[0].url.params["format"] == "json"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(403, text="Forbidden"), "search.formats"),
        (httpx.Response(429), "server.limiter"),
        (httpx.Response(502), "Serverfehler (HTTP 502)"),
        (httpx.Response(404), "unerwarteter Status HTTP 404"),
    ],
)
async def test_ping_explains_what_is_wrong(response: httpx.Response, message: str) -> None:
    async with client(answering(response, [])) as search:
        result = await search.ping()

    assert result.ok is False
    assert message in result.message
    assert result.refused is (response.status_code == 403)


async def test_ping_unreachable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with client(refuse) as search:
        result = await search.ping()

    assert result.ok is False
    assert result.message == "SearXNG: nicht erreichbar"


def test_the_default_address_is_the_service_of_the_example_compose() -> None:
    assert SearxngSettings().url == "http://searxng:8080"
    assert SearxngSettings().enabled is False


def test_build_needs_an_address_but_not_enabled() -> None:
    with pytest.raises(NotConfiguredError) as error:
        build_web_search(SearxngSettings(url=""))

    assert error.value.missing == ("url",)
    assert isinstance(build_web_search(SearxngSettings(url=URL)), SearxngClient)
