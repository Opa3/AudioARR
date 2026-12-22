"""Where a book of the library belongs by the name templates, and why it is not there (UP-24).

``check_layout`` takes a description of every book folder (``ShelfEntry``: its path and what
AudioARR knows about the book) and the library settings, and returns per folder the path the
templates give (``expected_path``) together with the reasons it differs (``LayoutFinding``).

Pure functions, no database and no disk. Nothing here changes the library; moving books is
UP-25 and starts from what this module says.

How the expected path is built, level by level of the template:

- **Author**: for a volume of a series, the author folder that already holds its series
  folder: the book's own one, else one of an author of the book, else the only one there is
  ("Die drei ???" has another author per episode, the series stays in one place). Otherwise
  an existing author folder that names the same person ("Jordan, Robert" is Robert Jordan),
  the book's own folder first. Only if none fits, the template's name.
- **Series**: an existing series folder is used if it names the same series
  (``naming.series_key``: spelling, a leading article, "&"/"and", Audible's edition marks)
  and has the language suffix of the template. A folder "Das Rad der Zeit" without "(DE)"
  therefore does not fit the default template; that is reported as ``language_suffix``.
- **Book**: the template's name with the volume number padded like the other volumes of the
  series folder. The book's own folder name is kept if it names the same volume and title
  (``naming.titles_match``: additions in brackets, the series in front of the title and a
  subtitle do not matter); only the form of its number is adapted. A narrator in curly
  braces ("{Jim Dale}"), which Audiobookshelf reads, always stays. An ASIN in the name
  ("[B0EXAMPLE1]") does not, unless the template has ``{asin}``.

Spelling alone never makes a book misplaced, so a check of a library sorted by AudioARR finds
nothing.

A source without a series is not proof that a book has none: Audible lists some volumes
without their series (prequels, novellas, other releases). A book that lies numbered in a
series folder ("Die Sturmlicht-Chroniken/02 - Der Pfad der Winde") therefore keeps the series
and volume number of its folder names (``catalog_without_series``), and a move that rests on
them is never sure. A book that lies unnumbered in what looks like a series folder is reported
as ``not_in_series``, but that alone never makes a move sure either. A book that lies
unnumbered in the series folder its sources name stays there without a number.

A series without a volume number is still a series ("Secret Projects" has none in
``metadata.json``): the book goes into the series folder with a book folder without a number
(``position_missing``), and that move is never sure.

For a book without a volume number the sources are weak evidence of its series: Audible files
collections and companion books under a series, and people group such books in folders of
their own. Once the language model has looked at the folder, its decision stands in for them
(``ai_series``, set by ``review.shelf_entry``): the series it names, or none, and from there
the same templates as for every other book.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum

from audioarr.core.importer.naming import (
    clean_series_name,
    clean_title,
    format_position,
    is_safe_name,
    name_key,
    normalize_position,
    position_width,
    render,
    same_person,
    sanitize,
    series_key,
    split_people,
    titles_match,
    uses,
    without_asin,
    without_language_suffix,
)
from audioarr.core.library.scanner import FolderInfo, parse_folder_names
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language
from audioarr.integrations.library.base import normalize_rel_path


class IdentitySource(StrEnum):
    CATALOG = "catalog"
    """The folder is linked to a book of the catalog (Audible)."""
    METADATA = "metadata"
    """From the folder's metadata.json."""
    AUDIOBOOKSHELF = "audiobookshelf"
    """From what Audiobookshelf shows for the folder."""


class CheckStatus(StrEnum):
    OK = "ok"
    """The book lies where the templates put it."""
    MISPLACED = "misplaced"
    """The book belongs elsewhere: ``expected_path``."""
    REVIEW = "review"
    """Something needs a person: no expected path can be built, or the sources disagree."""
    UNIDENTIFIED = "unidentified"
    """Nothing but folder names is known about the book."""


class LayoutCode(StrEnum):
    NO_AUTHOR_FOLDER = "no_author_folder"
    """The book folder lies directly in the library folder."""
    TOO_DEEP = "too_deep"
    """The book folder lies deeper than the template."""
    MISSING_SERIES_FOLDER = "missing_series_folder"
    """A volume of a series lies directly in its author folder."""
    NOT_IN_SERIES = "not_in_series"
    """A book without series lies in what looks like a series folder, without a volume number.
    The sources may only lack the series, so the move out is never sure."""
    CATALOG_WITHOUT_SERIES = "catalog_without_series"
    """No source names a series, but the folder is a numbered volume in a series folder: the
    series and volume number of the folder names are kept (detail: the series folder). Audible
    lists some prequels and novellas without series. A move then is never sure."""
    AUTHOR_FOLDER = "author_folder"
    """The book lies in the folder of another author."""
    SERIES_FOLDER = "series_folder"
    """The series folder has another name."""
    LANGUAGE_SUFFIX = "language_suffix"
    """The series folder lacks the language suffix ("(DE)") or has another one."""
    BOOK_FOLDER = "book_folder"
    """The book folder has another name (title, number format)."""
    POSITION_DIFFERS = "position_differs"
    """The volume number in the folder name is not the one AudioARR knows."""
    POSITION_MISSING = "position_missing"
    """The book is a volume of a series, but its number is unknown (detail: the series). It
    belongs into the series folder, with a book folder without a number; never sure."""
    LANGUAGE_UNKNOWN = "language_unknown"
    """The template needs the language, but it is unknown."""
    AUTHOR_UNKNOWN = "author_unknown"
    """The template needs the author, but it is unknown."""
    INVALID_NAME = "invalid_name"
    """The template gives no usable folder name."""
    TARGET_TAKEN = "target_taken"
    """Another book lies at the expected path, or is expected there as well."""
    DUPLICATE = "duplicate"
    """Another folder holds the same book."""
    SOURCES_DISAGREE = "sources_disagree"
    """Catalog, metadata.json and Audiobookshelf say different things about the book."""
    CATALOG_SERIES_DIFFERS = "catalog_series_differs"
    """The catalog names another series or volume number, but metadata.json or
    Audiobookshelf name the series folder the book lies in: the book stays there, because
    Audiobookshelf shows what metadata.json says (detail: what the catalog says)."""
    CATALOG_MISMATCH = "catalog_mismatch"
    """The catalog book the folder is linked to does not fit it (title, author, series or
    language): the folder is checked by metadata.json and Audiobookshelf instead, and a
    person should link it anew (detail: the catalog book)."""
    FOLDER_OTHER_BOOK = "folder_other_book"
    """The book folder names another book than the one the path is built from: no word of the
    two titles in common (detail: the title of the folder). The link, or the metadata.json
    Audiobookshelf wrote after a wrong match, may be wrong, so a move is never sure."""
    AI_SERIES = "ai_series"
    """No source knows a volume number for the book, and the language model decided which
    series it belongs to, or that it belongs to none (detail: the series, with the number if
    the model named one, or "keine Serie"). A note: a move that rests on it is never sure
    (the identity is not), and a book that lies where the decision puts it is in order."""
    UNIDENTIFIED = "unidentified"
    """Only folder names are known: neither catalog, metadata.json nor Audiobookshelf."""


REVIEW_CODES = frozenset(
    {
        LayoutCode.LANGUAGE_UNKNOWN,
        LayoutCode.AUTHOR_UNKNOWN,
        LayoutCode.INVALID_NAME,
        LayoutCode.TARGET_TAKEN,
    }
)
"""Codes that leave a book without an expected path."""
DOUBT_CODES = frozenset(
    {
        LayoutCode.DUPLICATE,
        LayoutCode.SOURCES_DISAGREE,
        LayoutCode.NOT_IN_SERIES,
        LayoutCode.CATALOG_MISMATCH,
        LayoutCode.POSITION_MISSING,
        LayoutCode.FOLDER_OTHER_BOOK,
    }
)
"""Codes that make a move doubtful without preventing it."""


@dataclass(frozen=True)
class Identity:
    """What the book is: the values the name templates are filled with."""

    source: IdentitySource
    title: str
    authors: tuple[str, ...] = ()
    series: str | None = None
    position: str | None = None
    subtitle: str | None = None
    language: Language | None = None
    year: str | None = None
    narrator: str | None = None
    asin: str | None = None
    sure: bool = False
    """The identity is certain: linked by ASIN or by hand."""

    def values(self) -> dict[str, str]:
        """Template values. Series and title without what Audible adds to them."""
        series = (
            without_language_suffix(clean_series_name(self.series, self.authors))
            if self.series
            else ""
        )
        return {
            "author": self.authors[0] if self.authors else "",
            "series": series,
            "position": "",
            "title": clean_title(self.title, self.series),
            "subtitle": self.subtitle or "",
            "language": self.language.value.upper() if self.language else "",
            "year": self.year or "",
            "narrator": self.narrator or "",
            "asin": self.asin or "",
        }


@dataclass(frozen=True)
class LayoutFinding:
    code: LayoutCode
    detail: str = ""


@dataclass(frozen=True)
class ShelfEntry:
    """One book folder of the library."""

    item_id: int
    rel_path: str
    identity: Identity | None
    """``None``: nothing but the folder names is known."""
    book_id: int | None = None
    notes: tuple[LayoutFinding, ...] = ()
    """Findings from outside the layout, e.g. ``sources_disagree``."""
    author_doubt: str = ""
    """The sources name different authors (detail of ``sources_disagree``). Only a doubt
    when the book would change its author folder."""

    @property
    def parts(self) -> tuple[str, ...]:
        return tuple(self.rel_path.split("/"))


@dataclass
class LayoutCheck:
    item_id: int
    rel_path: str
    status: CheckStatus
    expected_path: str | None
    findings: list[LayoutFinding] = field(default_factory=list)
    sure: bool = False
    """A move to ``expected_path`` rests on a certain identity and nothing speaks against it."""

    @property
    def codes(self) -> list[LayoutCode]:
        return [finding.code for finding in self.findings]


def check_layout(
    entries: Sequence[ShelfEntry], settings: LibrarySettings
) -> dict[int, LayoutCheck]:
    """Expected path and findings for every entry, by ``item_id``."""
    shelf = _Shelf(entries)
    checks = {entry.item_id: _check(entry, shelf, settings) for entry in entries}
    _mark_conflicts(entries, checks)
    _mark_duplicates(entries, checks)
    for check in checks.values():
        _settle(check)
    return checks


# --- one entry ----------------------------------------------------------------------------


class _Shelf:
    """Folder names of the library, to find existing author and series folders."""

    def __init__(self, entries: Iterable[ShelfEntry]) -> None:
        self.children: dict[tuple[str, ...], set[str]] = defaultdict(set)
        """Folder names below a parent, for folders that contain books further down."""
        self.books: dict[tuple[str, ...], list[str]] = defaultdict(list)
        """Book folder names directly below a parent."""
        for entry in entries:
            parts = entry.parts
            for depth in range(len(parts) - 1):
                self.children[parts[:depth]].add(parts[depth])
            self.books[parts[:-1]].append(parts[-1])


def _check(entry: ShelfEntry, shelf: _Shelf, settings: LibrarySettings) -> LayoutCheck:
    check = LayoutCheck(
        item_id=entry.item_id,
        rel_path=entry.rel_path,
        status=CheckStatus.OK,
        expected_path=None,
        findings=list(entry.notes),
    )
    identity = entry.identity
    parts = entry.parts
    if identity is None:
        check.findings.insert(0, LayoutFinding(LayoutCode.UNIDENTIFIED))
        if len(parts) == 1:
            check.findings.append(LayoutFinding(LayoutCode.NO_AUTHOR_FOLDER))
        elif len(parts) > 3:
            check.findings.append(LayoutFinding(LayoutCode.TOO_DEEP))
        return check

    if not identity.series:
        kept = _series_of_folder(parts)
        if kept is not None:
            series, position, folder = kept
            identity = replace(identity, series=series, position=position, sure=False)
            check.findings.append(LayoutFinding(LayoutCode.CATALOG_WITHOUT_SERIES, folder))

    template = (
        settings.series_folder_template if identity.series else settings.standalone_folder_template
    )
    missing = _missing_values(identity, template)
    if missing:
        check.findings[:0] = missing
        return check
    # Unnumbered extras of a series (music, a Christmas special) may stay in its folder.
    unnumbered = (
        bool(identity.series)
        and not identity.position
        and uses(template, "position")
        and not _in_series_folder(parts, identity, template)
    )

    folders = _expected_folders(entry, identity, template, shelf)
    unusable = next((name for name in folders if not is_safe_name(name)), None)
    if unusable is not None:
        check.findings.insert(0, LayoutFinding(LayoutCode.INVALID_NAME, unusable or template))
        return check
    check.expected_path = "/".join(folders)
    check.sure = identity.sure
    other_author = len(parts) > 1 and len(folders) > 1 and folders[0] != parts[0]
    if other_author and "{author}" in template.split("/")[0]:
        if entry.author_doubt:
            check.findings.append(LayoutFinding(LayoutCode.SOURCES_DISAGREE, entry.author_doubt))
        if not _author_fits(folders[0], identity.authors):
            # Into the series folder of another author: a person looks first.
            check.sure = False
    if check.expected_path != entry.rel_path:
        check.findings[:0] = _differences(parts, tuple(folders), identity, template)
    elif identity.series and len(parts) == 3:
        # Same path, but the number in the folder may still be another one (e.g. a template
        # without {position}).
        check.findings[:0] = _position_note(parts, identity)
    if unnumbered:
        check.findings.append(LayoutFinding(LayoutCode.POSITION_MISSING, identity.series or ""))
    return check


def _series_of_folder(parts: tuple[str, ...]) -> tuple[str, str, str] | None:
    """Series, volume number and series folder of a numbered volume folder in a series folder.

    "Brandon Sanderson/Die Sturmlicht-Chroniken/03.5 - Der Splitter der Dämmerung" gives
    ("Die Sturmlicht-Chroniken", "3.5", "Die Sturmlicht-Chroniken").
    """
    if len(parts) < 3:
        return None
    info = parse_folder_names(parts[-3:])
    if not info.series or not info.sequence or not info.series_folder:
        return None
    return info.series, info.sequence, info.series_folder


def _in_series_folder(parts: tuple[str, ...], identity: Identity, template: str) -> bool:
    """The book lies in a folder of its series, at the template's level."""
    levels = template.split("/")
    if not identity.series or len(parts) != len(levels):
        return False
    index = next((i for i, level in enumerate(levels[:-1]) if "{series}" in level), None)
    if index is None:
        return False
    rendered = sanitize(render(levels[index], identity.values()))
    return _series_fits(parts[index], rendered, identity, levels[index])


def _missing_values(identity: Identity, template: str) -> list[LayoutFinding]:
    missing: list[LayoutFinding] = []
    if not identity.authors and uses(template, "author"):
        missing.append(LayoutFinding(LayoutCode.AUTHOR_UNKNOWN))
    if identity.language is None and uses(template, "language"):
        missing.append(LayoutFinding(LayoutCode.LANGUAGE_UNKNOWN))
    return missing


def _expected_folders(
    entry: ShelfEntry, identity: Identity, template: str, shelf: _Shelf
) -> list[str]:
    parts = entry.parts
    values = identity.values()
    levels = template.split("/")
    folders: list[str] = []
    for index, level in enumerate(levels):
        parent = tuple(folders)
        last = index == len(levels) - 1
        # The book's own folder at this level, if it lies below the same parent.
        own = parts[index] if len(parts) > index and parts[:index] == parent else None
        if last:
            folders.append(_book_folder(parts, identity, level, shelf.books.get(parent, [])))
            continue
        rendered = sanitize(render(level, values))
        existing = sorted(shelf.children.get(parent, set()))
        if "{series}" in level:
            fits = [name for name in existing if _series_fits(name, rendered, identity, level)]
            if not fits and own is not None and _same_series_folder(own, identity):
                # Only the suffix or Audible's additions are wrong: keep the person's name.
                plain = without_language_suffix(clean_series_name(own))
                rendered = sanitize(render(level, {**values, "series": plain}))
        elif "{author}" in level:
            following = levels[index + 1] if index + 1 < len(levels) - 1 else ""
            holder = _series_holder(parts, parent, identity, following, shelf)
            if holder is not None:
                folders.append(holder)
                continue
            fits = [name for name in existing if _author_fits(name, identity.authors)]
        else:
            fits = [name for name in existing if name_key(name) == name_key(rendered)]
        folders.append(_choose(fits, own, rendered))
    return folders


def _series_holder(
    parts: tuple[str, ...], parent: tuple[str, ...], identity: Identity, level: str, shelf: _Shelf
) -> str | None:
    """The author folder below ``parent`` that already holds the series folder of the book.

    The book's own one first, then one of an author of the book, then the only one there is.
    ``None`` for a book without series, or when no or several other folders hold it.
    """
    if not identity.series or "{series}" not in level:
        return None
    series_name = sanitize(render(level, identity.values()))
    holders = [
        name
        for name in sorted(shelf.children.get(parent, set()))
        if any(
            _series_fits(child, series_name, identity, level)
            for child in shelf.children.get((*parent, name), set())
        )
    ]
    depth = len(parent)
    own = parts[depth] if len(parts) > depth + 2 and parts[:depth] == parent else None
    if own in holders:
        return own
    by_author = [name for name in holders if _author_fits(name, identity.authors)]
    if by_author:
        return by_author[0]
    return holders[0] if len(holders) == 1 else None


_LEADING_NUMBER = re.compile(r"^\d{1,3}(?:[.,]\d{1,2})?")


def _book_folder(
    parts: tuple[str, ...], identity: Identity, level: str, siblings: list[str]
) -> str:
    """Name of the book folder: the template's, or the book's own one if it names the same
    volume. The narrator of the own folder ("{Jim Dale}") stays in either case."""
    values = identity.values()
    position = format_position(identity.position, position_width(siblings))
    rendered = sanitize(render(level, {**values, "position": position}))
    own = parts[-1]
    if name_key(own) == name_key(rendered):
        return own
    if "{asin}" not in level:
        # The catalog number is no part of a name the template does not ask it for:
        # "Morning on the Harvest [B0EXAMPLE1]" loses it with the rest of the own name kept.
        own = without_asin(own)
        if name_key(own) == name_key(rendered):
            return own
    folder = parse_folder_names(("author", "series", own))
    numbered = "{position}" in level
    if not _same_book(folder, identity, numbered=numbered):
        return _with_narrator(rendered, folder.narrator, level)
    number = _LEADING_NUMBER.match(own)
    if numbered and number and position:
        # Only the form of the number may differ ("1 - X" among "01 - Y").
        return own if number.group() == position else sanitize(position + own[number.end() :])
    kept = sanitize(render(level, {**values, "position": position, "title": folder.title}))
    return _with_narrator(kept, folder.narrator, level)


def _same_book(folder: FolderInfo, identity: Identity, *, numbered: bool) -> bool:
    if numbered and normalize_position(folder.sequence) != normalize_position(identity.position):
        return False
    return titles_match(folder.title, identity.title, identity.series)


def _with_narrator(name: str, narrator: str | None, level: str) -> str:
    if not narrator or "{narrator}" in level or f"{{{narrator}}}" in name:
        return name
    return sanitize(f"{name} {{{narrator}}}")


def _choose(fits: list[str], own: str | None, rendered: str) -> str:
    """The book's own folder if it fits, else the template's name, else another one that fits."""
    if own is not None and own in fits:
        return own
    if rendered in fits:
        return rendered
    exact = [name for name in fits if name_key(name) == name_key(rendered)]
    if exact:
        return exact[0]
    return fits[0] if fits else rendered


def _author_fits(folder: str, authors: Sequence[str]) -> bool:
    if any(same_person(folder, author) for author in authors):
        return True
    people = split_people(folder)
    return len(people) > 1 and any(
        same_person(person, author) for person in people for author in authors
    )


def _same_series_folder(folder: str, identity: Identity) -> bool:
    info = parse_folder_names(("author", folder, "book"))
    if not info.series or not identity.series:
        return False
    return series_key(info.series) == series_key(identity.series)


def _series_fits(folder: str, rendered: str, identity: Identity, level: str) -> bool:
    """``folder`` is a folder of the book's series in the form of the template."""
    if name_key(folder) == name_key(rendered):
        return True
    if not identity.series:
        return False
    info = parse_folder_names(("author", folder, "book"))
    if info.series is None or series_key(info.series) != series_key(identity.series):
        return False
    if clean_series_name(info.series) != " ".join(info.series.split()):
        # "Throne of Glass (German Edition)": renamed to the plain name.
        return False
    if "{language}" in level:
        return info.language is identity.language
    # A template without language: a folder with the right suffix fits as well.
    return info.language in (None, identity.language)


def _differences(
    parts: tuple[str, ...], folders: tuple[str, ...], identity: Identity, template: str
) -> list[LayoutFinding]:
    findings: list[LayoutFinding] = []
    levels = template.split("/")
    if len(parts) == 1 and len(folders) > 1:
        findings.append(LayoutFinding(LayoutCode.NO_AUTHOR_FOLDER))
    elif len(parts) > max(len(folders), 3):
        findings.append(LayoutFinding(LayoutCode.TOO_DEEP))
    elif len(parts) < len(folders) and identity.series:
        findings.append(LayoutFinding(LayoutCode.MISSING_SERIES_FOLDER, folders[-2]))
    elif len(parts) > len(folders) and not identity.series:
        findings.append(LayoutFinding(LayoutCode.NOT_IN_SERIES, parts[-2]))

    for index, (have, want) in enumerate(zip(parts[:-1], folders[:-1], strict=False)):
        if have == want:
            continue
        level = levels[index] if index < len(levels) else ""
        if "{author}" in level:
            findings.append(LayoutFinding(LayoutCode.AUTHOR_FOLDER, have))
            break
        if "{series}" in level and len(parts) == len(folders):
            info = parse_folder_names(("author", have, "book"))
            same_name = (
                info.series is not None
                and identity.series is not None
                and series_key(info.series) == series_key(identity.series)
            )
            code = LayoutCode.LANGUAGE_SUFFIX if same_name else LayoutCode.SERIES_FOLDER
            findings.append(LayoutFinding(code, have))
        break

    renamed = parts[-1] != folders[-1] if len(parts) == len(folders) else not findings
    if renamed:
        findings.append(LayoutFinding(LayoutCode.BOOK_FOLDER, parts[-1]))
    findings.extend(_position_note(parts, identity))
    return findings


def _position_note(parts: tuple[str, ...], identity: Identity) -> list[LayoutFinding]:
    if not identity.series or len(parts) < 3:
        return []
    sequence = parse_folder_names(parts[-3:]).sequence
    if sequence and normalize_position(sequence) != normalize_position(identity.position):
        return [LayoutFinding(LayoutCode.POSITION_DIFFERS, f"{sequence} → {identity.position}")]
    return []


# --- across entries -----------------------------------------------------------------------


def _mark_conflicts(entries: Sequence[ShelfEntry], checks: Mapping[int, LayoutCheck]) -> None:
    """Two books expected at the same path, or a book expected where another one stays."""
    staying = {
        _key(check.rel_path): check
        for check in checks.values()
        if check.expected_path is None or check.expected_path == check.rel_path
    }
    movers: dict[str, list[LayoutCheck]] = defaultdict(list)
    for entry in entries:
        check = checks[entry.item_id]
        if check.expected_path is not None and check.expected_path != check.rel_path:
            movers[_key(check.expected_path)].append(check)

    for key, group in movers.items():
        occupant = staying.get(key)
        for check in group:
            if occupant is not None:
                _take(check, occupant.rel_path)
            elif len(group) > 1:
                _take(check, ", ".join(other.rel_path for other in group if other is not check))
            else:
                # Not into a book folder that stays where it is.
                parts = key.split("/")
                inside = next(
                    (
                        staying[p]
                        for d in range(1, len(parts))
                        if (p := "/".join(parts[:d])) in staying
                    ),
                    None,
                )
                if inside is not None:
                    _take(check, inside.rel_path)


def _key(rel_path: str) -> str:
    """Paths that count as the same place, also on file systems that ignore case."""
    return normalize_rel_path(rel_path).casefold()


def _take(check: LayoutCheck, other: str) -> None:
    if LayoutCode.TARGET_TAKEN not in check.codes:
        check.findings.insert(0, LayoutFinding(LayoutCode.TARGET_TAKEN, other))


def _mark_duplicates(entries: Sequence[ShelfEntry], checks: Mapping[int, LayoutCheck]) -> None:
    by_book: dict[int, list[ShelfEntry]] = defaultdict(list)
    for entry in entries:
        if entry.book_id is not None:
            by_book[entry.book_id].append(entry)
    for group in by_book.values():
        if len(group) < 2:
            continue
        for entry in group:
            others = ", ".join(other.rel_path for other in group if other is not entry)
            checks[entry.item_id].findings.append(LayoutFinding(LayoutCode.DUPLICATE, others))


def _settle(check: LayoutCheck) -> None:
    codes = set(check.codes)
    if LayoutCode.UNIDENTIFIED in codes:
        check.status = CheckStatus.UNIDENTIFIED
        check.expected_path = None
        check.sure = False
    elif codes & REVIEW_CODES:
        check.status = CheckStatus.REVIEW
        check.sure = False
        if LayoutCode.TARGET_TAKEN not in codes:
            check.expected_path = None
    elif check.expected_path is not None and check.expected_path != check.rel_path:
        check.status = CheckStatus.MISPLACED
        check.sure = check.sure and not codes & DOUBT_CODES
    elif codes & DOUBT_CODES or LayoutCode.POSITION_DIFFERS in codes:
        check.status = CheckStatus.REVIEW
        check.sure = False
    else:
        check.status = CheckStatus.OK


__all__ = [
    "DOUBT_CODES",
    "REVIEW_CODES",
    "CheckStatus",
    "Identity",
    "IdentitySource",
    "LayoutCheck",
    "LayoutCode",
    "LayoutFinding",
    "ShelfEntry",
    "check_layout",
]
