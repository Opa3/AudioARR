import json
from collections.abc import AsyncIterator, Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from audioarr.core.types import EditionKind, Language
from audioarr.integrations.base import (
    IntegrationError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.metadata.audnexus import AudibleRegion, AudnexusProvider
from audioarr.integrations.metadata.base import ChapterTimings, MetadataProvider, SeriesRef
from audioarr.integrations.metadata.cache import TTLCache
from audioarr.integrations.metadata.ratelimit import RateLimiter

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent / "fixtures"

AUDIBLE_DE = "api.audible.de"
AUDIBLE_US = "api.audible.com"
AUDNEXUS = "api.audnex.us"

CATALOG = "/1.0/catalog/products"
WAY_OF_KINGS = "B003ZWFO7E"
NAME_DES_WINDES = "B0092PNN4O"
DREI_FRAGEZEICHEN = "B0B25FG9Q2"
HAIL_MARY = "B08G9PRS1K"
UNKNOWN = "B000000000"

type Handler = Callable[[httpx.Request], httpx.Response]


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def unknown_product(asin: str) -> dict[str, Any]:
    """What Audible returns for an ASIN it does not know: HTTP 200 and an empty product."""
    return {"asin": asin, "asset_details": [], "is_vvab": False}


class FakeApis:
    """Stands in for the Audible catalog API (DE and US) and for Audnexus.

    Unknown products behave like the real catalog. Any other request without a route fails the
    test, so no test can pass by accident on a request it did not expect.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self._routes: dict[tuple[str, str], Handler] = {}

    def on(self, host: str, path: str, response: Any, *, status: int = 200) -> None:
        """Answer ``host`` + ``path`` with JSON data, or with whatever a handler returns."""
        if callable(response):
            self._routes[host, path] = response
        else:
            self._routes[host, path] = lambda request: httpx.Response(status, json=response)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        handler = self._routes.get((request.url.host, request.url.path))
        if handler is not None:
            return handler(request)
        if request.url.host in (AUDIBLE_DE, AUDIBLE_US) and request.url.path.startswith(
            f"{CATALOG}/"
        ):
            asin = request.url.path.rsplit("/", 1)[1]
            return httpx.Response(
                200, json={"product": unknown_product(asin), "response_groups": ["always-returned"]}
            )
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    def to(self, host: str) -> list[httpx.Request]:
        return [request for request in self.requests if request.url.host == host]


@pytest.fixture
def apis() -> FakeApis:
    return FakeApis()


@pytest.fixture
async def provider(apis: FakeApis) -> AsyncIterator[AudnexusProvider]:
    async with _provider(apis) as audible:
        yield audible


def _provider(apis: FakeApis, **options: Any) -> AudnexusProvider:
    return AudnexusProvider(transport=httpx.MockTransport(apis), **options)


def test_provider_implements_the_interface(provider: AudnexusProvider) -> None:
    assert isinstance(provider, MetadataProvider)
    assert provider.name == "audible"


# --- search -------------------------------------------------------------------------------


async def test_search_maps_an_audible_product(provider: AudnexusProvider, apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    results = await provider.search("Der Name des Windes", language=Language.DE)

    edition = results[0]
    assert edition.provider == "audible"
    assert edition.provider_id == edition.asin == NAME_DES_WINDES
    assert edition.title == "Der Name des Windes"
    assert edition.subtitle == "Die Königsmörder-Chronik 1"
    assert edition.authors == ["Patrick Rothfuss"]  # translators are not authors
    assert edition.narrators == ["Stefan Kaminski"]
    assert edition.series == [
        SeriesRef(name="Die Königsmörder-Chronik", position="1", provider_id="B00FYVJ0YM")
    ]
    assert edition.language is Language.DE
    assert edition.abridged is False
    assert edition.kind is EditionKind.READING
    assert edition.runtime_minutes == 1688
    assert edition.release_date == date(2012, 9, 3)
    assert edition.publisher == "der Hörverlag"
    assert (
        edition.description == "Erster Absatz mit „Zitat“.\nZweiter Absatz & mehr.\nDritter Absatz."
    )
    assert edition.cover_url is not None
    assert edition.cover_url.endswith("._SL1024_.jpg")
    assert edition.sample_url == (
        "https://samples.audible.de/bk/example/000001/bk_example_000001_sample.mp3"
    )
    assert edition.isbn == "9783844508031"


async def test_a_sample_anywhere_but_at_audible_is_left_out(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    answer = fixture("audible_de_search.json")
    answer["products"][0]["sample_url"] = "https://example.test/bk_example_000001_sample.mp3"
    apis.on(AUDIBLE_DE, CATALOG, answer)

    results = await provider.search("Der Name des Windes", language=Language.DE)

    assert results[0].title == "Der Name des Windes"
    assert results[0].sample_url is None
    assert results[1].sample_url is None  # Audible named none


async def test_search_asks_the_catalog_of_the_language(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    await provider.search("  Der Name   des Windes ", language=Language.DE, limit=5)

    (request,) = apis.requests
    assert request.url.host == AUDIBLE_DE
    params = request.url.params
    assert params["keywords"] == "Der Name des Windes"
    assert params["num_results"] == "5"
    assert params["products_sort_by"] == "Relevance"
    assert params["image_sizes"] == "500,1024"
    groups = params["response_groups"].split(",")
    assert {"contributors", "media", "product_attrs", "product_desc", "series"} <= set(groups)
    assert "sample" in groups  # the address of the sample
    # Audible returns an empty product when both of these are requested together.
    assert not {"product_details", "relationships"} <= set(groups)


async def test_search_keeps_only_books_in_the_wanted_language(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    results = await provider.search("name", language=Language.DE)

    titles = [edition.title for edition in results]
    assert "Beispiel-Podcast" not in titles
    assert "The Way of Kings" not in titles  # English title in the German catalog
    assert all(edition.language is Language.DE for edition in results)


async def test_search_lists_unabridged_editions_first(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    results = await provider.search("name", language=Language.DE)

    assert [(edition.title, edition.abridged) for edition in results] == [
        ("Der Name des Windes", False),
        ("Wo der Wind die Namen trägt", False),
        ("Der Name der Rose", False),
        ("Das Phänomen Harry Potter. Das Hörbuch zum Buch", True),
    ]


async def test_search_tells_audio_dramas_from_readings(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))
    apis.on(AUDIBLE_US, CATALOG, fixture("audible_us_search.json"))

    german = {e.title: e.kind for e in await provider.search("name", language=Language.DE)}
    english = {e.title: e.kind for e in await provider.search("kings", language=Language.EN)}

    # Audible marks audio dramas with the content type "Performance" ...
    assert german["Wo der Wind die Namen trägt"] is EditionKind.AUDIO_DRAMA
    assert german["Der Name des Windes"] is EditionKind.READING
    # ... but files some as a plain product and only says so in the title.
    assert english["Way of the Wolf [Dramatized Adaptation]"] is EditionKind.AUDIO_DRAMA
    assert english["The Way of Kings"] is EditionKind.READING


async def test_search_puts_the_main_series_first(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_US, CATALOG, fixture("audible_us_search.json"))

    results = await provider.search("the way of kings", language=Language.EN)

    way_of_kings = next(edition for edition in results if edition.asin == WAY_OF_KINGS)
    assert way_of_kings.series == [
        SeriesRef(name="The Stormlight Archive", position="1", provider_id="B006K1RP8I"),
        SeriesRef(name="The Cosmere", position=None, provider_id="B0DMXTJ8WH"),
    ]
    assert results[-1].title == "The Scarlet Letter"  # abridged, although Audible ranked it first


async def test_search_without_language_merges_all_regions(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))
    apis.on(AUDIBLE_US, CATALOG, fixture("audible_us_search.json"))

    results = await provider.search("kings")

    asins = [edition.provider_id for edition in results]
    assert len(asins) == len(set(asins))  # "The Way of Kings" is in both catalogs
    assert {edition.language for edition in results} == {Language.DE, Language.EN}
    # The regions take turns, so the best match of each is near the top.
    assert {NAME_DES_WINDES, WAY_OF_KINGS} <= set(asins[:3])
    assert all(edition.abridged for edition in results[-2:])


async def test_search_respects_the_limit(provider: AudnexusProvider, apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    assert len(await provider.search("name", language=Language.DE, limit=2)) == 2
    assert await provider.search("name", language=Language.DE, limit=0) == []


async def test_search_never_asks_for_more_than_audible_allows(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    await provider.search("name", language=Language.DE, limit=500)

    assert apis.requests[0].url.params["num_results"] == "50"


async def test_empty_query_sends_no_request(provider: AudnexusProvider, apis: FakeApis) -> None:
    assert await provider.search("   ") == []
    assert apis.requests == []


async def test_search_in_a_region_that_is_not_configured_finds_nothing(apis: FakeApis) -> None:
    async with _provider(apis, regions=[AudibleRegion.US]) as provider:
        assert await provider.search("name", language=Language.DE) == []
    assert apis.requests == []


# --- author_works ------------------------------------------------------------------------


async def test_author_works_asks_for_the_newest_books_of_the_author(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    works = await provider.author_works("  Patrick   Rothfuss ", language=Language.DE, limit=20)

    (request,) = apis.requests
    assert request.url.host == AUDIBLE_DE
    params = request.url.params
    assert params["author"] == "Patrick Rothfuss"
    assert "keywords" not in params
    assert params["products_sort_by"] == "-ReleaseDate"
    assert params["num_results"] == "20"
    # Only books in the wanted language, in the order Audible gave them (newest first).
    assert works
    assert all(edition.language is Language.DE for edition in works)
    assert "Beispiel-Podcast" not in [edition.title for edition in works]


async def test_author_works_is_cached(provider: AudnexusProvider, apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    first = await provider.author_works("Patrick Rothfuss", language=Language.DE)
    first[0].title = "changed"
    second = await provider.author_works("patrick rothfuss", language=Language.DE)

    assert len(apis.requests) == 1
    assert second[0].title != "changed"


# --- author_catalog ----------------------------------------------------------------------


def _listed(asin: str, language: str = "german", kind: str = "SinglePartBook") -> dict[str, Any]:
    return {
        "asin": asin,
        "title": f"Buch {asin}",
        "language": language,
        "content_delivery_type": kind,
        "authors": [{"name": "Brandon Sanderson"}],
    }


class AuthorList:
    """The list Audible keeps for an author name, 50 entries a page, every language mixed."""

    def __init__(self, entries: list[dict[str, Any]], *, counted: bool = True) -> None:
        self.entries = entries
        self.counted = counted
        self.failing: set[int] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        if page in self.failing:
            return httpx.Response(503)
        size = int(request.url.params["num_results"])
        body: dict[str, Any] = {"products": self.entries[page * size : (page + 1) * size]}
        if self.counted:
            body["total_results"] = len(self.entries)
        return httpx.Response(200, json=body)


def _mixed(count: int) -> list[dict[str, Any]]:
    """Every fifth entry is German, the rest English, as at audible.de."""
    return [
        _listed(f"B0{index:08d}", "german" if index % 5 == 0 else "english")
        for index in range(count)
    ]


async def test_author_catalog_reads_every_page(provider: AudnexusProvider, apis: FakeApis) -> None:
    listed = AuthorList(_mixed(235))
    apis.on(AUDIBLE_DE, CATALOG, listed)

    catalog = await provider.author_catalog(" Brandon  Sanderson ", language=Language.DE)

    assert sorted(int(request.url.params["page"]) for request in apis.requests) == [0, 1, 2, 3, 4]
    params = apis.requests[0].url.params
    assert params["author"] == "Brandon Sanderson"
    assert params["num_results"] == "50"
    assert params["products_sort_by"] == "-ReleaseDate"
    assert "keywords" not in params
    assert catalog.complete is True
    # The German books of all five pages, in the order of the list (newest first).
    assert [edition.provider_id for edition in catalog.editions] == [
        f"B0{index:08d}" for index in range(0, 235, 5)
    ]


async def test_author_catalog_goes_by_the_count_not_by_a_short_page(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    """Audible drops entries from a page now and then (49 instead of 50 for Stephen King):
    a page that is not full is not the last one."""
    entries = _mixed(120)
    entries[7] = _listed("B0PODCAST1", kind="PodcastParent")

    def short_first_page(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        products = entries[page * 50 : (page + 1) * 50]
        if page == 0:
            products = products[:49]
        return httpx.Response(200, json={"products": products, "total_results": 120})

    apis.on(AUDIBLE_DE, CATALOG, short_first_page)

    catalog = await provider.author_catalog("Brandon Sanderson", language=Language.DE)

    assert len(apis.requests) == 3
    assert catalog.complete is True
    assert catalog.editions[-1].provider_id == "B000000115"
    assert "B0PODCAST1" not in [edition.provider_id for edition in catalog.editions]


async def test_author_catalog_stops_at_the_allowed_entries(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, AuthorList(_mixed(477)))

    catalog = await provider.author_catalog("Stephen King", language=Language.DE, max_entries=200)

    assert sorted(int(request.url.params["page"]) for request in apis.requests) == [0, 1, 2, 3]
    assert catalog.complete is False
    assert len(catalog.editions) == 40


async def test_author_catalog_without_a_count_reads_until_a_page_is_empty(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, AuthorList(_mixed(100), counted=False))

    catalog = await provider.author_catalog("Brandon Sanderson", language=Language.DE)

    assert [int(request.url.params["page"]) for request in apis.requests] == [0, 1, 2]
    assert catalog.complete is True
    assert len(catalog.editions) == 20


async def test_author_catalog_keeps_its_pages(provider: AudnexusProvider, apis: FakeApis) -> None:
    """A second look asks for nothing, and after a failed page only for that one."""
    listed = AuthorList(_mixed(150))
    listed.failing = {2}
    apis.on(AUDIBLE_DE, CATALOG, listed)

    with pytest.raises(IntegrationError):
        await provider.author_catalog("Brandon Sanderson", language=Language.DE)
    listed.failing = set()
    before = len(apis.requests)
    first = await provider.author_catalog("brandon sanderson", language=Language.DE)
    first.editions[0].title = "changed"
    second = await provider.author_catalog("Brandon Sanderson", language=Language.DE)

    assert [int(request.url.params["page"]) for request in apis.requests[before:]] == [2]
    assert len(first.editions) == 30
    assert second.editions[0].title != "changed"
    # A book seen in the list is known as an edition without another request.
    assert await provider.get_edition("B000000005", language=Language.DE) is not None
    assert len(apis.requests) == before + 1


async def test_author_catalog_of_nobody(provider: AudnexusProvider, apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, CATALOG, AuthorList([]))

    catalog = await provider.author_catalog("Niemand", language=Language.DE)

    assert catalog.editions == []
    assert catalog.complete is True
    assert len(apis.requests) == 1


async def test_author_catalog_without_name_or_region_sends_no_request(apis: FakeApis) -> None:
    async with _provider(apis, regions=[AudibleRegion.US]) as provider:
        assert (await provider.author_catalog("Jemand", language=Language.DE)).editions == []
        assert (await provider.author_catalog("  ", language=Language.EN)).editions == []
    assert apis.requests == []


async def test_author_works_without_name_or_region_sends_no_request(apis: FakeApis) -> None:
    async with _provider(apis, regions=[AudibleRegion.US]) as provider:
        assert await provider.author_works("Patrick Rothfuss", language=Language.DE) == []
        assert await provider.author_works("  ", language=Language.EN) == []
        assert await provider.author_works("Brandon Sanderson", language=Language.EN, limit=0) == []
    assert apis.requests == []


async def test_search_is_cached_and_returns_independent_copies(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    first = await provider.search("Der Name des Windes", language=Language.DE)
    first[0].authors.append("changed by the caller")
    second = await provider.search("der name des windes", language=Language.DE)

    assert len(apis.requests) == 1
    assert second[0].authors == ["Patrick Rothfuss"]


async def test_search_with_a_broken_answer_is_a_response_error(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, {"message": "something else"})

    with pytest.raises(IntegrationResponseError):
        await provider.search("name", language=Language.DE)


# --- edition ------------------------------------------------------------------------------


async def test_get_edition_by_asin(provider: AudnexusProvider, apis: FakeApis) -> None:
    apis.on(AUDIBLE_US, f"{CATALOG}/{WAY_OF_KINGS}", fixture("audible_us_product.json"))

    edition = await provider.get_edition(WAY_OF_KINGS, language=Language.EN)

    assert edition is not None
    assert edition.title == "The Way of Kings"
    assert edition.authors == ["Brandon Sanderson"]
    assert edition.narrators == ["Michael Kramer", "Kate Reading"]
    assert edition.language is Language.EN
    assert edition.abridged is False
    assert edition.kind is EditionKind.READING
    assert edition.description == "First paragraph.\nSecond paragraph."
    assert edition.isbn == "9781427209764"
    (request,) = apis.requests
    assert request.url.host == AUDIBLE_US
    assert "relationships" not in request.url.params["response_groups"]


async def test_get_edition_looks_in_the_other_region_if_needed(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_US, f"{CATALOG}/{WAY_OF_KINGS}", fixture("audible_us_product.json"))

    without_hint = await provider.get_edition(WAY_OF_KINGS)
    with_wrong_hint = await provider.get_edition(WAY_OF_KINGS, language=Language.DE)

    assert without_hint is not None
    assert with_wrong_hint is not None
    assert with_wrong_hint.language is Language.EN
    # German catalog first (it does not know the ASIN), then the US one. Both answers are cached.
    assert [request.url.host for request in apis.requests] == [AUDIBLE_DE, AUDIBLE_US]


async def test_get_edition_returns_none_for_an_unknown_asin(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, f"{CATALOG}/{UNKNOWN}", fixture("audible_unknown_product.json"))
    apis.on(AUDIBLE_US, f"{CATALOG}/{UNKNOWN}", {"message": "not found"}, status=404)

    assert await provider.get_edition(UNKNOWN) is None
    assert await provider.get_edition(UNKNOWN) is None
    assert len(apis.requests) == 2  # "not found" is cached too


@pytest.mark.parametrize("value", ["", "B003ZWFO7", "B003ZWFO7E1", "../health", "B003 WFO7E"])
async def test_invalid_asins_send_no_request(
    provider: AudnexusProvider, apis: FakeApis, value: str
) -> None:
    assert await provider.get_edition(value) is None
    assert await provider.get_series(value) is None
    assert await provider.get_chapters(value) == []
    assert apis.requests == []


async def test_asin_is_normalised(provider: AudnexusProvider, apis: FakeApis) -> None:
    apis.on(AUDIBLE_US, f"{CATALOG}/{WAY_OF_KINGS}", fixture("audible_us_product.json"))

    edition = await provider.get_edition(f" {WAY_OF_KINGS.lower()} ", language=Language.EN)

    assert edition is not None
    assert edition.provider_id == WAY_OF_KINGS


async def test_edition_seen_in_a_search_needs_no_second_request(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))
    await provider.search("Der Name des Windes", language=Language.DE)

    edition = await provider.get_edition(NAME_DES_WINDES, language=Language.DE)

    assert edition is not None
    assert edition.title == "Der Name des Windes"
    assert len(apis.requests) == 1


async def test_podcast_is_not_an_edition(provider: AudnexusProvider, apis: FakeApis) -> None:
    podcast = next(
        product
        for product in fixture("audible_de_search.json")["products"]
        if product["content_delivery_type"] == "PodcastParent"
    )
    apis.on(AUDIBLE_DE, f"{CATALOG}/{podcast['asin']}", {"product": podcast})

    assert await provider.get_edition(podcast["asin"], language=Language.DE) is None


# --- series -------------------------------------------------------------------------------


def _volumes_handler(
    products: list[dict[str, Any]], *, cut_off_after: int | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    """Answer ``?asins=...`` like Audible: known products in full, unknown ones empty."""
    known = {product["asin"]: product for product in products}

    def handler(request: httpx.Request) -> httpx.Response:
        asins = request.url.params["asins"].split(",")[:cut_off_after]
        found = [known.get(asin, unknown_product(asin)) for asin in asins]
        return httpx.Response(200, json={"products": found, "total_results": len(found)})

    return handler


async def test_get_series_lists_the_volumes_in_order(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, f"{CATALOG}/{DREI_FRAGEZEICHEN}", fixture("audible_de_series.json"))
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_series_volumes.json"))

    series = await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)

    assert series is not None
    assert series.provider == "audible"
    assert series.provider_id == DREI_FRAGEZEICHEN
    assert series.name == "Die drei ???"
    assert series.language is Language.DE
    assert [(e.series[0].position, e.title) for e in series.editions] == [
        ("1", "Die drei ??? und der Super-Papagei"),
        ("3", "Die drei ??? und der Karpatenhund"),
        ("24", "Die drei ??? und die silberne Spinne"),
        ("147", "Grusel auf Campbell Castle"),
        ("167", "Die drei ??? und das blaue Biest"),
        ("215", "Die drei ??? und die verlorene Zeit"),
    ]
    assert all(e.series[0].provider_id == DREI_FRAGEZEICHEN for e in series.editions)
    assert all(e.kind is EditionKind.AUDIO_DRAMA for e in series.editions)

    series_request, volumes_request = apis.requests
    assert "relationships" in series_request.url.params["response_groups"]
    assert "product_details" not in series_request.url.params["response_groups"]
    assert len(volumes_request.url.params["asins"].split(",")) == 6
    assert "relationships" not in volumes_request.url.params["response_groups"]


async def test_get_series_drops_a_placeholder_whose_volume_is_there(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    volumes = fixture("audible_de_series_volumes.json")["products"]
    first, second = volumes[0], volumes[1]
    position = first["series"][0]["sequence"]
    # Audible lists a planned volume with the date 2200-01-01. Volume 1 is out next to its
    # placeholder, the second volume here is only planned.
    holder = {**first, "asin": "B0HOLDER01", "release_date": "2200-01-01"}
    planned = {**second, "release_date": "2200-01-01"}
    series_answer = fixture("audible_de_series.json")
    series_answer["product"]["relationships"] = [
        {
            "asin": product["asin"],
            "relationship_to_product": "child",
            "relationship_type": "series",
            "sequence": product["series"][0]["sequence"],
            "sort": str(index),
        }
        for index, product in enumerate([holder, first, planned])
    ]
    apis.on(AUDIBLE_DE, f"{CATALOG}/{DREI_FRAGEZEICHEN}", series_answer)
    apis.on(AUDIBLE_DE, CATALOG, _volumes_handler([holder, first, planned]))

    series = await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)

    assert series is not None
    assert [e.provider_id for e in series.editions] == [first["asin"], second["asin"]]
    assert series.editions[0].series[0].position == position


async def test_get_series_skips_volumes_audible_no_longer_knows(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    volumes = fixture("audible_de_series_volumes.json")["products"]
    apis.on(AUDIBLE_DE, f"{CATALOG}/{DREI_FRAGEZEICHEN}", fixture("audible_de_series.json"))
    apis.on(AUDIBLE_DE, CATALOG, _volumes_handler(volumes[:4]))

    series = await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)

    assert series is not None
    assert len(series.editions) == 4
    assert len(apis.requests) == 2  # the empty products were an answer, so no second attempt


async def test_get_series_takes_the_position_from_the_series_if_the_volume_has_none(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    volumes = fixture("audible_de_series_volumes.json")["products"]
    for volume in volumes:
        del volume["series"]
    apis.on(AUDIBLE_DE, f"{CATALOG}/{DREI_FRAGEZEICHEN}", fixture("audible_de_series.json"))
    apis.on(AUDIBLE_DE, CATALOG, _volumes_handler(volumes))

    series = await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)

    assert series is not None
    assert series.editions[0].series == [
        SeriesRef(name="Die drei ???", position="1", provider_id=DREI_FRAGEZEICHEN)
    ]


def _large_series(count: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    template = fixture("audible_de_series_volumes.json")["products"][0]
    series = fixture("audible_de_series.json")
    volumes = []
    relationships = []
    for number in range(1, count + 1):
        asin = f"B0VOL{number:05d}"
        volumes.append({**template, "asin": asin, "title": f"Folge {number}", "series": []})
        relationships.append(
            {
                "asin": asin,
                "relationship_to_product": "child",
                "relationship_type": "series",
                "sequence": str(number),
                "sort": str(number + 1),
            }
        )
    series["product"]["relationships"] = list(reversed(relationships))
    return series, volumes


async def test_get_series_fetches_large_series_in_batches(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    series_data, volumes = _large_series(120)
    apis.on(AUDIBLE_DE, f"{CATALOG}/{DREI_FRAGEZEICHEN}", series_data)
    apis.on(AUDIBLE_DE, CATALOG, _volumes_handler(volumes))

    series = await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)

    assert series is not None
    assert [e.series[0].position for e in series.editions] == [str(n) for n in range(1, 121)]
    batch_sizes = [len(r.url.params["asins"].split(",")) for r in apis.requests[1:]]
    assert batch_sizes == [50, 50, 20]


async def test_get_series_asks_again_if_audible_cuts_a_batch_short(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    series_data, volumes = _large_series(50)
    apis.on(AUDIBLE_DE, f"{CATALOG}/{DREI_FRAGEZEICHEN}", series_data)
    apis.on(AUDIBLE_DE, CATALOG, _volumes_handler(volumes, cut_off_after=20))

    series = await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)

    assert series is not None
    assert len(series.editions) == 50
    batch_sizes = [len(r.url.params["asins"].split(",")) for r in apis.requests[1:]]
    assert batch_sizes == [50, 10, 10, 10]


async def test_get_series_returns_none_for_a_book_or_an_unknown_asin(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, f"{CATALOG}/{WAY_OF_KINGS}", fixture("audible_us_product.json"))
    apis.on(AUDIBLE_US, f"{CATALOG}/{WAY_OF_KINGS}", fixture("audible_us_product.json"))

    assert await provider.get_series(WAY_OF_KINGS) is None
    assert await provider.get_series(UNKNOWN) is None


async def test_get_series_is_cached_and_remembers_the_volumes(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, f"{CATALOG}/{DREI_FRAGEZEICHEN}", fixture("audible_de_series.json"))
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_series_volumes.json"))

    first = await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)
    assert first is not None
    first.editions.clear()
    second = await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)
    volume = await provider.get_edition("B0B1QKF361", language=Language.DE)

    assert second is not None
    assert len(second.editions) == 6
    assert volume is not None
    assert volume.title == "Die drei ??? und der Super-Papagei"
    assert len(apis.requests) == 2


# --- chapters -----------------------------------------------------------------------------


async def test_get_chapters_from_audnexus(provider: AudnexusProvider, apis: FakeApis) -> None:
    apis.on(AUDNEXUS, f"/books/{HAIL_MARY}/chapters", fixture("audnexus_chapters.json"))

    chapters = await provider.get_chapters(HAIL_MARY, language=Language.EN)

    assert [(c.title, c.start_ms, c.length_ms) for c in chapters] == [
        ("Opening Credits", 0, 11264),
        ("Dedication", 11264, 5909),
        ("Chapter 1", 17173, 2203838),
        ("End Credits", 58206218, 37983),
    ]
    (request,) = apis.requests
    assert request.url.params["region"] == "us"

    assert await provider.get_chapters(HAIL_MARY, language=Language.EN) == chapters
    assert len(apis.requests) == 1


async def test_get_chapters_tries_the_other_region(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["region"] == "de":
            return httpx.Response(404, json=fixture("audnexus_not_found.json"))
        return httpx.Response(200, json=fixture("audnexus_chapters.json"))

    apis.on(AUDNEXUS, f"/books/{HAIL_MARY}/chapters", handler)

    chapters = await provider.get_chapters(HAIL_MARY)

    assert len(chapters) == 4
    assert [request.url.params["region"] for request in apis.requests] == ["de", "us"]


@pytest.mark.parametrize("status", [400, 404])
async def test_get_chapters_returns_nothing_if_audnexus_has_none(
    provider: AudnexusProvider, apis: FakeApis, status: int
) -> None:
    # 404: unknown book. 400: the ASIN is a podcast, not a book.
    apis.on(
        AUDNEXUS, f"/books/{UNKNOWN}/chapters", fixture("audnexus_not_found.json"), status=status
    )

    assert await provider.get_chapters(UNKNOWN) == []


async def test_chapter_set_carries_runtime_and_audibles_own_clips(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    body = fixture("audnexus_chapters.json") | {
        "brandIntroDurationMs": 2043,
        "brandOutroDurationMs": 5061,
    }
    apis.on(AUDNEXUS, f"/books/{HAIL_MARY}/chapters", body)

    found = await provider.get_chapter_set(HAIL_MARY, language=Language.EN)

    assert isinstance(provider, ChapterTimings)
    assert found is not None
    assert (found.provider_id, found.runtime_ms, found.intro_ms, found.outro_ms) == (
        HAIL_MARY,
        58244201,
        2043,
        5061,
    )
    assert found.accurate
    assert len(found.chapters) == 4
    # The same answer serves the plain chapter list: one request for both.
    found.chapters.clear()
    assert len(await provider.get_chapters(HAIL_MARY, language=Language.EN)) == 4
    assert len(apis.requests) == 1


async def test_chapter_set_tells_when_audible_does_not_vouch_for_the_times(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    body = fixture("audnexus_chapters.json") | {"isAccurate": False, "runtimeLengthMs": 0}
    apis.on(AUDNEXUS, f"/books/{HAIL_MARY}/chapters", body)

    found = await provider.get_chapter_set(HAIL_MARY, language=Language.EN)

    assert found is not None
    assert (found.accurate, found.runtime_ms) == (False, None)


async def test_chapter_set_is_none_without_chapters(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDNEXUS, f"/books/{UNKNOWN}/chapters", fixture("audnexus_not_found.json"), status=404)
    apis.on(AUDNEXUS, f"/books/{HAIL_MARY}/chapters", {"asin": HAIL_MARY, "chapters": []})

    assert await provider.get_chapter_set(UNKNOWN) is None
    assert await provider.get_chapter_set(HAIL_MARY) is None
    assert await provider.get_chapter_set("not an asin") is None


# --- failures -----------------------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_rate_limit_and_server_errors_are_worth_retrying(
    provider: AudnexusProvider, apis: FakeApis, status: int
) -> None:
    apis.on(AUDIBLE_DE, f"{CATALOG}/{WAY_OF_KINGS}", {}, status=status)
    apis.on(AUDNEXUS, f"/books/{HAIL_MARY}/chapters", {}, status=status)

    with pytest.raises(IntegrationUnavailableError) as audible_error:
        await provider.get_edition(WAY_OF_KINGS)
    with pytest.raises(IntegrationUnavailableError) as audnexus_error:
        await provider.get_chapters(HAIL_MARY)

    assert audible_error.value.status_code == status
    assert "Audible (de)" in str(audible_error.value)
    assert "Audnexus" in str(audnexus_error.value)


async def test_unreachable_api_is_unavailable(provider: AudnexusProvider, apis: FakeApis) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    apis.on(AUDIBLE_DE, CATALOG, handler)

    with pytest.raises(IntegrationUnavailableError):
        await provider.search("name", language=Language.DE)


async def test_failures_are_not_cached(provider: AudnexusProvider, apis: FakeApis) -> None:
    apis.on(AUDIBLE_US, f"{CATALOG}/{WAY_OF_KINGS}", {}, status=503)
    with pytest.raises(IntegrationUnavailableError):
        await provider.get_edition(WAY_OF_KINGS, language=Language.EN)

    apis.on(AUDIBLE_US, f"{CATALOG}/{WAY_OF_KINGS}", fixture("audible_us_product.json"))

    assert await provider.get_edition(WAY_OF_KINGS, language=Language.EN) is not None


async def test_answer_that_is_not_json_is_a_response_error(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, lambda request: httpx.Response(200, text="<html>"))

    with pytest.raises(IntegrationResponseError):
        await provider.search("name", language=Language.DE)


# --- cache and rate limit -----------------------------------------------------------------


class CountingLimiter(RateLimiter):
    def __init__(self) -> None:
        super().__init__(max_calls=1000, period=1.0)
        self.calls = 0

    async def acquire(self) -> None:
        self.calls += 1
        await super().acquire()


async def test_every_request_goes_through_its_rate_limiter(apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, f"{CATALOG}/{DREI_FRAGEZEICHEN}", fixture("audible_de_series.json"))
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_series_volumes.json"))
    apis.on(AUDNEXUS, f"/books/{HAIL_MARY}/chapters", fixture("audnexus_chapters.json"))
    audible, audnexus = CountingLimiter(), CountingLimiter()

    async with _provider(apis, audible_limiter=audible, audnexus_limiter=audnexus) as provider:
        await provider.get_series(DREI_FRAGEZEICHEN, language=Language.DE)
        await provider.get_chapters(HAIL_MARY, language=Language.EN)
        await provider.get_chapters(HAIL_MARY, language=Language.EN)  # cached, no request

    assert audible.calls == len(apis.to(AUDIBLE_DE)) == 2
    assert audnexus.calls == len(apis.to(AUDNEXUS)) == 1


async def test_providers_can_share_one_cache(apis: FakeApis) -> None:
    apis.on(AUDIBLE_US, f"{CATALOG}/{WAY_OF_KINGS}", fixture("audible_us_product.json"))
    cache = TTLCache()

    async with _provider(apis, cache=cache) as first:
        await first.get_edition(WAY_OF_KINGS, language=Language.EN)
    async with _provider(apis, cache=cache) as second:
        assert await second.get_edition(WAY_OF_KINGS, language=Language.EN) is not None

    assert len(apis.requests) == 1


# --- connection test ----------------------------------------------------------------------


async def test_connection_test_checks_both_catalogs_and_audnexus(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, {"products": [], "total_results": 0})
    apis.on(AUDIBLE_US, CATALOG, {"products": [], "total_results": 0})
    apis.on(AUDNEXUS, "/health", fixture("audnexus_health.json"))

    result = await provider.test()

    assert result.ok
    assert {request.url.host for request in apis.requests} == {AUDIBLE_DE, AUDIBLE_US, AUDNEXUS}


async def test_connection_test_reports_which_system_failed(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    apis.on(AUDIBLE_DE, CATALOG, {"products": []})
    apis.on(AUDIBLE_US, CATALOG, {"products": []})
    unhealthy = {**fixture("audnexus_health.json"), "status": "unhealthy"}
    apis.on(AUDNEXUS, "/health", unhealthy, status=503)

    result = await provider.test()

    assert not result.ok
    assert "Audnexus" in result.message


async def test_connection_test_fails_if_audible_is_unreachable(
    provider: AudnexusProvider, apis: FakeApis
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    apis.on(AUDIBLE_DE, CATALOG, handler)

    result = await provider.test()

    assert not result.ok
    assert "Audible (de)" in result.message


def test_at_least_one_region_is_required() -> None:
    with pytest.raises(ValueError, match="region"):
        AudnexusProvider(regions=[])
