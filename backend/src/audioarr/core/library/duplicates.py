"""Books that lie in the library more than once: find them, and let a person decide.

Finding only reads the database. Two present book folders count as the same book when

- both are linked to the same book of the catalog (``same_book``; certain),
- they are linked to two books of the catalog that are one work in one language: the same main
  title by a shared author and not two volumes of one series, or the same work at Hardcover
  (``other_edition``; Audible lists some releases under a book of their own),
- they hold one work in two languages (``other_language``): the same work at Hardcover, the same
  volume of a series that has the same name in both languages or was linked as its translation,
  or the same title by a shared author,
- at least one of them is not linked to the catalog, and folder names, ``metadata.json`` or
  Audiobookshelf name the same book for both: the same ASIN, the same title by the same author,
  or the same volume of the same series (``same_names``).

Everything but ``same_book`` is a guess the page marks as one. A translated title is not
recognised without one of the links above: German and English titles differ, and Audible does
not link them.

Folders that belong together form a group. A person either keeps all of them (remembered per
pair in ``detected["duplicates"]["kept_with"]``, so the group stays away until another folder
joins it), or picks what stays: one folder, or several, such as one per language. Several that
stay are remembered like a group that was kept. The others go to the trash of the library
(``core.library.trash``): a rename inside the library folder. Nothing is deleted, hardlinks of
downloads that still seed stay hardlinks, and every folder can be brought back. Audiobookshelf
marks such an item as missing at its next scan and keeps it, with everyone's progress, until a
person removes it there; a folder that is brought back is found again by its inode.

``suggest`` names the folder that speaks for itself, if one does: the only one somebody listened
to (the progress in Audiobookshelf belongs to the item), else the one that is better by the
default quality profile. Never across languages: which language stays is a matter of taste.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from itertools import combinations
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import is_omnibus_position, position_sort, same_title, title_parts
from audioarr.core.importer.naming import person_key, series_key, title_core
from audioarr.core.library.inventory import folder_asin, item_asin
from audioarr.core.library.sorting import busy_items
from audioarr.core.releases.scoring import ScoringRules
from audioarr.core.upgrades import Quality, is_better, item_quality
from audioarr.core.wishes import OPEN_STATUSES
from audioarr.db.models import Book, BookAuthor, LibraryItem, SeriesBook, Wish

NOTE = "duplicates"
"""Key in ``LibraryItem.detected`` for what a person decided about duplicates."""
TRASH_REASON = "duplicate"
"""``detected["trashed"]["reason"]`` of a folder put away as a duplicate."""


class DuplicateReason(StrEnum):
    """Why two folders count as the same book, the most certain first."""

    SAME_BOOK = "same_book"
    OTHER_EDITION = "other_edition"
    OTHER_LANGUAGE = "other_language"
    SAME_NAMES = "same_names"


_ORDER = {reason: index for index, reason in enumerate(DuplicateReason)}


class SuggestReason(StrEnum):
    LISTENED = "listened"
    """The only folder somebody listened to in Audiobookshelf."""
    QUALITY = "quality"
    """Better than every other folder by the default quality profile."""


@dataclass(frozen=True)
class Listening:
    """Who listened to a folder in Audiobookshelf."""

    listeners: int = 0
    seconds: float = 0.0


@dataclass(frozen=True)
class DuplicateMember:
    """One folder of a group, with what tells it from the others."""

    item: LibraryItem
    title: str
    authors: tuple[str, ...]
    language: str | None
    series: str | None
    position: str | None
    narrators: tuple[str, ...]
    abridged: bool | None
    kind: str | None
    """``reading`` or ``audio_drama``, if the folder is linked to an edition."""
    asin: str | None
    quality: Quality


@dataclass(frozen=True)
class DuplicateGroup:
    members: tuple[DuplicateMember, ...]
    reasons: tuple[DuplicateReason, ...]
    kept: bool = False
    """A person chose to keep all of them."""

    @property
    def key(self) -> str:
        return "-".join(str(member.item.id) for member in self.members)

    @property
    def sure(self) -> bool:
        """All folders are linked to the same book of the catalog."""
        return self.reasons == (DuplicateReason.SAME_BOOK,)

    @property
    def item_ids(self) -> frozenset[int]:
        return frozenset(member.item.id for member in self.members)


# --- facts per folder ------------------------------------------------------------------------


@dataclass(frozen=True)
class _SeriesFact:
    key: str
    """``series_key`` of the name."""
    name: str
    position: float
    series_id: int | None = None
    root_id: int | None = None
    """The series in its original language, for series of the catalog."""


@dataclass(frozen=True)
class _Entry:
    item: LibraryItem
    book: Book | None
    title: str
    authors: tuple[str, ...]
    author_ids: frozenset[int]
    language: str | None
    series: tuple[_SeriesFact, ...]
    series_name: str | None
    position: str | None

    @property
    def id(self) -> int:
        return self.item.id

    @property
    def people(self) -> frozenset[tuple[str, ...]]:
        return frozenset(key for name in self.authors if (key := person_key(name)))


def _linked_entry(item: LibraryItem, book: Book) -> _Entry:
    links = sorted(book.series_links, key=lambda link: (not link.is_primary, link.series_id))
    facts = [
        _SeriesFact(
            key=series_key(link.series.name),
            name=link.series.name,
            position=sort,
            series_id=link.series_id,
            root_id=link.series.original_series_id or link.series_id,
        )
        for link in links
        if (sort := position_sort(link.position)) is not None
        and not is_omnibus_position(link.position)
    ]
    first = links[0] if links else None
    return _Entry(
        item=item,
        book=book,
        title=book.title,
        authors=tuple(link.author.name for link in book.author_links),
        author_ids=frozenset(link.author_id for link in book.author_links),
        language=book.language.value,
        series=tuple(facts),
        series_name=first.series.name if first else None,
        position=first.position if first else None,
    )


def _folder_entry(item: LibraryItem) -> _Entry:
    detected: dict[str, Any] = item.detected or {}
    server: dict[str, Any] = detected.get("server") or {}
    title = str(detected.get("title") or server.get("title") or item.path.rsplit("/", 1)[-1])
    authors = [str(name) for name in detected.get("authors") or server.get("authors") or []]
    named = [
        entry
        for entry in detected.get("series") or server.get("series") or []
        if isinstance(entry, dict) and entry.get("name")
    ]
    facts = [
        _SeriesFact(key=series_key(str(entry["name"])), name=str(entry["name"]), position=sort)
        for entry in named
        if (sort := position_sort(str(entry.get("sequence") or ""))) is not None
        and not is_omnibus_position(str(entry.get("sequence") or ""))
    ]
    language = item.language.value if item.language else detected.get("language")
    return _Entry(
        item=item,
        book=None,
        title=title,
        authors=tuple(authors),
        author_ids=frozenset(),
        language=str(language) if language else None,
        series=tuple(facts),
        series_name=str(named[0]["name"]) if named else None,
        position=str(named[0].get("sequence") or "") or None if named else None,
    )


async def _entries(session: AsyncSession) -> list[_Entry]:
    rows = await session.scalars(
        select(LibraryItem)
        .where(LibraryItem.is_missing.is_(False))
        .options(
            selectinload(LibraryItem.edition),
            selectinload(LibraryItem.book)
            .selectinload(Book.author_links)
            .selectinload(BookAuthor.author),
            selectinload(LibraryItem.book)
            .selectinload(Book.series_links)
            .selectinload(SeriesBook.series),
        )
        .order_by(LibraryItem.path, LibraryItem.id)
    )
    return [
        _linked_entry(item, item.book) if item.book is not None else _folder_entry(item)
        for item in rows
    ]


# --- pairs -----------------------------------------------------------------------------------


class _Pairs:
    def __init__(self) -> None:
        self.found: dict[tuple[int, int], DuplicateReason] = {}

    def add(self, one: _Entry, other: _Entry, reason: DuplicateReason) -> None:
        key = (min(one.id, other.id), max(one.id, other.id))
        known = self.found.get(key)
        if known is None or _ORDER[reason] < _ORDER[known]:
            self.found[key] = reason


def _other_language(one: _Entry, other: _Entry) -> bool:
    return bool(one.language and other.language and one.language != other.language)


def _other_volume(one: _Entry, other: _Entry) -> bool:
    """Both are volumes of one series and carry different numbers."""
    mine = {fact.key: fact.position for fact in one.series}
    theirs = {fact.key: fact.position for fact in other.series}
    by_id = {fact.root_id: fact.position for fact in one.series if fact.root_id is not None}
    for fact in other.series:
        if fact.root_id in by_id and by_id[fact.root_id] != fact.position:
            return True
    return any(mine[key] != theirs[key] for key in mine.keys() & theirs.keys())


def _same_work(one: _Entry, other: _Entry) -> DuplicateReason:
    return (
        DuplicateReason.OTHER_LANGUAGE
        if _other_language(one, other)
        else DuplicateReason.OTHER_EDITION
    )


def _catalog_pairs(
    entries: Sequence[_Entry], pairs: _Pairs, last_volume: Mapping[int, float]
) -> None:
    """Pairs among folders linked to the catalog."""
    by_book: dict[int, list[_Entry]] = defaultdict(list)
    by_title: dict[str, list[_Entry]] = defaultdict(list)
    by_hardcover: dict[str, list[_Entry]] = defaultdict(list)
    by_volume: dict[tuple[str, float], list[tuple[_Entry, _SeriesFact]]] = defaultdict(list)
    by_root: dict[tuple[int, float], list[tuple[_Entry, _SeriesFact]]] = defaultdict(list)
    for entry in entries:
        book = entry.book
        if book is None:
            continue
        by_book[book.id].append(entry)
        by_title[title_parts(entry.title)[0]].append(entry)
        if book.hardcover_id:
            by_hardcover[book.hardcover_id].append(entry)
        for fact in entry.series:
            by_volume[fact.key, fact.position].append((entry, fact))
            if fact.root_id is not None:
                by_root[fact.root_id, fact.position].append((entry, fact))

    for group in by_book.values():
        for one, other in combinations(group, 2):
            pairs.add(one, other, DuplicateReason.SAME_BOOK)

    def two_books(one: _Entry, other: _Entry) -> bool:
        return one.book is not None and other.book is not None and one.book.id != other.book.id

    for group in by_title.values():
        for one, other in combinations(group, 2):
            if (
                two_books(one, other)
                and one.author_ids & other.author_ids
                and same_title(one.title, other.title)
                and not _other_volume(one, other)
            ):
                pairs.add(one, other, _same_work(one, other))
    for group in by_hardcover.values():
        for one, other in combinations(group, 2):
            if two_books(one, other):
                pairs.add(one, other, _same_work(one, other))
    # The same volume of a series named alike in both languages ("Harry Potter").
    for volumes in by_volume.values():
        for (one, _), (other, _) in combinations(volumes, 2):
            if (
                two_books(one, other)
                and _other_language(one, other)
                and one.author_ids & other.author_ids
            ):
                pairs.add(one, other, DuplicateReason.OTHER_LANGUAGE)
    # The same volume of a series and of the series linked as its translation. Publishers
    # split long novels for a translation: series of different length do not line up.
    for volumes in by_root.values():
        for (one, mine), (other, theirs) in combinations(volumes, 2):
            if not two_books(one, other) or not _other_language(one, other):
                continue
            ends = (last_volume.get(mine.series_id or 0), last_volume.get(theirs.series_id or 0))
            if ends[0] is not None and ends[1] is not None and int(ends[0]) != int(ends[1]):
                continue
            pairs.add(one, other, DuplicateReason.OTHER_LANGUAGE)


def _folder_pairs(entries: Sequence[_Entry], pairs: _Pairs) -> None:
    """Pairs with at least one folder that is not linked to the catalog."""
    if all(entry.book is not None for entry in entries):
        return
    by_asin: dict[str, list[_Entry]] = defaultdict(list)
    by_title: dict[str, list[_Entry]] = defaultdict(list)
    by_volume: dict[tuple[str, float], list[_Entry]] = defaultdict(list)
    for entry in entries:
        asin = folder_asin(entry.item)
        if asin:
            by_asin[asin].append(entry)
        core = title_core(entry.title, entry.series_name)
        if core:
            by_title[core].append(entry)
        for fact in entry.series:
            by_volume[fact.key, fact.position].append(entry)

    def unlinked(one: _Entry, other: _Entry) -> bool:
        return one.book is None or other.book is None

    def reason(one: _Entry, other: _Entry) -> DuplicateReason:
        return (
            DuplicateReason.OTHER_LANGUAGE
            if _other_language(one, other)
            else DuplicateReason.SAME_NAMES
        )

    for group in by_asin.values():
        for one, other in combinations(group, 2):
            if unlinked(one, other):
                pairs.add(one, other, DuplicateReason.SAME_NAMES)
    for group in by_title.values():
        for one, other in combinations(group, 2):
            if unlinked(one, other) and one.people & other.people and not _other_volume(one, other):
                pairs.add(one, other, reason(one, other))
    for group in by_volume.values():
        for one, other in combinations(group, 2):
            # Without an author on one side the series and its number have to do.
            if unlinked(one, other) and (
                one.people & other.people or not one.people or not other.people
            ):
                pairs.add(one, other, reason(one, other))


async def _last_volumes(session: AsyncSession) -> dict[int, float]:
    """The highest volume number the catalog knows per series."""
    rows = await session.execute(
        select(SeriesBook.series_id, func.max(SeriesBook.position_sort)).group_by(
            SeriesBook.series_id
        )
    )
    return {series_id: last for series_id, last in rows if last is not None}


# --- groups ----------------------------------------------------------------------------------


def kept_with(item: LibraryItem) -> frozenset[int]:
    """Folders a person chose to keep next to ``item``."""
    note = (item.detected or {}).get(NOTE) or {}
    return frozenset(int(other) for other in note.get("kept_with") or [])


def _member(entry: _Entry) -> DuplicateMember:
    item = entry.item
    edition = item.edition
    detected: dict[str, Any] = item.detected or {}
    narrators = (edition.narrators if edition is not None else None) or detected.get("narrators")
    return DuplicateMember(
        item=item,
        title=entry.title,
        authors=entry.authors,
        language=entry.language,
        series=entry.series_name,
        position=entry.position,
        narrators=tuple(str(name) for name in narrators or []),
        abridged=edition.abridged if edition is not None else None,
        kind=edition.kind.value if edition is not None else None,
        asin=(edition.asin if edition is not None else None) or item_asin(item),
        quality=item_quality(item, edition),
    )


def _group(
    entries: Mapping[int, _Entry], pairs: Mapping[tuple[int, int], DuplicateReason], *, kept: bool
) -> list[DuplicateGroup]:
    parent = {item_id: item_id for pair in pairs for item_id in pair}

    def root(item_id: int) -> int:
        while parent[item_id] != item_id:
            parent[item_id] = parent[parent[item_id]]
            item_id = parent[item_id]
        return item_id

    for one, other in pairs:
        parent[root(one)] = root(other)
    members: dict[int, set[int]] = defaultdict(set)
    reasons: dict[int, set[DuplicateReason]] = defaultdict(set)
    for (one, other), reason in pairs.items():
        members[root(one)].update((one, other))
        reasons[root(one)].add(reason)
    groups = [
        DuplicateGroup(
            members=tuple(
                _member(entries[item_id])
                for item_id in sorted(ids, key=lambda item_id: entries[item_id].item.path)
            ),
            reasons=tuple(sorted(reasons[key], key=_ORDER.__getitem__)),
            kept=kept,
        )
        for key, ids in members.items()
    ]
    groups.sort(key=lambda group: (group.members[0].item.path.casefold(), group.key))
    return groups


async def _pairs_of(
    session: AsyncSession,
) -> tuple[dict[int, _Entry], dict[tuple[int, int], DuplicateReason]]:
    entries = await _entries(session)
    pairs = _Pairs()
    _catalog_pairs(entries, pairs, await _last_volumes(session))
    _folder_pairs(entries, pairs)
    return {entry.id: entry for entry in entries}, pairs.found


def _groups(
    entries: Mapping[int, _Entry], pairs: Mapping[tuple[int, int], DuplicateReason], *, kept: bool
) -> list[DuplicateGroup]:
    wanted = {
        pair: reason
        for pair, reason in pairs.items()
        if _is_kept(entries[pair[0]].item, entries[pair[1]].item) is kept
    }
    return _group(entries, wanted, kept=kept)


def _is_kept(one: LibraryItem, other: LibraryItem) -> bool:
    return other.id in kept_with(one) or one.id in kept_with(other)


async def find_duplicates(session: AsyncSession, *, kept: bool = False) -> list[DuplicateGroup]:
    """Groups of present folders that hold the same book, by path.

    ``kept``: the groups a person chose to keep instead of the open ones.
    """
    entries, pairs = await _pairs_of(session)
    return _groups(entries, pairs, kept=kept)


async def group_of(session: AsyncSession, item_ids: Iterable[int]) -> DuplicateGroup | None:
    """The group that holds all of ``item_ids``, open or kept. ``None``: they are no duplicates
    of each other (any more)."""
    wanted = frozenset(item_ids)
    if len(wanted) < 2:
        return None
    entries, pairs = await _pairs_of(session)
    for kept in (False, True):
        for group in _groups(entries, pairs, kept=kept):
            if wanted <= group.item_ids:
                return group
    return None


# --- what a person decides -------------------------------------------------------------------


def keep_all(items: Sequence[LibraryItem], *, by: str, now: datetime) -> None:
    """Remember that these folders stay next to each other."""
    ids = {item.id for item in items}
    for item in items:
        detected = dict(item.detected or {})
        note = dict(detected.get(NOTE) or {})
        note["kept_with"] = sorted(kept_with(item) | (ids - {item.id}))
        note["kept_by"] = by
        note["kept_at"] = now.isoformat()
        item.detected = {**detected, NOTE: note}


def show_again(items: Sequence[LibraryItem]) -> None:
    """Forget that these folders were kept next to each other."""
    ids = {item.id for item in items}
    for item in items:
        detected = dict(item.detected or {})
        note = dict(detected.get(NOTE) or {})
        left = sorted(kept_with(item) - ids)
        if left:
            note["kept_with"] = left
            detected[NOTE] = note
        else:
            detected.pop(NOTE, None)
        item.detected = detected


def stays_instead(group: DuplicateGroup, item_id: int, kept_ids: Sequence[int]) -> int:
    """Which of the folders that stay stands for ``item_id`` in the trash: the closest one.

    The same book of the catalog first, then the same language, then the order of ``kept_ids``.
    """
    members = {member.item.id: member for member in group.members}
    gone = members[item_id]

    def closeness(kept_id: int) -> tuple[bool, bool]:
        kept = members[kept_id]
        return (
            gone.item.book_id is not None and kept.item.book_id == gone.item.book_id,
            gone.language is not None and kept.language == gone.language,
        )

    return max(kept_ids, key=closeness)


async def blocked(session: AsyncSession, item_ids: Iterable[int]) -> dict[int, str]:
    """Folders that cannot go to the trash right now, with the reason in German."""
    ids = list(set(item_ids))
    found = await busy_items(session, ids)
    if not ids:
        return found
    rows = await session.execute(
        select(Wish.replaces_item_id, Wish.id).where(
            Wish.replaces_item_id.in_(ids), Wish.status.in_(OPEN_STATUSES)
        )
    )
    for item_id, wish_id in rows:
        if item_id is not None:
            found.setdefault(
                item_id, f"Wunsch {wish_id} sucht ein besseres Release für diesen Ordner"
            )
    return found


def suggest(
    group: DuplicateGroup,
    listening: Mapping[str, Listening] | None,
    rules: ScoringRules,
) -> tuple[int, SuggestReason] | None:
    """The folder that speaks for itself, with the reason. ``None``: nothing stands out.

    ``listening``: who listened, by Audiobookshelf item; ``None`` when that is not known.
    """
    if DuplicateReason.OTHER_LANGUAGE in group.reasons:
        return None
    if listening is not None:
        heard = [
            member
            for member in group.members
            if member.item.abs_item_id
            and (found := listening.get(member.item.abs_item_id)) is not None
            and found.seconds > 0
        ]
        if len(heard) == 1:
            return heard[0].item.id, SuggestReason.LISTENED
        if heard:
            return None
    for member in group.members:
        others = [other for other in group.members if other is not member]
        if all(is_better(member.quality, other.quality, rules) for other in others):
            return member.item.id, SuggestReason.QUALITY
    return None


__all__ = [
    "NOTE",
    "TRASH_REASON",
    "DuplicateGroup",
    "DuplicateMember",
    "DuplicateReason",
    "Listening",
    "SuggestReason",
    "blocked",
    "find_duplicates",
    "group_of",
    "keep_all",
    "kept_with",
    "show_again",
    "stays_instead",
    "suggest",
]
