"""Finding the audiobook of a book that another app names by title and author.

Filmarr knows from Wikidata which book a film is based on: its titles in German and English and
its authors. Which production in Audible's catalogue is that book? The search asks for the
title together with the first author; a hit counts only if its title is one of the titles
**and** an author of the hit is one of the authors (same rules as for the films behind a book,
``integrations/knowledge/names.py``): better no link than the link to another book
(``docs/verfilmungen.md``).

Of several productions that fit equally well (a title as written beats one with a subtitle) the
one in the preferred language wins, unabridged before abridged, and where that does not decide,
the order Audible found them in.
"""

from collections.abc import Sequence

from audioarr.core.types import Language
from audioarr.integrations.knowledge.names import (
    authors_only,
    matches_with_subtitle,
    same_person,
    title_key,
)
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

MAX_TITLES = 3
"""Titles tried per book: German and English, and one more."""
SEARCH_LIMIT = 20
MAX_TEXT = 200


def _distinct_titles(titles: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    found = []
    for title in titles:
        text = " ".join(title.split())[:MAX_TEXT]
        key = title_key(text)
        if key and key not in seen:
            seen.add(key)
            found.append(text)
    return found[:MAX_TITLES]


def is_the_book(edition: EditionMetadata, titles: Sequence[str], writers: Sequence[str]) -> int:
    """How well the edition is the book: ``2`` for the title as written, ``1`` for the title
    with a subtitle that adds nothing (``Dune: Roman``; ``Dune: Messiah`` is another book),
    ``0`` for another book. The author has to fit in both cases."""
    if not any(
        same_person(known, name) for known in writers for name in authors_only(edition.authors)
    ):
        return 0
    wanted = {title_key(title) for title in titles}
    if title_key(edition.title) in wanted:
        return 2
    return 1 if matches_with_subtitle(edition.title, wanted) else 0


async def find_audiobook(
    metadata: MetadataProvider,
    titles: Sequence[str],
    authors: Sequence[str],
    *,
    preferred: Language | None,
) -> EditionMetadata | None:
    """The production of the book in the catalogue, or ``None`` if there is none. Failures of
    the catalogue raise an ``IntegrationError``."""
    writers = authors_only(tuple(" ".join(name.split())[:MAX_TEXT] for name in authors))
    names = _distinct_titles(titles)
    if not writers or not names:
        return None
    found: dict[str, tuple[int, EditionMetadata]] = {}
    for name in names:
        for edition in await metadata.search(f"{name} {writers[0]}", limit=SEARCH_LIMIT):
            fit = is_the_book(edition, names, writers)
            if fit and edition.provider_id not in found:
                found[edition.provider_id] = (fit, edition)
    if not found:
        return None
    best = max(fit for fit, _ in found.values())
    candidates = [edition for fit, edition in found.values() if fit == best]

    def rank(position: int) -> tuple[int, int, int]:
        edition = candidates[position]
        language = 0 if preferred is not None and edition.language is preferred else 1
        return (language, 1 if edition.abridged is True else 0, position)

    return candidates[min(range(len(candidates)), key=rank)]
