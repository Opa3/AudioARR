"""Decide where a book goes in the library and whether that is safe, without changing anything.

``plan_import`` combines what the catalog says about the book (``ImportTarget``), what the
download contains (``SourceAnalysis``) and what the library already holds (``ScanResult``):

1. Folder names come from the templates in the settings, but existing folders win. An author
   folder is reused if its name or the books in it match the author, a series folder if its
   name or its books match the series and the language fits. "Das Rad der Zeit" without a
   language suffix is reused for German books if the books in it are German. Nothing is
   renamed.
2. Everything doubtful is a problem with a reason instead of a guess: two folders that could
   be the author, a series folder whose language nobody knows, a position that is already
   taken, a book that is already in the library, audio that is much shorter than expected.
3. The result is a complete ``ImportPlan`` that ``execute_import`` carries out.

The only disk access is reading: whether the target folders exist and are no links.
"""

import os
import stat
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from audioarr.core.importer.abs_metadata import build_metadata
from audioarr.core.importer.files import image_type
from audioarr.core.importer.images import image_size
from audioarr.core.importer.models import (
    ImportPlan,
    ImportProblem,
    ImportTarget,
    PlannedCover,
    PlannedFile,
    ProblemCode,
    SourceAnalysis,
    SourceFacts,
)
from audioarr.core.importer.naming import (
    clean_series_name,
    clean_title,
    file_name,
    format_position,
    is_placeholder_person,
    is_safe_name,
    name_key,
    normalize_position,
    position_width,
    render,
    same_person,
    sanitize,
    split_people,
    uses,
    without_language_suffix,
)
from audioarr.core.library.scanner import ScannedBook, ScanResult, parse_language
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language
from audioarr.integrations.library.base import normalize_rel_path
from audioarr.integrations.metadata.base import Chapter

RUNTIME_PROBLEM_RATIO = 0.2
"""Audio more than 20 % shorter or longer than the catalog says: probably the wrong book."""
RUNTIME_WARNING_RATIO = 0.05
CHAPTER_TOLERANCE_SECONDS = 30.0
"""Catalog chapters are used only if they end within this distance of the audio's end."""
MAX_COVER_BYTES = 20 * 1024 * 1024
MIN_COVER_PIXELS = 500
"""A cover with a shorter side than this looks blurred in Audiobookshelf: a warning, and a
larger cover in the download is taken instead of the catalog's."""
DEFAULT_POSITION_WIDTH = 2

_COVER_NAMES = ("cover", "folder", "front")
_CHAPTER_WORD = {Language.DE: "Kapitel", Language.EN: "Chapter"}


class _Role(Enum):
    AUTHOR = auto()
    SERIES = auto()
    BOOK = auto()
    FIXED = auto()


class _Fit(Enum):
    MATCH = auto()
    OTHER_LANGUAGE = auto()
    UNKNOWN_LANGUAGE = auto()
    NONE = auto()


@dataclass(frozen=True)
class _Book:
    """A scanned book with its path split into parts."""

    parts: tuple[str, ...]
    book: ScannedBook

    @property
    def key(self) -> str:
        return normalize_rel_path(self.book.rel_path)


def plan_import(
    target: ImportTarget,
    analysis: SourceAnalysis,
    library_settings: LibrarySettings,
    library_scan: ScanResult,
) -> ImportPlan:
    """Where and how ``analysis`` would be imported as ``target``. Never writes."""
    return _Planner(target, analysis, library_settings, library_scan).build()


class _Planner:
    def __init__(
        self,
        target: ImportTarget,
        analysis: SourceAnalysis,
        settings: LibrarySettings,
        scan: ScanResult,
    ) -> None:
        self.target = target
        self.analysis = analysis
        self.settings = settings
        self.root = Path(settings.root)
        if Path(scan.root).absolute() != self.root.absolute():
            raise ValueError("the library scan belongs to another library folder")
        self.books = [
            _Book(tuple(book.rel_path.split("/")), book) for book in scan.books if book.rel_path
        ]
        self.problems: list[ImportProblem] = list(analysis.problems)
        self.warnings: list[ImportProblem] = list(analysis.warnings)
        self.values = self._values()

    # ------------------------------------------------------------------ result

    def build(self) -> ImportPlan:
        self._check_target()
        self._check_source_location()
        template = (
            self.settings.series_folder_template
            if self.target.series
            else self.settings.standalone_folder_template
        )
        kept = self._replaced_folder()
        folders, existing = (kept, len(kept) - 1) if kept else self._folders(template)
        if folders:
            self._check_disk(folders)
        target_exists = self._check_library(folders) if folders else False
        self._check_against_audio()
        chapters = self._chapters()
        return ImportPlan(
            source=self.analysis.source,
            library_root=self.root,
            folders=folders,
            existing_folders=existing,
            target_exists=target_exists,
            files=self._files(),
            cover=self._cover(),
            metadata=build_metadata(self.target, chapters=chapters),
            transfer_mode=self.settings.transfer_mode,
            folder_mode=int(self.settings.folder_mode, 8),
            file_mode=int(self.settings.file_mode, 8),
            problems=_unique(self.problems),
            warnings=_unique(self.warnings),
            replaces=self.target.replaces,
            found=self._facts(),
        )

    def _facts(self) -> SourceFacts:
        analysis = self.analysis
        duration = analysis.total_duration
        tags = analysis.first_tags
        tag_language = parse_language(tags.get("language") or tags.get("lang"))
        title = tags.get("album") or (tags.get("title") if analysis.is_single_file else None)
        return SourceFacts(
            files=len(analysis.audio_files),
            bytes=analysis.total_bytes,
            duration_seconds=duration,
            formats=analysis.formats,
            bitrate_kbps=round(analysis.total_bytes * 8 / duration / 1000) if duration else None,
            tag_title=title or None,
            tag_language=tag_language.value if tag_language else None,
        )

    def _problem(
        self,
        code: ProblemCode,
        detail: str = "",
        rel_path: str = "",
        choices: Sequence[str] = (),
    ) -> None:
        self.problems.append(
            ImportProblem(code=code, detail=detail, rel_path=rel_path, choices=tuple(choices))
        )

    def _warning(self, code: ProblemCode, detail: str = "", rel_path: str = "") -> None:
        self.warnings.append(ImportProblem(code=code, detail=detail, rel_path=rel_path))

    # ------------------------------------------------------------------ checks

    def _values(self) -> dict[str, str]:
        target = self.target
        # Folder names without what Audible adds ("(German Edition)", ", Book 1"), like the
        # check of the library expects them.
        series = clean_series_name(target.series, target.authors) if target.series else ""
        authors = [name for name in target.authors if not is_placeholder_person(name)]
        authors = authors or list(target.authors)
        return {
            "author": authors[0] if authors else "",
            "series": without_language_suffix(series) if series else "",
            "position": "",
            "title": clean_title(target.title, target.series),
            "subtitle": target.subtitle or "",
            "language": target.language.value.upper() if target.language else "",
            "year": str(target.release_date.year) if target.release_date else "",
            "narrator": target.narrators[0] if target.narrators else "",
            "asin": target.asin or "",
        }

    def _check_target(self) -> None:
        target = self.target
        template = (
            self.settings.series_folder_template
            if target.series
            else self.settings.standalone_folder_template
        )
        if not target.title.strip():
            self._problem(ProblemCode.TITLE_MISSING)
        if not target.authors and uses(template, "author"):
            self._problem(ProblemCode.AUTHOR_MISSING)
        if target.language is None and uses(template, "language"):
            self._problem(ProblemCode.LANGUAGE_MISSING)
        if target.series and not target.series_position and uses(template, "position"):
            self._problem(ProblemCode.POSITION_MISSING, detail=target.series)

    def _check_source_location(self) -> None:
        if not self.root.is_absolute():
            self._problem(ProblemCode.UNSAFE_PATH, detail="library folder is not absolute")
            return
        source = Path(os.path.realpath(self.analysis.source))
        root = Path(os.path.realpath(self.root))
        if source.is_relative_to(root) or root.is_relative_to(source):
            self._problem(ProblemCode.UNSAFE_PATH, detail="download and library folder overlap")

    def _check_disk(self, folders: list[str]) -> None:
        """Existing parts of the target path must be real folders, not links or files."""
        path = self.root
        for index, name in enumerate(folders):
            path = path / name
            try:
                info = path.lstat()
            except FileNotFoundError:
                return
            except OSError as exc:
                self._problem(
                    ProblemCode.UNSAFE_PATH,
                    detail=exc.strerror or "not readable",
                    rel_path="/".join(folders[: index + 1]),
                )
                return
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                self._problem(
                    ProblemCode.UNSAFE_PATH,
                    detail="link or file instead of a folder",
                    rel_path="/".join(folders[: index + 1]),
                )
                return

    def _check_library(self, folders: list[str]) -> bool:
        """Conflicts with books that are already there. Returns whether this is a re-run."""
        rel_path = "/".join(folders)
        key = normalize_rel_path(rel_path)
        target = self.target
        target_exists = False
        # An upgrade replaces this one: it is no conflict.
        replaced = normalize_rel_path(target.replaces) if target.replaces else None
        if replaced is not None and key.startswith(replaced + "/"):
            self._problem(
                ProblemCode.UNSAFE_PATH,
                detail="the book to replace contains the target folder",
                rel_path=rel_path,
            )
        elif replaced is not None:
            # The whole folder goes to the recycle folder: never one that holds other books.
            inside = next((b for b in self.books if b.key.startswith(replaced + "/")), None)
            if inside is not None:
                self._problem(
                    ProblemCode.UNSAFE_PATH,
                    detail="the book to replace contains other books",
                    rel_path=inside.book.rel_path,
                )

        existing = next((book for book in self.books if book.key == key), None)
        if existing is not None:
            if (
                existing.book.audio_file_count == len(self.analysis.audio_files)
                and existing.book.audio_bytes == self.analysis.total_bytes
            ):
                target_exists = True
            elif key != replaced:
                self._problem(ProblemCode.TARGET_EXISTS, rel_path=rel_path)
        elif key != replaced and _has_entries(self.root.joinpath(*folders)):
            self._problem(
                ProblemCode.TARGET_EXISTS, detail="folder is not empty", rel_path=rel_path
            )

        position = normalize_position(target.series_position)
        flagged: set[str] = set()
        if target.series and position:
            for sibling in self._children(tuple(folders[:-1]), depth=len(folders)):
                if sibling.key in (key, replaced):
                    continue
                if normalize_position(self._sequence_of(sibling.book)) == position:
                    self._problem(ProblemCode.DUPLICATE_POSITION, rel_path=sibling.book.rel_path)
                    flagged.add(sibling.key)

        for other in self.books:
            if other.key in (key, replaced) or other.key in flagged:
                continue
            if self._same_book(other.book):
                self._problem(ProblemCode.ALREADY_IN_LIBRARY, rel_path=other.book.rel_path)
        return target_exists

    def _same_book(self, book: ScannedBook) -> bool:
        target = self.target
        metadata = book.metadata
        if target.asin and metadata and metadata.asin:
            return metadata.asin.casefold() == target.asin.casefold()
        if name_key(book.title) != name_key(target.title):
            return False
        if not any(same_person(a, b) for a in book.authors for b in target.authors):
            return False
        if book.language and target.language and book.language != target.language:
            return False
        if target.series:
            sequence = self._sequence_of(book)
            if sequence and normalize_position(sequence) != normalize_position(
                target.series_position
            ):
                return False
        return True

    def _check_against_audio(self) -> None:
        target = self.target
        duration = self.analysis.total_duration
        if target.runtime_minutes and duration:
            expected = target.runtime_minutes * 60
            ratio = abs(duration - expected) / expected
            detail = f"expected {target.runtime_minutes} min, found {round(duration / 60)} min"
            if ratio > RUNTIME_PROBLEM_RATIO:
                self._problem(ProblemCode.RUNTIME_MISMATCH, detail=detail)
            elif ratio > RUNTIME_WARNING_RATIO:
                self._warning(ProblemCode.RUNTIME_DEVIATION, detail=detail)

        tags = self.analysis.first_tags
        tag_language = parse_language(tags.get("language") or tags.get("lang"))
        if tag_language and target.language and tag_language is not target.language:
            self._problem(
                ProblemCode.LANGUAGE_MISMATCH,
                detail=f"tags say {tag_language.value}, catalog says {target.language.value}",
            )

        album = tags.get("album") or (tags.get("title") if self.analysis.is_single_file else None)
        if album and not _shares_words(album, [target.title, target.series or ""]):
            self._warning(ProblemCode.TAGS_DIFFER, detail=album)

    # ------------------------------------------------------------------ folders

    def _replaced_folder(self) -> list[str] | None:
        """An upgrade stays in the folder of the book it replaces.

        Audiobookshelf finds its items by path first: a new book in the same folder keeps the
        item, and with it listening progress, collections and bookmarks. In another folder
        the old item would be shown as missing and the book would start as a new one. Moving
        a folder that lies elsewhere is the job of the library check (UP-25).

        ``None``: no upgrade, or what is replaced is a single file or gone. The name templates
        decide then.
        """
        if not self.target.replaces:
            return None
        parts = self.target.replaces.strip("/").split("/")
        if not all(is_safe_name(part) for part in parts):
            return None
        try:
            info = self.root.joinpath(*parts).lstat()
        except OSError:
            return None
        return parts if stat.S_ISDIR(info.st_mode) else None

    def _folders(self, template: str) -> tuple[list[str], int]:
        """Folder names of the target, and how many of them exist already (from the left)."""
        levels = template.split("/")
        roles = [_role(level, index == len(levels) - 1) for index, level in enumerate(levels)]
        folders: list[str] = []
        existing = 0
        all_existing = True
        for index, (level, role) in enumerate(zip(levels, roles, strict=True)):
            parent = tuple(folders)
            if role is _Role.AUTHOR:
                name, found = self._author_folder(parent, level)
            elif role is _Role.SERIES:
                name, found = self._series_folder(parent, level)
            elif role is _Role.BOOK:
                name, found = self._book_folder(parent, level), False
            else:
                name = sanitize(render(level, self.values))
                found = any(book.parts[: index + 1] == (*parent, name) for book in self.books)
            if not is_safe_name(name):
                self._problem(ProblemCode.INVALID_NAME, detail=name or level)
                return [], 0
            folders.append(name)
            all_existing = all_existing and found
            if all_existing:
                existing += 1
        return folders, existing

    def _children(self, parent: tuple[str, ...], *, depth: int) -> list[_Book]:
        """Books exactly ``depth`` parts deep below ``parent``."""
        size = len(parent)
        return [b for b in self.books if len(b.parts) == depth and b.parts[:size] == parent]

    def _below(self, parent: tuple[str, ...]) -> list[_Book]:
        size = len(parent)
        return [b for b in self.books if len(b.parts) > size + 1 and b.parts[:size] == parent]

    def _author_folder(self, parent: tuple[str, ...], level: str) -> tuple[str, bool]:
        level_index = len(parent)
        below = self._below(parent)
        names = sorted({book.parts[level_index] for book in below})
        if self.target.author_folder:
            return self.target.author_folder, self.target.author_folder in names
        rendered = sanitize(render(level, self.values))

        authors = self.target.authors
        for group in ([authors[0]], authors[1:]) if authors else ():
            matches = [
                name
                for name in names
                if self._author_fits(
                    name, [b for b in below if b.parts[level_index] == name], group
                )
            ]
            if len(matches) == 1:
                return matches[0], True
            if len(matches) > 1:
                exact = [name for name in matches if name == rendered]
                if exact:
                    return exact[0], True
                self._problem(
                    ProblemCode.AUTHOR_FOLDER_AMBIGUOUS, detail=", ".join(matches), choices=matches
                )
                return matches[0], True
        return rendered, rendered in names

    @staticmethod
    def _author_fits(folder: str, books: list[_Book], authors: list[str]) -> bool:
        if any(same_person(folder, author) for author in authors):
            return True
        people = split_people(folder)
        if len(people) > 1 and any(
            same_person(person, author) for person in people for author in authors
        ):
            return True
        # The folder name may be spelled differently; the books in it know their authors.
        with_metadata = [b for b in books if b.book.metadata and b.book.metadata.authors]
        if not with_metadata:
            return False
        agreeing = [
            b
            for b in with_metadata
            if b.book.metadata
            and any(same_person(a, t) for a in b.book.metadata.authors for t in authors)
        ]
        return bool(agreeing) and len(agreeing) * 2 >= len(with_metadata)

    def _series_folder(self, parent: tuple[str, ...], level: str) -> tuple[str, bool]:
        level_index = len(parent)
        candidates = self._children(parent, depth=level_index + 2)
        names = sorted({book.parts[level_index] for book in candidates})
        if self.target.series_folder:
            return self.target.series_folder, self.target.series_folder in names
        rendered = sanitize(render(level, self.values))

        fits = {
            name: self._series_fits([b for b in candidates if b.parts[level_index] == name])
            for name in names
        }
        matches = [name for name, fit in fits.items() if fit is _Fit.MATCH]
        unknown = [name for name, fit in fits.items() if fit is _Fit.UNKNOWN_LANGUAGE]
        if rendered in matches:
            return rendered, True
        if len(matches) == 1:
            return matches[0], True
        if len(matches) > 1:
            self._problem(
                ProblemCode.SERIES_FOLDER_AMBIGUOUS, detail=", ".join(matches), choices=matches
            )
            return matches[0], True
        if len(unknown) == 1:
            self._problem(ProblemCode.SERIES_LANGUAGE_UNKNOWN, rel_path=_join(parent, unknown[0]))
            return unknown[0], True
        if len(unknown) > 1:
            self._problem(
                ProblemCode.SERIES_FOLDER_AMBIGUOUS, detail=", ".join(unknown), choices=unknown
            )
            return unknown[0], True

        elsewhere = sorted(
            {
                _join(book.parts[:level_index], book.parts[level_index])
                for book in self.books
                if len(book.parts) == level_index + 2 and book.parts[:level_index] != parent
            }
        )
        found_elsewhere = [
            path
            for path in elsewhere
            if self._series_fits([b for b in self.books if b.key.startswith(path + "/")])
            is _Fit.MATCH
        ]
        if found_elsewhere:
            self._warning(ProblemCode.SERIES_FOLDER_ELSEWHERE, detail=", ".join(found_elsewhere))
        return rendered, rendered in names

    def _series_fits(self, books: list[_Book]) -> _Fit:
        target = self.target
        if not books or not target.series:
            return _Fit.NONE
        folder = books[0].book.folder
        wanted = name_key(target.series)
        named = folder.series is not None and name_key(folder.series) == wanted
        listed = any(
            name_key(entry.name) == wanted
            for b in books
            if b.book.metadata
            for entry in b.book.metadata.series
        )
        if not (named or listed):
            return _Fit.NONE
        if target.language is None:
            return _Fit.MATCH
        if folder.language is not None:
            return _Fit.MATCH if folder.language is target.language else _Fit.OTHER_LANGUAGE
        languages = {b.book.language for b in books if b.book.language}
        if languages == {target.language}:
            return _Fit.MATCH
        if languages and target.language not in languages:
            return _Fit.OTHER_LANGUAGE
        return _Fit.UNKNOWN_LANGUAGE

    def _book_folder(self, parent: tuple[str, ...], level: str) -> str:
        if self.target.book_folder:
            return self.target.book_folder
        siblings = [b.parts[-1] for b in self._children(parent, depth=len(parent) + 1)]
        width = position_width(siblings, DEFAULT_POSITION_WIDTH)
        values = {**self.values, "position": format_position(self.target.series_position, width)}
        return sanitize(render(level, values))

    def _sequence_of(self, book: ScannedBook) -> str | None:
        wanted = name_key(self.target.series or "")
        for entry in book.series:
            if name_key(entry.name) == wanted and entry.sequence:
                return entry.sequence
        return book.folder.sequence

    # ------------------------------------------------------------------ files

    def _files(self) -> list[PlannedFile]:
        audio_files = self.analysis.audio_files
        count = len(audio_files)
        width = max(2, len(str(count)))
        planned: list[PlannedFile] = []
        taken: set[str] = set()
        for index, audio in enumerate(audio_files, start=1):
            template = (
                self.settings.single_file_template
                if count == 1
                else self.settings.multi_file_template
            )
            values = {
                **self.values,
                "position": format_position(self.target.series_position, DEFAULT_POSITION_WIDTH),
                "index": str(index).zfill(width),
                "count": str(count),
            }
            suffix = Path(audio.rel_path).suffix.lower()
            name = file_name(template, values, suffix)
            stem, number = name[: -len(suffix)] if suffix else name, 2
            while name.casefold() in taken:
                name = f"{stem} ({number}){suffix}"
                number += 1
            taken.add(name.casefold())
            planned.append(PlannedFile(source=audio.path, name=name, size=audio.size))
        return planned

    def _cover(self) -> PlannedCover | None:
        """The catalog's cover, unless it is small and the download has a larger one."""
        catalog = self._catalog_cover()
        found = self._download_cover()
        if catalog is None or (found is not None and _larger(found, catalog)):
            catalog = found
        if catalog is None:
            if not self.analysis.has_embedded_cover:
                self._warning(ProblemCode.COVER_MISSING)
            return None
        pixels = (
            min(catalog.width, catalog.height)
            if catalog.width is not None and catalog.height is not None
            else None
        )
        if pixels is not None and pixels < MIN_COVER_PIXELS:
            self._warning(ProblemCode.COVER_SMALL, detail=f"{catalog.width}x{catalog.height}")
        return catalog

    def _catalog_cover(self) -> PlannedCover | None:
        if not self.target.cover:
            return None
        detected = image_type(self.target.cover[:16])
        if detected and len(self.target.cover) <= MAX_COVER_BYTES:
            pixels = image_size(self.target.cover)
            return PlannedCover(
                name=f"cover.{detected.value}",
                data=self.target.cover,
                width=pixels[0] if pixels else None,
                height=pixels[1] if pixels else None,
            )
        self._warning(ProblemCode.COVER_INVALID, detail="catalog cover is no usable image")
        return None

    def _download_cover(self) -> PlannedCover | None:
        usable = [image for image in self.analysis.images if image.image_type is not None]
        chosen = None
        for wanted in _COVER_NAMES:
            chosen = next(
                (image for image in usable if Path(image.rel_path).stem.lower() == wanted), None
            )
            if chosen:
                break
        if chosen is None and usable:
            chosen = usable[0]
        if chosen is not None and chosen.image_type is not None:
            return PlannedCover(
                name=f"cover.{chosen.image_type.value}",
                source=chosen.path,
                width=chosen.width,
                height=chosen.height,
            )
        return None

    def _chapters(self) -> list[Chapter]:
        """Catalog chapters, if the audio has none of its own and they fit its length."""
        chapters = self.target.chapters
        if not chapters:
            return []
        audio_files = self.analysis.audio_files
        if len(audio_files) == 1 and len(audio_files[0].chapters) >= 2:
            return []
        duration = self.analysis.total_duration
        end = max(chapter.start_ms + chapter.length_ms for chapter in chapters) / 1000
        if duration is None or abs(end - duration) > CHAPTER_TOLERANCE_SECONDS:
            found = f"{round(duration)} s" if duration is not None else "unknown"
            self._warning(
                ProblemCode.CHAPTERS_NOT_USED,
                detail=f"chapters end at {round(end)} s, audio is {found}",
            )
            return []
        word = _CHAPTER_WORD.get(self.target.language or Language.EN, "Chapter")
        ordered = sorted(chapters, key=lambda chapter: chapter.start_ms)
        return [
            chapter
            if chapter.title.strip()
            else chapter.model_copy(update={"title": f"{word} {index}"})
            for index, chapter in enumerate(ordered, start=1)
        ]


def _larger(found: PlannedCover, catalog: PlannedCover) -> bool:
    """The download's cover replaces a catalog cover that is too small, if it is larger."""
    if None in (found.width, found.height, catalog.width, catalog.height):
        return False
    have = min(catalog.width or 0, catalog.height or 0)
    return have < MIN_COVER_PIXELS and min(found.width or 0, found.height or 0) > have


def _role(level: str, is_last: bool) -> _Role:
    if "{series}" in level:
        return _Role.SERIES
    if is_last:
        return _Role.BOOK
    if "{author}" in level:
        return _Role.AUTHOR
    return _Role.FIXED


def _join(parent: Iterable[str], name: str) -> str:
    return "/".join((*parent, name))


def _has_entries(path: Path) -> bool:
    try:
        with os.scandir(path) as entries:
            return any(True for _ in entries)
    except OSError:
        return False


def _shares_words(text: str, others: list[str]) -> bool:
    # Short words ("der", "the", "und") are shared by almost any two titles.
    words = {word for word in name_key(text).split() if len(word) > 3 or word.isdigit()}
    if not words:
        return True
    return any(words & set(name_key(other).split()) for other in others)


def _unique(problems: list[ImportProblem]) -> list[ImportProblem]:
    seen: set[ImportProblem] = set()
    result: list[ImportProblem] = []
    for problem in problems:
        if problem not in seen:
            seen.add(problem)
            result.append(problem)
    return result
