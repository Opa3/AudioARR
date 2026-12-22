"""The search of Audiobookshelf as a stand-in for Audible (AP-033).

Audiobookshelf has its own way to the Audible catalog ("Match" tab, provider ``audible.de`` or
``audible``). When AudioARR's own requests to Audible fail (no answer, blocked, a changed
response), ``WithLibraryFallback`` asks Audiobookshelf instead, so searching and wishing still
work:

- ``search`` and ``get_edition`` fall back. Audiobookshelf answers a search with the same
  editions, ASINs and series positions as Audible; an ASIN as the title finds that edition.
- ``get_series``, ``author_works``, ``author_catalog`` and ``get_chapters`` do not: the search
  of Audiobookshelf cannot list the volumes of a series or the books of an author. Their
  errors stay.
- Neither does browsing for the discover page (``CatalogBrowser``): it is passed on to the
  primary provider, and is empty if that cannot browse.

What Audiobookshelf passes on is less than Audible's own answer: no Audible id for the series
(the catalog finds the series by name, author and language, and learns the id the next time
Audible answers), no release day, and reading or audio drama only from the title. Editions from
here carry ``provider = "audiobookshelf"``, which the catalog keeps as the source of the data.
Hits without ASIN or without German or English as language are left out.
"""

import logging
import re
from collections.abc import Callable

from audioarr.core.types import EditionKind, Language
from audioarr.integrations.base import ConnectionTestResult, IntegrationError
from audioarr.integrations.library.base import LibrarySearchHit, LibraryTarget
from audioarr.integrations.metadata.audnexus import is_drama_title
from audioarr.integrations.metadata.base import (
    AuthorCatalog,
    BrowseOrder,
    CatalogBrowser,
    Chapter,
    ChapterSet,
    ChapterTimings,
    EditionMetadata,
    MetadataProvider,
    SeriesMetadata,
    SeriesRef,
    Similarity,
)

logger = logging.getLogger(__name__)

PROVIDER = "audiobookshelf"
ABS_PROVIDER = {Language.DE: "audible.de", Language.EN: "audible"}
"""The provider names of Audiobookshelf for the two catalogs AudioARR uses."""

_LANGUAGES = {
    "german": Language.DE,
    "deutsch": Language.DE,
    "de": Language.DE,
    "english": Language.EN,
    "englisch": Language.EN,
    "en": Language.EN,
}
_ASIN = re.compile(r"[A-Z0-9]{10}")

type LibraryFactory = Callable[[], LibraryTarget | None]
"""Builds the Audiobookshelf adapter from the current settings; ``None`` if not set up."""


class WithLibraryFallback:
    """``MetadataProvider``: the primary provider, and Audiobookshelf's search when it fails."""

    def __init__(self, primary: MetadataProvider, library: LibraryFactory) -> None:
        self._primary = primary
        self._library = library
        self.name = primary.name

    @property
    def primary(self) -> MetadataProvider:
        return self._primary

    async def test(self) -> ConnectionTestResult:
        return await self._primary.test()

    async def search(
        self, query: str, *, language: Language | None = None, limit: int = 20
    ) -> list[EditionMetadata]:
        try:
            return await self._primary.search(query, language=language, limit=limit)
        except IntegrationError as exc:
            found = await self._search_library(query, language)
            if found is None:
                raise
            logger.warning(
                "%s did not answer (%s); %d hits from the search of Audiobookshelf",
                self.name,
                exc,
                len(found),
            )
            return found[:limit]

    async def get_edition(
        self, provider_id: str, *, language: Language | None = None
    ) -> EditionMetadata | None:
        try:
            return await self._primary.get_edition(provider_id, language=language)
        except IntegrationError as exc:
            asin = provider_id.strip().upper()
            if not _ASIN.fullmatch(asin):
                raise
            found = await self._search_library(asin, language, other_language=True)
            if found is None:
                raise
            logger.warning(
                "%s did not answer (%s); edition %s looked up through Audiobookshelf",
                self.name,
                exc,
                asin,
            )
            return next((edition for edition in found if edition.asin == asin), None)

    async def author_works(
        self, author: str, *, language: Language, limit: int = 50
    ) -> list[EditionMetadata]:
        return await self._primary.author_works(author, language=language, limit=limit)

    async def author_catalog(
        self, author: str, *, language: Language, max_entries: int = 1000
    ) -> AuthorCatalog:
        return await self._primary.author_catalog(
            author, language=language, max_entries=max_entries
        )

    async def get_series(
        self, provider_id: str, *, language: Language | None = None
    ) -> SeriesMetadata | None:
        return await self._primary.get_series(provider_id, language=language)

    async def get_chapters(
        self, provider_id: str, *, language: Language | None = None
    ) -> list[Chapter]:
        return await self._primary.get_chapters(provider_id, language=language)

    async def get_chapter_set(
        self, provider_id: str, *, language: Language | None = None
    ) -> ChapterSet | None:
        """Passed on like ``get_chapters``. A primary without runtimes gives its chapters."""
        if isinstance(self._primary, ChapterTimings):
            return await self._primary.get_chapter_set(provider_id, language=language)
        chapters = await self._primary.get_chapters(provider_id, language=language)
        return ChapterSet(provider_id=provider_id, chapters=chapters) if chapters else None

    async def browse(
        self, *, language: Language, order: BrowseOrder, page: int = 0, limit: int = 50
    ) -> list[EditionMetadata]:
        if not isinstance(self._primary, CatalogBrowser):
            return []
        return await self._primary.browse(language=language, order=order, page=page, limit=limit)

    async def narrator_works(
        self, narrator: str, *, language: Language, limit: int = 50
    ) -> list[EditionMetadata]:
        if not isinstance(self._primary, CatalogBrowser):
            return []
        return await self._primary.narrator_works(narrator, language=language, limit=limit)

    async def similar(
        self,
        provider_id: str,
        *,
        similarity: Similarity,
        language: Language | None = None,
        limit: int = 20,
    ) -> list[EditionMetadata]:
        if not isinstance(self._primary, CatalogBrowser):
            return []
        return await self._primary.similar(
            provider_id, similarity=similarity, language=language, limit=limit
        )

    async def aclose(self) -> None:
        close = getattr(self._primary, "aclose", None)
        if close is not None:
            await close()

    async def _search_library(
        self, title: str, language: Language | None, *, other_language: bool = False
    ) -> list[EditionMetadata] | None:
        """Editions from Audiobookshelf, or ``None`` if it is not set up or fails as well.

        ``language`` picks the catalog; ``None`` asks both, German first. ``other_language``
        keeps editions in another language than asked for (an ASIN lookup, like Audible's).
        """
        target = self._library()
        if target is None:
            return None
        catalogs = [language] if language is not None else [Language.DE, Language.EN]
        found: dict[str, EditionMetadata] = {}
        try:
            for catalog in catalogs:
                for hit in await target.search_books(title, None, provider=ABS_PROVIDER[catalog]):
                    edition = edition_from_hit(hit)
                    if edition is None or edition.provider_id in found:
                        continue
                    if language not in {None, edition.language} and not other_language:
                        continue
                    found[edition.provider_id] = edition
        except IntegrationError as exc:
            logger.warning("Audiobookshelf could not stand in for Audible: %s", exc)
            return None
        finally:
            await target.aclose()
        # Like Audible's search: unabridged before abridged, otherwise in the order found.
        return sorted(found.values(), key=lambda edition: edition.abridged is True)


def edition_from_hit(hit: LibrarySearchHit) -> EditionMetadata | None:
    """An Audible edition as Audiobookshelf passes it on; ``None`` without ASIN or language."""
    asin = (hit.asin or "").strip().upper()
    language = _LANGUAGES.get((hit.language or "").strip().lower())
    if not _ASIN.fullmatch(asin) or language is None:
        return None
    return EditionMetadata(
        provider=PROVIDER,
        provider_id=asin,
        asin=asin,
        title=hit.title,
        subtitle=hit.subtitle,
        authors=_names(hit.author),
        narrators=_names(hit.narrator),
        series=[SeriesRef(name=name, position=position or None) for name, position in hit.series],
        language=language,
        abridged=hit.abridged,
        kind=EditionKind.AUDIO_DRAMA if is_drama_title(hit.title, hit.subtitle) else None,
        runtime_minutes=hit.duration_minutes or None,
        publisher=hit.publisher,
        description=hit.description,
        cover_url=hit.cover,
    )


def _names(text: str | None) -> list[str]:
    """Audiobookshelf joins several names with ", "."""
    return [name.strip() for name in (text or "").split(", ") if name.strip()]
