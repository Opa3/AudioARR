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

import re
from typing import Any

from audioarr.core.catalog import position_sort, same_title
from audioarr.core.importer.naming import (
    is_placeholder_person,
    same_person,
    series_key,
    title_core,
)
from audioarr.core.library import split_books
from audioarr.core.types import EditionKind, Language
from audioarr.integrations.metadata.base import EditionMetadata

SEARCH_LIMIT = 20

LANGUAGE_NAMES = {Language.DE: "Deutsch", Language.EN: "Englisch"}

_PARENTHESES = re.compile(r"\([^)]*\)")
_PART_AT_END = re.compile(
    r"\s*[-\u2013\u2014:,]?\s*\b(?:teil|part|cd)\s*\d{1,2}\s*$", re.IGNORECASE
)
_ARTICLES = frozenset({"der", "die", "das", "the"})


def contradicts(found: EditionMetadata | None, detected: dict[str, Any]) -> bool:
    """Whether Audible's answer for the ASIN cannot be the book in the folder."""
    if found is None or found.language is None:
        return True
    language = detected.get("language")
    return bool(language) and language != found.language.value


def _language(value: object) -> Language | None:
    try:
        return Language(value) if isinstance(value, str) else None
    except ValueError:
        return None


def isbn_language(isbn: object) -> Language | None:
    """The language an ISBN stands for: 978-3 is German, 978-0 and 978-1 are English."""
    digits = re.sub(r"[^0-9Xx]", "", str(isbn or ""))
    if len(digits) == 13:
        digits = digits[3:] if digits.startswith("978") else ""
    if len(digits) != 10:
        return None
    return {"3": Language.DE, "0": Language.EN, "1": Language.EN}.get(digits[0])


def spoken_language(detected: dict[str, Any], read: str | None) -> Language | None:
    """The language of the folder, unless its ISBN and ``read``, what the language model reads
    in it, both name the other one: a series folder "... (DE)" can hold an English volume."""
    named, model = _language(detected.get("language")), _language(read)
    if model is not None and model is isbn_language(detected.get("isbn")):
        return model
    return named


def folder_language(detected: dict[str, Any]) -> Language | None:
    return spoken_language(detected, detected.get("ai_language"))


def _named_authors(detected: dict[str, Any]) -> list[str]:
    """The folder's authors, without entries such as "N.N." that name nobody."""
    return [
        str(author)
        for author in detected.get("authors") or []
        if author and not is_placeholder_person(str(author))
    ]


def _search_title(detected: dict[str, Any]) -> str:
    """The folder's title without remarks such as "(Neuauflage)"."""
    return " ".join(_PARENTHESES.sub(" ", str(detected.get("title") or "")).split())


def without_part(title: str) -> str:
    """ "Salzkrone - Teil 01" -> "Salzkrone"."""
    return _PART_AT_END.sub("", title) or title


def search_query(detected: dict[str, Any]) -> str | None:
    """Title and first author of the folder, or None without a title."""
    title = _search_title(detected)
    if not title:
        return None
    authors = _named_authors(detected)
    return f"{title} {authors[0]}" if authors else title


def search_queries(detected: dict[str, Any]) -> list[str]:
    """What to search for, in this order, until a hit fits: title and author, then series and
    title. The episodes of a long series are listed as "<series> und ...", and the author a
    folder names for them is often not the one Audible names. A folder "<title> - Part 01" may
    hold all of it, so the title is searched without that as well."""
    query = search_query(detected)
    if query is None:
        return []
    series = split_books.series_name(detected)
    if series is None:
        return [query]
    title = _search_title(detected)
    return [query, *dict.fromkeys(f"{series} {text}" for text in (title, without_part(title)))]


def _episode_title(title: str, series: str) -> str:
    """A title without the series name in front of it and the "und" and article that follow:
    "Die Turm ??? und der stumme Wächter" -> "stumme waechter"."""
    words = title_core(title, series).split()
    if words[:1] in (["und"], ["and"]):
        words = words[1:]
        if words and words[0] in _ARTICLES:
            words = words[1:]
    return " ".join(words)


def _same_episode(edition: EditionMetadata, title: str, series: str) -> bool:
    mine = _episode_title(title, series)
    return bool(mine) and mine == _episode_title(edition.title, series)


def resembles(edition: EditionMetadata, detected: dict[str, Any]) -> bool:
    """Whether a hit may be the folder's book under a longer or shorter title: "Advent calendar -
    <title>", "<narrator> reads <title>", or a folder "<title> - Part 01". Series or author have
    to be the folder's, volume numbers must not differ.

    That alone is not enough to link anything: only for hits with exactly the folder's length
    (``automatch.by_length``).
    """
    language = folder_language(detected)
    if edition.language is None or (language is not None and edition.language is not language):
        return False
    volumes = split_books.folder_series(detected)
    names = {name for name, _sort in volumes}
    for ref in edition.series:
        entry = (series_key(ref.name), position_sort(ref.position))
        if entry[0] in names and entry[1] is not None and entry not in volumes:
            return False
    # A series next to the folder's with numbers of its own is another one: "<series> Junior".
    own = split_books.series_names(detected)
    family = [
        ref.name
        for ref in edition.series
        if series_key(ref.name) in own
        or (not ref.position and split_books.in_series_family(ref.name, detected))
    ]
    if not family and not any(
        same_person(mine, theirs) for mine in _named_authors(detected) for theirs in edition.authors
    ):
        return False
    title = without_part(_search_title(detected))
    for name in {split_books.series_name(detected) or "", *family}:
        mine, theirs = _episode_title(title, name), _episode_title(edition.title, name)
        shorter, longer = sorted((mine, theirs), key=len)
        if mine and mine == theirs:
            return True
        if len(shorter.split()) > 1 and longer.endswith(f" {shorter}"):
            return True
    return False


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
    number. ``wrong``: an ASIN that must not be taken.

    In a series the folder is in too, the title may carry the series name in front. An audio
    drama whose series, volume number and title all agree may have another author: its episodes
    are written by various people, and folders name the inventor of the series or nobody. So
    may a special without a number, filed under "<series> Specials" for example, and an episode
    whose folder names no number.
    """
    if edition.language is None or (language is not None and edition.language is not language):
        return False
    if (edition.asin or edition.provider_id) == wrong:
        return False
    title = str(detected.get("title") or "")
    volumes = split_books.folder_series(detected)
    names = split_books.series_names(detected)
    shared = [ref for ref in edition.series if series_key(ref.name) in names]
    if not (
        same_title(edition.title, title)
        or (edition.subtitle and same_title(f"{edition.title}: {edition.subtitle}", title))
        or any(_same_episode(edition, title, ref.name) for ref in shared)
    ):
        return False
    episode = edition.kind is EditionKind.AUDIO_DRAMA and any(
        (series_key(ref.name), position_sort(ref.position)) in volumes
        or (not volumes and series_key(ref.name) in names)
        or (not ref.position and split_books.in_series_family(ref.name, detected))
        for ref in edition.series
    )
    if (
        not episode
        and any(detected.get("authors") or [])
        and not any(
            same_person(mine, theirs)
            for mine in _named_authors(detected)
            for theirs in edition.authors
        )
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
    "isbn_language",
    "note",
    "pick_replacement",
    "resembles",
    "search_queries",
    "search_query",
    "spoken_language",
    "without_part",
]
