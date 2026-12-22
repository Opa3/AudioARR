"""Chapters for the merged M4B (AP-076).

The chapter interface other parts of AudioARR build on, for example the AI suggestion of chapter
names (AP-102):

- ``prepare_chapters`` picks the chapters from the sources in the order of the import concept:
  chapters inside the files, then the file boundaries with the titles from the file tags, then
  the Audible chapters if their total length fits the audio. Names that say nothing ("Track 03",
  "Stadt des Verderbens - 001") become "Kapitel N" / "Chapter N".
- ``ChapterPlan`` is JSON-ready and stored with the conversion. ``generic`` marks the names a
  person (or an AI suggestion confirmed by a person) may want to improve.
- ``rename_chapters`` takes new names for the same chapters. The timing never changes.

Pure functions: no database, no network, no files.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from audioarr.core.types import Language
from audioarr.integrations.metadata.base import Chapter

CATALOG_TOLERANCE = 30.0
"""Seconds. Catalog chapters are used only if they end this close to the end of the audio."""
MAX_TITLE_LENGTH = 200

_GENERIC_WORDS = frozenset(
    {
        "track",
        "tracks",
        "titel",
        "title",
        "teil",
        "part",
        "pt",
        "kapitel",
        "kap",
        "chapter",
        "chap",
        "ch",
        "cd",
        "disc",
        "disk",
        "side",
        "seite",
        "von",
        "of",
        "aus",
        "datei",
        "file",
        "audio",
        "audiobook",
        "hörbuch",
        "hoerbuch",
        "folge",
        "abschnitt",
        "section",
        "segment",
        "nr",
        "no",
        "unabridged",
        "ungekürzt",
        "ungekuerzt",
        "mp3",
        "m4a",
        "m4b",
        "aac",
    }
)
_ROMAN = re.compile(r"^(?=[ivxlc])c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$")
"""Roman numbers up to 399, so that words like "civil" stay names."""
_SEPARATORS = re.compile(
    r"[\s_\-.,:;!?/\\|()\[\]{}#'\"*+=~\u2013\u2014\u201a\u2018\u2019\u201e\u201c\u201d]+"
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class ChapterSource(StrEnum):
    EMBEDDED = "embedded"
    """Chapters stored inside the audio files."""
    FILES = "files"
    """One chapter per file, named after the title tag of the file."""
    CATALOG = "catalog"
    """Chapters from Audible for the edition, because their length fits."""
    NUMBERED = "numbered"
    """No source had names worth keeping: boundaries of the best source, "Kapitel N"."""
    MANUAL = "manual"
    """Names confirmed by a person."""


class PreparedChapter(BaseModel):
    model_config = ConfigDict(frozen=True)

    start: float
    """Seconds from the start of the book."""
    end: float
    title: str
    generic: bool = False
    """The name says nothing beyond a number."""


class ChapterPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: ChapterSource
    chapters: list[PreparedChapter] = Field(default_factory=list)
    duration: float
    """Length of the audio the chapters cover, in seconds."""
    language: Language | None = None

    @property
    def all_generic(self) -> bool:
        return all(chapter.generic for chapter in self.chapters)


class ChapterFile(BaseModel):
    """What ``prepare_chapters`` needs to know about one audio file, in play order."""

    model_config = ConfigDict(frozen=True)

    duration: float
    name: str = ""
    """File name, used when there is no title tag."""
    tag_title: str | None = None
    chapters: list[PreparedChapter] = Field(default_factory=list)
    """Chapters embedded in the file, in seconds from the start of the file."""


def chapter_word(language: Language | None) -> str:
    return "Chapter" if language is Language.EN else "Kapitel"


def numbered_title(index: int, language: Language | None) -> str:
    return f"{chapter_word(language)} {index}"


def _words(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).casefold()
    return [word for word in _SEPARATORS.split(text) if word]


def is_generic_title(title: str | None, *, context: Iterable[str] = ()) -> bool:
    """Whether a chapter name says nothing beyond a number.

    ``context`` holds names that do not count either because every file carries them: the book
    title, the series, the authors. "Stadt des Verderbens - 001" is generic for the book
    "Stadt des Verderbens", "01 - Prolog" is not.
    """
    words = _words(title or "")
    if not words:
        return True
    for phrase in sorted({tuple(_words(text)) for text in context if text}, key=len, reverse=True):
        if not phrase:
            continue
        size = len(phrase)
        index = 0
        kept: list[str] = []
        while index < len(words):
            if tuple(words[index : index + size]) == phrase:
                index += size
                continue
            kept.append(words[index])
            index += 1
        words = kept
    for word in words:
        if word in _GENERIC_WORDS or _ROMAN.match(word):
            continue
        if any(character.isdigit() for character in word) and not any(
            character.isalpha() for character in word.strip("0123456789")
        ):
            continue
        # A number glued to a generic word: "track03", "cd2", "teil1".
        stripped = word.rstrip("0123456789")
        if stripped != word and stripped in _GENERIC_WORDS:
            continue
        return False
    return True


def _clean(title: str | None) -> str:
    text = _CONTROL.sub(" ", unicodedata.normalize("NFC", title or ""))
    return " ".join(text.split())[:MAX_TITLE_LENGTH]


def _file_title(file: ChapterFile) -> str:
    if file.tag_title and file.tag_title.strip():
        return _clean(file.tag_title)
    name = file.name.rsplit("/", 1)[-1]
    return _clean(name.rsplit(".", 1)[0] if "." in name else name)


def _embedded(files: Sequence[ChapterFile]) -> list[PreparedChapter]:
    """The chapters of all files on one time line. A file without chapters is one chapter."""
    chapters: list[PreparedChapter] = []
    offset = 0.0
    for file in files:
        if file.chapters:
            for chapter in sorted(file.chapters, key=lambda found: found.start):
                start = offset + max(0.0, chapter.start)
                end = offset + min(file.duration, max(chapter.end, chapter.start))
                if end > start:
                    chapters.append(PreparedChapter(start=start, end=end, title=chapter.title))
        else:
            chapters.append(
                PreparedChapter(start=offset, end=offset + file.duration, title=_file_title(file))
            )
        offset += file.duration
    return chapters


def _per_file(files: Sequence[ChapterFile]) -> list[PreparedChapter]:
    chapters: list[PreparedChapter] = []
    offset = 0.0
    for file in files:
        chapters.append(
            PreparedChapter(start=offset, end=offset + file.duration, title=_file_title(file))
        )
        offset += file.duration
    return chapters


def _from_catalog(catalog: Sequence[Chapter], duration: float) -> list[PreparedChapter]:
    """Audible chapters, if they end within ``CATALOG_TOLERANCE`` of the end of the audio."""
    if not catalog or duration <= 0:
        return []
    ordered = sorted(catalog, key=lambda chapter: chapter.start_ms)
    end = max(chapter.start_ms + chapter.length_ms for chapter in ordered) / 1000
    if abs(end - duration) > CATALOG_TOLERANCE:
        return []
    chapters = []
    for index, chapter in enumerate(ordered):
        start = chapter.start_ms / 1000
        # The last chapter ends with the audio, so no second is lost or invented.
        stop = (
            duration if index == len(ordered) - 1 else (chapter.start_ms + chapter.length_ms) / 1000
        )
        stop = min(stop, duration)
        if stop > start:
            chapters.append(PreparedChapter(start=start, end=stop, title=_clean(chapter.title)))
    return chapters


def _mark(chapters: list[PreparedChapter], context: Sequence[str]) -> list[PreparedChapter]:
    """Set ``generic``. Names that all chapters share apart from numbers count as generic."""
    marked = [
        chapter.model_copy(update={"generic": is_generic_title(chapter.title, context=context)})
        for chapter in chapters
    ]
    if len(marked) >= 2:
        stems = {
            " ".join(word for word in _words(chapter.title) if not word.isdigit())
            for chapter in marked
        }
        if len(stems) == 1:
            marked = [chapter.model_copy(update={"generic": True}) for chapter in marked]
    return marked


def names_say_nothing(titles: Sequence[str], *, context: Sequence[str] = ()) -> bool:
    """Whether no name in a set of chapters says more than a number.

    The same judgement as for a merged file: generic names, and names that all chapters share
    apart from numbers. For the check of the chapters in the library (``core/chapters``).
    """
    chapters = [
        PreparedChapter(start=float(index), end=float(index + 1), title=_clean(title))
        for index, title in enumerate(titles)
    ]
    return all(chapter.generic for chapter in _mark(chapters, context))


def _numbered(chapters: list[PreparedChapter], language: Language | None) -> list[PreparedChapter]:
    """Generic names become "Kapitel N"; names worth keeping stay."""
    return [
        chapter.model_copy(update={"title": numbered_title(index, language), "generic": True})
        if chapter.generic or not chapter.title
        else chapter
        for index, chapter in enumerate(chapters, start=1)
    ]


def prepare_chapters(
    files: Sequence[ChapterFile],
    *,
    catalog: Sequence[Chapter] = (),
    language: Language | None = None,
    context: Sequence[str] = (),
) -> ChapterPlan:
    """Chapters for the merged file, from the best source (see the module description).

    ``files`` are the audio files in play order, ``catalog`` the chapters Audible lists for the
    edition, ``context`` book title, series and authors (they do not make a name meaningful).
    """
    duration = sum(file.duration for file in files)
    embedded = _mark(_embedded(files), context) if any(file.chapters for file in files) else []
    per_file = _mark(_per_file(files), context)
    from_catalog = _mark(_from_catalog(catalog, duration), context)

    def plan(source: ChapterSource, chapters: list[PreparedChapter]) -> ChapterPlan:
        return ChapterPlan(
            source=source,
            chapters=_numbered(chapters, language),
            duration=duration,
            language=language,
        )

    named = (
        (ChapterSource.EMBEDDED, embedded if len(embedded) >= 2 else []),
        (ChapterSource.FILES, per_file if len(per_file) >= 2 else []),
        (ChapterSource.CATALOG, from_catalog),
    )
    for source, chapters in named:
        if chapters and not all(chapter.generic for chapter in chapters):
            return plan(source, chapters)
    # Nothing has names worth keeping: take the best boundaries and number them. Embedded
    # chapters are exact, Audible's are real chapters, file boundaries are often arbitrary.
    for chapters in (embedded if len(embedded) >= 2 else [], from_catalog, per_file):
        if chapters:
            return plan(ChapterSource.NUMBERED, chapters)
    return ChapterPlan(source=ChapterSource.NUMBERED, duration=duration, language=language)


def rename_chapters(
    plan: ChapterPlan, titles: Sequence[str], *, context: Sequence[str] = ()
) -> ChapterPlan:
    """The same chapters with new names, as a person confirmed them.

    Raises ``ValueError`` if the number of names does not match or a name is empty.
    """
    if len(titles) != len(plan.chapters):
        raise ValueError(f"expected {len(plan.chapters)} chapter names, got {len(titles)}")
    renamed = []
    for index, (chapter, title) in enumerate(zip(plan.chapters, titles, strict=True), start=1):
        cleaned = _clean(title)
        if not cleaned:
            raise ValueError(f"chapter {index} has no name")
        renamed.append(
            chapter.model_copy(
                update={"title": cleaned, "generic": is_generic_title(cleaned, context=context)}
            )
        )
    return plan.model_copy(update={"source": ChapterSource.MANUAL, "chapters": renamed})
