"""Data exchanged between the import steps: analysis, plan and outcome.

All models are Pydantic models, so the job that drives an import can store them as JSON (for
example a plan that waits for the user to confirm it) and the API can show them.
"""

from collections.abc import Collection
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from audioarr.core.settings.schema import TransferMode
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import Chapter, EditionMetadata


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, ser_json_bytes="base64", val_json_bytes="base64")


class ProblemCode(StrEnum):
    """Why a source cannot be imported automatically, or what the user should know.

    The same codes are used for problems (they block the import) and warnings (they don't).
    The web UI translates them, ``detail`` carries the data for the message.
    """

    # Source files
    SOURCE_MISSING = "source_missing"
    """There is nothing at the reported path: moved, or the client and AudioARR see the folders
    under different paths."""
    SOURCE_UNREADABLE = "source_unreadable"
    """The download, or a part of it, may not be read (permissions, a failing drive)."""
    SYMLINK = "symlink"
    FORBIDDEN_FILE = "forbidden_file"
    """An executable or a file that is no regular file."""
    ARCHIVE = "archive"
    INCOMPLETE_DOWNLOAD = "incomplete_download"
    UNKNOWN_FILE_TYPE = "unknown_file_type"
    NO_AUDIO = "no_audio"
    UNREADABLE_AUDIO = "unreadable_audio"
    VIDEO_CONTENT = "video_content"
    MIXED_FORMATS = "mixed_formats"
    NESTED_FOLDERS = "nested_folders"
    """Audio files in several sub-folders that are not CD/disc folders."""
    ORDER_UNCLEAR = "order_unclear"
    ORDER_CONFLICT = "order_conflict"
    """Track tags and file names give different orders."""
    MISSING_PARTS = "missing_parts"
    DURATION_UNKNOWN = "duration_unknown"

    # Target and library
    TITLE_MISSING = "title_missing"
    AUTHOR_MISSING = "author_missing"
    LANGUAGE_MISSING = "language_missing"
    POSITION_MISSING = "position_missing"
    INVALID_NAME = "invalid_name"
    UNSAFE_PATH = "unsafe_path"
    AUTHOR_FOLDER_AMBIGUOUS = "author_folder_ambiguous"
    SERIES_FOLDER_AMBIGUOUS = "series_folder_ambiguous"
    SERIES_LANGUAGE_UNKNOWN = "series_language_unknown"
    """An existing series folder fits, but neither its name nor its books tell the language."""
    SERIES_FOLDER_ELSEWHERE = "series_folder_elsewhere"
    TARGET_EXISTS = "target_exists"
    DUPLICATE_POSITION = "duplicate_position"
    ALREADY_IN_LIBRARY = "already_in_library"
    LANGUAGE_MISMATCH = "language_mismatch"
    RUNTIME_MISMATCH = "runtime_mismatch"
    RUNTIME_DEVIATION = "runtime_deviation"
    TAGS_DIFFER = "tags_differ"
    CHAPTERS_NOT_USED = "chapters_not_used"
    COVER_MISSING = "cover_missing"
    COVER_INVALID = "cover_invalid"
    COVER_SMALL = "cover_small"
    """The best cover found is smaller than ``planner.MIN_COVER_PIXELS``."""
    SOURCE_PERMISSIONS = "source_permissions"
    """A linked file is readable only by its owner; Audiobookshelf may not be able to read it."""

    @property
    def overridable(self) -> bool:
        """Whether the user may confirm the import despite this problem."""
        return self in _OVERRIDABLE


_OVERRIDABLE = frozenset(
    {
        ProblemCode.UNKNOWN_FILE_TYPE,
        ProblemCode.MIXED_FORMATS,
        ProblemCode.NESTED_FOLDERS,
        ProblemCode.ORDER_UNCLEAR,
        ProblemCode.ORDER_CONFLICT,
        ProblemCode.MISSING_PARTS,
        ProblemCode.SERIES_LANGUAGE_UNKNOWN,
        ProblemCode.DUPLICATE_POSITION,
        ProblemCode.ALREADY_IN_LIBRARY,
        ProblemCode.LANGUAGE_MISMATCH,
        ProblemCode.RUNTIME_MISMATCH,
    }
)


class ImportProblem(_Frozen):
    code: ProblemCode
    detail: str = ""
    """Data for the message, e.g. the conflicting folder. Never a secret."""
    rel_path: str = ""
    """Concerned file or folder, relative to the source or the library folder."""
    choices: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)
    """The folders a person may choose from for an ambiguous author or series folder, each a
    name exactly as it is in the library. ``detail`` joins them with commas, which a folder
    name may hold itself. Left out of the stored plan when empty."""


class FileKind(StrEnum):
    AUDIO = "audio"
    IMAGE = "image"
    COMPANION = "companion"
    """Allowed but not imported: nfo, cue, pdf, ..."""
    IGNORED = "ignored"
    """Hidden files and junk like Thumbs.db."""
    EXECUTABLE = "executable"
    ARCHIVE = "archive"
    INCOMPLETE = "incomplete"
    UNKNOWN = "unknown"
    SYMLINK = "symlink"
    SPECIAL = "special"
    """Device, socket, pipe: no regular file."""


class SourceFile(_Frozen):
    rel_path: str
    """Relative to the source folder, with forward slashes."""
    kind: FileKind
    size: int = 0


class ProbeChapter(_Frozen):
    title: str | None = None
    start: float
    """Seconds from the start of the file."""
    end: float


class ImageType(StrEnum):
    JPEG = "jpg"
    PNG = "png"
    WEBP = "webp"


class SourceImage(_Frozen):
    path: Path
    rel_path: str
    size: int
    image_type: ImageType | None
    """Detected from the content. ``None``: the file is no image we can use as cover."""
    width: int | None = None
    height: int | None = None
    """Pixels, ``None`` if the file does not say."""


class AudioFile(_Frozen):
    path: Path
    """Absolute path in the download folder."""
    rel_path: str
    size: int
    format: str
    """File extension without the dot, lower case, e.g. "m4b"."""
    codec: str | None = None
    duration: float | None = None
    """Seconds."""
    bitrate: int | None = None
    """Bits per second."""
    sample_rate: int | None = None
    channels: int | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    """Tags with lower-case keys, container tags first, then those of the audio stream."""
    chapters: list[ProbeChapter] = Field(default_factory=list)
    has_embedded_cover: bool = False
    disc: int | None = None
    """Disc or folder number used for the order."""
    track: int | None = None
    """Number used for the order, from the file name or the tags."""


class OrderSource(StrEnum):
    SINGLE = "single"
    FILE_NAMES = "file_names"
    TAGS = "tags"
    NATURAL = "natural"
    """Sorted by name only, because neither file names nor tags gave usable numbers."""


class SourceAnalysis(_Frozen):
    source: Path
    is_single_file: bool
    audio_files: list[AudioFile]
    """In play order."""
    images: list[SourceImage] = Field(default_factory=list)
    other_files: list[SourceFile] = Field(default_factory=list)
    """Companion, ignored and rejected files."""
    order_source: OrderSource
    problems: list[ImportProblem] = Field(default_factory=list)
    warnings: list[ImportProblem] = Field(default_factory=list)

    @property
    def formats(self) -> list[str]:
        return sorted({audio.format for audio in self.audio_files})

    @property
    def total_bytes(self) -> int:
        return sum(audio.size for audio in self.audio_files)

    @property
    def total_duration(self) -> float | None:
        """Seconds, ``None`` if the duration of any file is unknown."""
        durations = [audio.duration for audio in self.audio_files]
        if not durations or any(duration is None for duration in durations):
            return None
        return sum(duration for duration in durations if duration is not None)

    @property
    def has_embedded_cover(self) -> bool:
        return any(audio.has_embedded_cover for audio in self.audio_files)

    @property
    def first_tags(self) -> dict[str, str]:
        """Tags of the first file in play order. Audiobookshelf reads its tags the same way."""
        return dict(self.audio_files[0].tags) if self.audio_files else {}


class ImportTarget(_Frozen):
    """What the book is, according to the catalog. Drives names, metadata.json and checks."""

    title: str
    subtitle: str | None = None
    authors: list[str] = Field(default_factory=list)
    narrators: list[str] = Field(default_factory=list)
    series: str | None = None
    series_position: str | None = None
    """Position as text, because "1.5" and "1-3" exist."""
    language: Language | None = None
    asin: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    release_date: date | None = None
    description: str | None = None
    genres: list[str] = Field(default_factory=list)
    abridged: bool | None = None
    runtime_minutes: int | None = None
    """Expected length, compared with the audio files."""
    cover_url: str | None = None
    cover: bytes | None = None
    """Cover image, already downloaded by the caller. The import never goes online."""
    chapters: list[Chapter] = Field(default_factory=list)
    """Chapters from the metadata provider. Used only if they fit the audio files."""
    author_folder: str | None = None
    """Existing folder names from the catalog. If set, they win over the name templates."""
    series_folder: str | None = None
    book_folder: str | None = None
    replaces: str | None = None
    """An upgrade: the book folder (or file) in the library, relative to the library folder,
    that this import replaces. It does not count as a conflict, and the import moves it to the
    recycle folder."""

    @classmethod
    def from_edition(cls, edition: EditionMetadata, **overrides: Any) -> "ImportTarget":
        """Build a target from provider metadata. ``overrides`` set or replace fields."""
        primary = edition.series[0] if edition.series else None
        values: dict[str, Any] = {
            "title": edition.title,
            "subtitle": edition.subtitle,
            "authors": list(edition.authors),
            "narrators": list(edition.narrators),
            "series": primary.name if primary else None,
            "series_position": primary.position if primary else None,
            "language": edition.language,
            "asin": edition.asin,
            "isbn": edition.isbn,
            "publisher": edition.publisher,
            "release_date": edition.release_date,
            "description": edition.description,
            "abridged": edition.abridged,
            "runtime_minutes": edition.runtime_minutes,
            "cover_url": edition.cover_url,
        }
        values.update(overrides)
        return cls(**values)


class PlannedFile(_Frozen):
    source: Path
    name: str
    """File name inside the book folder."""
    size: int


class PlannedCover(_Frozen):
    name: str
    """cover.jpg, cover.png or cover.webp, matching the content."""
    source: Path | None = None
    """Image file in the download folder, linked like the audio files."""
    data: bytes | None = None
    """Image from the catalog, written as a new file."""
    width: int | None = None
    height: int | None = None
    """Pixels, ``None`` if the image does not say."""

    @property
    def from_catalog(self) -> bool:
        return self.data is not None


class SourceFacts(_Frozen):
    """What the audio files of a download are, kept with the plan for whoever has to decide
    about an import that stopped (``ImportPlan.found``)."""

    files: int
    bytes: int
    duration_seconds: float | None = None
    """``None`` if the duration of any file is unknown."""
    formats: list[str] = Field(default_factory=list)
    """File extensions, lower case, e.g. ``["m4b"]``."""
    bitrate_kbps: int | None = None
    """Average over all files, worked out from size and duration."""
    tag_title: str | None = None
    """Album (or, for a single file, title) from the tags of the first file."""
    tag_language: str | None = None
    """Language code from the tags of the first file, if they name one."""


class ImportPlan(_Frozen):
    """Everything ``execute_import`` needs. Computed without changing anything."""

    source: Path
    library_root: Path
    folders: list[str]
    """Target folder as path parts below the library folder, e.g. author, series, book."""
    existing_folders: int = 0
    """How many of ``folders`` (from the left) already exist and are reused."""
    target_exists: bool = False
    """The book folder exists with the same number and size of audio files: an earlier run."""
    files: list[PlannedFile] = Field(default_factory=list)
    cover: PlannedCover | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    """Content of metadata.json in the format of Audiobookshelf."""
    transfer_mode: TransferMode = TransferMode.HARDLINK
    folder_mode: int = 0o775
    file_mode: int = 0o664
    problems: list[ImportProblem] = Field(default_factory=list)
    warnings: list[ImportProblem] = Field(default_factory=list)
    replaces: str | None = None
    """Book folder (or file) the import replaces, relative to the library folder."""
    found: SourceFacts | None = None
    """What the files are. ``None`` in plans stored before this field existed."""

    @property
    def rel_path(self) -> str:
        return "/".join(self.folders)

    @property
    def path(self) -> Path:
        return self.library_root.joinpath(*self.folders)

    @property
    def can_import(self) -> bool:
        return not self.problems

    def blocking_problems(self, accept: Collection[ProblemCode] = ()) -> list[ImportProblem]:
        """Problems that still block the import if the user confirmed the codes in ``accept``."""
        return [
            problem
            for problem in self.problems
            if not (problem.code in accept and problem.code.overridable)
        ]


class TransferMethod(StrEnum):
    HARDLINK = "hardlink"
    COPY = "copy"
    WRITTEN = "written"
    """Created by AudioARR (metadata.json, cover from the catalog)."""


class TransferredFile(_Frozen):
    name: str
    method: TransferMethod
    size: int


class ImportStatus(StrEnum):
    IMPORTED = "imported"
    ALREADY_PRESENT = "already_present"
    """An earlier run imported exactly these files. Nothing was changed."""


class ImportOutcome(_Frozen):
    status: ImportStatus
    rel_path: str
    path: Path
    files: list[TransferredFile] = Field(default_factory=list)
    created_folders: list[str] = Field(default_factory=list)
    """Folders that did not exist before, relative to the library folder."""
    recycled: str | None = None
    """Where the replaced book went (``ImportPlan.replaces``), relative to the library folder.
    ``None`` if nothing was replaced."""
    warnings: list[ImportProblem] = Field(default_factory=list)
