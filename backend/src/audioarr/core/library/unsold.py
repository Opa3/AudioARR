"""Folders with a book Audible does not sell: the book is created on its own.

Runs after ``automatch`` found no edition (``jobs/library.py``). Two questions come first:

- Is the book really missing at Audible? Not when Audible lists the folder's volume of its
  series, or a book of the author or series with a similar title: such a folder may just be
  named badly (``listed``). A book Audible sells only in parts counts as missing when the folder
  is as long as all parts together (``holds_whole_book``).
- What is the book? The other book databases are asked for title and author (``is_book``,
  ``other_sources.find_book``). One that knows the book settles it. Otherwise the folder's own
  data has to do, but only after the language model had its turn, if one is set up.

Whatever stays unclear stays open, with the reason in ``detected["auto_match"]["why"]`` for the
page "Ordner ohne Buch". The reasons are German, like those of ``wrong_asin``.
"""

from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import (
    CatalogError,
    OwnBook,
    add_own_book,
    clean_position,
    position_sort,
    same_title,
)
from audioarr.core.history import record
from audioarr.core.importer.naming import (
    is_placeholder_person,
    name_key,
    same_person,
    series_key,
    title_core,
    title_words,
    titles_match,
    without_language_suffix,
)
from audioarr.core.library import inventory, split_books
from audioarr.core.library.automatch import same_length
from audioarr.core.library.wrong_asin import without_part
from audioarr.core.types import Language
from audioarr.db.models import LibraryItem
from audioarr.integrations.metadata.base import EditionMetadata, SeriesRef
from audioarr.integrations.metadata.books import BookHit

SOURCE_NAMES = {
    "dnb": "Deutsche Nationalbibliothek",
    "hardcover": "Hardcover",
    None: "dem Ordner",
}

LANGUAGE_UNKNOWN = "Audible führt das Buch nicht, und die Sprache des Ordners ist nicht erkennbar"
DATA_MISSING = "Audible führt das Buch nicht, und der Ordner nennt keinen Titel oder Autor"
WAITS_FOR_AI = "Audible führt das Buch nicht, die KI sieht sich den Ordner noch an"
SOURCES_DOWN = "Audible führt das Buch nicht, und die anderen Quellen antworten gerade nicht"

_ROMAN = {
    numeral: str(value)
    for value, numeral in enumerate(("ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"), 2)
}


# --- books in parts -----------------------------------------------------------------------


def _hours(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02}"


def _part_lengths(parts: Iterable[EditionMetadata]) -> dict[int, int | None]:
    lengths: dict[int, int | None] = {}
    for hit in parts:
        part = split_books.edition_part(hit)
        if part is not None:
            lengths[part.number] = lengths.get(part.number) or hit.runtime_minutes
    return dict(sorted(lengths.items()))


def holds_whole_book(parts: Sequence[EditionMetadata], folder_minutes: int | None) -> bool:
    """Whether the folder is as long as all parts of its book together. Every part has to be
    listed with its length, and none of them may be that long itself."""
    lengths = _part_lengths(parts)
    known = [minutes for minutes in lengths.values() if minutes]
    if (
        not folder_minutes
        or len(known) < 2
        or len(known) != len(lengths)
        or list(lengths) != list(range(1, len(lengths) + 1))
    ):
        return False
    return same_length(folder_minutes, sum(known)) and not any(
        same_length(folder_minutes, minutes) for minutes in known
    )


def unclear_part(parts: Sequence[EditionMetadata], folder_minutes: int | None) -> str:
    """Why a folder is neither one of the parts nor the whole book."""
    if not folder_minutes:
        return "Audible verkauft das Buch in Teilen, und die Länge des Ordners ist nicht lesbar"
    lengths = [_hours(minutes) for minutes in _part_lengths(parts).values() if minutes]
    return (
        f"Audible verkauft das Buch in Teilen ({' und '.join(lengths)} Std.), der Ordner ist "
        f"{_hours(folder_minutes)} Std. lang. Das passt nicht eindeutig zu einem Teil oder zum "
        "ganzen Buch"
    )


def unclear_edition(hits: Sequence[EditionMetadata], folder_minutes: int | None) -> str:
    """Why none of the editions with the folder's title was taken."""
    if folder_minutes and not any(same_length(folder_minutes, h.runtime_minutes) for h in hits):
        length = _hours(hits[0].runtime_minutes or 0)
        return (
            f"Audible führt „{hits[0].title}“ mit {length} Std., der Ordner ist "
            f"{_hours(folder_minutes)} Std. lang"
        )
    return f"Bei Audible passen mehrere Fassungen von „{hits[0].title}“"


# --- is it missing at Audible? ------------------------------------------------------------


def volume_query(detected: dict[str, Any]) -> str | None:
    """Series and volume number: finds the volume whatever its title is."""
    volumes = split_books.folder_series(detected)
    series = split_books.series_name(detected)
    return f"{series} {volumes[0][1]:g}" if series and volumes else None


def _numbers(*texts: str | None) -> set[str]:
    words = [word for text in texts if text for word in name_key(text).split()]
    return {_ROMAN.get(word, word) for word in words if word.isdigit() or word in _ROMAN}


def _similar(edition: EditionMetadata, title: str, series: str | None) -> bool:
    """Most words of the shorter title are in the other one. Not when the folder names a number
    the edition lacks: "Harbor Voyage II" is not "Harbor Voyage". "Harbor Voyage - Part 1" may
    be some of it."""
    title = without_part(title)
    if _numbers(title) - _numbers(edition.title, edition.subtitle):
        return False
    if titles_match(edition.title, title, series):
        return True
    mine, theirs = title_words(title, series), title_words(edition.title, series)
    return bool(mine and theirs) and 2 * len(mine & theirs) > min(len(mine), len(theirs))


class Listing(NamedTuple):
    """What Audible lists in the folder's place."""

    why: str | None = None
    """Why the book is probably at Audible after all."""
    misnumbered: bool = False
    """The folder's volume number belongs to another book there."""


def _folder_volume(hit: EditionMetadata, detected: dict[str, Any]) -> SeriesRef | None:
    volumes = split_books.folder_series(detected)
    return next(
        (r for r in hit.series if (series_key(r.name), position_sort(r.position)) in volumes), None
    )


def lists_volume(results: Iterable[EditionMetadata], detected: dict[str, Any]) -> bool:
    """Whether a hit has the folder's volume number in its series."""
    return any(_folder_volume(hit, detected) for hit in results)


def listed(
    results: Iterable[EditionMetadata],
    detected: dict[str, Any],
    language: Language,
    path: str,
    folder_minutes: int | None,
) -> Listing:
    """Whether the book is probably at Audible after all. A book with the folder's volume number
    is another one when neither title nor length are the folder's: bonus episodes and books of
    fans often carry a number that is taken."""
    title = str(detected.get("title") or "")
    series = split_books.series_name(detected)
    authors = named_authors(detected, path)
    misnumbered = False
    for hit in results:
        if hit.language is not language:
            continue
        if (ref := _folder_volume(hit, detected)) is not None:
            if (
                folder_minutes
                and not same_length(folder_minutes, hit.runtime_minutes)
                and not _similar(hit, title, series)
            ):
                misnumbered = True
                continue
            return Listing(f"Audible führt Band {ref.position} von „{ref.name}“ als „{hit.title}“")
        related = any(
            same_person(mine, theirs) for mine in authors for theirs in hit.authors
        ) or any(split_books.in_series_family(ref.name, detected) for ref in hit.series)
        if related and _similar(hit, title, series):
            return Listing(f"Audible führt ein ähnliches Buch: „{hit.title}“")
    return Listing(misnumbered=misnumbered)


# --- what is it? --------------------------------------------------------------------------


def named_authors(detected: dict[str, Any], path: str) -> list[str]:
    """The authors the folder's sources name, else the author folder. No "N.N."."""
    server = detected.get("server") or {}
    folders = path.split("/")
    sources = [
        detected.get("authors") or [],
        server.get("authors") or [],
        folders[:1] if len(folders) > 1 else [],
    ]
    for names in sources:
        if named := [str(n) for n in names if n and not is_placeholder_person(str(n))]:
            return named
    return []


def is_book(hit: BookHit, detected: dict[str, Any], path: str) -> bool:
    """Whether a hit of a book database is the folder's book: same title and an author of it.
    The subtitle may be missing on one side."""
    title = str(detected.get("title") or "")
    series = split_books.series_name(detected)
    full = f"{hit.title}: {hit.subtitle}" if hit.subtitle else hit.title
    core = title_core(title, series)
    if not (
        same_title(full, title) or core in {title_core(hit.title, series), title_core(full, series)}
    ):
        return False
    return any(
        same_person(mine, theirs)
        for mine in named_authors(detected, path)
        for theirs in hit.authors
    )


def own_book(
    detected: dict[str, Any],
    path: str,
    language: Language,
    hit: BookHit | None,
    *,
    numbered: bool = True,
) -> OwnBook | None:
    """The book to create. Series and volume of the folder count more than those of the hit,
    as when a person creates the book. ``numbered``: the volume number is the book's own. None
    when the folder names no title or author."""
    title = " ".join(str(detected.get("title") or "").split())
    authors = (hit.authors if hit else None) or named_authors(detected, path)
    if not authors or not title_words(title):
        return None
    entries = detected.get("series") or (detected.get("server") or {}).get("series") or []
    entry = next((e for e in entries if e.get("sequence")), entries[0] if entries else None)
    series = hit.series if hit else None
    position = clean_position(hit.position) if hit else None
    if entry is not None and entry.get("name"):
        series = without_language_suffix(str(entry["name"]))
        position = clean_position(str(entry.get("sequence") or ""))
    return OwnBook(
        title=hit.title if hit else title,
        authors=authors,
        language=language,
        series=series,
        position=position if series and numbered else None,
        isbn=hit.isbn if hit else None,
        publisher=hit.publisher if hit else None,
        cover_url=hit.cover_url if hit else None,
        source=hit.source if hit else None,
    )


async def create(session: AsyncSession, row: LibraryItem, wanted: OwnBook) -> list[int]:
    """Create the book and link the folder to it. Returns the wishes fulfilled by that.

    Flushes, does not commit. Raises ``CatalogError`` when the catalog has another book in the
    folder's place; the caller rolls back.
    """
    book, edition, created = await add_own_book(session, wanted)
    if not created and not titles_match(book.title, wanted.title, wanted.series):
        raise CatalogError(f"Band {wanted.position} von „{wanted.series}“ ist schon „{book.title}“")
    row.book_id = book.id
    row.edition_id = edition.id if edition else None
    detected = dict(row.detected or {})
    for note in ("lookup_failed", "auto_match", "ai_checked", "ai_failed"):
        detected.pop(note, None)
    row.detected = {**detected, "auto_linked": {"by": "own", "source": wanted.source or "folder"}}
    record(
        session,
        "library.linked",
        f"Automatisch angelegt: {row.path} → „{book.title}“, nicht bei Audible, Angaben aus: "
        f"{SOURCE_NAMES.get(wanted.source, wanted.source)}",
        book_id=book.id,
        data={"library_item_id": row.id, "edition_id": row.edition_id},
    )
    await session.flush()
    await inventory.remember_item_folders(session, [row])
    return await inventory.settle_wishes(session, [row])


__all__ = [
    "DATA_MISSING",
    "LANGUAGE_UNKNOWN",
    "SOURCES_DOWN",
    "WAITS_FOR_AI",
    "Listing",
    "create",
    "holds_whole_book",
    "is_book",
    "listed",
    "lists_volume",
    "named_authors",
    "own_book",
    "unclear_edition",
    "unclear_part",
    "volume_query",
]
