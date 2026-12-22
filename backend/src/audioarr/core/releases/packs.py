"""Collection releases (AP-049): one torrent with several volumes of a series.

Pure functions: what a release name says about the volumes in it, which parts of a finished
download are volumes, and which part is which volume. The database side is in
``core/packs.py``.

**Volumes of a pack** come from the name: "Das Rad der Zeit 1-3", "Band 1 bis 3", "Bände
1-14", "Books 1-5". A pack without a range ("Box Set", "Gesamtausgabe") counts as a pack with
unknown volumes: it is never downloaded without a person.

**Parts of a download:** below single wrapper folders, every folder with audio files in it and
every audio file directly in the folder is one part ("01 - Drohende Schatten/",
"Band 2.m4b"). More loose audio files than the pack has volumes are the tracks of a book, not
volumes. A pack whose volumes are not separated (all chapters of all volumes in one folder)
has no parts and needs a person.

**Which part is which volume:** a number with a word like "Band", "Book" or "Teil", else a
leading number, else the only number in the name that is one of the pack's volumes; or the
title of a volume. Disc, chapter and track numbers ("CD 1", "Kapitel 2") are no volumes. Each
volume gets at most one part and each part at most one volume; what is unclear is left out
rather than guessed.
"""

import os
import re
import stat
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from audioarr.core.catalog import is_omnibus_position, position_sort
from audioarr.core.library.scanner import AUDIO_EXTENSIONS
from audioarr.core.releases.parser import ParsedRelease
from audioarr.core.releases.scoring import name_fits_book

MAX_VOLUMES = 60
"""A range wider than this is not a range of volumes ("1-100" is something else)."""

_PACK_WORDS = re.compile(
    r"\b(box ?set|sammelband|sammelbox|gesamtausgabe|complete series|collection|bundle|"
    r"komplette serie|alle b(ae|ä)nde)\b",
    re.IGNORECASE,
)
_RANGE = re.compile(
    r"(?<![\d.,])(\d{1,3})\s*(?:-|\u2013|\u2014|bis|to|und|&)\s*(\d{1,3})(?![\d.,])",
    re.IGNORECASE,
)
_NOT_VOLUMES = re.compile(
    r"\b(?:cds?|discs?|disks?|kapitel|chapters?|tracks?|kbps|kbit)\W*$", re.IGNORECASE
)
"""Before a range: "CD 1-12" are the discs of one book, not volumes."""
_NOT_VOLUMES_AFTER = re.compile(r"^\s*(?:kbps|kbit|kb/s|khz|mb|gb|min|std|h)\b", re.IGNORECASE)
"""After a range: "64-96 kbps" is a bitrate."""
_VOLUME_WORD = re.compile(
    r"\b(?:b(?:ae|ä)nde?|bd|b(?:ue|ü)cher|buch|books?|teile?|folgen?|vol(?:ume)?s?|"
    r"episoden?|parts?|nr|no)\.?\s*#?\s*(\d{1,3}(?:[.,]5)?)(?![\d])",
    re.IGNORECASE,
)
_TRACK = re.compile(
    r"\b(?:cds?|discs?|disks?|kapitel|kap|chapters?|tracks?)\.?\s*#?\s*\d{1,3}(?![\d])",
    re.IGNORECASE,
)
"""In a part name: "CD 1", "Kapitel 2" are a disc or a chapter, not a volume."""
_LEADING = re.compile(r"^\s*[\[(]?(\d{1,3})(?![\d.,])")
_NUMBER = re.compile(r"(?<![\d.,])(\d{1,3})(?![\d.,])")


@dataclass(frozen=True)
class Pack:
    """What a release name says about the volumes in it."""

    positions: tuple[str, ...]
    """Volume positions ("1", "2", "3"). Empty: a pack, volumes unknown."""


@dataclass(frozen=True)
class PackPart:
    """A folder or an audio file of a download that holds one volume."""

    name: str
    """Without the extension for files."""
    path: str


@dataclass(frozen=True)
class Volume:
    key: int
    """Whatever the caller uses to find the volume again, e.g. the book id."""
    position: str
    title: str


def pack_of(title: str, parsed: ParsedRelease) -> Pack | None:
    """The pack a release name describes, or ``None`` for a single volume."""
    if is_omnibus_position(parsed.series_position):
        positions = _range(parsed.series_position or "")
        if positions:
            return Pack(positions)
    found = _range(title)
    if found:
        return Pack(found)
    if _PACK_WORDS.search(title):
        return Pack(())
    return None


def _range(text: str) -> tuple[str, ...]:
    for match in _RANGE.finditer(text):
        if _NOT_VOLUMES.search(text[: match.start()]) or _NOT_VOLUMES_AFTER.match(
            text[match.end() :]
        ):
            continue
        first, last = int(match.group(1)), int(match.group(2))
        if 1 <= first < last and last - first < MAX_VOLUMES:
            return tuple(str(number) for number in range(first, last + 1))
    return ()


def contains(pack: Pack, position: str | None) -> bool:
    """Whether the pack holds this volume. Unknown volumes hold nothing for sure."""
    wanted = position_sort(position)
    return wanted is not None and any(position_sort(p) == wanted for p in pack.positions)


def find_parts(root: str, max_files: int) -> list[PackPart]:
    """The parts of a finished download, one per volume. Blocking: run it in a thread.

    Single wrapper folders are skipped. Hidden entries and symbolic links are left out. Loose
    audio files are parts only if there are at most ``max_files`` of them (the number of
    volumes); more are the tracks of one book.
    """
    current = Path(root)
    if not current.is_dir():
        return []
    for _ in range(3):
        folders, files = _children(current)
        if len(folders) == 1 and not files:
            current = folders[0]
            continue
        break
    folders, files = _children(current)
    parts = [PackPart(folder.name, str(folder)) for folder in folders if _has_audio(folder)]
    if len(files) <= max_files:
        parts.extend(PackPart(file.stem, str(file)) for file in files)
    return sorted(parts, key=lambda part: part.name.casefold())


def _children(folder: Path) -> tuple[list[Path], list[Path]]:
    folders: list[Path] = []
    files: list[Path] = []
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return folders, files
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            mode = entry.stat(follow_symlinks=False).st_mode
        except OSError:
            continue
        if stat.S_ISDIR(mode):
            folders.append(Path(entry.path))
        elif stat.S_ISREG(mode) and Path(entry.name).suffix.lower() in AUDIO_EXTENSIONS:
            files.append(Path(entry.path))
    return folders, files


def _has_audio(folder: Path, depth: int = 0) -> bool:
    folders, files = _children(folder)
    if files:
        return True
    return depth < 3 and any(_has_audio(child, depth + 1) for child in folders)


def part_position(name: str, positions: Iterable[str]) -> str | None:
    """The volume position a part name gives, if it is one of ``positions``."""
    expected = {position_sort(position): position for position in positions}
    expected.pop(None, None)

    def known(number: str) -> str | None:
        return expected.get(position_sort(number))

    name = _TRACK.sub(" ", name)
    for match in _VOLUME_WORD.finditer(name):
        found = known(match.group(1))
        if found is not None:
            return found
    leading = _LEADING.match(name)
    if leading and (found := known(leading.group(1))) is not None:
        return found
    numbers = {known(match.group(1)) for match in _NUMBER.finditer(name)} - {None}
    return numbers.pop() if len(numbers) == 1 else None


def assign_parts(parts: Sequence[PackPart], volumes: Sequence[Volume]) -> dict[int, PackPart]:
    """Which part is which volume, by volume key. Unclear parts and volumes are left out."""
    by_position = {position_sort(volume.position): volume for volume in volumes}
    positions = [volume.position for volume in volumes]
    chosen: dict[int, list[PackPart]] = {}
    for part in parts:
        volume = _volume_of(part, by_position, positions, volumes)
        if volume is not None:
            chosen.setdefault(volume.key, []).append(part)
    return {key: found[0] for key, found in chosen.items() if len(found) == 1}


def _volume_of(
    part: PackPart,
    by_position: dict[float | None, Volume],
    positions: list[str],
    volumes: Sequence[Volume],
) -> Volume | None:
    titled = [volume for volume in volumes if name_fits_book(part.name, volume.title, ())]
    by_title = max(titled, key=lambda volume: len(volume.title)) if titled else None
    position = part_position(part.name, positions)
    by_number = by_position.get(position_sort(position)) if position is not None else None
    if by_number is not None and by_title is not None and by_number.key != by_title.key:
        # "02 - Drohende Schatten": the number and the title say different things.
        return None
    return by_number or by_title
