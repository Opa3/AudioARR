"""Books Audible sells in parts, under another title than the folder has.

A long book often comes in German as "<original series> 1" and "<original series> 2", with
"<German series> 1.1" and "1.2" as subtitle or series number; the title of the book itself is
named nowhere, so a search by title cannot find them. What still fits the folder is the name of
its series, its volume number, the author and above all the length: a part is much shorter than
the whole book, so a folder holding the whole book matches none of them.

"1.5" alone is a story between two volumes, not half a book: parts count as such only when at
least two different ones of a volume are listed.

The functions here only compare names and numbers; ``automatch`` decides what gets linked.
"""

import re
from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from audioarr.core.catalog import position_sort
from audioarr.core.importer.naming import same_person, series_key, without_language_suffix
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import EditionMetadata

SEARCH_LIMIT = 50
"""Hits read when looking for the parts of a book: they stand between the other volumes."""

_PART = re.compile(r"(?<![\d.,])(\d{1,2})\.([1-9])\s*$")
_NUMBER_AT_END = re.compile(r"\s+\d{1,2}\s*$")
_NAMED_PART = re.compile(r"\b(?:teil|part)\s*([1-9])\b", re.IGNORECASE)


class Part(NamedTuple):
    volume: int
    number: int


def part_of(subtitle: str | None, positions: Iterable[str | None]) -> Part | None:
    """Which part of which volume an edition is: "1.2" is the second part of volume 1."""
    for text in [*positions, subtitle]:
        if text and (match := _PART.search(text)):
            return Part(int(match[1]), int(match[2]))
    return None


def names_of(title: str, subtitle: str | None, series: Iterable[str | None]) -> set[str]:
    """The series names a part is filed under: its series, and its title and subtitle without
    the number."""
    texts = [*(name for name in series if name), _NUMBER_AT_END.sub("", title)]
    if subtitle:
        texts.append(_PART.sub("", subtitle))
    return {key for text in texts if (key := series_key(text.strip()))}


def edition_part(edition: EditionMetadata) -> Part | None:
    return part_of(edition.subtitle, [ref.position for ref in edition.series])


def edition_names(edition: EditionMetadata) -> set[str]:
    return names_of(edition.title, edition.subtitle, [ref.name for ref in edition.series])


def _folder_entries(detected: dict[str, Any]) -> list[tuple[str, float | None]]:
    server = detected.get("server") or {}
    return [
        (str(entry["name"]), position_sort(entry.get("sequence")))
        for entry in [*(detected.get("series") or []), *(server.get("series") or [])]
        if entry.get("name")
    ]


def folder_series(detected: dict[str, Any]) -> list[tuple[str, float]]:
    """Series and volume numbers the folder's sources name, the series as ``series_key``."""
    return [
        (series_key(name), sort) for name, sort in _folder_entries(detected) if sort is not None
    ]


def series_names(detected: dict[str, Any]) -> set[str]:
    """The series of the folder as ``series_key``, also those without a volume number."""
    return {series_key(name) for name, _sort in _folder_entries(detected)}


def is_folder_volume(part: Part, names: set[str], detected: dict[str, Any]) -> bool:
    """Whether a part belongs to the folder's volume of its series. A folder numbered "1.2"
    holds that part only."""
    for name, sort in folder_series(detected):
        if name not in names or int(sort) != part.volume:
            continue
        if sort.is_integer() or sort == float(f"{part.volume}.{part.number}"):
            return True
    return False


def named_part(*texts: str | None) -> int | None:
    """The part a folder names itself ("Teil 2", "Part 2"), if any."""
    for text in texts:
        if text and (match := _NAMED_PART.search(text)):
            return int(match[1])
    return None


def in_series_family(name: str, detected: dict[str, Any]) -> bool:
    """Whether a series is one of the folder's or filed next to it: "<series> Specials"."""
    key = series_key(name)
    return any(f"{key} ".startswith(f"{mine} ") for mine in series_names(detected))


def series_name(detected: dict[str, Any]) -> str | None:
    """The folder's first series, one with a volume number before others, without a language
    suffix."""
    entries = sorted(_folder_entries(detected), key=lambda entry: entry[1] is None)
    return without_language_suffix(entries[0][0]) if entries else None


def parts_query(detected: dict[str, Any]) -> str | None:
    """What to search for to find the parts: series and first author of the folder. None for a
    folder without a numbered series."""
    series = series_name(detected)
    authors = [str(author) for author in detected.get("authors") or [] if author]
    if series is None or not authors or not folder_series(detected):
        return None
    return f"{series} {authors[0]}"


def folder_parts(
    results: Sequence[EditionMetadata],
    detected: dict[str, Any],
    language: Language | None,
    folder_name: str,
) -> list[EditionMetadata]:
    """The hits that are parts of the folder's volume of its series, by one of its authors.
    Empty unless that volume is listed in at least two different parts."""
    authors = [str(author) for author in detected.get("authors") or [] if author]
    series = {name for name, _sort in folder_series(detected)}
    listed: list[tuple[Part, EditionMetadata]] = []
    for hit in results:
        part = edition_part(hit)
        if part is None or hit.language is None or not edition_names(hit) & series:
            continue
        if language is not None and hit.language is not language:
            continue
        if any(same_person(mine, theirs) for mine in authors for theirs in hit.authors):
            listed.append((part, hit))
    split = {
        part.volume
        for part, _hit in listed
        if len({other.number for other, _ in listed if other.volume == part.volume}) > 1
    }
    wanted = named_part(str(detected.get("title") or ""), folder_name)
    return [
        hit
        for part, hit in listed
        if part.volume in split
        and is_folder_volume(part, edition_names(hit), detected)
        and wanted in (None, part.number)
    ]


__all__ = [
    "SEARCH_LIMIT",
    "Part",
    "edition_names",
    "edition_part",
    "folder_parts",
    "folder_series",
    "in_series_family",
    "is_folder_volume",
    "named_part",
    "names_of",
    "part_of",
    "parts_query",
    "series_name",
    "series_names",
]
