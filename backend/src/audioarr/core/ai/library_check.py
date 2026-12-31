"""AI check of the library (UP-26, AP-260 to AP-263).

For one book folder:

1. AudioARR reads the folder itself (file names, tags and length of the audio files, read only)
   and compares it with the catalog entry linked to it: runtime, language, narrator, abridged,
   audio drama, and what the check of the library found about series and volume (``doubts``,
   AP-261). These rules need no language model.
2. The model reads the folder: which book it holds, whether the linked catalog entry is that
   book, and search terms for Audible (AP-260).
3. For a folder without a catalog entry, or one whose entry the model doubts, AudioARR searches
   Audible with those terms and the model picks the edition the folder holds among the hits.
4. Where the model names another volume number than the catalog (series disagreements, AP-262),
   that becomes a suggestion as well.
5. The model says which series the book belongs to, by fixed rules (``TASK_READ``) and with
   the names the catalog and the library already use. For a linked book it confirmed, that is
   the ``series_decision``: the check of the library takes it for books no source knows a
   volume number for (``library/review.py``, kept by ``jobs/ai.py``).

Suggestions (``guard.py``): the person links a candidate through
``POST /api/v1/inventory/items/{id}/link`` and corrects a volume number through
``PATCH /api/v1/series/{id}/books/{id}``. One exception, with ``library.auto_match``: a folder
without a book is linked on its own when the answer is sure and passes hard checks
(``core/library/automatch``). Limits (AP-263): at most ``MAX_ITEMS`` folders per
request, one folder after the other, and the daily and monthly limits of the AI settings.
"""

import asyncio
import os
import re
import stat
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.ai.guard import Data
from audioarr.core.ai.service import AiAnswer, AiRequest, AiService
from audioarr.core.catalog import clean_position
from audioarr.core.importer.ffprobe import FfprobeError, ProbeResult, run_ffprobe
from audioarr.core.importer.naming import same_person, series_key, without_language_suffix
from audioarr.core.library import split_books
from audioarr.core.library.inventory import server_minutes
from audioarr.core.library.scanner import AUDIO_EXTENSIONS, parse_folder_names
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import EditionKind, Language
from audioarr.db.models import (
    Book,
    BookAuthor,
    Edition,
    LibraryCheck,
    LibraryItem,
    SeriesBook,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

FEATURE = "library_check"
MAX_ITEMS = 10
"""Folders per request (AP-263). They are checked one after the other."""
MAX_FILE_NAMES = 40
MAX_PROBED = 150
"""Audio files whose length is read. A book with more files gets no length."""
MAX_QUERIES = 3
MAX_CANDIDATES = 8
MAX_SERIES = 40
"""Series folders of the author named to the model."""
REVISION = 2
"""What a check answers. 2: with ``series_decision``, read by the rules of ``TASK_READ`` for
the series. An older result does not decide the series of a book."""
RUNTIME_TOLERANCE = 0.1
RUNTIME_MIN_MINUTES = 10
TAG_KEYS = (
    "title",
    "album",
    "artist",
    "album_artist",
    "composer",
    "genre",
    "date",
    "language",
    "series",
    "series-part",
    "mvnm",
    "mvin",
    "grouping",
    "comment",
)

type Prober = Callable[[Path], ProbeResult]

TASK_READ = """\
The <data kind="folder"> element describes one book folder of an audiobook library: its path \
(author, series and book folders), the names of its files, tags of the first audio file, the \
length of all audio files, and what its metadata.json and Audiobookshelf say. A \
<data kind="catalog"> element, if present, is the book AudioARR has linked to the folder. The \
<data kind="doubts"> element, if present, lists what AudioARR's own checks found suspicious. The \
<data kind="series"> element, if present, names the series the catalog lists the book in and \
the series of this author the library already has folders for.

Work out which audiobook the folder holds:
- title, authors, language ("de" or "en"), narrators, abridged (true, false or null when \
unknown), dramatized (true for a dramatised production, "Hörspiel"; false for a reading).
- series, position: the series the book belongs to and its volume number there, numbered as \
in the language of the folder. Always decide by the same rules:
  - A volume of a series: that series by its official name, as the publisher and the audiobook \
shops name it for the edition in the language of the folder, and its number.
  - A book that officially belongs to one series without a number of its own (a companion \
volume, a special, a series whose volumes are not numbered): that series, position null.
  - A standalone book, and a collection or anthology that spans several series or belongs to \
none: series null, position null.
  - A folder that only groups books ("Collections", "Standalones", "Einzelbände", \
"Sonstiges") is not a series, whatever metadata.json or Audiobookshelf call it. A shop that \
files a collection under one of the series it touches does not make it a volume of that series.
  - When the book belongs to a series the <data kind="series"> element names, answer with \
exactly that name, so that one series always has one name.
- linked: "yes" if the catalog entry is this book (same work, same language, same kind of \
edition), "no" if it is clearly another book or another edition, "unclear" when the material \
does not decide, "none" when there is no catalog entry.
- queries: up to three search terms for the Audible catalog that would find this edition, the \
most specific first (title and author; add "Hörspiel" or the narrator when that tells editions \
apart). Leave it empty when linked is "yes".
- reason: one or two short sentences in German on what your reading is based on, mentioning \
the doubts if there are any."""

TASK_CHOOSE = """\
The <data kind="folder_reading"> element is what a book folder holds according to a first \
reading, the <data kind="folder"> element the folder itself. The <data kind="candidate"> \
elements are editions from the Audible catalog; their ref attribute is the ASIN.

Pick the edition the folder holds: the same work, the same language, the same kind (reading or \
dramatised), abridged or not, and a runtime close to the length of the folder where both are \
known. When none of them fits, answer asin null.
- asin: the ASIN of the edition, or null.
- confidence: "high" only when title, author, language and kind of edition clearly fit, \
"medium" when one of them is uncertain, else "low". For a folder without a catalog entry a \
"high" answer is applied on its own, so never give it for a different work by the same author.
- position: the volume number of the book in its series, if the material shows it.
- reason: one or two short sentences in German.

A long book is often sold in parts, under the name of its series instead of its own title \
("... 1" and "... 2", numbered "1.1" and "1.2"). That is the same work. A folder holds such a \
part when its length matches it, and none of them when it is much longer: then it holds the \
whole book."""


# --- what is checked ----------------------------------------------------------------------


class FolderLook(BaseModel):
    """What AudioARR reads in the folder itself."""

    found: bool
    file_names: list[str] = Field(default_factory=list)
    """The first file names, audio files first, relative to the book folder."""
    files: int = 0
    audio_files: int = 0
    duration_minutes: int | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    """Tags of the first audio file that say something about the book."""


type DoubtCode = Literal["runtime", "language", "narrator", "abridged", "dramatized", "sources"]


class Doubt(BaseModel):
    code: DoubtCode
    detail: str
    """In German, e.g. "Ordner 8:12 h, Katalog 10:30 h"."""


class CatalogFacts(BaseModel):
    book_id: int
    edition_id: int | None
    title: str
    authors: list[str]
    series_id: int | None
    series: str | None
    position: str | None
    position_locked: bool
    language: Language
    asin: str | None
    narrators: list[str]
    runtime_minutes: int | None
    abridged: bool | None
    kind: EditionKind | None


# --- what the model answers ---------------------------------------------------------------


class FolderReading(AiAnswer):
    """First call: what the folder holds."""

    title: str | None = None
    authors: list[str] = Field(default_factory=list)
    series: str | None = None
    position: str | None = None
    language: Literal["de", "en"] | None = None
    narrators: list[str] = Field(default_factory=list)
    abridged: bool | None = None
    dramatized: bool | None = None
    linked: Literal["yes", "no", "unclear", "none"]
    queries: list[str] = Field(default_factory=list)
    reason: str


class CandidateChoice(AiAnswer):
    """Second call: which search hit it is."""

    asin: str | None = None
    confidence: Literal["high", "medium", "low"]
    position: str | None = None
    reason: str


# --- what the API returns -----------------------------------------------------------------


class Candidate(BaseModel):
    asin: str
    title: str
    subtitle: str | None
    authors: list[str]
    narrators: list[str]
    series: str | None
    position: str | None
    language: Language | None
    runtime_minutes: int | None
    abridged: bool | None
    kind: EditionKind | None
    release_date: str | None
    cover_url: str | None
    linked: bool
    """The edition the folder is linked to now."""


class SeriesDecision(BaseModel):
    """Which series the book belongs to, as the model decided by the rules of ``TASK_READ``."""

    series: str | None
    """``None``: a standalone book, or a collection that belongs to no single series."""
    position: str | None
    """The volume number, if the model named a valid one."""


class PositionSuggestion(BaseModel):
    series_id: int
    series: str
    book_id: int
    current: str | None
    suggested: str


type Verdict = Literal["confirmed", "doubtful", "wrong", "identified", "unknown"]


class LibraryCheckAdvice(BaseModel):
    """The checked answer for one folder, as the API returns it."""

    library_item_id: int
    path: str
    folder: FolderLook
    catalog: CatalogFacts | None
    doubts: list[Doubt]
    reading: FolderReading
    verdict: Verdict
    """``confirmed``: the linked entry is right. ``doubtful``: the model cannot tell.
    ``wrong``: the linked entry is another book. ``identified``: a folder without entry, an
    edition fits. ``unknown``: no edition fits."""
    reason: str
    candidates: list[Candidate]
    best_asin: str | None
    """Among ``candidates``; ``None`` when none fits or the linked entry is right."""
    confidence: Literal["high", "medium", "low"] | None
    choice_reason: str | None
    position: PositionSuggestion | None
    series_decision: SeriesDecision | None = None
    """For a linked book the model confirmed. The check of the library uses it when no source
    knows a volume number. ``None``: the link is not confirmed, so nothing is decided."""
    revision: int = REVISION
    problems: list[str]
    """Searches at Audible that failed; the advice is based on the rest."""
    linked_automatically: bool = False
    """The folder was linked to ``best_asin`` without a person (``core/library/automatch``)."""
    model: str
    call_ids: list[int]


class LibraryCheckError(Exception):
    """Nothing to check. The message is shown in the UI."""


# --- reading the folder -------------------------------------------------------------------


def read_folder(
    root: Path, rel_path: str, *, probe: Prober = run_ffprobe, max_probed: int = MAX_PROBED
) -> FolderLook:
    """File names, tags and length of a book folder. Only reads; follows no links. The length
    stays unknown for more than ``max_probed`` audio files."""
    base = Path(root)
    folder = base / rel_path
    try:
        info = folder.lstat()
        inside = folder.resolve().is_relative_to(base.resolve())
    except OSError:
        return FolderLook(found=False)
    if not inside or stat.S_ISLNK(info.st_mode):
        return FolderLook(found=False)
    if not stat.S_ISDIR(info.st_mode):
        single = [folder] if folder.suffix.lower() in AUDIO_EXTENSIONS else []
        return _look([folder.name], single, probe, max_probed)
    names: list[str] = []
    audio: list[Path] = []
    for directory, folders, files in os.walk(folder, followlinks=False):
        folders.sort()
        for name in sorted(files):
            path = Path(directory) / name
            rel = str(path.relative_to(folder))
            names.append(rel)
            if path.suffix.lower() in AUDIO_EXTENSIONS and not path.is_symlink():
                audio.append(path)
    return _look(names, audio, probe, max_probed)


def _look(names: list[str], audio: list[Path], probe: Prober, max_probed: int) -> FolderLook:
    audio_names = {path.name for path in audio}
    ordered = sorted(names, key=lambda name: (Path(name).name not in audio_names, name))
    look = FolderLook(
        found=True,
        file_names=ordered[:MAX_FILE_NAMES],
        files=len(names),
        audio_files=len(audio),
    )
    if not audio:
        return look
    seconds = 0.0
    complete = len(audio) <= max_probed
    for index, path in enumerate(audio[:max_probed]):
        try:
            result = probe(path)
        except (FfprobeError, OSError):
            complete = False
            if index == 0:
                break
            continue
        if index == 0:
            look.tags = _tags(result.tags)
        duration = result.audio_duration or result.duration
        if duration is None:
            complete = False
        else:
            seconds += duration
    if complete and seconds > 0:
        look.duration_minutes = round(seconds / 60)
    return look


def _tags(raw: dict[str, str]) -> dict[str, str]:
    tags = {key.lower(): value for key, value in raw.items()}
    return {key: " ".join(tags[key].split())[:300] for key in TAG_KEYS if tags.get(key)}


# --- doubts (rules, no model) -------------------------------------------------------------

_ABRIDGED = re.compile(r"(?<!un)(gekürzt|gekuerzt|abridged)", re.IGNORECASE)
_UNABRIDGED = re.compile(r"ungekürzt|ungekuerzt|unabridged", re.IGNORECASE)
_DRAMA = re.compile(r"hörspiel|hoerspiel|audio ?drama|dramati[sz]", re.IGNORECASE)
_READING = re.compile(r"lesung|gelesen von|read by|narrated by", re.IGNORECASE)


def find_doubts(
    item: LibraryItem, catalog: CatalogFacts | None, look: FolderLook, check: LibraryCheck | None
) -> list[Doubt]:
    """What speaks against the linked catalog entry (AP-261) and between the sources (AP-262)."""
    doubts: list[Doubt] = []
    if check is not None:
        for finding in check.findings or []:
            if finding.get("code") == "sources_disagree":
                doubts.append(Doubt(code="sources", detail=str(finding.get("detail") or "")))
    if catalog is None:
        return doubts
    if look.duration_minutes and catalog.runtime_minutes:
        difference = abs(look.duration_minutes - catalog.runtime_minutes)
        allowed = max(RUNTIME_MIN_MINUTES, catalog.runtime_minutes * RUNTIME_TOLERANCE)
        if difference > allowed:
            doubts.append(
                Doubt(
                    code="runtime",
                    detail=f"Ordner {_hours(look.duration_minutes)}, "
                    f"Katalog {_hours(catalog.runtime_minutes)}",
                )
            )
    if item.language is not None and item.language != catalog.language:
        doubts.append(
            Doubt(
                code="language",
                detail=f"Ordner {item.language.value.upper()}, "
                f"Katalog {catalog.language.value.upper()}",
            )
        )
    narrators = [str(name) for name in (item.detected or {}).get("narrators") or []]
    if (
        narrators
        and catalog.narrators
        and not any(same_person(a, b) for a in narrators for b in catalog.narrators)
    ):
        doubts.append(
            Doubt(
                code="narrator",
                detail=f"Ordner {', '.join(narrators)}, Katalog {', '.join(catalog.narrators)}",
            )
        )
    text = " ".join([item.path, look.tags.get("album", ""), look.tags.get("title", "")])
    if catalog.abridged is False and _ABRIDGED.search(text) and not _UNABRIDGED.search(text):
        doubts.append(Doubt(code="abridged", detail="Ordner: gekürzt, Katalog: ungekürzt"))
    elif catalog.abridged is True and _UNABRIDGED.search(text):
        doubts.append(Doubt(code="abridged", detail="Ordner: ungekürzt, Katalog: gekürzt"))
    genre = look.tags.get("genre", "")
    if catalog.kind is EditionKind.READING and (_DRAMA.search(text) or _DRAMA.search(genre)):
        doubts.append(Doubt(code="dramatized", detail="Ordner: Hörspiel, Katalog: Lesung"))
    elif catalog.kind is EditionKind.AUDIO_DRAMA and _READING.search(text):
        doubts.append(Doubt(code="dramatized", detail="Ordner: Lesung, Katalog: Hörspiel"))
    return doubts


def _hours(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d} h"


# --- the check ----------------------------------------------------------------------------


async def check_item(
    session: AsyncSession,
    ai: AiService,
    metadata: MetadataProvider,
    settings: LibrarySettings,
    item_id: int,
    *,
    actor: str = "system",
    probe: Prober = run_ffprobe,
) -> LibraryCheckAdvice:
    item = await session.scalar(
        select(LibraryItem)
        .where(LibraryItem.id == item_id)
        .options(
            selectinload(LibraryItem.book).options(
                selectinload(Book.author_links).selectinload(BookAuthor.author),
                selectinload(Book.series_links).selectinload(SeriesBook.series),
                selectinload(Book.editions),
            ),
            selectinload(LibraryItem.edition),
        )
    )
    if item is None:
        raise LibraryCheckError(f"Ordner {item_id} gibt es nicht")
    if item.is_missing:
        raise LibraryCheckError(f"„{item.path}“ wurde beim letzten Einlesen nicht gefunden")
    look = await asyncio.to_thread(read_folder, Path(settings.root), item.path, probe=probe)
    if not look.found:
        raise LibraryCheckError(f"„{item.path}“ ist nicht lesbar oder kein echter Ordner")
    if look.duration_minutes is None:
        look.duration_minutes = server_minutes(item.detected)
    check = await session.get(LibraryCheck, item.id)
    catalog = catalog_facts(item)
    doubts = find_doubts(item, catalog, look, check)

    material = [folder_data(item, look)]
    if catalog is not None:
        material.append(catalog_data(catalog))
    named = series_data(item, await _series_folders(session, item))
    if named is not None:
        material.append(named)
    if doubts:
        material.append(
            Data(kind="doubts", text="\n".join(f"{d.code}: {d.detail}" for d in doubts))
        )
    first = await ai.ask(
        AiRequest(
            feature=FEATURE,
            task=TASK_READ,
            data=material,
            output=FolderReading,
            question="Which audiobook does the folder hold?",
            actor=actor,
            book_id=item.book_id,
        )
    )
    reading = first.value
    if catalog is None:
        reading.linked = "none"
    call_ids = [first.call_id]
    model = first.model

    candidates: list[Candidate] = []
    problems: list[str] = []
    choice: CandidateChoice | None = None
    if reading.linked != "yes":
        language = _language(reading, item, catalog)
        found, problems = await _search(metadata, _queries(reading), language)
        if catalog is None:
            found = await _with_parts(metadata, item, found, language, problems)
        current = catalog.asin if catalog else None
        candidates = [candidate(edition, current) for edition in found]
        if candidates:
            second = await ai.ask(
                AiRequest(
                    feature=FEATURE,
                    task=TASK_CHOOSE,
                    data=[
                        reading_data(reading),
                        folder_data(item, look),
                        *(candidate_data(entry) for entry in candidates),
                    ],
                    output=CandidateChoice,
                    question="Which edition does the folder hold?",
                    actor=actor,
                    book_id=item.book_id,
                )
            )
            choice = second.value
            call_ids.append(second.call_id)
            model = second.model

    known = {entry.asin for entry in candidates}
    best = (choice.asin or "").strip().upper() if choice else ""
    best_asin = best if best in known else None
    verdict = _verdict(catalog, reading, best_asin)
    if verdict == "confirmed":
        best_asin = None
    return LibraryCheckAdvice(
        library_item_id=item.id,
        path=item.path,
        folder=look,
        catalog=catalog,
        doubts=doubts,
        reading=reading,
        verdict=verdict,
        reason=reading.reason.strip(),
        candidates=candidates,
        best_asin=best_asin,
        confidence=choice.confidence if choice and best_asin else None,
        choice_reason=choice.reason.strip() if choice else None,
        position=_position(catalog, verdict, reading, choice),
        series_decision=_series_decision(verdict, reading),
        problems=problems,
        model=model,
        call_ids=call_ids,
    )


def _verdict(
    catalog: CatalogFacts | None, reading: FolderReading, best_asin: str | None
) -> Verdict:
    if catalog is None:
        return "identified" if best_asin else "unknown"
    if reading.linked == "yes" or (best_asin is not None and best_asin == catalog.asin):
        return "confirmed"
    if reading.linked == "no":
        return "wrong"
    return "doubtful"


def _position(
    catalog: CatalogFacts | None,
    verdict: Verdict,
    reading: FolderReading,
    choice: CandidateChoice | None,
) -> PositionSuggestion | None:
    """Another volume number for the linked book (AP-262), never over one set by hand."""
    if (
        catalog is None
        or verdict != "confirmed"
        or catalog.series_id is None
        or catalog.series is None
        or catalog.position_locked
    ):
        return None
    named = " ".join((reading.series or "").split())
    if named and series_key(named) != series_key(catalog.series):
        # The number the model names counts in another series.
        own = None
    else:
        own = clean_position(reading.position)
    suggested = own or clean_position(choice.position if choice else None)
    if suggested is None or suggested == catalog.position:
        return None
    return PositionSuggestion(
        series_id=catalog.series_id,
        series=catalog.series,
        book_id=catalog.book_id,
        current=catalog.position,
        suggested=suggested,
    )


_NO_SERIES = frozenset({"", "-", "keine", "keine serie", "none", "null", "n/a"})


def _series_decision(verdict: Verdict, reading: FolderReading) -> SeriesDecision | None:
    """What the model said about the series, once it took the linked book for the right one.
    For another book than the linked one the reading says nothing about the linked one."""
    if verdict != "confirmed":
        return None
    name = " ".join((reading.series or "").split())
    if name.casefold() in _NO_SERIES:
        return SeriesDecision(series=None, position=None)
    return SeriesDecision(series=name, position=clean_position(reading.position))


async def _series_folders(session: AsyncSession, item: LibraryItem) -> list[str]:
    """The series of the author folder the book lies in: folders with a numbered volume. A
    folder that only groups books has none and is left out."""
    author = item.path.split("/")[0]
    paths = await session.scalars(select(LibraryItem.path).where(LibraryItem.is_missing.is_(False)))
    found: dict[str, str] = {}
    for path in paths:
        parts = path.split("/")
        if len(parts) < 3 or parts[0] != author or not all(parts):
            continue
        info = parse_folder_names(tuple(parts[-3:]))
        if info.series and info.sequence:
            found.setdefault(series_key(info.series), without_language_suffix(info.series))
    return sorted(found.values(), key=str.casefold)[:MAX_SERIES]


def _language(
    reading: FolderReading, item: LibraryItem, catalog: CatalogFacts | None
) -> Language | None:
    if reading.language:
        return Language(reading.language)
    if item.language is not None:
        return item.language
    return catalog.language if catalog else None


def _queries(reading: FolderReading) -> list[str]:
    queries = [" ".join(query.split())[:200] for query in reading.queries]
    if reading.title:
        author = reading.authors[0] if reading.authors else ""
        queries.append(f"{reading.title} {author}".strip())
    return [query for query in dict.fromkeys(queries) if query][:MAX_QUERIES]


async def _search(
    metadata: MetadataProvider, queries: Sequence[str], language: Language | None
) -> tuple[list[EditionMetadata], list[str]]:
    found: dict[str, EditionMetadata] = {}
    problems: list[str] = []
    for query in queries:
        try:
            hits = await metadata.search(query, language=language, limit=5)
        except IntegrationError as exc:
            problems.append(f"Suche „{query}“: {exc}")
            continue
        for hit in hits:
            asin = (hit.asin or hit.provider_id or "").upper()
            if asin and asin not in found:
                found[asin] = hit
        if len(found) >= MAX_CANDIDATES:
            break
    return list(found.values())[:MAX_CANDIDATES], problems


async def _with_parts(
    metadata: MetadataProvider,
    item: LibraryItem,
    found: list[EditionMetadata],
    language: Language | None,
    problems: list[str],
) -> list[EditionMetadata]:
    """``found``, led by the parts of the folder's book where it is sold in parts: those have
    another title, so the model's search terms miss them (``core/library/split_books``)."""
    detected = item.detected or {}
    query = split_books.parts_query(detected)
    if query is None:
        return found
    try:
        hits = await metadata.search(query, language=language, limit=split_books.SEARCH_LIMIT)
    except IntegrationError as exc:
        problems.append(f"Suche „{query}“: {exc}")
        return found
    parts = split_books.folder_parts(hits, detected, language, item.path.split("/")[-1])
    merged: dict[str, EditionMetadata] = {}
    for hit in [*parts, *found]:
        merged.setdefault((hit.asin or hit.provider_id).upper(), hit)
    return list(merged.values())[:MAX_CANDIDATES]


# --- material -----------------------------------------------------------------------------


def catalog_facts(item: LibraryItem) -> CatalogFacts | None:
    book = item.book
    if book is None:
        return None
    edition: Edition | None = item.edition or (book.editions[0] if book.editions else None)
    primary = next((link for link in book.series_links if link.is_primary), None)
    return CatalogFacts(
        book_id=book.id,
        edition_id=edition.id if edition else None,
        title=book.title,
        authors=[link.author.name for link in book.author_links],
        series_id=primary.series_id if primary else None,
        series=primary.series.name if primary else None,
        position=primary.position if primary else None,
        position_locked=bool(primary.position_locked) if primary else False,
        language=book.language,
        asin=edition.asin if edition else None,
        narrators=list(edition.narrators or []) if edition else [],
        runtime_minutes=edition.runtime_minutes if edition else None,
        abridged=edition.abridged if edition else None,
        kind=edition.kind if edition else None,
    )


def folder_data(item: LibraryItem, look: FolderLook) -> Data:
    detected = item.detected or {}
    lines = [f"Pfad: {item.path}", f"Dateien: {look.files}, davon Audio: {look.audio_files}"]
    if look.duration_minutes:
        lines.append(f"Länge: {_hours(look.duration_minutes)}")
    if look.file_names:
        lines.append("Dateinamen:\n" + "\n".join(f"  {name}" for name in look.file_names))
    if look.tags:
        lines.append("Tags:\n" + "\n".join(f"  {k}: {v}" for k, v in look.tags.items()))
    if detected.get("metadata_file"):
        lines.append(f"metadata.json: {_facts(detected)}")
    server = detected.get("server")
    if isinstance(server, dict):
        lines.append(f"Audiobookshelf: {_facts(server)}")
    return Data(kind="folder", ref=str(item.id), text="\n".join(lines))


def _facts(facts: dict[str, object]) -> str:
    parts = [f"Titel {facts.get('title') or '?'}"]
    authors = facts.get("authors")
    if isinstance(authors, list) and authors:
        parts.append("Autor " + ", ".join(str(author) for author in authors))
    series = facts.get("series")
    if isinstance(series, list):
        for entry in series:
            if isinstance(entry, dict) and entry.get("name"):
                parts.append(f"Serie {entry['name']} {entry.get('sequence') or ''}".strip())
    for key, label in (("language", "Sprache"), ("asin", "ASIN")):
        if facts.get(key):
            parts.append(f"{label} {facts[key]}")
    narrators = facts.get("narrators")
    if isinstance(narrators, list) and narrators:
        parts.append("Sprecher " + ", ".join(str(name) for name in narrators))
    return "; ".join(parts)


def catalog_data(catalog: CatalogFacts) -> Data:
    lines = [
        f"Titel: {catalog.title}",
        f"Autor: {', '.join(catalog.authors) or 'unbekannt'}",
        f"Sprache: {catalog.language.value}",
    ]
    if catalog.series:
        lines.append(f"Serie: {catalog.series}, Band {catalog.position or 'unbekannt'}")
    if catalog.asin:
        lines.append(f"ASIN: {catalog.asin}")
    if catalog.narrators:
        lines.append(f"Sprecher: {', '.join(catalog.narrators)}")
    if catalog.runtime_minutes:
        lines.append(f"Laufzeit: {_hours(catalog.runtime_minutes)}")
    if catalog.abridged is not None:
        lines.append("gekürzt" if catalog.abridged else "ungekürzt")
    if catalog.kind is not None:
        lines.append("Hörspiel" if catalog.kind is EditionKind.AUDIO_DRAMA else "Lesung")
    return Data(kind="catalog", ref=str(catalog.book_id), text="\n".join(lines))


def series_data(item: LibraryItem, folders: Sequence[str]) -> Data | None:
    """The names a series may be called by: those of the catalog for this book and the series
    folders of the author."""
    lines: list[str] = []
    links = item.book.series_links if item.book is not None else []
    if links:
        listed = "; ".join(
            f"{link.series.name} (Band {link.position})"
            if link.position
            else f"{link.series.name} (ohne Bandnummer)"
            for link in links
        )
        lines.append(f"Serien des Buchs im Katalog: {listed}")
    if folders:
        lines.append(f"Serien dieses Autors in der Bibliothek: {'; '.join(folders)}")
    return Data(kind="series", text="\n".join(lines)) if lines else None


def reading_data(reading: FolderReading) -> Data:
    lines = [
        f"Titel: {reading.title or 'unbekannt'}",
        f"Autor: {', '.join(reading.authors) or 'unbekannt'}",
        f"Serie: {reading.series or 'keine'}, Band {reading.position or 'unbekannt'}",
        f"Sprache: {reading.language or 'unbekannt'}",
        f"Sprecher: {', '.join(reading.narrators) or 'unbekannt'}",
        f"gekürzt: {_yes_no(reading.abridged)}",
        f"Hörspiel: {_yes_no(reading.dramatized)}",
    ]
    return Data(kind="folder_reading", text="\n".join(lines))


def _yes_no(value: bool | None) -> str:
    return "unbekannt" if value is None else ("ja" if value else "nein")


def candidate(edition: EditionMetadata, current: str | None) -> Candidate:
    asin = (edition.asin or edition.provider_id).upper()
    series = edition.series[0] if edition.series else None
    return Candidate(
        asin=asin,
        title=edition.title,
        subtitle=edition.subtitle,
        authors=list(edition.authors),
        narrators=list(edition.narrators),
        series=series.name if series else None,
        position=series.position if series else None,
        language=edition.language,
        runtime_minutes=edition.runtime_minutes,
        abridged=edition.abridged,
        kind=edition.kind,
        release_date=edition.release_date.isoformat() if edition.release_date else None,
        cover_url=edition.cover_url,
        linked=current is not None and asin == current.upper(),
    )


def candidate_data(entry: Candidate) -> Data:
    lines = [
        f"Titel: {entry.title}" + (f": {entry.subtitle}" if entry.subtitle else ""),
        f"Autor: {', '.join(entry.authors) or 'unbekannt'}",
        f"Sprecher: {', '.join(entry.narrators) or 'unbekannt'}",
        f"Sprache: {entry.language.value if entry.language else 'unbekannt'}",
    ]
    if entry.series:
        lines.append(f"Serie: {entry.series}, Band {entry.position or 'unbekannt'}")
    if entry.runtime_minutes:
        lines.append(f"Laufzeit: {_hours(entry.runtime_minutes)}")
    if entry.abridged is not None:
        lines.append("gekürzt" if entry.abridged else "ungekürzt")
    if entry.kind is not None:
        lines.append("Hörspiel" if entry.kind is EditionKind.AUDIO_DRAMA else "Lesung")
    return Data(kind="candidate", ref=entry.asin, text="\n".join(lines))


__all__ = [
    "FEATURE",
    "MAX_ITEMS",
    "REVISION",
    "Candidate",
    "CatalogFacts",
    "Doubt",
    "FolderLook",
    "FolderReading",
    "LibraryCheckAdvice",
    "LibraryCheckError",
    "SeriesDecision",
    "check_item",
    "find_doubts",
    "read_folder",
]
