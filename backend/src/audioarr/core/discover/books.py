"""Detail pages of the discover page: editions of a book, authors, people (AP-171, AP-176).

Audible lists every production of a book as its own product: the unabridged reading, an
abridged one, the audio drama, a new reading with another narrator. They share title and
author, so the editions of a book are found by searching for both and keeping what matches.
"""

import logging
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from audioarr.core.types import EditionKind, Language, known_day
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import (
    CatalogBrowser,
    EditionMetadata,
    MetadataProvider,
    Similarity,
    without_replaced,
)

logger = logging.getLogger(__name__)

MAX_SIMILAR = 15
# Words Audible adds to titles of some productions but that do not make another work.
_NOISE = re.compile(
    r"\((?:un)?gek(?:ü|ue)rzt\)|\((?:un)?abridged\)|\bh(?:ö|oe)rspiel\b|\bdramati[sz]ed\b",
    re.IGNORECASE,
)
_NON_WORD = re.compile(r"[^\w]+")
_PARENTHESES = re.compile(r"\([^)]*\)")

AUTHOR_ENTRIES = 1000
"""Entries of an author's list the author page reads at most (20 pages at Audible)."""
PEOPLE_ENTRIES = 500
"""The same for the search for authors, which should answer within a few seconds."""


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", _NOISE.sub(" ", text)).casefold()
    return " ".join(_NON_WORD.sub(" ", text).split())


def normalized(text: str) -> str:
    """``text`` for comparing titles and names: folded, without punctuation and additions
    like "(ungekürzt)"."""
    return _norm(text)


def _names(names: Iterable[str]) -> set[str]:
    return {_norm(name) for name in names if name.strip()}


def same_work(one: EditionMetadata, other: EditionMetadata) -> bool:
    """Both are productions of the same book: same title and a shared author."""
    if one.language is not other.language:
        return False
    if not _names(one.authors) & _names(other.authors):
        return False
    return _norm(one.title) == _norm(other.title)


def _title_key(title: str) -> str:
    """A title for telling books apart: additions in parentheses do not count, so "Kinder des
    Nebels" and "Kinder des Nebels (Die Nebelgeborenen 1)" are one book. What follows a colon
    does count: "Legion" and "Legion: Skin Deep" are two."""
    return _norm(_PARENTHESES.sub(" ", title)) or _norm(title)


def _volume(edition: EditionMetadata) -> tuple[str, str] | None:
    """Series and position of an edition, if it has both."""
    ref = edition.series[0] if edition.series else None
    if ref is None or not ref.position:
        return None
    return (ref.provider_id or _norm(ref.name), ref.position)


def _other_volume(one: EditionMetadata, other: EditionMetadata) -> bool:
    mine, theirs = _volume(one), _volume(other)
    return mine is not None and theirs is not None and mine[0] == theirs[0] and mine != theirs


def one_per_book(editions: Iterable[EditionMetadata]) -> list[EditionMetadata]:
    """One edition per book, in the order given.

    Audible lists every production of a book on its own: the reading, an older or abridged one,
    the audio drama. Where a list should show books, the best of them stays (one filed under a
    series, then unabridged readings, audio dramas, abridged ones; longer first), in the place
    of the first. The same book: the same title, and not two volumes of one series. The
    editions come from one author and one language. The other productions stay reachable on
    the page of the book.
    """
    kept: list[EditionMetadata] = []
    by_title: dict[str, list[int]] = {}
    for edition in editions:
        places = by_title.setdefault(_title_key(edition.title), [])
        place = next((i for i in places if not _other_volume(edition, kept[i])), None)
        if place is None:
            places.append(len(kept))
            kept.append(edition)
        elif _shown_first(edition) < _shown_first(kept[place]):
            kept[place] = edition
    return kept


def _shown_first(edition: EditionMetadata) -> tuple[int, int, int, int]:
    return (0 if edition.series else 1, *_edition_rank(edition))


def _edition_rank(edition: EditionMetadata) -> tuple[int, int, int]:
    """Unabridged readings first, then audio dramas, abridged last; longer first."""
    abridged = 1 if edition.abridged else 0
    drama = 1 if edition.kind is EditionKind.AUDIO_DRAMA else 0
    return (abridged, drama, -(edition.runtime_minutes or 0))


async def editions_of(
    metadata: MetadataProvider, edition: EditionMetadata
) -> list[EditionMetadata]:
    """All productions of the book of ``edition`` that the provider finds, ``edition`` first.

    A failing search leaves only ``edition``: the page still works.
    """
    query = " ".join([edition.title, *edition.authors[:1]])
    try:
        found = await metadata.search(query, language=edition.language, limit=30)
    except IntegrationError as exc:
        logger.warning("Editions of %s not searched: %s", edition.provider_id, exc)
        found = []
    others = {
        hit.provider_id: hit
        for hit in found
        if hit.provider_id != edition.provider_id and same_work(hit, edition)
    }
    return [edition, *sorted(others.values(), key=_edition_rank)]


async def similar_to(
    browser: CatalogBrowser | None, edition: EditionMetadata, *, exclude: Iterable[str] = ()
) -> list[EditionMetadata]:
    """What the provider considers similar, in the language of ``edition``.

    Never fails: similar titles are a bonus on the page.
    """
    if browser is None:
        return []
    skip = {edition.provider_id, *exclude}
    try:
        found = await browser.similar(
            edition.provider_id,
            similarity=Similarity.SIMILAR,
            language=edition.language,
            limit=MAX_SIMILAR + len(skip),
        )
    except IntegrationError as exc:
        logger.warning("Similar titles of %s not loaded: %s", edition.provider_id, exc)
        return []
    return [hit for hit in found if hit.provider_id not in skip][:MAX_SIMILAR]


# --- authors ------------------------------------------------------------------------------


def position_key(position: str | None) -> float:
    """Sort key of a position in a series: "2,5" is 2.5, "1-3" is 1, anything else last."""
    if not position:
        return float("inf")
    head = position.replace(",", ".").split("-")[0].strip()
    try:
        return float(head)
    except ValueError:
        return float("inf")


@dataclass
class SeriesGroup:
    asin: str | None
    name: str
    editions: list[EditionMetadata] = field(default_factory=list)

    @property
    def newest(self) -> date:
        days = (known_day(e.release_date) for e in self.editions)
        return max((day for day in days if day is not None), default=date.min)


@dataclass
class AuthorWorks:
    name: str
    series: list[SeriesGroup]
    """Newest series first, volumes in reading order."""
    standalone: list[EditionMetadata]
    """Newest first."""
    complete: bool = True
    """``False``: the provider lists more under the name than was read (``AUTHOR_ENTRIES``),
    so older books can be missing."""


def writes(edition: EditionMetadata, author: str) -> bool:
    return _norm(author) in _names(edition.authors)


async def author_page(metadata: MetadataProvider, author: str, language: Language) -> AuthorWorks:
    """Every book of an author in one language, grouped by their first series.

    The whole list of the provider is read, not only its newest entries: those are mostly
    other languages and other productions (of the newest 50 for Brandon Sanderson at audible.de
    seven are German). Each book appears once (``one_per_book``).
    """
    name = " ".join(author.split())
    catalog = await metadata.author_catalog(name, language=language, max_entries=AUTHOR_ENTRIES)
    works = without_replaced(
        one_per_book(edition for edition in catalog.editions if writes(edition, name))
    )
    groups: dict[str, SeriesGroup] = {}
    standalone = []
    for edition in works:
        ref = edition.series[0] if edition.series else None
        if ref is None:
            standalone.append(edition)
            continue
        key = ref.provider_id or ref.name
        groups.setdefault(key, SeriesGroup(asin=ref.provider_id, name=ref.name)).editions.append(
            edition
        )
    for group in groups.values():
        group.editions.sort(key=lambda e: position_key(e.series[0].position))
    series = sorted(groups.values(), key=lambda group: group.newest, reverse=True)
    return AuthorWorks(name=name, series=series, standalone=standalone, complete=catalog.complete)


# --- people search ------------------------------------------------------------------------


@dataclass(frozen=True)
class Person:
    name: str
    books: int
    """Books of theirs among the hits."""
    cover_url: str | None
    complete: bool = False
    """``books`` is every book of theirs in the language, as their page lists them. ``False``:
    only those among the newest entries of the provider."""


def _matches(name: str, words: list[str]) -> bool:
    folded = _norm(name)
    return all(word in folded for word in words)


async def find_people(
    metadata: MetadataProvider,
    browser: CatalogBrowser | None,
    query: str,
    *,
    narrators: bool,
    language: Language,
    limit: int = 20,
) -> list[Person]:
    """Authors (or narrators) whose name holds every word of ``query``, most books first.

    Audible has no search for people: the names come from the books it lists for the name.
    For authors that is the whole list (up to ``PEOPLE_ENTRIES`` entries), counted as their
    page shows it, one per book; the page then needs no further request. For narrators it is
    still the newest 50 entries.
    """
    words = _norm(query).split()
    if not words:
        return []
    complete = False
    if narrators:
        if browser is None:
            return []
        editions = await browser.narrator_works(query, language=language)
    else:
        catalog = await metadata.author_catalog(
            query, language=language, max_entries=PEOPLE_ENTRIES
        )
        editions, complete = catalog.editions, catalog.complete
    works: dict[str, list[EditionMetadata]] = {}
    for edition in editions:
        for name in edition.narrators if narrators else edition.authors:
            if _matches(name, words):
                works.setdefault(name, []).append(edition)
    people = [
        Person(
            name=name,
            books=len(theirs if narrators else one_per_book(theirs)),
            cover_url=theirs[0].cover_url,
            complete=complete,
        )
        for name, theirs in works.items()
    ]
    # Stable: with the same number of books, whoever has the newer one comes first.
    return sorted(people, key=lambda person: -person.books)[:limit]
