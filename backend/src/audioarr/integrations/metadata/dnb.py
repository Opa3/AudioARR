"""The catalog of the German National Library (DNB), over its free SRU interface.

``GET https://services.dnb.de/sru/dnb`` needs no account (https://www.dnb.de/EN/sru). The query
is CQL; bare words search every field, joined with ``and``. Answers come as MARC 21: title 245,
author 100 and 700, series and volume 800/830/490, language 041, ISBN 020, publisher 264. The
catalog lists every edition of a book (hardcover, paperback, e-book), so editions of one work
are merged here. It has no covers that may be reused (they belong to the VLB).

Only the words of the search are sent, nothing about the person.
"""

import re
from xml.etree import ElementTree

import httpx

from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationResponseError
from audioarr.integrations.http import build_client, request
from audioarr.integrations.metadata.books import BookHit

SYSTEM = "Deutsche Nationalbibliothek"
BASE_URL = "https://services.dnb.de"
MAX_RECORDS = 50
MAX_WORDS = 12
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_SRW = "{http://www.loc.gov/zing/srw/}"
_MARC = "{http://www.loc.gov/MARC21/slim}"
_WORD = re.compile(r"\w+")
_OPERATORS = frozenset({"and", "or", "not", "prox"})
_BOOK_TYPES = frozenset("ai")
"""Leader position 6: text and spoken word; no scores, maps or films."""
_LANGUAGES = {"ger": Language.DE, "eng": Language.EN}
_NON_SORT = re.compile("[\x88\x89\x98\x9c]")
"""Marks around articles that do not count for sorting ("Die" in "Die Saga")."""
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_YEAR = re.compile(r"(1[5-9]|20)\d\d")
_GENRE_SUBTITLES = frozenset({"roman", "a novel", "novel", "thriller", "kriminalroman"})


def words(query: str) -> list[str]:
    """The words to ask for: without punctuation, single letters and CQL operators."""
    found = [
        word
        for word in _WORD.findall(query)
        if (len(word) > 1 or word.isdigit()) and word.casefold() not in _OPERATORS
    ]
    return found[:MAX_WORDS]


def _clean(text: str | None) -> str:
    return " ".join(_NON_SORT.sub("", text or "").split()).strip(" /:;,=")


class _Record:
    def __init__(self, element: ElementTree.Element) -> None:
        self.element = element

    def fields(self, tag: str) -> list[ElementTree.Element]:
        return [f for f in self.element.findall(f"{_MARC}datafield") if f.get("tag") == tag]

    def values(self, tag: str, code: str) -> list[str]:
        return [
            text
            for field in self.fields(tag)
            for sub in field.findall(f"{_MARC}subfield")
            if sub.get("code") == code and (text := _clean(sub.text))
        ]

    def first(self, tag: str, code: str) -> str | None:
        return next(iter(self.values(tag, code)), None)

    def authors(self) -> list[str]:
        names = self.values("100", "a")
        for field in self.fields("700"):
            parts = {sub.get("code"): sub.text for sub in field.findall(f"{_MARC}subfield")}
            if parts.get("4") == "aut" and not parts.get("t"):
                names.append(_clean(parts.get("a")))
        return list(dict.fromkeys(_natural_name(name) for name in names if name))

    def series(self) -> tuple[str | None, str | None]:
        for tag, title in (("800", "t"), ("830", "a"), ("490", "a")):
            if name := self.first(tag, title):
                volume = _NUMBER.search(self.first(tag, "v") or "")
                return name, volume.group().replace(",", ".") if volume else None
        return None, None


def _natural_name(name: str) -> str:
    """Turns "Vale, Tamsin" into "Tamsin Vale"."""
    family, _, given = name.partition(",")
    return f"{given.strip()} {family.strip()}".strip()


def _hit(element: ElementTree.Element) -> BookHit | None:
    record = _Record(element)
    leader = element.findtext(f"{_MARC}leader") or ""
    title = record.first("245", "a")
    authors = record.authors()
    language = _LANGUAGES.get(record.first("041", "a") or "")
    if leader[6:7] not in _BOOK_TYPES or not title or not authors or language is None:
        return None
    subtitle = record.first("245", "b")
    if subtitle and subtitle.casefold() in _GENRE_SUBTITLES:
        subtitle = None
    series, position = record.series()
    year = _YEAR.search(record.first("264", "c") or "")
    isbns = (re.sub(r"[^0-9X]", "", value.split(" ")[0]) for value in record.values("020", "a"))
    return BookHit(
        source="dnb",
        title=title,
        subtitle=subtitle,
        authors=authors,
        series=series,
        position=position,
        language=language,
        year=int(year.group()) if year else None,
        isbn=next((isbn for isbn in isbns if len(isbn) == 13), None),
        publisher=record.first("264", "b"),
    )


def merge(hits: list[BookHit]) -> list[BookHit]:
    """One hit per title, first author and language, in the order the catalog answered.

    The newest edition gives the data; what it lacks comes from the older ones.
    """
    works: dict[tuple[str, str, Language | None], list[BookHit]] = {}
    for hit in hits:
        key = (hit.title.casefold(), hit.authors[0].casefold(), hit.language)
        works.setdefault(key, []).append(hit)
    merged = []
    for editions in works.values():
        editions.sort(key=lambda hit: hit.year or 0, reverse=True)
        best = editions[0]
        series = next((hit for hit in editions if hit.series and hit.position), None)
        series = series or next((hit for hit in editions if hit.series), best)
        merged.append(
            best.model_copy(update={"series": series.series, "position": series.position})
        )
    return merged


def parse(body: str) -> list[BookHit]:
    unreadable = IntegrationResponseError(f"{SYSTEM}: unerwartete Antwort")
    if "<!DOCTYPE" in body or "<!ENTITY" in body:
        raise unreadable
    try:
        root = ElementTree.fromstring(body)  # noqa: S314 - documents with a DTD are refused above
    except ElementTree.ParseError as exc:
        raise unreadable from exc
    if root.tag != f"{_SRW}searchRetrieveResponse" or root.find(f"{_SRW}diagnostics") is not None:
        raise unreadable
    return merge([hit for element in root.iter(f"{_MARC}record") if (hit := _hit(element))])


class DnbClient:
    """Asks the catalog of the German National Library."""

    name = SYSTEM

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = build_client(BASE_URL, timeout=_TIMEOUT, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search(self, query: str, *, language: Language | None = None) -> list[BookHit]:
        asked = words(query)
        if not asked:
            return []
        response = await request(
            self._client,
            "GET",
            "/sru/dnb",
            system=SYSTEM,
            params={
                "version": "1.1",
                "operation": "searchRetrieve",
                "query": " and ".join(asked),
                "recordSchema": "MARC21-xml",
                "maximumRecords": str(MAX_RECORDS),
            },
        )
        hits = parse(response.text)
        return [hit for hit in hits if language is None or hit.language is language]
