"""Wikidata as the knowledge base for "which films and series are based on this book".

Public, no account. Two steps, because Audible knows a book by title and author and Wikidata
by an item number:

1. ``wbsearchentities`` (``www.wikidata.org/w/api.php``) finds items by title, in the language
   of the edition and in English.
2. One SPARQL query (``query.wikidata.org``) reads, for those items, the author and the films
   and series that are based on it (``P144``, or the other way round ``P4969``, or on the series
   the book is part of, ``P179``). Only a film or series with a TMDB number counts: that number
   is how Filmarr and Seerr know it.

The answer is only used for items whose title is that of the book **and** whose author is one
of the authors: ``Dune`` by Frank Herbert is the novel, not every item called Dune.

Properties: ``P50`` author, ``P144`` based on, ``P4969`` derivative work, ``P179`` part of the
series, ``P4947`` TMDB movie ID, ``P4983`` TMDB TV series ID, ``P577`` publication date. The
numbers are those listed on ``wikidata.org/wiki/Property:...``; the queries were not run against
the live service from the development machine (``docs/verfilmungen.md``). Labels come in German,
English and ``mul`` (the language of names that are the same in every language).
"""

import logging
import re
from collections.abc import Mapping, Sequence
from types import TracebackType
from typing import Any, Literal, Self

import httpx

from audioarr import __version__
from audioarr.integrations.base import IntegrationResponseError
from audioarr.integrations.http import build_client, request_json

from .base import Adaptation, Via
from .names import matches_with_subtitle, same_person, search_texts, title_key

logger = logging.getLogger(__name__)

SYSTEM = "Wikidata"
BASE_URL = "https://www.wikidata.org"
SPARQL_URL = "https://query.wikidata.org/sparql"
USER_AGENT = f"AudioARR/{__version__} (self-hosted; looks up the films behind a book)"
"""Wikimedia asks automated clients to say what they are. No contact details of a person."""

LANGUAGES = ("de", "en")
SEARCH_LIMIT = 20
MAX_CANDIDATES = 40
MAX_ADAPTATIONS = 12
QUERY_LIMIT = 3000
_LABEL_COLUMNS = (("de", "De"), ("en", "En"), ("mul", "Mul"))
"""Label language and the end of the column that holds it: ``workDe``, ``authorEn``..."""

_ITEM = re.compile(r"^Q\d+$")
_ENTITY = re.compile(r"/entity/(Q\d+)$")


def _query(items: Sequence[str]) -> str:
    # One column per label language, so a row is one author of one work with one film (and not
    # every combination of their labels), and the year is the earliest one: a film often has a
    # publication date per country, and the answer is cut at ``LIMIT``.
    values = " ".join(f"wd:{item}" for item in items if _ITEM.match(item))

    def labels(item: str, prefix: str) -> str:
        return " ".join(
            f"OPTIONAL {{ ?{item} rdfs:label ?{prefix}{suffix} . "
            f'FILTER(LANG(?{prefix}{suffix}) = "{language}") }}'
            for language, suffix in _LABEL_COLUMNS
        )

    columns = " ".join(
        f"?{prefix}{suffix}"
        for prefix in ("work", "author", "film")
        for _, suffix in _LABEL_COLUMNS
    )
    return f"""
SELECT ?work ?author ?film ?via ?movieId ?tvId {columns} (MIN(?filmYear) AS ?year) WHERE {{
  VALUES ?work {{ {values} }}
  ?work wdt:P50 ?author .
  {labels("work", "work")}
  {labels("author", "author")}
  OPTIONAL {{
    {{ ?film wdt:P144 ?work . BIND("work" AS ?via) }}
    UNION {{ ?work wdt:P4969 ?film . BIND("work" AS ?via) }}
    UNION {{ ?work wdt:P179 ?series . ?film wdt:P144 ?series . BIND("series" AS ?via) }}
    OPTIONAL {{ ?film wdt:P4947 ?movieId }}
    OPTIONAL {{ ?film wdt:P4983 ?tvId }}
    FILTER(BOUND(?movieId) || BOUND(?tvId))
    {labels("film", "film")}
    OPTIONAL {{ ?film wdt:P577 ?date . BIND(YEAR(?date) AS ?filmYear) }}
  }}
}}
GROUP BY ?work ?author ?film ?via ?movieId ?tvId {columns}
LIMIT {QUERY_LIMIT}
"""


def _value(row: Mapping[str, Any], name: str) -> str | None:
    cell = row.get(name)
    if not isinstance(cell, Mapping):
        return None
    value = cell.get("value")
    return value if isinstance(value, str) and value else None


def _item(row: Mapping[str, Any], name: str) -> str | None:
    value = _value(row, name)
    found = _ENTITY.search(value) if value else None
    return found.group(1) if found else None


def _labels(row: Mapping[str, Any], prefix: str) -> dict[str, str]:
    """The labels of ``prefix`` (``work``, ``author``, ``film``) in this row, by language."""
    found = {}
    for language, suffix in _LABEL_COLUMNS:
        value = _value(row, f"{prefix}{suffix}")
        if value:
            found[language] = value
    return found


def _named(names: Mapping[str, str]) -> dict[str, str]:
    """German and English name; one that is the same in every language (``mul``) serves both."""
    return {
        language: found
        for language in LANGUAGES
        if (found := names.get(language) or names.get("mul"))
    }


class _Work:
    def __init__(self) -> None:
        self.labels: dict[str, str] = {}
        self.authors: dict[str, dict[str, str]] = {}
        self.films: dict[str, _Film] = {}


class _Film:
    def __init__(self) -> None:
        self.titles: dict[str, str] = {}
        self.movie_id: int | None = None
        self.tv_id: int | None = None
        self.years: list[int] = []
        self.via: str = "series"


def _number(value: str | None) -> int | None:
    """A whole number as Wikidata writes it. The values are typed in by people: anything else,
    and absurdly long digit strings, is no number."""
    if value is None or len(value) > 10 or not (value.isascii() and value.isdigit()):
        return None
    return int(value)


def _keys(work: _Work) -> set[str]:
    return {title_key(label) for label in work.labels.values()}


def _written_by(work: _Work, authors: Sequence[str]) -> bool:
    names = [name for by_language in work.authors.values() for name in by_language.values()]
    return any(same_person(known, name) for known in authors for name in names)


def parse_adaptations(
    payload: object, *, title: str, authors: Sequence[str]
) -> tuple[bool, list[Adaptation]]:
    """What the SPARQL answer says about the book ``title`` by ``authors``.

    Returns whether a work of that title and author is among the items at all, and the films
    and series based on it (oldest first). Items of another title or another author are
    ignored.
    """
    if not isinstance(payload, Mapping) or not isinstance(payload.get("results"), Mapping):
        raise IntegrationResponseError(f"{SYSTEM}: unerwartete Antwort")
    rows = payload["results"].get("bindings")
    if not isinstance(rows, list):
        raise IntegrationResponseError(f"{SYSTEM}: unerwartete Antwort")

    works: dict[str, _Work] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        work_id = _item(row, "work")
        if work_id is None:
            continue
        work = works.setdefault(work_id, _Work())
        for language, label in _labels(row, "work").items():
            work.labels.setdefault(language, label)
        author = _item(row, "author")
        if author:
            for language, name in _labels(row, "author").items():
                work.authors.setdefault(author, {}).setdefault(language, name)
        film_id = _item(row, "film")
        movie_id, tv_id = _number(_value(row, "movieId")), _number(_value(row, "tvId"))
        if film_id is None or (movie_id is None and tv_id is None):
            continue
        film = work.films.setdefault(film_id, _Film())
        film.movie_id = film.movie_id or movie_id
        film.tv_id = film.tv_id or tv_id
        for language, name in _labels(row, "film").items():
            film.titles.setdefault(language, name)
        year = _number(_value(row, "year"))
        if year is not None:
            film.years.append(year)
        if _value(row, "via") == "work":
            film.via = "work"

    by_author = [work for work in works.values() if _written_by(work, authors)]
    # The title as written beats the title with a subtitle: "Dune: Messiah" is the book
    # "Dune Messiah", not the book "Dune". A subtitle that adds nothing ("Dune: Roman") is
    # allowed only when no work has the title as written.
    exact = [work for work in by_author if title_key(title) in _keys(work)]
    chosen = exact or [work for work in by_author if matches_with_subtitle(title, _keys(work))]
    found = bool(chosen)
    adaptations: dict[str, Adaptation] = {}
    for work in chosen:
        for film_id, film in work.films.items():
            titles = _named(film.titles)
            if not titles:
                continue
            kind: Literal["movie", "series"] = "movie" if film.movie_id is not None else "series"
            tmdb_id = film.movie_id if film.movie_id is not None else film.tv_id
            if tmdb_id is None:
                continue
            earlier = adaptations.get(film_id)
            via: Via = (
                "work" if film.via == "work" or (earlier and earlier.via == "work") else "series"
            )
            adaptations[film_id] = Adaptation(
                id=film_id,
                kind=kind,
                tmdb_id=tmdb_id,
                names=titles,
                year=min(film.years) if film.years else None,
                via=via,
            )
    ordered = sorted(
        adaptations.values(),
        key=lambda one: (one.via != "work", one.year is None, one.year or 0, one.tmdb_id),
    )
    return found, ordered[:MAX_ADAPTATIONS]


def _rows(payload: object) -> int:
    results = payload.get("results") if isinstance(payload, Mapping) else None
    rows = results.get("bindings") if isinstance(results, Mapping) else None
    return len(rows) if isinstance(rows, list) else 0


def parse_search(payload: object) -> list[str]:
    """The items a ``wbsearchentities`` answer lists, best first."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("search"), list):
        raise IntegrationResponseError(f"{SYSTEM}: unerwartete Antwort")
    ids = []
    for hit in payload["search"]:
        item = hit.get("id") if isinstance(hit, Mapping) else None
        if isinstance(item, str) and _ITEM.match(item) and item not in ids:
            ids.append(item)
    return ids


class WikidataAdaptations:
    """Asks Wikidata. One per application, closed with ``aclose``."""

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = build_client(
            BASE_URL, headers={"User-Agent": USER_AGENT}, transport=transport
        )

    async def adaptations_of(
        self, title: str, authors: tuple[str, ...], language: str | None
    ) -> list[Adaptation]:
        texts = search_texts(title)
        if not texts or not authors:
            return []
        candidates: list[str] = []
        languages = [language, "en"] if language and language != "en" else ["en"]
        for text in texts:
            for search_language in languages:
                for item in await self._search(text, search_language):
                    if item not in candidates:
                        candidates.append(item)
        if not candidates:
            return []
        payload = await request_json(
            self._client,
            "GET",
            SPARQL_URL,
            system=SYSTEM,
            params={"query": _query(candidates[:MAX_CANDIDATES]), "format": "json"},
            headers={"Accept": "application/sparql-results+json"},
        )
        _, adaptations = parse_adaptations(payload, title=title, authors=authors)
        if _rows(payload) >= QUERY_LIMIT:
            logger.warning(
                "Wikidata answered with %d rows, the films may be incomplete", QUERY_LIMIT
            )
        return adaptations

    async def _search(self, text: str, language: str) -> list[str]:
        payload = await request_json(
            self._client,
            "GET",
            "/w/api.php",
            system=SYSTEM,
            params={
                "action": "wbsearchentities",
                "search": text,
                "language": language,
                "uselang": language,
                "type": "item",
                "limit": SEARCH_LIMIT,
                "format": "json",
            },
        )
        return parse_search(payload)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()
