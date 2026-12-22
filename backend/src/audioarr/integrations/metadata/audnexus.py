"""Audible metadata for the regions DE and US.

Two public APIs, neither needs a token:

- The Audible catalog API (``api.audible.de``, ``api.audible.com``) for search, editions and
  series. Audnexus and Audiobookshelf read the same catalog, so titles, series names and
  positions match what Audiobookshelf shows later. Audnexus itself cannot list the volumes of a
  series and does not pass on the content type that separates a reading from an audio drama.
- Audnexus (``api.audnex.us``) for chapters. Audible only hands those to signed-in clients.

Browsing for the discover page (``CatalogBrowser``) uses the same catalog API: best sellers
(``products_sort_by=BestSellers``), the works of a narrator (``narrator=``) and similar titles
(``/catalog/products/{asin}/sims``). Neither needs a token either.

The identifier of an edition and of a series is the ASIN.
"""

import asyncio
import html
import logging
import re
from collections.abc import Awaitable, Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from functools import partial
from itertools import batched, zip_longest
from types import TracebackType
from typing import Any, Self

import httpx

from audioarr.core.types import EditionKind, Language
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationError,
    IntegrationResponseError,
)
from audioarr.integrations.http import build_client, request_json
from audioarr.integrations.metadata.base import (
    AuthorCatalog,
    BrowseOrder,
    Chapter,
    ChapterSet,
    EditionMetadata,
    SeriesMetadata,
    SeriesRef,
    Similarity,
    without_replaced,
)
from audioarr.integrations.metadata.cache import TTLCache
from audioarr.integrations.metadata.ratelimit import RateLimiter
from audioarr.integrations.metadata.samples import is_sample_url

logger = logging.getLogger(__name__)

PROVIDER_NAME = "audible"
AUDNEXUS_URL = "https://api.audnex.us"


class AudibleRegion(StrEnum):
    """Audible marketplaces AudioARR uses. The value is the region code Audnexus expects."""

    DE = "de"
    US = "us"


_AUDIBLE_URLS = {
    AudibleRegion.DE: "https://api.audible.de",
    AudibleRegion.US: "https://api.audible.com",
}
_REGION_FOR_LANGUAGE = {Language.DE: AudibleRegion.DE, Language.EN: AudibleRegion.US}
_LANGUAGES = {"german": Language.DE, "english": Language.EN}
_ABRIDGED = {"unabridged": False, "abridged": True}

# Audible answers with an empty product when "product_details" and "relationships" are
# requested together, so editions and series use separate sets of response groups.
# "sample" adds ``sample_url``, the address of the sample (checked on 22.11.2026: the products
# stay complete with it).
_EDITION_GROUPS = (
    "contributors,media,product_attrs,product_desc,product_details,product_extended_attrs,"
    "sample,series"
)
_SERIES_GROUPS = "product_attrs,product_desc,relationships"
# The similar titles ("sims") do not offer "product_details" (only the ISBN is in there).
_SIMS_GROUPS = "contributors,media,product_attrs,product_desc,product_extended_attrs,series"
_IMAGE_SIZES = "500,1024"

_BOOK_DELIVERY_TYPES = frozenset({"SinglePartBook", "MultiPartBook"})
_SERIES_DELIVERY_TYPE = "BookSeries"
_DRAMA_CONTENT_TYPE = "Performance"
_READING_CONTENT_TYPE = "Product"
# Audible files some dramatised productions as a plain product and only says so in the title,
# for example "Way of the Wolf [Dramatized Adaptation]".
_DRAMA_MARKER = re.compile(
    r"h(ö|oe)rspiel|dramati[sz]ed|dramati[sz]ation|audio ?drama|radio (play|drama)",
    re.IGNORECASE,
)
# Audible lists translators and editors among the authors as "Name - translator".
_CONTRIBUTOR_ROLE = re.compile(r"\s+-\s+\w[\w .]*$")
_ASIN = re.compile(r"[A-Z0-9]{10}")
# Tags that start a new line when a publisher summary is turned into plain text.
_BLOCK_TAG = re.compile(r"<br\s*/?>|</?(?:p|div|li|ul|ol)\b[^>]*>", re.IGNORECASE)

_MAX_SEARCH_RESULTS = 50
_BATCH_SIZE = 50
_RETRY_BATCH_SIZE = 10

_HOUR = 3600.0
_TTL_SEARCH = _HOUR
_TTL_EDITION = 24 * _HOUR
_TTL_SERIES = 12 * _HOUR
_TTL_CHAPTERS = 7 * 24 * _HOUR
_TTL_NOT_FOUND = _HOUR / 4
_TTL_BROWSE = 6 * _HOUR

_BROWSE_SORT = {BrowseOrder.POPULAR: "BestSellers", BrowseOrder.NEWEST: "-ReleaseDate"}
_SIMILARITY = {
    Similarity.SIMILAR: "RawSimilarities",
    Similarity.SAME_AUTHOR: "ByTheSameAuthor",
    Similarity.SAME_NARRATOR: "ByTheSameNarrator",
    Similarity.SAME_SERIES: "InTheSameSeries",
    Similarity.NEXT_IN_SERIES: "NextInSameSeries",
}


@dataclass(frozen=True)
class _CatalogPage:
    """One page of the list Audible keeps for an author name."""

    editions: list[EditionMetadata]
    entries: int
    """Entries on the page, books or not: an empty page is past the end of the list."""
    total: int | None
    """Entries of the whole list, in every language (``total_results``)."""


class AudnexusProvider:
    """``MetadataProvider`` for Audible, with chapters from Audnexus.

    ``regions`` lists the marketplaces in the order they are asked when no language is given.
    Pass a shared ``cache`` to keep answers across provider instances. ``transport`` exists for
    tests.
    """

    name = PROVIDER_NAME

    def __init__(
        self,
        *,
        regions: Sequence[AudibleRegion] = (AudibleRegion.DE, AudibleRegion.US),
        audnexus_url: str = AUDNEXUS_URL,
        cache: TTLCache | None = None,
        audible_limiter: RateLimiter | None = None,
        audnexus_limiter: RateLimiter | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not regions:
            raise ValueError("at least one region is required")
        self._regions = tuple(dict.fromkeys(regions))
        self._cache = cache if cache is not None else TTLCache()
        self._audible_limiter = audible_limiter or RateLimiter(max_calls=3, period=1.0)
        self._audnexus_limiter = audnexus_limiter or RateLimiter(max_calls=60, period=60.0)
        self._audible = {
            region: build_client(_AUDIBLE_URLS[region], transport=transport)
            for region in self._regions
        }
        self._audnexus = build_client(audnexus_url, transport=transport)

    async def aclose(self) -> None:
        for client in (*self._audible.values(), self._audnexus):
            await client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    # --- MetadataProvider -----------------------------------------------------------------

    async def test(self) -> ConnectionTestResult:
        try:
            for region in self._regions:
                await self._audible_get(
                    region, "/1.0/catalog/products", {"num_results": "1", "keywords": "test"}
                )
            health = await self._audnexus_get("/health", {})
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        if not isinstance(health, Mapping) or health.get("status") != "healthy":
            return ConnectionTestResult(ok=False, message="Audnexus: meldet sich als gestört")
        return ConnectionTestResult(ok=True, message="Audible-Katalog und Audnexus erreichbar")

    async def search(
        self, query: str, *, language: Language | None = None, limit: int = 20
    ) -> list[EditionMetadata]:
        keywords = " ".join(query.split())
        if not keywords or limit < 1:
            return []
        if language is None:
            regions = self._regions
        else:
            regions = tuple(r for r in self._regions if r is _REGION_FOR_LANGUAGE[language])
        count = min(limit, _MAX_SEARCH_RESULTS)
        per_region = await asyncio.gather(
            *(self._search_region(region, keywords, count) for region in regions)
        )

        # Take turns between the regions, so the best matches of each stay on top.
        merged: dict[str, EditionMetadata] = {}
        for rank in zip_longest(*per_region):
            for edition in rank:
                if edition is None or edition.provider_id in merged:
                    continue
                if language is not None and edition.language is not language:
                    continue
                merged[edition.provider_id] = edition
        # Stable: relevance decides within the unabridged and within the abridged editions.
        ordered = sorted(merged.values(), key=lambda edition: edition.abridged is True)
        return _copies(ordered[:limit])

    async def author_works(
        self, author: str, *, language: Language, limit: int = 50
    ) -> list[EditionMetadata]:
        name = " ".join(author.split())
        if not name or limit < 1:
            return []
        region = _REGION_FOR_LANGUAGE[language]
        if region not in self._audible:
            return []
        count = min(limit, _MAX_SEARCH_RESULTS)

        async def load() -> list[EditionMetadata]:
            data = await self._audible_get(
                region,
                "/1.0/catalog/products",
                {
                    "author": name,
                    "num_results": str(count),
                    "products_sort_by": "-ReleaseDate",
                    "response_groups": _EDITION_GROUPS,
                    "image_sizes": _IMAGE_SIZES,
                },
            )
            return self._editions_from(region, _products(data))

        editions = await self._cached(("author", region, name.casefold(), count), load, _TTL_SEARCH)
        return _copies(edition for edition in editions if edition.language is language)

    async def author_catalog(
        self, author: str, *, language: Language, max_entries: int = 1000
    ) -> AuthorCatalog:
        """Every book Audible files under the name, page by page.

        A marketplace sells every language, and the list has no language filter: of the 235
        entries for Brandon Sanderson at audible.de 42 are German, spread over all five pages.
        So the whole list is read (50 per page, the pages side by side within the rate limit)
        and each page is kept on its own, which lets a second look and a retry after a failed
        page ask only for what is missing.
        """
        name = " ".join(author.split())
        region = _REGION_FOR_LANGUAGE[language]
        if not name or max_entries < 1 or region not in self._audible:
            return AuthorCatalog()
        allowed = -(-max_entries // _MAX_SEARCH_RESULTS)
        pages = [await self._author_page(region, name, 0)]
        total = pages[0].total
        if total is not None:
            needed = max(1, -(-total // _MAX_SEARCH_RESULTS))
            pages += await asyncio.gather(
                *(self._author_page(region, name, page) for page in range(1, min(needed, allowed)))
            )
            complete = needed <= allowed
        else:
            # No count in the answer: go on until a page comes back empty.
            while pages[-1].entries and len(pages) < allowed:
                pages.append(await self._author_page(region, name, len(pages)))
            complete = pages[-1].entries == 0
        if not complete:
            logger.info(
                "Audible (%s): %s has more than %d entries, only the newest were read",
                region.value,
                name,
                allowed * _MAX_SEARCH_RESULTS,
            )
        editions = {
            edition.provider_id: edition
            for page in pages
            for edition in page.editions
            if edition.language is language
        }
        return AuthorCatalog(editions=_copies(editions.values()), complete=complete)

    async def _author_page(self, region: AudibleRegion, name: str, page: int) -> "_CatalogPage":
        async def load() -> _CatalogPage:
            data = await self._audible_get(
                region,
                "/1.0/catalog/products",
                {
                    "author": name,
                    "page": str(page),
                    "num_results": str(_MAX_SEARCH_RESULTS),
                    "products_sort_by": "-ReleaseDate",
                    "response_groups": _EDITION_GROUPS,
                    "image_sizes": _IMAGE_SIZES,
                },
            )
            products = _products(data)
            return _CatalogPage(
                editions=self._editions_from(region, products),
                entries=len(products),
                total=_int(data.get("total_results")),
            )

        return await self._cached(("author-page", region, name.casefold(), page), load, _TTL_SEARCH)

    async def get_edition(
        self, provider_id: str, *, language: Language | None = None
    ) -> EditionMetadata | None:
        asin = _normalise_asin(provider_id)
        if asin is None:
            return None
        for region in self._region_order(language):
            edition = await self._edition(region, asin)
            if edition is not None:
                return edition.model_copy(deep=True)
        return None

    async def get_series(
        self, provider_id: str, *, language: Language | None = None
    ) -> SeriesMetadata | None:
        asin = _normalise_asin(provider_id)
        if asin is None:
            return None
        for region in self._region_order(language):
            series = await self._cached(
                ("series", region, asin), partial(self._load_series, region, asin), _TTL_SERIES
            )
            if series is not None:
                return series.model_copy(deep=True)
        return None

    async def get_chapters(
        self, provider_id: str, *, language: Language | None = None
    ) -> list[Chapter]:
        asin = _normalise_asin(provider_id)
        if asin is None:
            return []
        found = await self.get_chapter_set(asin, language=language)
        return found.chapters if found is not None else []

    async def get_chapter_set(
        self, provider_id: str, *, language: Language | None = None
    ) -> ChapterSet | None:
        """The chapters with the runtime and Audible's own clips (``ChapterTimings``)."""
        asin = _normalise_asin(provider_id)
        if asin is None:
            return None
        for region in self._region_order(language):
            found = await self._cached(
                ("chapters", region, asin),
                partial(self._load_chapters, region, asin),
                _TTL_CHAPTERS,
            )
            if found is not None and found.chapters:
                return found.model_copy(deep=True)
        return None

    # --- CatalogBrowser (UP-17) -----------------------------------------------------------

    async def browse(
        self, *, language: Language, order: BrowseOrder, page: int = 0, limit: int = 50
    ) -> list[EditionMetadata]:
        region = _REGION_FOR_LANGUAGE[language]
        if region not in self._audible or limit < 1 or page < 0:
            return []
        count = min(limit, _MAX_SEARCH_RESULTS)

        async def load() -> list[EditionMetadata]:
            data = await self._audible_get(
                region,
                "/1.0/catalog/products",
                {
                    # Audible counts pages from 0: page 0 and no page give the same answer.
                    "page": str(page),
                    "num_results": str(count),
                    "products_sort_by": _BROWSE_SORT[order],
                    "response_groups": _EDITION_GROUPS,
                    "image_sizes": _IMAGE_SIZES,
                },
            )
            return self._editions_from(region, _products(data))

        editions = await self._cached(("browse", region, order, page, count), load, _TTL_BROWSE)
        # The marketplace of a language sells books in other languages too.
        return _copies(edition for edition in editions if edition.language is language)

    async def narrator_works(
        self, narrator: str, *, language: Language, limit: int = 50
    ) -> list[EditionMetadata]:
        name = " ".join(narrator.split())
        region = _REGION_FOR_LANGUAGE[language]
        if not name or limit < 1 or region not in self._audible:
            return []
        count = min(limit, _MAX_SEARCH_RESULTS)

        async def load() -> list[EditionMetadata]:
            data = await self._audible_get(
                region,
                "/1.0/catalog/products",
                {
                    "narrator": name,
                    "num_results": str(count),
                    "products_sort_by": "-ReleaseDate",
                    "response_groups": _EDITION_GROUPS,
                    "image_sizes": _IMAGE_SIZES,
                },
            )
            return self._editions_from(region, _products(data))

        editions = await self._cached(
            ("narrator", region, name.casefold(), count), load, _TTL_SEARCH
        )
        return _copies(edition for edition in editions if edition.language is language)

    async def similar(
        self,
        provider_id: str,
        *,
        similarity: Similarity,
        language: Language | None = None,
        limit: int = 20,
    ) -> list[EditionMetadata]:
        asin = _normalise_asin(provider_id)
        if asin is None or limit < 1:
            return []
        count = min(limit, _MAX_SEARCH_RESULTS)
        for region in self._region_order(language):
            editions = await self._cached(
                ("similar", region, asin, similarity, count),
                partial(self._load_similar, region, asin, similarity, count),
                _TTL_SEARCH,
            )
            if editions:
                return _copies(
                    edition
                    for edition in editions
                    if language is None or edition.language is language
                )
        return []

    async def _load_similar(
        self, region: AudibleRegion, asin: str, similarity: Similarity, count: int
    ) -> list[EditionMetadata]:
        # 404: Audible does not sell this ASIN in this region.
        data = await self._audible_get(
            region,
            f"/1.0/catalog/products/{asin}/sims",
            {
                "similarity_type": _SIMILARITY[similarity],
                "num_results": str(count),
                "response_groups": _SIMS_GROUPS,
                "image_sizes": _IMAGE_SIZES,
            },
            not_found={},
        )
        products = data.get("similar_products") if isinstance(data, Mapping) else None
        if not isinstance(products, list):
            return []
        # Not remembered as editions: without "product_details" they lack the ISBN.
        editions = (
            _edition_from_product(product) for product in products if isinstance(product, Mapping)
        )
        return [edition for edition in editions if edition is not None]

    # --- loading --------------------------------------------------------------------------

    def _region_order(self, language: Language | None) -> tuple[AudibleRegion, ...]:
        if language is None:
            return self._regions
        preferred = _REGION_FOR_LANGUAGE[language]
        return tuple(sorted(self._regions, key=lambda region: region is not preferred))

    async def _cached[T](
        self, key: tuple[Hashable, ...], loader: Callable[[], Awaitable[T]], ttl: float
    ) -> T:
        """Cache per provider. Empty answers ("not found") are kept for a short time only."""
        return await self._cache.get_or_load(
            (PROVIDER_NAME, *key), loader, ttl=lambda loaded: ttl if loaded else _TTL_NOT_FOUND
        )

    async def _search_region(
        self, region: AudibleRegion, keywords: str, count: int
    ) -> list[EditionMetadata]:
        async def load() -> list[EditionMetadata]:
            data = await self._audible_get(
                region,
                "/1.0/catalog/products",
                {
                    "keywords": keywords,
                    "num_results": str(count),
                    "products_sort_by": "Relevance",
                    "response_groups": _EDITION_GROUPS,
                    "image_sizes": _IMAGE_SIZES,
                },
            )
            return self._editions_from(region, _products(data))

        return await self._cached(("search", region, keywords.casefold(), count), load, _TTL_SEARCH)

    async def _edition(self, region: AudibleRegion, asin: str) -> EditionMetadata | None:
        async def load() -> EditionMetadata | None:
            data = await self._audible_get(
                region,
                f"/1.0/catalog/products/{asin}",
                {"response_groups": _EDITION_GROUPS, "image_sizes": _IMAGE_SIZES},
                not_found=None,
            )
            product = data.get("product") if isinstance(data, Mapping) else None
            return _edition_from_product(product) if isinstance(product, Mapping) else None

        return await self._cached(("edition", region, asin), load, _TTL_EDITION)

    async def _load_series(self, region: AudibleRegion, asin: str) -> SeriesMetadata | None:
        data = await self._audible_get(
            region,
            f"/1.0/catalog/products/{asin}",
            {"response_groups": _SERIES_GROUPS},
            not_found=None,
        )
        product = data.get("product") if isinstance(data, Mapping) else None
        if not isinstance(product, Mapping):
            return None
        name = _text(product.get("title"))
        if name is None or product.get("content_delivery_type") != _SERIES_DELIVERY_TYPE:
            return None

        positions = _volume_positions(product.get("relationships"))
        editions = await self._editions_by_asin(region, list(positions))
        volumes: list[EditionMetadata] = []
        for volume_asin, position in positions.items():
            edition = editions.get(volume_asin)
            if edition is None:
                continue
            # Put this series first. The volume's own entry wins over the list of the series.
            own = next((ref for ref in edition.series if ref.provider_id == asin), None)
            others = [ref for ref in edition.series if ref.provider_id != asin]
            ref = SeriesRef(
                name=own.name if own else name,
                position=(own.position if own else None) or position,
                provider_id=asin,
            )
            volumes.append(edition.model_copy(update={"series": [ref, *others]}))
        volumes = without_replaced(volumes)
        return SeriesMetadata(
            provider=PROVIDER_NAME,
            provider_id=asin,
            name=name,
            language=_LANGUAGES.get(str(product.get("language"))),
            editions=volumes,
        )

    async def _editions_by_asin(
        self, region: AudibleRegion, asins: Sequence[str]
    ) -> dict[str, EditionMetadata]:
        """Fetch many editions with as few requests as possible."""
        editions: dict[str, EditionMetadata] = {}
        unanswered: list[str] = []
        for batch in batched(asins, _BATCH_SIZE, strict=False):
            answered = await self._load_batch(region, batch, editions)
            unanswered.extend(asin for asin in batch if asin not in answered)
        # An ASIN Audible does not know still comes back as an empty product. One that is
        # missing entirely was cut off, so ask again in smaller batches.
        for batch in batched(unanswered, _RETRY_BATCH_SIZE, strict=False):
            answered = await self._load_batch(region, batch, editions)
            for asin in batch:
                if asin not in answered:
                    logger.warning("Audible (%s): no answer for volume %s", region, asin)
        return editions

    async def _load_batch(
        self, region: AudibleRegion, asins: Sequence[str], into: dict[str, EditionMetadata]
    ) -> set[str]:
        data = await self._audible_get(
            region,
            "/1.0/catalog/products",
            {
                "asins": ",".join(asins),
                "response_groups": _EDITION_GROUPS,
                "image_sizes": _IMAGE_SIZES,
            },
        )
        products = _products(data)
        for edition in self._editions_from(region, products):
            into[edition.provider_id] = edition
        return {str(product.get("asin")) for product in products}

    def _editions_from(
        self, region: AudibleRegion, products: Iterable[Mapping[str, Any]]
    ) -> list[EditionMetadata]:
        """Map products and remember each one, so a later ``get_edition`` needs no request."""
        editions = []
        for product in products:
            edition = _edition_from_product(product)
            if edition is not None:
                editions.append(edition)
                key = (PROVIDER_NAME, "edition", region, edition.provider_id)
                self._cache.set(key, edition, _TTL_EDITION)
        return editions

    async def _load_chapters(self, region: AudibleRegion, asin: str) -> ChapterSet | None:
        # 404: unknown here or not sold in this region. 400: not a book, for example a podcast.
        data = await self._audnexus_get(
            f"/books/{asin}/chapters", {"region": region.value}, not_found=None, statuses=(400, 404)
        )
        raw = data.get("chapters") if isinstance(data, Mapping) else None
        if not isinstance(raw, list):
            return None
        chapters = []
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            start, length = _int(item.get("startOffsetMs")), _int(item.get("lengthMs"))
            if start is None or length is None:
                continue
            title = _text(item.get("title")) or ""
            chapters.append(Chapter(title=title, start_ms=start, length_ms=length))
        if not chapters:
            return None
        runtime = _int(data.get("runtimeLengthMs"))
        return ChapterSet(
            provider_id=asin,
            chapters=chapters,
            runtime_ms=runtime if runtime and runtime > 0 else None,
            intro_ms=max(_int(data.get("brandIntroDurationMs")) or 0, 0),
            outro_ms=max(_int(data.get("brandOutroDurationMs")) or 0, 0),
            # Only an explicit "no" counts: older answers do not carry the field.
            accurate=data.get("isAccurate") is not False,
        )

    # --- HTTP -----------------------------------------------------------------------------

    async def _audible_get(
        self, region: AudibleRegion, path: str, params: Mapping[str, str], **options: Any
    ) -> Any:
        return await _get(
            self._audible[region],
            self._audible_limiter,
            f"Audible ({region.value})",
            path,
            params,
            **options,
        )

    async def _audnexus_get(self, path: str, params: Mapping[str, str], **options: Any) -> Any:
        return await _get(
            self._audnexus, self._audnexus_limiter, "Audnexus", path, params, **options
        )


_RAISE: Any = object()


async def _get(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    system: str,
    path: str,
    params: Mapping[str, str],
    *,
    not_found: Any = _RAISE,
    statuses: tuple[int, ...] = (404,),
) -> Any:
    """Rate limited GET. With ``not_found`` set, the given statuses return it instead of raising."""
    async with limiter:
        try:
            return await request_json(client, "GET", path, system=system, params=dict(params))
        except IntegrationResponseError as exc:
            if not_found is not _RAISE and exc.status_code in statuses:
                return not_found
            raise


# --- mapping ------------------------------------------------------------------------------


def _normalise_asin(value: str) -> str | None:
    """Return the ASIN in its canonical form, or ``None`` if ``value`` cannot be one.

    The ASIN becomes part of a URL path, so anything else must not get through.
    """
    asin = value.strip().upper()
    return asin if _ASIN.fullmatch(asin) else None


def _products(data: Any) -> list[Mapping[str, Any]]:
    products = data.get("products") if isinstance(data, Mapping) else None
    if not isinstance(products, list):
        raise IntegrationResponseError("Audible: response has no product list")
    return [product for product in products if isinstance(product, Mapping)]


def _edition_from_product(product: Mapping[str, Any]) -> EditionMetadata | None:
    """Map an Audible catalog product. ``None`` for unknown ASINs and for anything but a book."""
    asin = _text(product.get("asin"))
    title = _text(product.get("title"))
    if asin is None or title is None:
        return None
    if product.get("content_delivery_type") not in _BOOK_DELIVERY_TYPES:
        return None
    subtitle = _text(product.get("subtitle"))
    return EditionMetadata(
        provider=PROVIDER_NAME,
        provider_id=asin,
        title=title,
        subtitle=subtitle,
        authors=_authors(product.get("authors")),
        narrators=_names(product.get("narrators")),
        series=_series_refs(product.get("series"), _text(product.get("publication_name"))),
        language=_LANGUAGES.get(str(product.get("language"))),
        abridged=_ABRIDGED.get(str(product.get("format_type"))),
        kind=_kind(_text(product.get("content_type")), title, subtitle),
        runtime_minutes=_int(product.get("runtime_length_min")) or None,
        release_date=_date(product.get("release_date")) or _date(product.get("issue_date")),
        publisher=_text(product.get("publisher_name")),
        description=_plain_text(
            product.get("publisher_summary") or product.get("merchandising_summary")
        ),
        cover_url=_cover_url(product.get("product_images")),
        sample_url=_sample_url(product.get("sample_url")),
        asin=asin,
        isbn=_text(product.get("isbn")),
    )


def is_drama_title(title: str, subtitle: str | None) -> bool:
    """Title or subtitle call the edition an audio drama ("Hörspiel", "Dramatized Adaptation")."""
    return _DRAMA_MARKER.search(f"{title} {subtitle or ''}") is not None


def _kind(content_type: str | None, title: str, subtitle: str | None) -> EditionKind | None:
    if content_type == _DRAMA_CONTENT_TYPE or is_drama_title(title, subtitle):
        return EditionKind.AUDIO_DRAMA
    if content_type == _READING_CONTENT_TYPE:
        return EditionKind.READING
    # Lectures, shows, speeches and the like are neither.
    return None


def _names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    names = (_text(item.get("name")) for item in value if isinstance(item, Mapping))
    return list(dict.fromkeys(name for name in names if name))


def _authors(value: Any) -> list[str]:
    names = _names(value)
    writers = [name for name in names if not _CONTRIBUTOR_ROLE.search(name)]
    return writers or names


def _series_refs(value: Any, publication_name: str | None) -> list[SeriesRef]:
    """All series of a product. The one Audible publishes it under comes first, as in Audnexus."""
    if not isinstance(value, list):
        return []
    refs = []
    for item in value:
        if not isinstance(item, Mapping):
            continue
        name = _text(item.get("title"))
        if name is None:
            continue
        refs.append(
            SeriesRef(
                name=name,
                position=_text(item.get("sequence")),
                provider_id=_text(item.get("asin")),
            )
        )
    return sorted(refs, key=lambda ref: ref.name != publication_name)


def _volume_positions(value: Any) -> dict[str, str | None]:
    """ASIN and position of the volumes of a series, in the order Audible sorts them."""
    if not isinstance(value, list):
        return {}
    children = []
    for item in value:
        if not isinstance(item, Mapping):
            continue
        if item.get("relationship_to_product") != "child" or (
            item.get("relationship_type") != "series"
        ):
            continue
        asin = _normalise_asin(str(item.get("asin")))
        if asin is not None:
            children.append((_sort_key(item.get("sort")), asin, _text(item.get("sequence"))))
    children.sort(key=lambda child: child[0])
    return {asin: position for _, asin, position in children}


def _sort_key(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("inf")


def _cover_url(value: Any) -> str | None:
    if not isinstance(value, Mapping):
        return None
    sizes = {int(size): url for size, url in value.items() if str(size).isdigit()}
    return _text(sizes[max(sizes)]) if sizes else None


def _sample_url(value: Any) -> str | None:
    """The sample, if it is where Audible keeps its samples (``is_sample_url``)."""
    url = _text(value)
    return url if url is not None and is_sample_url(url) else None


def _plain_text(value: Any) -> str | None:
    """Turn the HTML of a publisher summary into plain text with paragraphs."""
    if not isinstance(value, str):
        return None
    text = _BLOCK_TAG.sub("\n", value)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line) or None


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return int(value)


def _date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _copies[T: (EditionMetadata, Chapter)](items: Iterable[T]) -> list[T]:
    """Cached models are shared. Hand out copies, so a caller cannot change the cache."""
    return [item.model_copy(deep=True) for item in items]
