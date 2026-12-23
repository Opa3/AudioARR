"""Which Audible edition a list entry means (AP-204).

Entries of Goodreads and Hardcover name a book (a work), not an audiobook. AudioARR searches the
Audible catalog for title and author in the language of the list and takes a hit only if both
fit: the title nearly the same (series in brackets and subtitles aside), and one author with the
same surname. Anything less goes to the review list with up to five hits to choose from.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from audioarr.core.types import Language
from audioarr.integrations.metadata.base import EditionMetadata

SURE = 0.9
"""Title similarity a hit needs, with a fitting author."""
SURE_WITHOUT_AUTHOR = 0.97
"""Title similarity a hit needs when the entry names no author."""
MAX_CANDIDATES = 5

# "The Way of Kings (The Stormlight Archive, #1)", "Dune (Dune Chronicles #1)"
_SERIES_SUFFIX = re.compile(r"\s*\([^()]*#\s*\d[\d.,\- ]*\)\s*$")
_TRAILING_BRACKETS = re.compile(r"\s*[\(\[][^()\[\]]*[\)\]]\s*$")
_ROLE = re.compile(r"\s+-\s+[^-]+$")
"""Audible names translators and the like as "Name - translator"."""
_NOT_WORD = re.compile(r"[^\w]+")


@dataclass(frozen=True, slots=True)
class Match:
    edition: EditionMetadata | None
    """The hit to take, ``None`` if there is no sure one."""
    candidates: list[EditionMetadata] = field(default_factory=list)
    """Best hits for the review list, best first. Empty when ``edition`` is set."""
    reason: str | None = None
    """Why there is no sure hit, for the UI."""


def search_title(title: str) -> str:
    """The title to search for: without the series in brackets Goodreads appends."""
    cleaned = _SERIES_SUFFIX.sub("", title).strip()
    return cleaned or title.strip()


def search_query(title: str, authors: Sequence[str]) -> str:
    query = search_title(title)
    if authors:
        query = f"{query} {_without_role(authors[0])}"
    return query


def _without_role(name: str) -> str:
    return _ROLE.sub("", name).strip()


def normalize(text: str) -> str:
    """Lower case, no accents, ``ß`` as ``ss``, words separated by single spaces."""
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("ß", "ss"))
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(_NOT_WORD.sub(" ", plain).split())


def _title_forms(title: str, subtitle: str | None = None) -> tuple[set[str], set[str]]:
    """The full forms of a title, and those cut off before a ":"."""
    full = {search_title(title), _TRAILING_BRACKETS.sub("", title)}
    short = {form.split(":", 1)[0] for form in full if ":" in form}
    if subtitle:
        full.add(f"{title} {subtitle}")
    return _normalized(full), _normalized(short)


def _normalized(forms: set[str]) -> set[str]:
    return {normalize(form) for form in forms} - {""}


def title_score(entry_title: str, edition: EditionMetadata) -> float:
    """How alike the titles are, 0 to 1, the best of their usual forms.

    A cut off form is only compared with a full one: two of them may be nothing but the name of
    the series, which every volume shares.
    """
    wanted, wanted_short = _title_forms(entry_title)
    offered, offered_short = _title_forms(edition.title, edition.subtitle)
    pairs = [
        *((one, other) for one in wanted for other in offered | offered_short),
        *((one, other) for one in wanted_short for other in offered),
    ]
    return max((SequenceMatcher(None, one, other).ratio() for one, other in pairs), default=0.0)


def _surname(name: str) -> str:
    words = normalize(_without_role(name)).split()
    return words[-1] if words else ""


def authors_match(entry_authors: Sequence[str], edition: EditionMetadata) -> bool | None:
    """``True`` if one author has the same surname, ``None`` if the entry names no author."""
    wanted = {_surname(name) for name in entry_authors} - {""}
    if not wanted:
        return None
    offered = {_surname(name) for name in edition.authors} - {""}
    return bool(wanted & offered)


def _sure(score: float, authors: bool | None) -> bool:
    if authors is None:
        return score >= SURE_WITHOUT_AUTHOR
    return authors and score >= SURE


def choose(
    title: str,
    authors: Sequence[str],
    hits: Sequence[EditionMetadata],
    *,
    language: Language | None,
) -> Match:
    """The sure hit in ``language`` among ``hits``, else the best ones to choose from.

    Of several sure hits the most similar title wins, unabridged before abridged and the longer
    runtime after that (the quality profile picks among the editions of the book later on).
    """
    scored = [
        (title_score(title, hit), authors_match(authors, hit), hit)
        for hit in hits
        if hit.asin or hit.provider_id
    ]
    sure = [
        (score, hit)
        for score, by, hit in scored
        if _sure(score, by) and (language is None or hit.language is language)
    ]
    if sure:
        best = max(score for score, _ in sure)
        close = [hit for score, hit in sure if score >= best - 0.02]
        close.sort(key=lambda hit: (bool(hit.abridged), -(hit.runtime_minutes or 0)))
        return Match(edition=close[0])
    ranked = sorted(scored, key=lambda row: (row[1] is not False, row[0]), reverse=True)
    candidates = [hit for _, _, hit in ranked[:MAX_CANDIDATES]]
    if not candidates:
        return Match(edition=None, reason="Kein Treffer bei Audible")
    if any(
        _sure(score, by) for score, by, hit in scored if language and hit.language is not language
    ):
        return Match(
            edition=None, candidates=candidates, reason="Nur in einer anderen Sprache gefunden"
        )
    return Match(edition=None, candidates=candidates, reason="Kein sicherer Treffer bei Audible")
