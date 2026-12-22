"""Whether the chapter marks of a book are usable (``docs/kapitel.md``).

Looks at what Audiobookshelf plays: the chapters of the book and the lengths of its audio
files. Pure functions: no database, no network, no files.

- ``missing``: no chapters, or one chapter for a whole book.
- ``broken``: the times are wrong (chapters overlap, lie behind the end of the audio, stop long
  before it, or leave holes).
- ``tracks``: the chapters are only the audio files, with names that say nothing ("Track 07").
  Audiobookshelf makes these up for a book of several files without chapters of its own.
"""

from collections.abc import Sequence
from enum import StrEnum
from itertools import pairwise

from pydantic import BaseModel, ConfigDict, Field

from audioarr.core.m4b.chapters import names_say_nothing
from audioarr.integrations.library.base import LibraryChapter

MIN_BOOK_SECONDS = 30 * 60.0
"""A shorter recording is fine with one chapter or none."""
OVERLAP_TOLERANCE = 1.0
"""Seconds a chapter may start before the previous one ends."""
GAP_TOLERANCE = 10.0
"""Seconds without a chapter, before the first one or between two, that still count as none."""
END_TOLERANCE = 30.0
END_SHARE = 0.005
"""The last chapter may end this long before the audio does: 30 s or 0.5 %, the larger."""
BEYOND_TOLERANCE = 5.0
"""Seconds a chapter may reach past the end of the audio."""
TRACK_TOLERANCE = 1.0
"""Seconds a chapter may differ from a file boundary and still be that file."""


class ChapterStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"
    BROKEN = "broken"
    TRACKS = "tracks"


class ChapterCode(StrEnum):
    NONE = "none"
    """The book has no chapters."""
    SINGLE = "single"
    """One chapter for the whole book."""
    OVERLAP = "overlap"
    """Chapters are out of order or start before the previous one ended."""
    EMPTY = "empty"
    """Chapters without length."""
    BEYOND_END = "beyond_end"
    """Chapters lie behind the end of the audio."""
    ENDS_EARLY = "ends_early"
    """The last chapter stops long before the audio does."""
    GAP = "gap"
    """Stretches without a chapter, before the first one or between two."""
    TRACK_NAMES = "track_names"
    """One chapter per audio file, and no name says more than a number."""


class ChapterFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: ChapterCode
    count: int | None = None
    """How many chapters (or holes) are affected."""
    seconds: float | None = None
    """How much audio is affected."""


class ChapterVerdict(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: ChapterStatus
    findings: list[ChapterFinding] = Field(default_factory=list)
    chapter_count: int = 0
    duration: float | None = None
    """Length of the audio in seconds, if known."""


def audio_duration(file_durations: Sequence[float | None], fallback: float | None) -> float | None:
    """Length of the book: the sum of its files, or what the library server says."""
    known = [duration for duration in file_durations if duration and duration > 0]
    if known and len(known) == len(file_durations):
        return sum(known)
    return fallback if fallback and fallback > 0 else None


def _timing_findings(
    chapters: Sequence[LibraryChapter], duration: float | None
) -> list[ChapterFinding]:
    findings: list[ChapterFinding] = []
    empty = sum(1 for chapter in chapters if chapter.end <= chapter.start)
    if empty:
        findings.append(ChapterFinding(code=ChapterCode.EMPTY, count=empty))
    overlaps = sum(
        1
        for previous, chapter in pairwise(chapters)
        if chapter.start < previous.start or chapter.start < previous.end - OVERLAP_TOLERANCE
    )
    if overlaps:
        findings.append(ChapterFinding(code=ChapterCode.OVERLAP, count=overlaps))
    if duration is not None:
        beyond = sum(
            1
            for chapter in chapters
            if chapter.start >= duration + OVERLAP_TOLERANCE
            or chapter.end > duration + BEYOND_TOLERANCE
        )
        if beyond:
            findings.append(ChapterFinding(code=ChapterCode.BEYOND_END, count=beyond))
        left = duration - max(chapter.end for chapter in chapters)
        if left > max(END_TOLERANCE, END_SHARE * duration):
            findings.append(ChapterFinding(code=ChapterCode.ENDS_EARLY, seconds=round(left, 1)))
    ordered = sorted(chapters, key=lambda chapter: chapter.start)
    holes = [ordered[0].start] + [
        chapter.start - previous.end for previous, chapter in pairwise(ordered)
    ]
    holes = [hole for hole in holes if hole > GAP_TOLERANCE]
    if holes:
        findings.append(
            ChapterFinding(code=ChapterCode.GAP, count=len(holes), seconds=round(sum(holes), 1))
        )
    return findings


def _are_the_files(chapters: Sequence[LibraryChapter], file_durations: Sequence[float]) -> bool:
    """Whether each chapter is exactly one audio file."""
    if len(chapters) < 2 or len(chapters) != len(file_durations):
        return False
    offset = 0.0
    for chapter, length in zip(chapters, file_durations, strict=True):
        if abs(chapter.start - offset) > TRACK_TOLERANCE:
            return False
        offset += length
        if abs(chapter.end - offset) > TRACK_TOLERANCE:
            return False
    return True


def inspect_chapters(
    chapters: Sequence[LibraryChapter],
    *,
    file_durations: Sequence[float | None] = (),
    duration: float | None = None,
    context: Sequence[str] = (),
) -> ChapterVerdict:
    """Judge the chapters of one book.

    ``chapters`` as the library server plays them, ``file_durations`` the lengths of its audio
    files in play order, ``duration`` the length the server reports for the book, ``context``
    book title, series and authors (they do not make a chapter name meaningful).
    """
    length = audio_duration(file_durations, duration)
    count = len(chapters)
    long_enough = length is None or length >= MIN_BOOK_SECONDS

    def verdict(status: ChapterStatus, *findings: ChapterFinding) -> ChapterVerdict:
        return ChapterVerdict(
            status=status, findings=list(findings), chapter_count=count, duration=length
        )

    if count == 0:
        if long_enough:
            return verdict(ChapterStatus.MISSING, ChapterFinding(code=ChapterCode.NONE))
        return verdict(ChapterStatus.OK)
    if count == 1:
        if long_enough:
            return verdict(
                ChapterStatus.MISSING, ChapterFinding(code=ChapterCode.SINGLE, seconds=length)
            )
        return verdict(ChapterStatus.OK)
    findings = _timing_findings(chapters, length)
    if findings:
        return verdict(ChapterStatus.BROKEN, *findings)
    lengths = [duration or 0.0 for duration in file_durations]
    if _are_the_files(chapters, lengths) and names_say_nothing(
        [chapter.title for chapter in chapters], context=context
    ):
        return verdict(
            ChapterStatus.TRACKS, ChapterFinding(code=ChapterCode.TRACK_NAMES, count=count)
        )
    return verdict(ChapterStatus.OK)
