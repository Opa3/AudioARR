"""Take the existing library into the database (AP-060) and find the gaps in series (AP-061).

The existing library is only read. Everything here works on database rows:

- ``apply_scan`` turns a folder scan (and, if available, what Audiobookshelf shows) into
  ``library_items`` rows. New folders become unmanaged rows, vanished ones are marked missing.
- ``match_items`` links rows to the catalog: by ASIN, otherwise by the same series and volume
  or the same author and title of a book the catalog already knows.
- ``settle_wishes`` closes open wishes whose book turned out to be in the library already.
- ``series_gaps`` lists series of which some volumes are owned and others are missing.

Looking up unknown ASINs at the metadata provider happens in the job (``jobs/library.py``).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import is_omnibus_position, position_sort, remember_folders, text_key
from audioarr.core.history import record
from audioarr.core.library.scanner import ScannedBook, ScanResult
from audioarr.core.wishes import OPEN_STATUSES, owned_elsewhere, refresh_parent
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AudioFormat,
    Book,
    BookAuthor,
    Edition,
    LibraryItem,
    Series,
    SeriesBook,
    Wish,
    WishStatus,
)
from audioarr.integrations.library.base import LibraryItem as ServerItem
from audioarr.integrations.library.base import LibrarySeriesRef, normalize_rel_path

SETTLED_BY_INVENTORY = frozenset({WishStatus.PENDING, WishStatus.NOT_FOUND})
"""Wishes that nothing works on right now. A wish with a running download or import is left
alone; it finishes on its own."""


@dataclass
class InventoryResult:
    books: int = 0
    """Book folders found on disk."""
    added: int = 0
    missing: int = 0
    """Rows whose folder vanished in this scan."""
    returned: int = 0
    """Rows whose folder is back."""
    in_audiobookshelf: int = 0
    """Folders Audiobookshelf shows as well."""
    missing_kept: bool = False
    """The scan found no book at all although the database knows some. Nothing was marked
    missing, because an unmounted share looks exactly like that."""
    issues: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "books": self.books,
            "added": self.added,
            "missing": self.missing,
            "returned": self.returned,
            "in_audiobookshelf": self.in_audiobookshelf,
            "missing_kept": self.missing_kept,
            "issues": self.issues,
        }


def detected_facts(book: ScannedBook) -> dict[str, Any]:
    """What folder names and ``metadata.json`` say about a book folder."""
    metadata = book.metadata
    narrators = list(metadata.narrators) if metadata and metadata.narrators else []
    if not narrators and book.folder.narrator:
        narrators = [book.folder.narrator]
    return {
        "title": book.title,
        "authors": book.authors,
        "series": [{"name": entry.name, "sequence": entry.sequence} for entry in book.series],
        "language": book.language.value if book.language else None,
        "narrators": narrators,
        "asin": (metadata.asin if metadata else None) or None,
        "isbn": (metadata.isbn if metadata else None) or None,
        "metadata_file": metadata is not None,
        "cover_file": book.cover_file,
    }


def server_facts(item: ServerItem) -> dict[str, Any]:
    """What Audiobookshelf shows for a book folder."""
    facts: dict[str, Any] = {
        "id": item.id,
        "title": item.title,
        "authors": list(item.authors),
        "series": [_series_fact(ref) for ref in item.series],
        "asin": item.asin or None,
    }
    if item.duration_seconds:
        facts["duration_seconds"] = item.duration_seconds
    # Identifiers for the links to series and author pages in Audiobookshelf (AP-191).
    author_ids = {ref.name: ref.id for ref in item.author_refs if ref.id}
    if author_ids:
        facts["author_ids"] = author_ids
    return facts


def server_minutes(detected: dict[str, Any] | None) -> int | None:
    """The length of a book folder as Audiobookshelf shows it."""
    seconds = ((detected or {}).get("server") or {}).get("duration_seconds")
    return round(seconds / 60) if seconds else None


def _series_fact(ref: LibrarySeriesRef) -> dict[str, Any]:
    fact: dict[str, Any] = {"name": ref.name, "sequence": ref.sequence}
    if ref.id:
        fact["id"] = ref.id
    return fact


def audio_format(formats: Sequence[str]) -> AudioFormat | None:
    if not formats:
        return None
    if len(set(formats)) > 1:
        return AudioFormat.OTHER
    try:
        return AudioFormat(formats[0].lower())
    except ValueError:
        return AudioFormat.OTHER


def item_asin(item: LibraryItem) -> str | None:
    """The ASIN of a row: from ``metadata.json``, otherwise from Audiobookshelf.

    An ASIN found to name another book (``asin_replaced``) gives way to the edition found by
    title, author and language instead, or to none.
    """
    detected = item.detected or {}
    asin = folder_asin(item)
    replaced = detected.get("asin_replaced") or {}
    if asin and replaced.get("wrong") == asin:
        return replaced.get("by")
    return asin


def folder_asin(item: LibraryItem) -> str | None:
    """The ASIN as ``metadata.json`` or Audiobookshelf name it, right or wrong."""
    detected = item.detected or {}
    server = detected.get("server") or {}
    asin = detected.get("asin") or server.get("asin")
    return str(asin).strip().upper() if asin else None


async def apply_scan(
    session: AsyncSession,
    scan: ScanResult,
    server_items: Sequence[ServerItem] | None,
    *,
    now: datetime,
) -> InventoryResult:
    """Bring ``library_items`` in line with the scan. Flushes, does not commit.

    ``server_items`` is what Audiobookshelf shows, or ``None`` if it is not set up or not
    reachable; known Audiobookshelf ids are kept then.
    """
    result = InventoryResult(
        books=len(scan.books),
        issues=[
            {"code": issue.code.value, "rel_path": issue.rel_path, "detail": issue.detail}
            for issue in scan.issues
        ],
    )
    rows = list(await session.scalars(select(LibraryItem)))
    by_key = {normalize_rel_path(row.path): row for row in rows}
    on_server = {
        normalize_rel_path(item.rel_path): item for item in server_items or () if item.rel_path
    }

    seen: set[str] = set()
    for book in scan.books:
        key = normalize_rel_path(book.rel_path)
        seen.add(key)
        row = by_key.get(key)
        if row is None:
            row = LibraryItem(path=book.rel_path, managed=False, files=[], detected={})
            session.add(row)
            by_key[key] = row
            result.added += 1
        elif row.is_missing:
            result.returned += 1
        row.is_missing = False
        row.last_scanned_at = now
        row.file_count = book.audio_file_count
        row.size_bytes = book.audio_bytes
        row.audio_format = audio_format(book.audio_formats) or row.audio_format
        row.language = book.language or row.language
        facts = detected_facts(book)
        server = on_server.get(key)
        if server is not None:
            facts["server"] = server_facts(server)
            row.abs_item_id = server.id
            row.abs_library_id = server.library_id
            result.in_audiobookshelf += 1
        elif server_items is None and (row.detected or {}).get("server"):
            facts["server"] = row.detected["server"]
        # Keep notes of earlier runs (e.g. a failed lookup), replace what the scan says. A
        # folder that is back is not in the trash any more.
        detected = {**(row.detected or {}), **facts}
        detected.pop("trashed", None)
        row.detected = detected

    vanished = [row for key, row in by_key.items() if key not in seen and not row.is_missing]
    if not scan.books and vanished:
        result.missing_kept = True
    else:
        for row in vanished:
            row.is_missing = True
            result.missing += 1
    await session.flush()
    return result


# --- matching ------------------------------------------------------------------------------


LOOKUP_REVISION = 2
"""Revision of the lookup that wrote a failure note (``detected.lookup_revision``).

Revision 2 is the one with the search by title, author and language for an ASIN that cannot
be right (``wrong_asin``). A note without it comes from an older version, which gave up at
the first answer ("ist weder Deutsch noch Englisch", "Audible kennt die ASIN nicht"): it
says nothing about what the search would find, so the folder is looked up once more. Raise
the number when the lookup learns something that makes old failures worth another try."""


def lookup_failed_now(detected: dict[str, Any] | None) -> bool:
    """Whether the folder's lookup failed under the current rules and is left alone."""
    detected = detected or {}
    return (
        bool(detected.get("lookup_failed")) and detected.get("lookup_revision") == LOOKUP_REVISION
    )


def with_lookup_revision(detected: dict[str, Any]) -> dict[str, Any]:
    """``detected`` with the revision of the lookup, if it carries a failure note."""
    if not detected.get("lookup_failed"):
        return detected
    return {**detected, "lookup_revision": LOOKUP_REVISION}


async def unmatched_asins(session: AsyncSession) -> list[str]:
    """ASINs of present, unmatched rows the catalog does not know, oldest rows first.

    Rows whose lookup failed before are left out, unless an older version wrote the note
    (``LOOKUP_REVISION``): those are tried once more.
    """
    rows = await session.scalars(
        select(LibraryItem)
        .where(LibraryItem.book_id.is_(None), LibraryItem.is_missing.is_(False))
        .order_by(LibraryItem.id)
    )
    asins: list[str] = []
    for row in rows:
        asin = item_asin(row)
        if asin and asin not in asins and not lookup_failed_now(row.detected):
            asins.append(asin)
    if not asins:
        return []
    known = set(await session.scalars(select(Edition.asin).where(Edition.asin.in_(asins))))
    return [asin for asin in asins if asin not in known]


def mark_lookup_failed(rows: Iterable[LibraryItem], asin: str, reason: str) -> None:
    for row in rows:
        if folder_asin(row) == asin:
            row.detected = with_lookup_revision({**(row.detected or {}), "lookup_failed": reason})


async def clear_lookup_failed(session: AsyncSession) -> int:
    """Forget failed lookups of present, unmatched rows, so they are tried again."""
    rows = await session.scalars(
        select(LibraryItem).where(LibraryItem.book_id.is_(None), LibraryItem.is_missing.is_(False))
    )
    cleared = 0
    for row in rows:
        detected = dict(row.detected or {})
        detected.pop("lookup_revision", None)
        if detected.pop("lookup_failed", None) is not None:
            # A wrong ASIN without a replacement is searched for again.
            if not (detected.get("asin_replaced") or {}).get("by"):
                detected.pop("asin_replaced", None)
                detected.pop("other_language", None)
            row.detected = detected
            cleared += 1
    await session.flush()
    return cleared


async def match_items(session: AsyncSession) -> list[LibraryItem]:
    """Link present, unmatched rows to the catalog. Returns the rows linked now.

    Order: ASIN of an edition; the same series (name and language) and volume; the same first
    author and title of a book without series. Two books matching equally well link nothing.
    Flushes, does not commit.
    """
    rows = list(
        await session.scalars(
            select(LibraryItem)
            .where(LibraryItem.book_id.is_(None), LibraryItem.is_missing.is_(False))
            .order_by(LibraryItem.id)
        )
    )
    if not rows:
        return []
    asins = {asin for row in rows if (asin := item_asin(row))}
    editions = {
        edition.asin: edition
        for edition in await session.scalars(select(Edition).where(Edition.asin.in_(asins)))
        if edition.asin
    }
    books = list(
        await session.scalars(
            select(Book).options(
                selectinload(Book.author_links).selectinload(BookAuthor.author),
                selectinload(Book.series_links).selectinload(SeriesBook.series),
            )
        )
    )
    by_series: dict[tuple[str, str], list[Book]] = {}
    by_title: dict[tuple[str, str], list[Book]] = {}
    for book in books:
        for link in book.series_links:
            sort = position_sort(link.position)
            if sort is not None:
                by_series.setdefault((text_key(link.series.name), str(sort)), []).append(book)
        if not book.series_links and book.author_links:
            first = book.author_links[0].author.name
            by_title.setdefault((text_key(first), text_key(book.title)), []).append(book)

    linked: list[LibraryItem] = []
    for row in rows:
        asin = item_asin(row)
        edition = editions.get(asin) if asin else None
        if edition is not None:
            row.book_id = edition.book_id
            row.edition_id = edition.id
            linked.append(row)
            continue
        match = _by_facts(row.detected or {}, by_series, by_title)
        if match is not None:
            row.book_id = match.id
            linked.append(row)
    if linked:
        await session.flush()
    return linked


def _by_facts(
    detected: dict[str, Any],
    by_series: dict[tuple[str, str], list[Book]],
    by_title: dict[tuple[str, str], list[Book]],
) -> Book | None:
    language = detected.get("language")
    candidates: list[Book] = []
    for entry in detected.get("series") or []:
        sort = position_sort(entry.get("sequence"))
        if entry.get("name") and sort is not None:
            candidates = by_series.get((text_key(entry["name"]), str(sort)), [])
            break
    authors = detected.get("authors") or []
    if not candidates and not detected.get("series") and authors and detected.get("title"):
        candidates = by_title.get((text_key(authors[0]), text_key(detected["title"])), [])
    if language:
        candidates = [book for book in candidates if book.language.value == language]
    unique = {book.id: book for book in candidates}
    return next(iter(unique.values())) if len(unique) == 1 else None


async def remember_item_folders(session: AsyncSession, rows: Iterable[LibraryItem]) -> None:
    """Keep the folder names of matched rows in the catalog, so new volumes land next to them."""
    for row in rows:
        if row.book_id is None:
            continue
        book = await session.scalar(
            select(Book)
            .where(Book.id == row.book_id)
            .options(
                selectinload(Book.author_links).selectinload(BookAuthor.author),
                selectinload(Book.series_links).selectinload(SeriesBook.series),
            )
        )
        if book is not None:
            remember_folders(book, row.path.split("/"))


async def settle_wishes(session: AsyncSession, rows: Iterable[LibraryItem]) -> list[int]:
    """Fulfil open wishes for books that are in the library already. Returns their ids."""
    paths = {row.book_id: row.path for row in rows if row.book_id is not None}
    if not paths:
        return []
    wishes = list(
        await session.scalars(
            select(Wish).where(
                Wish.book_id.in_(paths),
                Wish.status.in_(SETTLED_BY_INVENTORY),
                # An upgrade wish asks for something better than what is there.
                Wish.replaces_item_id.is_(None),
            )
        )
    )
    for wish in wishes:
        path = paths[wish.book_id] if wish.book_id is not None else ""
        wish.status = WishStatus.FULFILLED
        wish.status_message = f"Schon in der Bibliothek: {path}"
        wish.fulfilled_at = utcnow()
        record(
            session,
            "wish.found_in_library",
            wish.status_message,
            wish_id=wish.id,
            book_id=wish.book_id,
            data={"rel_path": path},
        )
    for parent_id in {wish.parent_id for wish in wishes if wish.parent_id is not None}:
        await refresh_parent(session, parent_id)
    await session.flush()
    return [wish.id for wish in wishes]


async def link_by_hand(
    session: AsyncSession,
    item: LibraryItem,
    book_id: int,
    edition_id: int | None,
    *,
    by: str | None = None,
) -> list[int]:
    """Link a row to a book chosen by a person. Returns the wishes fulfilled by that.

    Flushes, does not commit.
    """
    item.book_id = book_id
    item.edition_id = edition_id
    detected = dict(item.detected or {})
    for note in ("lookup_failed", "auto_match", "ai_checked", "ai_failed", "auto_linked"):
        detected.pop(note, None)
    item.detected = {**detected, "linked_by_hand": True}
    record(
        session,
        "library.linked",
        f"Von Hand zugeordnet: {item.path}",
        actor=f"user:{by}" if by else "system",
        book_id=book_id,
        data={"library_item_id": item.id, "edition_id": edition_id},
    )
    await session.flush()
    await remember_item_folders(session, [item])
    return await settle_wishes(session, [item])


# --- gaps ----------------------------------------------------------------------------------


@dataclass
class Volume:
    book_id: int
    position: str | None
    title: str
    owned: bool
    wish_id: int | None
    """An open wish for this volume."""
    omnibus: bool
    other_edition: bool = False
    """Owned as another book of the catalog: same title, language and an author in common,
    for example an older release with its own ASIN that Audible lists apart."""


@dataclass
class SeriesGaps:
    series_id: int
    name: str
    language: str
    author: str
    audible_id: str | None
    volumes_checked_at: datetime | None
    volumes: list[Volume]
    unknown_positions: list[str]
    """Whole numbers below the highest known volume that no volume has. The provider does not
    list them, for example because a volume is not available as an audiobook."""

    @property
    def owned(self) -> int:
        return sum(volume.owned for volume in self.volumes)

    @property
    def missing(self) -> list[Volume]:
        """Volumes a series wish would ask for: not owned, not wished, no omnibus."""
        return [
            volume
            for volume in self.volumes
            if not volume.owned and volume.wish_id is None and not volume.omnibus
        ]

    @property
    def wished(self) -> int:
        return sum(volume.wish_id is not None and not volume.owned for volume in self.volumes)


async def owned_series_ids(session: AsyncSession) -> list[int]:
    """Series with at least one volume present in the library."""
    rows = await session.scalars(
        select(SeriesBook.series_id)
        .join(LibraryItem, LibraryItem.book_id == SeriesBook.book_id)
        .where(LibraryItem.is_missing.is_(False))
        .distinct()
    )
    return sorted(set(rows))


async def series_gaps(
    session: AsyncSession, series_ids: Sequence[int] | None = None
) -> list[SeriesGaps]:
    """Volumes per series with owned and wished state, for series with owned volumes.

    ``series_ids`` limits the result; by default all series with an owned volume.
    """
    ids = list(series_ids) if series_ids is not None else await owned_series_ids(session)
    if not ids:
        return []
    series_rows = list(
        await session.scalars(
            select(Series)
            .where(Series.id.in_(ids))
            .options(
                selectinload(Series.author),
                selectinload(Series.book_links)
                .selectinload(SeriesBook.book)
                .selectinload(Book.author_links),
            )
        )
    )
    book_ids = {link.book_id for series in series_rows for link in series.book_links}
    owned = set(
        await session.scalars(
            select(LibraryItem.book_id).where(
                LibraryItem.book_id.in_(book_ids), LibraryItem.is_missing.is_(False)
            )
        )
    )
    unowned = [
        link.book
        for series in series_rows
        for link in series.book_links
        if link.book_id not in owned
    ]
    elsewhere = await owned_elsewhere(session, unowned)
    open_wishes: dict[int, int] = {}
    for wish in await session.scalars(
        select(Wish).where(Wish.book_id.in_(book_ids), Wish.status.in_(OPEN_STATUSES))
    ):
        if wish.book_id is not None:
            open_wishes.setdefault(wish.book_id, wish.id)

    result = []
    for series in series_rows:
        links = sorted(
            series.book_links,
            key=lambda link: (link.position_sort is None, link.position_sort or 0.0, link.book_id),
        )
        volumes = [
            Volume(
                book_id=link.book_id,
                position=link.position,
                title=link.book.title,
                owned=link.book_id in owned or link.book_id in elsewhere,
                wish_id=open_wishes.get(link.book_id),
                omnibus=is_omnibus_position(link.position),
                other_edition=link.book_id in elsewhere,
            )
            for link in links
        ]
        result.append(
            SeriesGaps(
                series_id=series.id,
                name=series.name,
                language=series.language.value,
                author=series.author.name,
                audible_id=series.audible_id,
                volumes_checked_at=series.volumes_checked_at,
                volumes=volumes,
                unknown_positions=_unknown_positions(link.position for link in links),
            )
        )
    result.sort(key=lambda gaps: (text_key(gaps.author), text_key(gaps.name), gaps.language))
    return result


def _unknown_positions(positions: Iterable[str | None]) -> list[str]:
    numbers: set[int] = set()
    for position in positions:
        if position and not is_omnibus_position(position):
            sort = position_sort(position)
            if sort is not None and sort == int(sort):
                numbers.add(int(sort))
    if not numbers:
        return []
    return [str(number) for number in range(1, max(numbers)) if number not in numbers]


__all__ = [
    "LOOKUP_REVISION",
    "SETTLED_BY_INVENTORY",
    "InventoryResult",
    "SeriesGaps",
    "Volume",
    "apply_scan",
    "audio_format",
    "clear_lookup_failed",
    "detected_facts",
    "folder_asin",
    "item_asin",
    "link_by_hand",
    "lookup_failed_now",
    "mark_lookup_failed",
    "match_items",
    "owned_series_ids",
    "remember_item_folders",
    "series_gaps",
    "settle_wishes",
    "unmatched_asins",
    "with_lookup_revision",
]
