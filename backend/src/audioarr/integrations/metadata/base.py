"""Interface for metadata providers."""

from collections.abc import Sequence
from datetime import date
from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from audioarr.core.types import EditionKind, Language, is_undated
from audioarr.integrations.base import ConnectionTestResult


class SeriesRef(BaseModel):
    """Membership of an edition in a series."""

    name: str
    position: str | None = None
    """Position as given by the provider. A string, because "1.5" and "1-3" exist."""
    provider_id: str | None = None


class EditionMetadata(BaseModel):
    """One concrete audiobook edition as a provider describes it."""

    provider: str
    provider_id: str
    """Identifier at the provider, for Audible the ASIN."""
    title: str
    subtitle: str | None = None
    authors: list[str] = Field(default_factory=list)
    narrators: list[str] = Field(default_factory=list)
    series: list[SeriesRef] = Field(default_factory=list)
    language: Language | None = None
    abridged: bool | None = None
    kind: EditionKind | None = None
    runtime_minutes: int | None = None
    release_date: date | None = None
    publisher: str | None = None
    description: str | None = None
    cover_url: str | None = None
    sample_url: str | None = None
    """A few minutes of the recording to listen to, where the provider offers one."""
    asin: str | None = None
    isbn: str | None = None


def without_replaced(editions: Sequence[EditionMetadata]) -> list[EditionMetadata]:
    """``editions`` without the placeholders whose volume is there by now.

    Audible announces planned volumes as placeholders (``is_undated``) and lists the edition
    that comes out next to them, under another ASIN with the same series and position. Seen on
    22.12.2026 in "Dungeon Crawler Carl (German Edition)", volume 3.
    """

    def volume(edition: EditionMetadata) -> tuple[str, str] | None:
        ref = edition.series[0] if edition.series else None
        if ref is None or ref.position is None:
            return None
        return ref.provider_id or ref.name, ref.position

    there = {volume(e) for e in editions if not is_undated(e.release_date)} - {None}
    return [e for e in editions if not is_undated(e.release_date) or volume(e) not in there]


class SeriesMetadata(BaseModel):
    provider: str
    provider_id: str
    name: str
    language: Language | None = None
    editions: list[EditionMetadata] = Field(default_factory=list)
    """All known volumes, each with its position in ``series``."""


class AuthorCatalog(BaseModel):
    """What a provider files under an author name in one language."""

    editions: list[EditionMetadata] = Field(default_factory=list)
    """Newest release first, announced ones included."""
    complete: bool = True
    """Everything the provider lists under the name was read. ``False``: the list is longer
    than the caller allowed, so only the newest part is here."""


class Chapter(BaseModel):
    title: str
    start_ms: int
    length_ms: int


class ChapterSet(BaseModel):
    """The chapters of one edition with what it takes to lay them over an audio file."""

    provider_id: str
    chapters: list[Chapter] = Field(default_factory=list)
    runtime_ms: int | None = None
    """Length of the audio the chapters were made for, the provider's own clips included."""
    intro_ms: int = 0
    """The provider's clip before the book ("Audible präsentiert"), part of ``runtime_ms``."""
    outro_ms: int = 0
    """The provider's clip after the book, part of ``runtime_ms``."""
    accurate: bool = True
    """The provider vouches for the times."""


@runtime_checkable
class MetadataProvider(Protocol):
    """A source of audiobook metadata.

    ``language`` is a hint where to look first. With ``None`` the provider asks all the
    marketplaces or catalogues it is configured for.

    - ``search`` returns only editions in ``language`` if one is given, and lists unabridged
      editions before abridged ones.
    - ``author_works`` lists the editions the provider files under an author name in one
      language, newest release first, including announced ones. The name match is the
      provider's; callers check ``authors`` on each edition. It looks at the newest ``limit``
      entries of the provider only, whatever their language: enough to notice new books.
    - ``author_catalog`` lists them all, by the same rules. A provider that pages reads at most
      ``max_entries`` entries (all languages count) and says in ``complete`` whether that was
      everything.
    - ``get_edition``, ``get_series`` and ``get_chapters`` identify their subject by
      ``provider_id`` alone. If it is not found where ``language`` points, the provider looks in
      the other places too, so the result can be in another language. Check ``language`` on it.
    - "Not found" is ``None`` or an empty list. Failures raise an ``IntegrationError``.
    """

    name: str

    async def test(self) -> ConnectionTestResult: ...

    async def search(
        self, query: str, *, language: Language | None = None, limit: int = 20
    ) -> list[EditionMetadata]: ...

    async def author_works(
        self, author: str, *, language: Language, limit: int = 50
    ) -> list[EditionMetadata]: ...

    async def author_catalog(
        self, author: str, *, language: Language, max_entries: int = 1000
    ) -> AuthorCatalog: ...

    async def get_edition(
        self, provider_id: str, *, language: Language | None = None
    ) -> EditionMetadata | None: ...

    async def get_series(
        self, provider_id: str, *, language: Language | None = None
    ) -> SeriesMetadata | None: ...

    async def get_chapters(
        self, provider_id: str, *, language: Language | None = None
    ) -> list[Chapter]: ...


@runtime_checkable
class ChapterTimings(Protocol):
    """A provider that knows the runtime its chapters belong to (``docs/kapitel.md``).

    Optional. ``get_chapter_set`` answers like ``get_chapters``: by ``provider_id`` alone,
    ``None`` if the provider has no chapters for it, failures raise an ``IntegrationError``.
    """

    async def get_chapter_set(
        self, provider_id: str, *, language: Language | None = None
    ) -> ChapterSet | None: ...


# --- Browsing without a search term (UP-17, ``docs/entdecken.md``) ---------------------------


class BrowseOrder(StrEnum):
    POPULAR = "popular"
    """Best sellers of the marketplace, announced books included."""
    NEWEST = "newest"
    """Newest release date first, announced books first of all."""


class Similarity(StrEnum):
    SIMILAR = "similar"
    """What the provider considers similar (bought together, same genre)."""
    SAME_AUTHOR = "same_author"
    SAME_NARRATOR = "same_narrator"
    SAME_SERIES = "same_series"
    NEXT_IN_SERIES = "next_in_series"


@runtime_checkable
class CatalogBrowser(Protocol):
    """A provider whose catalog can be browsed: lists, narrators, similar titles.

    Optional: the discover page leaves out what a provider cannot do. Like ``search``, every
    method returns only editions in ``language`` if one is given, and "nothing" is an empty
    list. Failures raise an ``IntegrationError``.

    - ``browse`` lists the catalog of one language in ``order``, ``page`` counts from 0.
    - ``narrator_works`` lists the editions a narrator reads, newest release first, including
      announced ones. The name match is the provider's; callers check ``narrators``.
    - ``similar`` lists editions related to ``provider_id`` in the way ``similarity`` says.
    """

    async def browse(
        self, *, language: Language, order: BrowseOrder, page: int = 0, limit: int = 50
    ) -> list[EditionMetadata]: ...

    async def narrator_works(
        self, narrator: str, *, language: Language, limit: int = 50
    ) -> list[EditionMetadata]: ...

    async def similar(
        self,
        provider_id: str,
        *,
        similarity: Similarity,
        language: Language | None = None,
        limit: int = 20,
    ) -> list[EditionMetadata]: ...
