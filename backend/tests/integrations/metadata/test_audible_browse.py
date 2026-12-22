"""Browsing the Audible catalog for the discover page (``CatalogBrowser``, UP-17).

The answers reuse ``audible_de_search.json``: best sellers, narrator lists and similar titles
come in the same product shape as a search (the similar titles under ``similar_products``).
"""

from datetime import date

import httpx
import pytest

from audioarr.core.types import Language
from audioarr.integrations.metadata.audnexus import AudibleRegion, AudnexusProvider
from audioarr.integrations.metadata.base import BrowseOrder, CatalogBrowser, Similarity
from audioarr.integrations.metadata.fallback import WithLibraryFallback

from .test_audnexus import AUDIBLE_DE, AUDIBLE_US, CATALOG, NAME_DES_WINDES, FakeApis, fixture

pytestmark = pytest.mark.integration


@pytest.fixture
def apis() -> FakeApis:
    return FakeApis()


def _provider(apis: FakeApis, **options: object) -> AudnexusProvider:
    return AudnexusProvider(transport=httpx.MockTransport(apis), **options)  # type: ignore[arg-type]


def _sims(request: httpx.Request) -> httpx.Response:
    products = fixture("audible_de_search.json")["products"]
    return httpx.Response(200, json={"similar_products": products, "response_groups": []})


async def test_provider_can_browse(apis: FakeApis) -> None:
    async with _provider(apis) as provider:
        assert isinstance(provider, CatalogBrowser)
        assert isinstance(WithLibraryFallback(provider, lambda: None), CatalogBrowser)


async def test_best_sellers_of_one_language(apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    async with _provider(apis) as provider:
        found = await provider.browse(language=Language.DE, order=BrowseOrder.POPULAR, page=2)

    (request,) = apis.requests
    params = request.url.params
    assert params["products_sort_by"] == "BestSellers"
    assert params["page"] == "2"
    assert params["num_results"] == "50"
    assert "keywords" not in params
    # The English book of the German marketplace and the podcast are left out.
    assert found[0].provider_id == NAME_DES_WINDES
    assert all(edition.language is Language.DE for edition in found)
    assert "Beispiel-Podcast" not in [edition.title for edition in found]


async def test_newest_asks_for_the_release_date(apis: FakeApis) -> None:
    apis.on(AUDIBLE_US, CATALOG, fixture("audible_us_search.json"))

    async with _provider(apis) as provider:
        await provider.browse(language=Language.EN, order=BrowseOrder.NEWEST, limit=10)

    (request,) = apis.requests
    assert request.url.host == AUDIBLE_US
    assert request.url.params["products_sort_by"] == "-ReleaseDate"
    assert request.url.params["page"] == "0"
    assert request.url.params["num_results"] == "10"


async def test_browsing_is_cached(apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    async with _provider(apis) as provider:
        first = await provider.browse(language=Language.DE, order=BrowseOrder.POPULAR)
        first[0].title = "changed"
        second = await provider.browse(language=Language.DE, order=BrowseOrder.POPULAR)
        # A book seen while browsing is known as an edition without another request.
        edition = await provider.get_edition(NAME_DES_WINDES, language=Language.DE)

    assert len(apis.requests) == 1
    assert second[0].title != "changed"
    assert edition is not None


async def test_browsing_without_region_sends_nothing(apis: FakeApis) -> None:
    async with _provider(apis, regions=[AudibleRegion.US]) as provider:
        assert await provider.browse(language=Language.DE, order=BrowseOrder.POPULAR) == []
        assert await provider.browse(language=Language.EN, order=BrowseOrder.POPULAR, page=-1) == []
        assert await provider.narrator_works("David Nathan", language=Language.DE) == []
    assert apis.requests == []


async def test_narrator_works_newest_first(apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, CATALOG, fixture("audible_de_search.json"))

    async with _provider(apis) as provider:
        found = await provider.narrator_works("  Stefan   Kaminski ", language=Language.DE)
        await provider.narrator_works("stefan kaminski", language=Language.DE)

    (request,) = apis.requests
    assert request.url.params["narrator"] == "Stefan Kaminski"
    assert request.url.params["products_sort_by"] == "-ReleaseDate"
    assert "author" not in request.url.params
    assert all(edition.language is Language.DE for edition in found)


async def test_similar_titles(apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, f"{CATALOG}/{NAME_DES_WINDES}/sims", _sims)

    async with _provider(apis) as provider:
        found = await provider.similar(
            NAME_DES_WINDES.lower(), similarity=Similarity.SAME_NARRATOR, language=Language.DE
        )
        edition = await provider.get_edition("B004V00KXC", language=Language.DE)

    sims = apis.requests[0]
    assert sims.url.params["similarity_type"] == "ByTheSameNarrator"
    # "product_details" is not offered for similar titles and must not be asked for.
    assert "product_details" not in sims.url.params["response_groups"]
    assert "series" in sims.url.params["response_groups"]
    assert found[0].release_date == date(2012, 9, 3)
    assert all(edition.language is Language.DE for edition in found)
    assert "Beispiel-Podcast" not in [edition.title for edition in found]
    # Similar titles lack the ISBN, so they are not kept as editions: this one is fetched
    # (and unknown to the fake catalog, so it ends as None).
    assert apis.requests[1].url.path == f"{CATALOG}/B004V00KXC"
    assert edition is None


async def test_similar_titles_try_the_other_marketplace(apis: FakeApis) -> None:
    apis.on(AUDIBLE_DE, f"{CATALOG}/{NAME_DES_WINDES}/sims", {"message": "not found"}, status=404)
    apis.on(AUDIBLE_US, f"{CATALOG}/{NAME_DES_WINDES}/sims", _sims)

    async with _provider(apis) as provider:
        found = await provider.similar(NAME_DES_WINDES, similarity=Similarity.SIMILAR)
        assert await provider.similar("not an asin", similarity=Similarity.SIMILAR) == []

    assert [request.url.host for request in apis.requests] == [AUDIBLE_DE, AUDIBLE_US]
    assert apis.requests[0].url.params["similarity_type"] == "RawSimilarities"
    assert found


async def test_fallback_without_browsing_provider_is_empty() -> None:
    from tests.fakes import FakeMetadata

    class Plain(FakeMetadata):
        browse = None  # type: ignore[assignment]

    wrapped = WithLibraryFallback(Plain(), lambda: None)
    assert await wrapped.browse(language=Language.DE, order=BrowseOrder.POPULAR) == []
    assert await wrapped.narrator_works("David Nathan", language=Language.DE) == []
    assert await wrapped.similar(NAME_DES_WINDES, similarity=Similarity.SIMILAR) == []
