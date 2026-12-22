"""Web research for the AI features: limits, only found pages, problems instead of failures."""

import pytest
from fastapi import FastAPI

from audioarr.core.ai import Research, ResearchLimits, WebResearch
from audioarr.core.settings import SearxngSettings
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.websearch.base import PageFetcher, WebSearch

from ..fakes import FakePageFetcher, FakeWebSearch, web_result

NARNIA = [
    web_result("https://wiki.test/narnia", "Narnia - Wiki", "sieben Bände"),
    web_result("https://shop.test/narnia", "Narnia Hörbuch"),
    web_result("https://blog.test/narnia", "Reihenfolge"),
]


def research(search: FakeWebSearch, fetcher: FakePageFetcher | None, **limits: int) -> Research:
    return Research(search, fetcher, limits=ResearchLimits(**limits), language="de")


async def test_searches_and_pages_become_data() -> None:
    search = FakeWebSearch({"Narnia Reihenfolge": NARNIA})
    fetcher = FakePageFetcher({"https://wiki.test/narnia": "Band 1: Das Wunder von Narnia"})

    async with research(search, fetcher, max_results=5) as found:
        results = await found.search("  Narnia   Reihenfolge ")
        pages = await found.read_results(results, 1)

    assert search.queries == [("Narnia Reihenfolge", "de", 5)]
    assert [page.url for page in pages] == ["https://wiki.test/narnia"]
    search_block, page_block = found.data()
    assert search_block.kind == "web_search"
    assert search_block.source == "SearXNG: Narnia Reihenfolge"
    assert search_block.text.splitlines()[:3] == [
        "1. Narnia - Wiki",
        "   https://wiki.test/narnia",
        "   sieben Bände",
    ]
    assert page_block.kind == "web_page"
    assert page_block.source == "https://wiki.test/narnia"
    assert page_block.text == "Seite https://wiki.test/narnia\n\nBand 1: Das Wunder von Narnia"
    assert search.closed == 1
    assert fetcher.closed == 1


async def test_the_number_of_searches_is_limited() -> None:
    search = FakeWebSearch(default=NARNIA)
    found = research(search, None, max_searches=2)

    assert await found.search("eins")
    assert await found.search("zwei")
    assert await found.search("drei") == []
    assert await found.search("   ") == []
    assert [query for query, _, _ in search.queries] == ["eins", "zwei"]
    assert found.searches_left == 0


async def test_only_pages_from_the_search_results_are_read() -> None:
    pages: dict[str, str | IntegrationUnavailableError] = {result.url: "Text" for result in NARNIA}
    pages["http://192.168.1.1/admin"] = "Router"
    fetcher = FakePageFetcher(pages)
    found = research(FakeWebSearch(default=NARNIA), fetcher, max_pages=2)

    assert await found.read("https://wiki.test/narnia") is None
    await found.search("Narnia")
    assert await found.read("http://192.168.1.1/admin") is None
    assert await found.read("https://wiki.test/narnia") is not None
    assert await found.read("https://wiki.test/narnia") is None
    assert await found.read("https://shop.test/narnia") is not None
    assert await found.read("https://blog.test/narnia") is None

    assert fetcher.fetched == ["https://wiki.test/narnia", "https://shop.test/narnia"]
    assert found.pages_left == 0


async def test_without_a_fetcher_no_pages_are_read() -> None:
    found = research(FakeWebSearch(default=NARNIA), None)
    results = await found.search("Narnia")

    assert found.pages_left == 0
    assert await found.read_results(results, 3) == []
    assert [block.kind for block in found.data()] == ["web_search"]


async def test_failures_become_problems_and_count_against_the_limits() -> None:
    down = IntegrationUnavailableError("SearXNG: not reachable")
    found = research(FakeWebSearch(error=down), FakePageFetcher(), max_searches=2)

    assert await found.search("Narnia") == []
    assert await found.search("Narnia") == []
    assert found.problems == ["SearXNG: not reachable"]
    assert found.data() == []

    pages = research(FakeWebSearch(default=NARNIA), FakePageFetcher(), max_pages=2)
    results = await pages.search("Narnia")

    assert await pages.read_results(results, 3) == []
    assert pages.problems == ["Web page: not reachable"]
    assert pages.pages_left == 0


@pytest.fixture
def web(app: FastAPI) -> tuple[WebResearch, FakeWebSearch, FakePageFetcher]:
    search = FakeWebSearch(default=NARNIA)
    fetcher = FakePageFetcher()
    service: WebResearch = app.state.research

    def build_search(_settings: SearxngSettings) -> WebSearch:
        return search

    def build_fetcher() -> PageFetcher:
        return fetcher

    service.search_factory = build_search
    service.fetcher_factory = build_fetcher
    return service, search, fetcher


async def test_research_needs_an_enabled_searxng(
    app: FastAPI, web: tuple[WebResearch, FakeWebSearch, FakePageFetcher]
) -> None:
    service, _search, _fetcher = web
    store = app.state.settings_store

    assert service.available is False
    assert service.start() is None  # off, although the default address is set
    await store.update("searxng", {"enabled": True, "url": ""})
    assert service.available is False
    assert service.start() is None
    await store.update("searxng", {"url": "http://searxng:8080", "max_results": 4, "max_pages": 0})

    started = service.start(language="de", max_searches=5)

    assert service.available is True
    assert started is not None
    assert started.limits == ResearchLimits(max_searches=5, max_results=4, max_pages=0)
    assert started.language == "de"
    assert started.pages_left == 0
    await started.aclose()
