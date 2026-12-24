"""Put the e-book of a finished download into the e-book folder.

The download is only ever read: the file is hardlinked or copied (the library setting
``transfer_mode``, never moved), so a torrent keeps seeding. Folders and names follow the
templates of the audiobook library. These functions do file work and run in a thread.
"""

import contextlib
import logging
import os
import shutil
import stat
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from audioarr.core.importer.files import HEADER_BYTES
from audioarr.core.importer.naming import (
    format_position,
    is_safe_name,
    name_key,
    render,
    sanitize,
)
from audioarr.core.releases.scoring import EBOOK_FORMATS, name_fits_book
from audioarr.core.settings import LibrarySettings, TransferMode

logger = logging.getLogger(__name__)

_MAX_ENTRIES = 20_000
"""Guard against a download folder that is no download (a whole disk)."""
_MAX_BYTES = 2_000_000_000
"""No e-book is larger, also no scanned one."""
_CHUNK = 1 << 20


class FilingError(Exception):
    """The e-book cannot be filed. The message is shown to the user."""


@dataclass(frozen=True)
class BookFacts:
    title: str
    authors: Sequence[str]
    series: str | None
    series_position: str | None
    language: str
    year: int | None


@dataclass(frozen=True)
class FiledEbook:
    path: str
    """Relative to the e-book folder."""
    file_format: str


def ebook_files(source: Path) -> list[Path]:
    """The e-book files of a download, by name and content. Links are not followed."""
    if _is_ebook(source):
        return [source]
    found: list[Path] = []
    seen = 0
    folders = [source]
    while folders:
        folder = folders.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if seen > _MAX_ENTRIES:
                raise FilingError("Der Download hat zu viele Dateien für ein E-Book")
            if entry.name.startswith("."):
                continue
            if entry.is_dir(follow_symlinks=False):
                folders.append(Path(entry.path))
            elif _is_ebook(Path(entry.path)):
                found.append(Path(entry.path))
    return sorted(found)


def _is_ebook(path: Path) -> bool:
    file_format = path.suffix.lower().lstrip(".")
    if file_format not in EBOOK_FORMATS:
        return False
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= _MAX_BYTES:
            return False
        with path.open("rb") as file:
            header = file.read(HEADER_BYTES)
        if looks_like(file_format, header) and (file_format != "epub" or _has_book(path)):
            return True
    except OSError:
        return False
    logger.warning("%s in a download is no %s file, left out", path.name, file_format.upper())
    return False


def looks_like(file_format: str, header: bytes) -> bool:
    """Whether a file that starts with ``header`` can be of this e-book format."""
    if file_format == "epub":
        return header.startswith(b"PK\x03\x04")
    if file_format == "pdf":
        return b"%PDF-" in header  # some have a few bytes in front
    return header[60:68] in (b"BOOKMOBI", b"TEXtREAd")  # MOBI, AZW3 (Palm database)


def _has_book(path: Path) -> bool:
    """An EPUB is a ZIP with this entry, which says where the book is in it."""
    try:
        with zipfile.ZipFile(path) as archive:
            archive.getinfo("META-INF/container.xml")
    except (zipfile.BadZipFile, KeyError, ValueError, NotImplementedError):
        return False
    return True


def choose_file(files: Sequence[Path], facts: BookFacts) -> Path:
    """The one file that is the book: the best format; among several of it the one whose name
    fits the title and author."""
    if not files:
        raise FilingError("Im Download ist kein E-Book (EPUB, AZW3, MOBI oder PDF)")
    for file_format in EBOOK_FORMATS:
        of_format = [f for f in files if f.suffix.lower() == f".{file_format}"]
        if len(of_format) == 1:
            return of_format[0]
        if of_format:
            exact = [f for f in of_format if name_key(f.stem) == name_key(facts.title)]
            fitting = [
                f for f in of_format if name_fits_book(f.stem, facts.title, list(facts.authors))
            ]
            for pick in (exact, fitting):
                if len(pick) == 1:
                    return pick[0]
            raise FilingError("Im Download sind mehrere E-Books, keines ist eindeutig das Buch")
    raise FilingError("Im Download ist kein E-Book (EPUB, AZW3, MOBI oder PDF)")


def target_folders(facts: BookFacts, library: LibrarySettings) -> list[str]:
    """Folder names below the e-book folder, from the templates of the library."""
    template = (
        library.series_folder_template
        if facts.series and facts.series_position
        else library.standalone_folder_template
    )
    values = {
        "author": facts.authors[0] if facts.authors else "Unbekannt",
        "series": facts.series or "",
        "position": format_position(facts.series_position, 2),
        "title": facts.title,
        "language": facts.language.upper(),
        "year": str(facts.year) if facts.year else "",
        "subtitle": "",
        "narrator": "",
        "asin": "",
    }
    folders = []
    for level in template.split("/"):
        name = sanitize(render(level, values))
        if not name:
            continue
        if not is_safe_name(name):
            raise FilingError(f"Aus „{name}“ lässt sich kein Ordnername machen")
        folders.append(name)
    return folders or [sanitize(facts.title) or "E-Book"]


def file_ebook(source: Path, root: Path, facts: BookFacts, library: LibrarySettings) -> FiledEbook:
    """Find the e-book below ``source`` and put it below ``root``. Filing it again changes
    nothing."""
    if not root.is_dir():
        raise FilingError(f"Den E-Book-Ordner {root} gibt es nicht")
    if not source.exists():
        raise FilingError(f"Der Download ist unter {source} nicht zu finden")
    chosen = choose_file(ebook_files(source), facts)
    suffix = chosen.suffix.lower()
    folder = root
    for name in target_folders(facts, library):
        folder = folder / name
        try:
            folder.mkdir()
        except FileExistsError:
            if folder.is_symlink() or not folder.is_dir():
                raise FilingError(f"{folder} ist kein Ordner") from None
        else:
            _chmod(folder, int(library.folder_mode, 8))
    stem = sanitize(facts.title) or "E-Book"
    for number in range(1, 100):
        target = folder / (f"{stem}{suffix}" if number == 1 else f"{stem} ({number}){suffix}")
        if target.exists() or target.is_symlink():
            if _same_file(chosen, target):
                break
            continue
        _transfer(chosen, target, library)
        break
    else:
        raise FilingError(f"In {folder} liegen schon zu viele Dateien mit diesem Namen")
    return FiledEbook(path=str(target.relative_to(root)), file_format=suffix.lstrip("."))


def _same_file(source: Path, target: Path) -> bool:
    if target.is_symlink():
        return False
    left, right = source.stat(), target.stat()
    if (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino):
        return True
    if left.st_size != right.st_size:
        return False
    with source.open("rb") as one, target.open("rb") as other:
        while chunk := one.read(_CHUNK):
            if chunk != other.read(_CHUNK):
                return False
    return True


def _transfer(source: Path, target: Path, library: LibrarySettings) -> None:
    if library.transfer_mode is TransferMode.HARDLINK:
        try:
            os.link(source, target, follow_symlinks=False)
            return
        except OSError:
            pass  # another disk, or a file system without links: copy
    part = target.with_name(f".{target.name}.part")
    try:
        shutil.copyfile(source, part, follow_symlinks=False)
        _chmod(part, int(library.file_mode, 8))
        part.replace(target)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise FilingError(f"Das E-Book ließ sich nicht kopieren: {exc.strerror}") from exc


def _chmod(path: Path, mode: int) -> None:
    with contextlib.suppress(OSError):  # some shares do not allow it: the file is there anyway
        path.chmod(mode)
