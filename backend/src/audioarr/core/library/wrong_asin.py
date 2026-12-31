"""A folder's ASIN that names another book than the folder holds.

``metadata.json`` or a bad match in Audiobookshelf can carry the ASIN of another edition:
"Tobias Vandermeer/Die Leuchtfeuer Trilogie (DE)/01 - Leuchtfeuer" with the ASIN of
"El segundo faro" in Spanish. Audible then answers with a book in another language than the
folder, or in a language AudioARR does not manage, or does not know the ASIN at all. Instead of
failing, the lookup searches Audible by the folder's title, first author and language and takes
the edition whose title, author, language and volume number fit (``pick_replacement``).

What happened stays in ``library_items.detected``:

- ``asin_replaced``: ``{"wrong": <ASIN of the folder>, "by": <ASIN found instead or None>,
  "named": <what Audible says the wrong ASIN is>}``. ``inventory.item_asin`` uses ``by``
  instead of the wrong ASIN, so linking goes on as for any ASIN.
- ``lookup_failed``: why nothing fitting was found, shown on the page "Ordner ohne Buch".
- ``other_language``: the folder names no language and Audible knows the book only in another
  language than German or English. Such folders can be filtered.

A link through a replaced ASIN rests on a search, not on the folder's own data, so the review
does not count it as certain.
"""

from typing import Any

from audioarr.core.catalog import position_sort, same_title
from audioarr.core.importer.naming import same_person
from audioarr.core.types import EditionKind, Language
from audioarr.integrations.metadata.base import EditionMetadata

SEARCH_LIMIT = 20

LANGUAGE_NAMES = {Language.DE: "Deutsch", Language.EN: "Englisch"}


def contradicts(found: EditionMetadata | None, detected: dict[str, Any]) -> bool:
    """Whether Audible's answer for the ASIN cannot be the book in the folder."""
    if found is None or found.language is None:
        return True
    language = detected.get("language")
    return bool(language) and language != found.language.value


def folder_language(detected: dict[str, Any]) -> Language | None:
    value = detected.get("language")
    try:
        return Language(value) if isinstance(value, str) else None
    except ValueError:
        return None


def search_query(detected: dict[str, Any]) -> str | None:
    """Title and first author of the folder, or None without a title."""
    title = str(detected.get("title") or "").strip()
    if not title:
        return None
    authors = [str(author) for author in detected.get("authors") or [] if author]
    return f"{title} {authors[0]}" if authors else title


def _volume(detected: dict[str, Any]) -> float | None:
    for entry in detected.get("series") or []:
        sort = position_sort(entry.get("sequence"))
        if sort is not None:
            return sort
    return None


def fits(
    edition: EditionMetadata,
    detected: dict[str, Any],
    language: Language | None,
    wrong: str = "",
) -> bool:
    """Whether a search hit has the folder's title, an author of it, its language and its volume
    number. ``wrong``: an ASIN that must not be taken."""
    if edition.language is None or (language is not None and edition.language is not language):
        return False
    if (edition.asin or edition.provider_id) == wrong:
        return False
    title = str(detected.get("title") or "")
    if not same_title(edition.title, title) and not (
        edition.subtitle and same_title(f"{edition.title}: {edition.subtitle}", title)
    ):
        return False
    authors = [str(author) for author in detected.get("authors") or [] if author]
    if authors and not any(
        same_person(mine, theirs) for mine in authors for theirs in edition.authors
    ):
        return False
    volume = _volume(detected)
    positions = [
        sort for ref in edition.series if (sort := position_sort(ref.position)) is not None
    ]
    return volume is None or not positions or volume in positions


def pick_replacement(
    results: list[EditionMetadata], detected: dict[str, Any], wrong: str
) -> EditionMetadata | None:
    """The search hit the folder holds: same title, author, language and volume number.

    Of several releases the unabridged reading comes first, otherwise Audible's order.
    """
    language = folder_language(detected)
    hits = [edition for edition in results if fits(edition, detected, language, wrong)]
    if not hits:
        return None
    hits.sort(key=lambda e: (e.abridged is True, e.kind is EditionKind.AUDIO_DRAMA))
    return hits[0]


def note(
    detected: dict[str, Any],
    wrong: str,
    found: EditionMetadata | None,
    replacement: EditionMetadata | None,
) -> dict[str, Any]:
    """``detected`` with what the search found, for the row of the folder."""
    named = found.title if found is not None else None
    result = {**detected}
    result.pop("lookup_failed", None)
    result.pop("other_language", None)
    result["asin_replaced"] = {
        "wrong": wrong,
        "by": (replacement.asin or replacement.provider_id) if replacement else None,
        "named": named,
    }
    if replacement is None:
        result["lookup_failed"] = failure(detected, wrong, found)
        language = folder_language(detected)
        if language is None and found is not None and found.language is None:
            result["other_language"] = True
    return result


def failure(detected: dict[str, Any], wrong: str, found: EditionMetadata | None) -> str:
    """Why the folder stays without a book, in German for the page."""
    title = str(detected.get("title") or "").strip()
    searched = (
        f"Die Suche nach „{title}“ fand keine passende deutsche oder englische Ausgabe"
        if title
        else "Ohne Titel im Ordner lässt sich nicht danach suchen"
    )
    if found is None:
        return f"Audible kennt die ASIN {wrong} nicht. {searched}"
    if found.language is None:
        return (
            f"Die ASIN {wrong} gehört zu „{found.title}“ in einer Sprache, die AudioARR nicht "
            f"verwaltet. {searched}"
        )
    language = folder_language(detected)
    folder = LANGUAGE_NAMES.get(language, str(language)) if language else "?"
    return (
        f"Die ASIN {wrong} gehört zu „{found.title}“ ({LANGUAGE_NAMES[found.language]}), der "
        f"Ordner ist {folder}. {searched}"
    )


__all__ = [
    "SEARCH_LIMIT",
    "contradicts",
    "failure",
    "fits",
    "folder_language",
    "note",
    "pick_replacement",
    "search_query",
]
