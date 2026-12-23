"""Read-only inventory of a library folder laid out the way Audiobookshelf expects it.

    Author/Series/NN - Title/     book in a series
    Author/Title/                 standalone book
    Title/                        book without an author folder

Each book folder holds the audio files and, optionally, ``metadata.json`` and a cover image as
Audiobookshelf writes them. Series folders may carry a language suffix ("Percy Jackson (DE)").

THIS MODULE NEVER WRITES. It lists directories, reads file sizes and reads ``metadata.json``,
nothing else: no creating, renaming, deleting or touching of files. A test enforces that. Keep
it that way; everything that changes the library belongs into the import code.

Scanning blocks on disk access. Call it through ``asyncio.to_thread`` from async code.
"""

import json
import os
import re
from collections.abc import Iterator
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from audioarr.core.types import Language

# Same list as Audiobookshelf, so both agree on which folders are books.
AUDIO_EXTENSIONS = frozenset(
    {
        ".aac",
        ".aif",
        ".aiff",
        ".awb",
        ".caf",
        ".flac",
        ".m4a",
        ".m4b",
        ".mka",
        ".mp3",
        ".mp4",
        ".mpeg",
        ".mpg",
        ".oga",
        ".ogg",
        ".opus",
        ".wav",
        ".webm",
        ".webma",
        ".wma",
    }
)
IMAGE_EXTENSIONS = frozenset({".jpeg", ".jpg", ".png", ".webp"})
METADATA_FILENAME = "metadata.json"
IGNORE_FILENAME = ".ignore"

_MAX_METADATA_BYTES = 8 * 1024 * 1024

# "CD1", "Disc 2", "Disk 03": sub-folders that belong to the book above them.
_DISC_FOLDER = re.compile(r"^(?:cd|dis[ck])\s*\d{1,3}$", re.IGNORECASE)
# Series as stored in metadata.json: "Name #14". Same rule as Audiobookshelf: the sequence is
# everything after the last " #" that contains neither whitespace nor another "#".
_SERIES_WITH_SEQUENCE = re.compile(r" #([^#\s]+)$")
_LANGUAGE_SUFFIX = re.compile(
    r"^(?P<name>.+?)\s*\((?P<code>" + "|".join(language.value for language in Language) + r")\)$",
    re.IGNORECASE,
)
# "14 - Title", "14. Title", "Band 14 - Title", "1.5 - Title". At most three digits, so a
# leading year ("1984 - ...") is not mistaken for a position in the series.
_SEQUENCE_PREFIX = re.compile(
    r"^(?:(?:vol(?:ume)?\.?|book|band|buch|teil)\s*)?"
    r"(?P<sequence>\d{1,3}(?:[.,]\d{1,2})?)"
    r"\s*(?:[-\u2013\u2014:]|\.)\s+"  # hyphen, en dash, em dash, colon or dot
    r"(?P<title>\S.*)$",
    re.IGNORECASE,
)
_NARRATOR_SUFFIX = re.compile(r"\s*\{(?P<narrator>[^{}]*)\}\s*$")
# What a download leaves behind in a folder name: "Title.MP3", cut to "Title.MP".
_FILE_EXTENSION_END = re.compile(
    r"\.(?:mp3?|m4[ab]|aac|flac|ogg|opus|wav|wma|zip|rar|7z|epub|pdf|cue)$", re.IGNORECASE
)
_DIGITS = re.compile(r"(\d+)")

_LANGUAGE_NAMES: dict[str, Language] = {
    "de": Language.DE,
    "deu": Language.DE,
    "ger": Language.DE,
    "german": Language.DE,
    "deutsch": Language.DE,
    "en": Language.EN,
    "eng": Language.EN,
    "english": Language.EN,
    "englisch": Language.EN,
}


class LibraryScanError(Exception):
    """The library folder itself cannot be scanned (missing, not a folder, not readable)."""


class ScanIssueCode(StrEnum):
    LOOSE_AUDIO_FILE = "loose_audio_file"
    """An audio file lies directly in the library folder instead of a book folder."""
    UNEXPECTED_DEPTH = "unexpected_depth"
    """A book folder lies deeper than Author/Series/Title."""
    METADATA_UNREADABLE = "metadata_unreadable"
    """metadata.json exists but is not a JSON object, too large or not readable."""
    DIRECTORY_UNREADABLE = "directory_unreadable"
    """A folder could not be listed, usually because of missing permissions."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ScanIssue(_Frozen):
    code: ScanIssueCode
    rel_path: str
    detail: str = ""


class SeriesEntry(_Frozen):
    name: str
    sequence: str | None = None
    """Position in the series. A string, because "1.5" and "1-3" exist."""


class FolderInfo(_Frozen):
    """What the folder names alone say about a book."""

    author: str | None = None
    series: str | None = None
    """Series name without the language suffix."""
    series_folder: str | None = None
    """Name of the series folder exactly as on disk, e.g. "Percy Jackson (DE)"."""
    language: Language | None = None
    """Language from the suffix of the series folder."""
    sequence: str | None = None
    title: str
    narrator: str | None = None
    """From a trailing "{Narrator}" in the folder name."""


class MetadataFile(_Frozen):
    """The parts of Audiobookshelf's metadata.json that AudioARR uses."""

    title: str | None = None
    subtitle: str | None = None
    authors: list[str] = Field(default_factory=list)
    narrators: list[str] = Field(default_factory=list)
    series: list[SeriesEntry] = Field(default_factory=list)
    genres: list[str] = Field(default_factory=list)
    language: str | None = None
    """Free text as stored by Audiobookshelf, e.g. "German" or "de"."""
    asin: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    published_year: str | None = None
    abridged: bool | None = None
    explicit: bool | None = None
    chapter_count: int = 0


class ScannedBook(_Frozen):
    rel_path: str
    """Folder relative to the library folder, with forward slashes, exactly as on disk."""
    folder: FolderInfo
    metadata: MetadataFile | None = None
    """Content of metadata.json, or ``None`` if there is none (or it is unreadable)."""
    cover_file: str | None = None
    """File name of the cover image inside the book folder."""
    audio_file_count: int
    audio_formats: list[str]
    """File extensions of the audio files without the dot, sorted, e.g. ["m4a"]."""
    audio_bytes: int

    # The values below combine both sources. metadata.json wins, because that is what
    # Audiobookshelf shows; the folder names fill the gaps.

    @property
    def title(self) -> str:
        return (self.metadata.title if self.metadata else None) or self.folder.title

    @property
    def authors(self) -> list[str]:
        if self.metadata and self.metadata.authors:
            return list(self.metadata.authors)
        return [self.folder.author] if self.folder.author else []

    @property
    def series(self) -> list[SeriesEntry]:
        if self.metadata and self.metadata.series:
            return list(self.metadata.series)
        if self.folder.series:
            return [SeriesEntry(name=self.folder.series, sequence=self.folder.sequence)]
        return []

    @property
    def language(self) -> Language | None:
        from_metadata = parse_language(self.metadata.language) if self.metadata else None
        return from_metadata or self.folder.language


class ScanResult(_Frozen):
    root: Path
    books: list[ScannedBook]
    issues: list[ScanIssue]


def scan_library(root: Path) -> ScanResult:
    """Walk the library folder ``root`` and describe every book folder in it. Never writes."""
    root = Path(root)
    try:
        is_directory = root.is_dir()
    except OSError as exc:
        raise LibraryScanError(f"keine Berechtigung oder Lesefehler ({exc.strerror})") from exc
    if not is_directory:
        raise LibraryScanError("es gibt ihn nicht oder er ist kein Ordner")

    books: list[ScannedBook] = []
    issues: list[ScanIssue] = []
    top = _list_directory(root)
    if top is None:
        raise LibraryScanError("sein Inhalt lässt sich nicht auflisten")
    _walk(root, (), top, books, issues)
    return ScanResult(root=root, books=books, issues=issues)


def parse_language(text: str | None) -> Language | None:
    """Map the free-text language of a metadata.json ("German", "de-DE") to a known language."""
    if not text:
        return None
    key = text.strip().lower()
    return _LANGUAGE_NAMES.get(key) or _LANGUAGE_NAMES.get(re.split(r"[-_]", key, maxsplit=1)[0])


def parse_series_text(text: str) -> SeriesEntry | None:
    """Split a series as stored in metadata.json ("Das Rad der Zeit #14") into name and sequence."""
    text = text.strip()
    match = _SERIES_WITH_SEQUENCE.search(text)
    if match:
        name = text[: match.start()].strip()
        return SeriesEntry(name=name, sequence=match.group(1)) if name else None
    return SeriesEntry(name=text) if text else None


def ends_in_file_extension(name: str) -> bool:
    """The name of a series or book folder that ends in a file extension ("... Novel.MP3",
    also cut to ".MP"): the name of a file, not of a series."""
    return bool(_FILE_EXTENSION_END.search(name.strip()))


def parse_folder_names(parts: tuple[str, ...]) -> FolderInfo:
    """Interpret the folder names of a book folder, given relative to the library folder.

    Like Audiobookshelf: the last folder is the title, the one above the series, the one above
    that the author. With two folders there is no series, with one there is no author either.
    """
    if not parts:
        raise ValueError("a book folder needs at least one path part")
    title = parts[-1]
    narrator: str | None = None
    narrator_match = _NARRATOR_SUFFIX.search(title)
    if narrator_match and title[: narrator_match.start()].strip():
        narrator = narrator_match.group("narrator").strip() or None
        title = title[: narrator_match.start()].strip()

    if len(parts) == 1:
        return FolderInfo(title=title, narrator=narrator)
    if len(parts) == 2:
        return FolderInfo(author=parts[0], title=title, narrator=narrator)

    series_folder = parts[-2]
    series, language = series_folder, None
    suffix_match = _LANGUAGE_SUFFIX.match(series_folder)
    if suffix_match:
        series = suffix_match.group("name")
        language = Language(suffix_match.group("code").lower())
    if ends_in_file_extension(series):
        # "The Lanterns of Tide and Ash A Harbor Cycle Novel.MP": what a download left
        # (the name of a file), no series. The folder below it is not a volume of anything.
        return FolderInfo(author=parts[-3], title=title, narrator=narrator)

    sequence: str | None = None
    sequence_match = _SEQUENCE_PREFIX.match(title)
    if sequence_match:
        sequence = _normalize_sequence(sequence_match.group("sequence"))
        title = sequence_match.group("title").strip()

    return FolderInfo(
        author=parts[-3],
        series=series,
        series_folder=series_folder,
        language=language,
        sequence=sequence,
        title=title,
        narrator=narrator,
    )


def _normalize_sequence(text: str) -> str:
    whole, _, fraction = text.replace(",", ".").partition(".")
    whole = whole.lstrip("0") or "0"
    return f"{whole}.{fraction}" if fraction else whole


class _Listing:
    """Visible content of one directory. Hidden entries and linked folders are left out."""

    __slots__ = ("directories", "files")

    def __init__(self) -> None:
        self.directories: list[str] = []
        self.files: list[tuple[str, int]] = []
        """File name and size in bytes."""

    def audio_files(self) -> list[tuple[str, int]]:
        return [(name, size) for name, size in self.files if _extension(name) in AUDIO_EXTENSIONS]


def _extension(name: str) -> str:
    return PurePosixPath(name).suffix.lower()


def _natural_key(name: str) -> list[tuple[int, int | str]]:
    """Sort key that puts "2 - ..." before "14 - ..."."""
    return [
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in _DIGITS.split(name)
        if part
    ]


def _list_directory(directory: Path) -> _Listing | None:
    """List a directory. ``None`` means it could not be read."""
    listing = _Listing()
    ignored = False
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name == IGNORE_FILENAME:
                    # Audiobookshelf skips folders that contain this file, so we do too.
                    ignored = True
                    continue
                if entry.name.startswith("."):
                    continue
                try:
                    # Linked folders are not followed: they could point outside the library
                    # or form a loop.
                    if entry.is_dir(follow_symlinks=False):
                        listing.directories.append(entry.name)
                    elif entry.is_file():
                        listing.files.append((entry.name, entry.stat().st_size))
                except OSError:
                    continue
    except OSError:
        return None
    if ignored:
        return _Listing()
    listing.directories.sort(key=_natural_key)
    listing.files.sort(key=lambda item: _natural_key(item[0]))
    return listing


def _rel_path(parts: tuple[str, ...]) -> str:
    return str(PurePosixPath(*parts)) if parts else ""


def _walk(
    directory: Path,
    parts: tuple[str, ...],
    listing: _Listing,
    books: list[ScannedBook],
    issues: list[ScanIssue],
) -> None:
    audio_files = listing.audio_files()
    if not parts:
        issues.extend(
            ScanIssue(code=ScanIssueCode.LOOSE_AUDIO_FILE, rel_path=name) for name, _ in audio_files
        )
    elif audio_files:
        # The first folder with audio files is the book. Everything below belongs to it.
        books.append(_read_book(directory, parts, listing, issues))
        return

    children: list[tuple[str, _Listing]] = []
    for name in listing.directories:
        child = _list_directory(directory / name)
        if child is None:
            issues.append(
                ScanIssue(
                    code=ScanIssueCode.DIRECTORY_UNREADABLE, rel_path=_rel_path((*parts, name))
                )
            )
            continue
        children.append((name, child))

    # A folder with nothing but "CD 1", "CD 2" below it is one book, not one book per disc.
    if parts and any(_DISC_FOLDER.match(name) and child.audio_files() for name, child in children):
        books.append(_read_book(directory, parts, listing, issues))
        return

    for name, child in children:
        _walk(directory / name, (*parts, name), child, books, issues)


def _iter_audio_files(
    directory: Path, parts: tuple[str, ...], listing: _Listing, issues: list[ScanIssue]
) -> Iterator[tuple[str, int]]:
    yield from listing.audio_files()
    for name in listing.directories:
        child_parts = (*parts, name)
        child = _list_directory(directory / name)
        if child is None:
            issues.append(
                ScanIssue(code=ScanIssueCode.DIRECTORY_UNREADABLE, rel_path=_rel_path(child_parts))
            )
            continue
        yield from _iter_audio_files(directory / name, child_parts, child, issues)


def _read_book(
    directory: Path, parts: tuple[str, ...], listing: _Listing, issues: list[ScanIssue]
) -> ScannedBook:
    rel_path = _rel_path(parts)
    if len(parts) > 3:
        issues.append(
            ScanIssue(
                code=ScanIssueCode.UNEXPECTED_DEPTH,
                rel_path=rel_path,
                detail="expected Author/Series/Title",
            )
        )

    count = 0
    total_bytes = 0
    formats: set[str] = set()
    for name, size in _iter_audio_files(directory, parts, listing, issues):
        count += 1
        total_bytes += size
        formats.add(_extension(name).removeprefix("."))

    file_names = [name for name, _ in listing.files]
    metadata: MetadataFile | None = None
    if METADATA_FILENAME in file_names:
        metadata, problem = _read_metadata_file(directory / METADATA_FILENAME)
        if problem:
            issues.append(
                ScanIssue(
                    code=ScanIssueCode.METADATA_UNREADABLE,
                    rel_path=f"{rel_path}/{METADATA_FILENAME}",
                    detail=problem,
                )
            )

    return ScannedBook(
        rel_path=rel_path,
        folder=parse_folder_names(parts),
        metadata=metadata,
        cover_file=_pick_cover(file_names),
        audio_file_count=count,
        audio_formats=sorted(formats),
        audio_bytes=total_bytes,
    )


def _pick_cover(file_names: list[str]) -> str | None:
    """Like Audiobookshelf: an image called "cover" wins, otherwise the first image."""
    images = [name for name in file_names if _extension(name) in IMAGE_EXTENSIONS]
    for name in images:
        if PurePosixPath(name).stem.lower() == "cover":
            return name
    return images[0] if images else None


def _read_metadata_file(path: Path) -> tuple[MetadataFile | None, str]:
    """Read a metadata.json. Returns the content, or ``None`` and what is wrong with the file."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_METADATA_BYTES + 1)
    except OSError as exc:
        return None, f"not readable: {exc.strerror}"
    if len(raw) > _MAX_METADATA_BYTES:
        return None, "file is too large"
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        return None, "not valid JSON"
    if not isinstance(data, dict):
        return None, "not a JSON object"
    return parse_metadata(data), ""


def parse_metadata(data: dict[str, Any]) -> MetadataFile:
    """Read the fields AudioARR needs from a parsed metadata.json.

    Tolerant on purpose: a field of the wrong type is treated as missing, so that one odd value
    does not hide the rest of the file.
    """
    # Old versions of Audiobookshelf nested the book fields under "metadata".
    nested = data.get("metadata")
    if isinstance(nested, dict):
        data = {**data, **nested}

    series: list[SeriesEntry] = []
    raw_series = data.get("series")
    for raw in raw_series if isinstance(raw_series, list) else []:
        entry: SeriesEntry | None = None
        if isinstance(raw, str):
            entry = parse_series_text(raw)
        elif isinstance(raw, dict) and isinstance(raw.get("name"), str) and raw["name"].strip():
            sequence = raw.get("sequence")
            entry = SeriesEntry(
                name=raw["name"].strip(),
                sequence=(str(sequence).strip() or None) if sequence is not None else None,
            )
        if entry and entry not in series:
            series.append(entry)

    chapters = data.get("chapters")
    return MetadataFile(
        title=_text(data.get("title")),
        subtitle=_text(data.get("subtitle")),
        authors=_names(data.get("authors")),
        narrators=_names(data.get("narrators")),
        series=series,
        genres=_names(data.get("genres")),
        language=_text(data.get("language")),
        asin=_text(data.get("asin")),
        isbn=_text(data.get("isbn")),
        publisher=_text(data.get("publisher")),
        published_year=_text(data.get("publishedYear")),
        abridged=_flag(data.get("abridged")),
        explicit=_flag(data.get("explicit")),
        chapter_count=len(chapters) if isinstance(chapters, list) else 0,
    )


def _text(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return value.strip() or None
    return None


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _names(value: object) -> list[str]:
    """A list of names. Entries may be strings or objects with a "name"."""
    names: list[str] = []
    for raw in value if isinstance(value, list) else []:
        name = _text(raw.get("name")) if isinstance(raw, dict) else _text(raw)
        if name and name not in names:
            names.append(name)
    return names
