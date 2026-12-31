"""Check the whole library against the name templates and keep the result (UP-24, AP-240..242).

``check_library`` builds what AudioARR knows about every present book folder, lets
``layout.check_layout`` work out where each one belongs, and stores the result in
``library_checks``. It runs at the end of every reading of the library (``library.sync``) and
when a person asks for it. Database only: the folders were read by the scan before.

What a book is, in this order:

1. the catalog, if the folder is linked to a book (by ASIN, by series and volume, by hand);
2. its ``metadata.json``;
3. what Audiobookshelf shows for it.

Without any of these only the folder names are known, and the book counts as unidentified:
the folder names are what is checked, so they cannot be the measure.

When the other sources say something else about the series, the volume number or the
language than the one the path is built from, the check notes ``sources_disagree``. Such a
book is never moved without a person looking at it. Different authors only count when the
book would change its author folder: "Die drei ???" has another author per episode. Author
entries such as "N.N." name nobody and are left out.

When the first source knows no series but a later one does (Audible lists some prequels
without), the series and volume of that later source are used. A series without a volume
number counts as well: the book goes into that series folder unnumbered, never surely
(``position_missing``). When none does, ``check_layout`` keeps the series of a numbered
volume folder in a series folder.

The catalog does not always win:

- When metadata.json or Audiobookshelf name the series folder the book lies in (and its
  number), but the catalog another series or number ("The Witcher Prequel" for "The Witcher"),
  the book stays: Audiobookshelf shows what metadata.json says, so a move would only part
  folder and display (``catalog_series_differs``). A series without a volume number is how
  Audible groups collections and companion books ("Arcanum Unbounded" in "The Mistborn Saga"):
  it never pulls a book out of the series folder that metadata.json or Audiobookshelf name,
  even when the other of the two repeats it.
- When the catalog book does not fit the folder at all (another title, or another author
  together with another series or language), the link is taken for wrong: metadata.json and
  Audiobookshelf decide, and a person should link the folder anew (``catalog_mismatch``).

For a book no source knows a volume number for, the language model decides once it has
looked at the folder (``core/ai/library_check``, kept on the row as ``detected["ai_series"]``):
the series it names with the number it knows, or no series. From there the templates apply as
for every book, so the same kind of book always ends up the same way (``ai_series``). Not
against a numbered volume folder in a folder of another series: there the folder names decide.
And a book without a series stays in the folder metadata.json or Audiobookshelf name as its
series (a folder a person groups books in, "Collections"): only a series the model names
takes it out of there.

And the sources together may be wrong: metadata.json is what Audiobookshelf wrote after a
match, and the link to the catalog often follows the ASIN in it. When the book folder names
another book than the one the path is built from (no word of the titles in common), a move is
never sure (``folder_other_book``). A link made by hand is a person's decision and stays.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import clean_position
from audioarr.core.importer.naming import (
    clean_series_name,
    is_placeholder_person,
    name_key,
    normalize_position,
    same_person,
    series_key,
    split_people,
    strip_narrator,
    title_words,
    titles_match,
    without_language_suffix,
)
from audioarr.core.library.layout import (
    CheckStatus,
    Identity,
    IdentitySource,
    LayoutCheck,
    LayoutCode,
    LayoutFinding,
    ShelfEntry,
    check_layout,
)
from audioarr.core.library.scanner import FolderInfo, ends_in_file_extension, parse_folder_names
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language, known_day
from audioarr.db.models import Book, BookAuthor, LibraryCheck, LibraryItem, SeriesBook

AI_SERIES = "ai_series"
"""Key in ``LibraryItem.detected``: the series the language model decided on, as
``{"series": name or None, "position": number or None, "book_id": the linked book}``."""

NEW_FOR = timedelta(days=7)
"""A folder AudioARR did not create counts as new for this long after it was first found."""

SOURCE_LABEL = {
    IdentitySource.CATALOG: "Katalog",
    IdentitySource.METADATA: "metadata.json",
    IdentitySource.AUDIOBOOKSHELF: "Audiobookshelf",
}


@dataclass
class ReviewSummary:
    checked: int = 0
    ok: int = 0
    misplaced: int = 0
    sure: int = 0
    """Of the misplaced books, those that can be moved without doubt."""
    review: int = 0
    unidentified: int = 0
    ignored: int = 0
    new: int = 0
    """Folders found in the last seven days that AudioARR did not create."""
    by_code: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "checked": self.checked,
            "ok": self.ok,
            "misplaced": self.misplaced,
            "sure": self.sure,
            "review": self.review,
            "unidentified": self.unidentified,
            "ignored": self.ignored,
            "new": self.new,
            "by_code": dict(sorted(self.by_code.items())),
        }


def is_new(item: LibraryItem, now: datetime) -> bool:
    return not item.managed and item.created_at is not None and now - item.created_at <= NEW_FOR


def ignored_key(check: LibraryCheck | LayoutCheck) -> str:
    """What a person agreed to leave as it is: the proposal and its reasons."""
    if isinstance(check, LayoutCheck):
        codes = [code.value for code in check.codes]
    else:
        codes = [str(finding.get("code")) for finding in check.findings or []]
    return f"{check.expected_path or ''}|{','.join(sorted(set(codes)))}"


async def check_library(
    session: AsyncSession, settings: LibrarySettings, *, now: datetime
) -> ReviewSummary:
    """Check every present book folder and store the result. Flushes, does not commit."""
    items = list(
        await session.scalars(
            select(LibraryItem)
            .where(LibraryItem.is_missing.is_(False))
            .options(
                selectinload(LibraryItem.book)
                .selectinload(Book.author_links)
                .selectinload(BookAuthor.author),
                selectinload(LibraryItem.book)
                .selectinload(Book.series_links)
                .selectinload(SeriesBook.series),
                selectinload(LibraryItem.book).selectinload(Book.editions),
                selectinload(LibraryItem.edition),
            )
            .order_by(LibraryItem.id)
        )
    )
    entries = [shelf_entry(item) for item in items]
    checks = check_layout(entries, settings)
    stored = {row.library_item_id: row for row in await session.scalars(select(LibraryCheck))}
    identities = {entry.item_id: entry.identity for entry in entries}

    summary = ReviewSummary()
    for item in items:
        check = checks[item.id]
        row = stored.pop(item.id, None)
        if row is None:
            row = LibraryCheck(library_item_id=item.id, ignored=False, approved=False)
            session.add(row)
        row.status = check.status.value
        row.sure = check.sure
        row.expected_path = check.expected_path
        row.findings = [{"code": f.code.value, "detail": f.detail} for f in check.findings]
        row.identity = identity_facts(identities[item.id])
        row.checked_at = now
        if row.ignored and row.ignored_key != ignored_key(check):
            # The proposal changed since a person left the book as it is: show it again.
            row.ignored = False
            row.ignored_key = None
            row.ignored_by = None
            row.ignored_at = None
        if row.approved and row.approved_key != ignored_key(check):
            # Approved was another move than the one proposed now: ask again.
            row.approved = False
            row.approved_key = None
            row.approved_by = None
            row.approved_at = None
        _count(summary, row, item, now)

    # Rows of folders that vanished.
    if stored:
        await session.execute(
            delete(LibraryCheck).where(LibraryCheck.library_item_id.in_(list(stored)))
        )
    await session.flush()
    return summary


def _count(summary: ReviewSummary, row: LibraryCheck, item: LibraryItem, now: datetime) -> None:
    summary.checked += 1
    if is_new(item, now):
        summary.new += 1
    if row.ignored:
        summary.ignored += 1
        return
    status = CheckStatus(row.status)
    if status is CheckStatus.OK:
        summary.ok += 1
    elif status is CheckStatus.MISPLACED:
        summary.misplaced += 1
        summary.sure += row.sure
    elif status is CheckStatus.REVIEW:
        summary.review += 1
    else:
        summary.unidentified += 1
    for finding in row.findings:
        code = str(finding.get("code"))
        summary.by_code[code] = summary.by_code.get(code, 0) + 1


async def summarize(
    session: AsyncSession, *, now: datetime
) -> tuple[ReviewSummary, datetime | None]:
    """Counts of the stored check and when it ran, without checking again."""
    summary = ReviewSummary()
    last: datetime | None = None
    rows = await session.execute(
        select(LibraryCheck, LibraryItem).join(
            LibraryItem, LibraryItem.id == LibraryCheck.library_item_id
        )
    )
    for row, item in rows:
        _count(summary, row, item, now)
        if last is None or row.checked_at > last:
            last = row.checked_at
    return summary, last


# --- what a book is -----------------------------------------------------------------------


def shelf_entry(item: LibraryItem) -> ShelfEntry:
    """What the check needs to know about a row: path, identity, notes."""
    parts = tuple(item.path.split("/"))
    folder = parse_folder_names(parts[-3:]) if parts and all(parts) else None
    shelf = _shelf_sources(item, parts)
    sources: list[Identity] = list(shelf)
    notes: list[LayoutFinding] = []
    book_id = item.book_id
    # The source the series of the identity comes from, when it is not the first one.
    series_from: IdentitySource | None = None
    if item.book is not None:
        catalog = _from_catalog(item, item.book, _named_series(shelf, folder, parts))
        own_authors = _real_authors(catalog.authors, catalog.series)
        by_hand = bool((item.detected or {}).get("linked_by_hand"))
        mismatch = (
            None
            if by_hand
            else _catalog_mismatch(replace(catalog, authors=own_authors), shelf, folder, parts)
        )
        if mismatch:
            notes.append(LayoutFinding(LayoutCode.CATALOG_MISMATCH, mismatch))
            # A wrong link is no proof that two folders hold the same book.
            # Without metadata.json and Audiobookshelf only the folder names are left: the
            # book counts as unidentified.
            book_id = None
        else:
            authors = own_authors or next((s.authors for s in shelf if s.authors), ())
            catalog = replace(catalog, authors=authors or catalog.authors)
            catalog, differs, renumbered = _keep_shelf_series(catalog, shelf, folder, parts)
            if differs is not None:
                notes.append(differs)
                series_from = _source_of_series(catalog.series, shelf)
            if renumbered:
                book_id = None
            sources = [catalog, *shelf]
    identity = sources[0] if sources else None
    if identity is not None and not identity.series:
        identity = _series_from_others(identity, sources[1:], folder, parts)
        series_from = _source_of_series(identity.series, sources[1:])
    disagree: tuple[LayoutFinding, ...] = ()
    author_doubt = ""
    if identity is not None:
        decided = _ai_series(item, identity, shelf, folder, parts)
        # Which series the sources name is no longer the question once the model decided.
        disagree, author_doubt = _disagreements(
            identity, sources[1:], folder, parts, series_from, series=decided is None
        )
        named = _folder_names_another_book(identity, folder, parts)
        if named and not (item.detected or {}).get("linked_by_hand"):
            notes.append(LayoutFinding(LayoutCode.FOLDER_OTHER_BOOK, named))
        if decided is not None:
            if series_key(decided[0].series or "") != series_key(identity.series or ""):
                # "The book stays in its series folder" is no longer what happens.
                notes = [n for n in notes if n.code is not LayoutCode.CATALOG_SERIES_DIFFERS]
            identity = decided[0]
            notes.append(decided[1])
    return ShelfEntry(
        item_id=item.id,
        rel_path=item.path,
        identity=identity,
        book_id=book_id,
        notes=(*notes, *disagree),
        author_doubt=author_doubt,
    )


def _shelf_sources(item: LibraryItem, parts: tuple[str, ...]) -> list[Identity]:
    """What metadata.json and Audiobookshelf say about the book, metadata.json first."""
    sources: list[Identity] = []
    detected = item.detected or {}
    language = _language(detected, item)
    if detected.get("metadata_file") and detected.get("title"):
        sources.append(_from_facts(IdentitySource.METADATA, detected, language, parts))
    server = detected.get("server") or {}
    if server.get("title"):
        sources.append(_from_facts(IdentitySource.AUDIOBOOKSHELF, server, language, parts))
    return sources


def _series_from_others(
    identity: Identity,
    others: Sequence[Identity],
    folder: FolderInfo | None,
    parts: tuple[str, ...],
) -> Identity:
    """The series of the next source that names one, when the first source has none.

    Audible lists some volumes without their series (prequels, novellas, older releases);
    ``metadata.json`` or Audiobookshelf still know it, so the book stays in its series folder.
    A source with a volume number comes first. One without a number counts as well ("Secret
    Projects" has none): Audiobookshelf shows the book in that series, so it belongs into
    that series folder, unnumbered. Not for a numbered volume folder in a series folder:
    there ``check_layout`` keeps the series and number of the folder names.
    """
    for other in others:
        if other.series and other.position:
            return replace(identity, series=other.series, position=other.position)
    numbered = folder is not None and len(parts) >= 3 and bool(folder.series and folder.sequence)
    if not numbered:
        for other in others:
            if other.series:
                return replace(identity, series=other.series, position=None)
    return identity


def _source_of_series(series: str | None, sources: Sequence[Identity]) -> IdentitySource | None:
    """The first of ``sources`` that names ``series``."""
    if not series:
        return None
    key = series_key(series)
    return next(
        (source.source for source in sources if source.series and series_key(source.series) == key),
        None,
    )


def set_ai_series(item: LibraryItem, series: str | None, position: str | None) -> bool:
    """Keep the decision of the language model on the row. ``True`` when it changed."""
    name = " ".join((series or "").split())
    name = without_language_suffix(clean_series_name(name)) if name else ""
    note = {
        "series": name or None,
        "position": clean_position(position) if name else None,
        "book_id": item.book_id,
    }
    detected = item.detected or {}
    if detected.get(AI_SERIES) == note:
        return False
    item.detected = {**detected, AI_SERIES: note}
    return True


def clear_ai_series(item: LibraryItem) -> bool:
    """Forget the decision, e.g. when the model no longer takes the link for right."""
    detected = item.detected or {}
    if AI_SERIES not in detected:
        return False
    item.detected = {key: value for key, value in detected.items() if key != AI_SERIES}
    return True


async def undecided_in_series_folders(session: AsyncSession) -> list[LibraryItem]:
    """Linked books that lie in order in a series folder, without a volume number, and that
    the language model has not decided the series of: a folder that only groups books
    ("Collections") holds such books, and the rules leave them there. By path.

    Books with a proposal are not among them; those are the cards of the swipe deck.
    """
    rows = await session.execute(
        select(LibraryItem, LibraryCheck.identity)
        .join(LibraryCheck, LibraryCheck.library_item_id == LibraryItem.id)
        .where(
            LibraryItem.is_missing.is_(False),
            LibraryItem.book_id.is_not(None),
            LibraryItem.path.like("%/%/%"),
            LibraryCheck.status == CheckStatus.OK.value,
            LibraryCheck.ignored.is_(False),
        )
        .order_by(LibraryItem.path, LibraryItem.id)
    )
    found: list[LibraryItem] = []
    for item, identity in rows:
        note = (item.detected or {}).get(AI_SERIES)
        if isinstance(note, dict) and note.get("book_id") == item.book_id:
            continue
        parts = tuple(item.path.split("/"))
        if (identity or {}).get("position") or parse_folder_names(parts[-3:]).sequence:
            continue
        found.append(item)
    return found


def _ai_series(
    item: LibraryItem,
    identity: Identity,
    shelf: Sequence[Identity],
    folder: FolderInfo | None,
    parts: tuple[str, ...],
) -> tuple[Identity, LayoutFinding] | None:
    """The identity with the series the language model decided on, and the note for it.

    Only for a book no source knows a volume number for, and only while the folder is linked
    to the book the model looked at; ``None`` otherwise. What rests on the model is never
    sure.
    """
    note = (item.detected or {}).get(AI_SERIES)
    if not isinstance(note, dict) or item.book_id is None or note.get("book_id") != item.book_id:
        return None
    links = item.book.series_links if item.book is not None else []
    numbers = [identity.position, *(s.position for s in shelf), *(link.position for link in links)]
    if any(numbers):
        return None
    name = str(note.get("series") or "").strip()
    # The number of a numbered volume folder in a series folder.
    numbered = folder.sequence if folder is not None and len(parts) >= 3 and folder.series else None
    if numbered and folder is not None and series_key(name) != series_key(folder.series or ""):
        # In the folder of another series, or the model names none: the folder names decide.
        return None
    if not name:
        if _in_the_folder_the_shelf_names(identity, shelf, folder, parts):
            # No series of its own, but a person filed it in a folder that groups books
            # ("Collections") and metadata.json or Audiobookshelf show that folder as its
            # series: it stays, so that folder and display keep saying the same.
            kept = replace(identity, sure=False)
            return kept, LayoutFinding(LayoutCode.AI_SERIES, "keine Serie, bleibt im Sammelordner")
        without = replace(identity, series=None, position=None, sure=False)
        return without, LayoutFinding(LayoutCode.AI_SERIES, "keine Serie")
    known = _known_series(name, item, shelf)
    position = clean_position(str(note.get("position") or "")) or numbered
    detail = f"{known} #{position}" if position else known
    decided = replace(identity, series=known, position=position, sure=False)
    return decided, LayoutFinding(LayoutCode.AI_SERIES, detail)


def _in_the_folder_the_shelf_names(
    identity: Identity,
    shelf: Sequence[Identity],
    folder: FolderInfo | None,
    parts: tuple[str, ...],
) -> bool:
    """The book lies in a series folder, and metadata.json or Audiobookshelf name that folder
    as its series (which is then the series of the identity as well)."""
    if folder is None or len(parts) < 3 or not folder.series or not identity.series:
        return False
    key = series_key(folder.series)
    return series_key(identity.series) == key and any(
        source.series and series_key(source.series) == key for source in shelf
    )


def _known_series(name: str, item: LibraryItem, shelf: Sequence[Identity]) -> str:
    """``name`` as the catalog or the shelf spell that series."""
    key = series_key(name)
    for link in item.book.series_links if item.book is not None else []:
        if series_key(link.series.name) == key:
            return link.series.name
    for source in shelf:
        if source.series and series_key(source.series) == key:
            return source.series
    return name


def _named_series(
    shelf: Sequence[Identity], folder: FolderInfo | None, parts: tuple[str, ...]
) -> list[str]:
    """Series the folder and the other sources name, to pick the catalog's series link."""
    names = [folder.series] if folder is not None and folder.series and len(parts) >= 3 else []
    return names + [source.series for source in shelf if source.series]


def _from_catalog(item: LibraryItem, book: Book, named: Sequence[str] = ()) -> Identity:
    links = book.series_links
    primary = next((link for link in links if link.is_primary), links[0] if links else None)
    # A book in several series ("Discworld", "Discworld - Witches"): the one the folder and
    # metadata.json name, else the primary one.
    chosen = next(
        (
            link
            for name in named
            for link in links
            if series_key(link.series.name) == series_key(name)
        ),
        primary,
    )
    edition = item.edition or (book.editions[0] if book.editions else None)
    released = known_day(book.release_date) or known_day(edition.release_date if edition else None)
    detected = item.detected or {}
    return Identity(
        source=IdentitySource.CATALOG,
        title=book.title,
        authors=tuple(link.author.name for link in book.author_links),
        series=chosen.series.name if chosen else None,
        position=chosen.position if chosen else None,
        subtitle=book.subtitle,
        language=book.language,
        year=str(released.year) if released else None,
        narrator=edition.narrators[0] if edition and edition.narrators else None,
        asin=edition.asin if edition else None,
        # A link through an ASIN found by search instead of the folder's own (wrong) one, or
        # made by the automatic matching, is not certain.
        sure=(
            item.edition_id is not None
            and not detected.get("asin_replaced")
            and not detected.get("auto_linked")
        )
        or bool(detected.get("linked_by_hand")),
    )


def _from_facts(
    source: IdentitySource,
    facts: dict[str, Any],
    language: Language | None,
    parts: tuple[str, ...] = (),
) -> Identity:
    series = next(
        (
            entry
            for entry in facts.get("series") or []
            if isinstance(entry, dict) and entry.get("name")
        ),
        None,
    )
    name = str(series["name"]) if series else None
    if name and ends_in_file_extension(without_language_suffix(name)):
        # The name of a file Audiobookshelf read from a folder ("... Novel.MP"), no series.
        name, series = None, None
    if name:
        # Audiobookshelf takes the series of a book without metadata.json from the folder
        # name and writes it into metadata.json like that: "Das Rad der Zeit (DE)".
        info = parse_folder_names(("author", name, "book"))
        language = language or info.language
        name = without_language_suffix(name)
    narrators = facts.get("narrators") or []
    authors = _real_authors(tuple(str(n) for n in facts.get("authors") or [] if n), name)
    if not authors and len(parts) >= 2 and not is_placeholder_person(parts[0]):
        authors = (parts[0],)
    return Identity(
        source=source,
        title=strip_narrator(str(facts.get("title") or "")),
        authors=authors,
        series=name,
        position=str(series["sequence"]) if series and series.get("sequence") else None,
        language=language,
        narrator=str(narrators[0]) if narrators else None,
        asin=str(facts["asin"]) if facts.get("asin") else None,
    )


def _real_authors(authors: Sequence[str], series: str | None) -> tuple[str, ...]:
    """Authors without "N.N." and without the series' name ("Warrior Cats" by "Warrior Cats")."""
    return tuple(
        author
        for author in authors
        if not is_placeholder_person(author)
        and not (series and series_key(author) == series_key(series))
    )


def _language(detected: dict[str, Any], item: LibraryItem) -> Language | None:
    value = detected.get("language")
    if value:
        try:
            return Language(value)
        except ValueError:
            return None
    return item.language


# --- when the catalog does not decide ------------------------------------------------------


def _keep_shelf_series(
    catalog: Identity,
    shelf: Sequence[Identity],
    folder: FolderInfo | None,
    parts: tuple[str, ...],
) -> tuple[Identity, LayoutFinding | None, bool]:
    """The series and number of metadata.json and Audiobookshelf, if the book lies in a folder
    of that series under that number, and the catalog says something else.

    metadata.json and Audiobookshelf have to agree. Unless nobody who says otherwise knows a
    volume number: then one of the two naming the folder is enough. A series with a number is
    a fact about the book. One without is often only how Audible groups a collection or a
    companion book, and Audiobookshelf repeats it after a match; that does not outweigh the
    folder a person put the book into.

    Returns the identity, the note for the check and whether only the number differs (then
    the link may be to another volume of the series and counts for no duplicate).
    """
    if folder is None or len(parts) < 3 or not folder.series:
        return catalog, None, False
    key = series_key(folder.series)
    named = [source for source in shelf if source.series]
    here = [source for source in named if series_key(source.series or "") == key]
    elsewhere = [source for source in named if series_key(source.series or "") != key]
    if not here:
        return catalog, None, False
    if elsewhere and (catalog.position or any(source.position for source in elsewhere)):
        return catalog, None, False
    name = here[0].series or ""
    position = here[0].position or folder.sequence
    if (
        folder.sequence
        and position
        and normalize_position(folder.sequence) != normalize_position(position)
    ):
        return catalog, None, False
    same_series = bool(catalog.series) and series_key(catalog.series or "") == series_key(name)
    if same_series and (
        not position or normalize_position(catalog.position) == normalize_position(position)
    ):
        return catalog, None, False
    said = (
        f"{catalog.series} #{catalog.position}" if catalog.position else catalog.series
    ) or "keine"
    kept = replace(catalog, series=name, position=position)
    return kept, LayoutFinding(LayoutCode.CATALOG_SERIES_DIFFERS, said), same_series


def _catalog_mismatch(
    catalog: Identity,
    shelf: Sequence[Identity],
    folder: FolderInfo | None,
    parts: tuple[str, ...],
) -> str | None:
    """A description of the catalog book if it does not fit the folder, else ``None``.

    Not the same book: no word of the title in common with metadata.json, Audiobookshelf and
    the folder name; or another title together with another author, series or language; or
    another author together with another series. The same series and volume number make
    a book the same despite another title, unless no word of it fits.
    """
    titles = [source.title for source in shelf if source.title]
    if folder is not None and folder.title:
        titles.append(folder.title)
    if not titles or not catalog.title:
        return None
    series = [(source.series, source.position) for source in shelf if source.series]
    if folder is not None and folder.series and len(parts) >= 3:
        series.append((folder.series, folder.sequence))
    same_volume = bool(catalog.series and catalog.position) and any(
        series_key(name or "") == series_key(catalog.series or "")
        and normalize_position(position) == normalize_position(catalog.position)
        for name, position in series
    )

    words = title_words(catalog.title, catalog.series)
    others = [found for title in titles if (found := title_words(title, catalog.series))]
    far = bool(words) and bool(others) and all(not words & other for other in others)
    other_title = not any(titles_match(title, catalog.title, catalog.series) for title in titles)

    people = [author for source in shelf for author in source.authors]
    if not people and folder is not None and folder.author:
        people = split_people(folder.author)
    other_author = (
        bool(catalog.authors) and bool(people) and not _common_person(catalog.authors, people)
    )
    other_series = (
        bool(catalog.series)
        and bool(series)
        and all(series_key(name or "") != series_key(catalog.series or "") for name, _ in series)
    )
    language = folder.language if folder is not None and folder.language else None
    language = language or next((source.language for source in shelf if source.language), None)
    other_language = bool(catalog.language and language and catalog.language is not language)

    if not (
        far
        or (other_title and not same_volume and (other_author or other_series or other_language))
        or (other_author and other_series)
    ):
        return None
    described = f"{catalog.authors[0]}: {catalog.title}" if catalog.authors else catalog.title
    if catalog.series:
        number = f" #{catalog.position}" if catalog.position else ""
        described += f" ({catalog.series}{number})"
    return described


_NO_TITLE_WORDS = frozenset(
    name_key(word)
    for word in (
        *("band", "teil", "buch", "folge", "hörbuch", "hörspiel", "ungekürzt", "gekürzt"),
        *("book", "volume", "vol", "part", "episode", "audiobook", "unabridged", "abridged"),
        *("cd", "mp3", "m4b"),
    )
)


def _folder_names_another_book(
    identity: Identity, folder: FolderInfo | None, parts: tuple[str, ...]
) -> str | None:
    """The title of the book folder, if it has no word in common with the title the path is
    built from, else ``None``.

    The link to the catalog often comes from the ASIN in metadata.json, and metadata.json is
    what Audiobookshelf wrote after a match: when that match was wrong, catalog, metadata.json
    and Audiobookshelf agree on the wrong book, and only the folder name still says what the
    folder holds ("Erin Hunter/The Place of No Stars" linked to "Warrior of Earth & Soul").
    A folder that names the same series and volume number is the same book whatever its title.
    """
    if folder is None or not folder.title or not identity.title:
        return None
    if (
        len(parts) >= 3
        and identity.series
        and identity.position
        and folder.series
        and series_key(folder.series) == series_key(identity.series)
        and normalize_position(folder.sequence) == normalize_position(identity.position)
    ):
        return None
    series = identity.series or (folder.series if len(parts) >= 3 else None)
    mine = title_words(identity.title, series)
    # "Band 3" or "Hörbuch" names no book at all.
    theirs = title_words(folder.title, series) - _NO_TITLE_WORDS
    if not mine or not theirs or mine & theirs:
        return None
    return folder.title


def _common_person(one: Sequence[str], other: Sequence[str]) -> bool:
    return any(same_person(left, right) for left in one for right in other)


def _disagreements(
    identity: Identity,
    others: Sequence[Identity],
    folder: FolderInfo | None = None,
    parts: tuple[str, ...] = (),
    series_from: IdentitySource | None = None,
    *,
    series: bool = True,
) -> tuple[tuple[LayoutFinding, ...], str]:
    """Where the other sources contradict the one the path is built from.

    ``series_from``: the source the series and number were taken from, when that is not the
    one the identity is from. ``series=False`` leaves series and number out: the language
    model decided them. Returns the findings and, apart, a contradiction of the authors.
    """
    details: list[str] = []
    authors: list[str] = []
    for other in others:
        for what, mine, theirs in _contradictions(identity, other):
            if not series and what in ("Serie", "Band"):
                continue
            said_by = series_from if series_from and what in ("Serie", "Band") else identity.source
            line = (
                f"{what}: {SOURCE_LABEL[said_by]} „{mine}“, {SOURCE_LABEL[other.source]} „{theirs}“"
            )
            (authors if what == "Autor" else details).append(line)
    # The language suffix of the folder ("(EN)") is what the person decided.
    if (
        folder is not None
        and folder.language
        and len(parts) >= 3
        and identity.language
        and identity.language is not folder.language
        and not any(other.language is folder.language for other in others)
    ):
        details.append(
            f"Sprache: {SOURCE_LABEL[identity.source]} „{identity.language.value}“, "
            f"Ordner „{folder.language.value}“"
        )
    findings = (LayoutFinding(LayoutCode.SOURCES_DISAGREE, "; ".join(details)),) if details else ()
    return findings, "; ".join(authors)


def _contradictions(mine: Identity, theirs: Identity) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    if mine.authors and theirs.authors and not _common_person(mine.authors, theirs.authors):
        found.append(("Autor", mine.authors[0], theirs.authors[0]))
    if mine.series and theirs.series:
        if series_key(mine.series) != series_key(theirs.series):
            found.append(("Serie", mine.series, theirs.series))
        elif (
            mine.position
            and theirs.position
            and normalize_position(mine.position) != normalize_position(theirs.position)
        ):
            found.append(("Band", mine.position, theirs.position))
    elif mine.series and not theirs.series and theirs.source is not IdentitySource.AUDIOBOOKSHELF:
        # Audiobookshelf may simply not have the series yet; metadata.json without it is worth
        # a look, because Audiobookshelf shows what metadata.json says.
        found.append(("Serie", mine.series, "keine"))
    if mine.language and theirs.language and mine.language is not theirs.language:
        found.append(("Sprache", mine.language.value, theirs.language.value))
    return found


def identity_facts(identity: Identity | None) -> dict[str, Any]:
    if identity is None:
        return {}
    return {
        "source": identity.source.value,
        "title": identity.title,
        "authors": list(identity.authors),
        "series": identity.series,
        "position": identity.position,
        "language": identity.language.value if identity.language else None,
        "asin": identity.asin,
        "sure": identity.sure,
    }


__all__ = [
    "NEW_FOR",
    "ReviewSummary",
    "check_library",
    "clear_ai_series",
    "identity_facts",
    "ignored_key",
    "is_new",
    "set_ai_series",
    "shelf_entry",
    "summarize",
    "undecided_in_series_folders",
]
