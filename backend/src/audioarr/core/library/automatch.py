"""Link folders without a book on their own (setting ``library.auto_match``).

Two steps. The rules first: the folder's title and first author are searched at Audible in the
folder's language, and an edition is taken only when title, an author, language, volume number
and, where both are known, length agree and only one kind of release is left
(``sure_edition``). Books Audible sells in parts are found by series, volume number and length
instead of the title (``split_books``, ``sure_part``), books under a slightly different title
by a length that is exactly the same (``by_length``). Then the language model, for the folders
the rules leave open (``jobs/ai.py``, ``ai.library_match``): its answer counts only when it is
sure and the edition passes hard checks of its own (``trusted``), so that another book of the
same author is never linked. A book Audible does not sell is created from other sources
(``unsold``).

What happened stays in ``library_items.detected``:

- ``auto_match``: the rules search ran and found nothing certain; it is not repeated for the
  same title and author until somebody asks for it. ``why`` says what is unclear, for the page.
  ``waits``: Audible does not sell the book; it is created once the model has looked as well.
- ``ai_checked``: the model looked at the folder and nothing was linked. It is not asked again
  until somebody asks for it, also when the stored answer is gone (jobs are purged).
- ``ai_failed``: ``{"job": <the last failed check>, "count": <failures in a row>}``.
- ``auto_linked``: ``{"by": "search" or "ai", "asin": ...}``, for a created book ``{"by": "own",
  "source": ...}``. The review does not count such a link as certain, so nothing is moved
  without a person. A person can link the folder anew.
"""

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.ai.library_check import (
    RUNTIME_MIN_MINUTES,
    RUNTIME_TOLERANCE,
    Candidate,
    LibraryCheckAdvice,
)
from audioarr.core.catalog import CatalogError, add_edition, position_sort
from audioarr.core.history import record
from audioarr.core.importer.naming import (
    is_placeholder_person,
    same_person,
    series_key,
    title_words,
)
from audioarr.core.library import inventory, split_books, wrong_asin
from audioarr.core.types import EditionKind
from audioarr.db.models import LibraryItem
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

REVISION = 4
"""Of the rules. Raise it when they learn something that makes old searches worth another try."""

EXACT_MINUTES = 2
EXACT_SHARE = 0.02
"""How far folder and edition may be apart to count as exactly as long (``by_length``)."""

MAX_FAILURES = 3
"""After this many failed checks in a row the folder no longer waits for the model. They are
hours apart (``jobs/ai.py``), so a short outage does not count."""

MAX_PROBED = 2000
"""Audio files read for a folder's length: it decides between the parts of a book, and books
ripped from discs come in many short files."""

type LinkedBy = Literal["search", "ai"]

SOURCE: dict[LinkedBy, str] = {"search": "Suche bei Audible", "ai": "von der KI erkannt"}


def same_length(folder_minutes: int | None, edition_minutes: int | None) -> bool:
    """Also true when one of the two is unknown."""
    if not folder_minutes or not edition_minutes:
        return True
    allowed = max(RUNTIME_MIN_MINUTES, edition_minutes * RUNTIME_TOLERANCE)
    return abs(folder_minutes - edition_minutes) <= allowed


# --- the rules ----------------------------------------------------------------------------


def search_note(detected: dict[str, Any]) -> dict[str, Any] | None:
    """What the rules would search for, or None when the folder gives too little: without a
    title or an author no hit is certain."""
    query = wrong_asin.search_query(detected)
    if query is None or not any(detected.get("authors") or []):
        return None
    return {"revision": REVISION, "query": query, "language": detected.get("language")}


def awaits_lookup(row: LibraryItem) -> bool:
    """The folder names an ASIN that was not looked up yet; that comes first."""
    return bool(inventory.item_asin(row)) and not inventory.lookup_failed_now(row.detected)


async def open_folders(session: AsyncSession) -> list[LibraryItem]:
    """Folders without a book that are there, leaving out other languages. "So lassen" in the
    review is about where a folder lies, not about which book it holds, so such folders count."""
    rows = await session.scalars(
        select(LibraryItem)
        .where(LibraryItem.book_id.is_(None), LibraryItem.is_missing.is_(False))
        .order_by(LibraryItem.id)
    )
    return [row for row in rows if not (row.detected or {}).get("other_language")]


def judged(row: LibraryItem) -> bool:
    """The language model looked at the folder under the current rules."""
    return (row.detected or {}).get("ai_checked") == REVISION


async def unsearched(session: AsyncSession, *, ai: bool) -> list[LibraryItem]:
    """Open folders the rules have not searched for yet, and those that waited for the model
    (``ai``: one is set up) and need not wait any more."""
    found = []
    for row in await open_folders(session):
        detected = row.detected or {}
        note = search_note(detected)
        if note is None or awaits_lookup(row):
            continue
        # A book in a language the catalog does not have: its title may be that of another book.
        if detected.get("other_language"):
            continue
        last = detected.get("auto_match") or {}
        done = all(last.get(key) == value for key, value in note.items())
        if done and not (last.get("waits") and (judged(row) or not ai)):
            continue
        found.append(row)
    return found


async def waiting(session: AsyncSession) -> bool:
    """Whether a folder the model has judged waits for its book to be created."""
    return any(
        judged(row) and ((row.detected or {}).get("auto_match") or {}).get("waits")
        for row in await open_folders(session)
    )


def fitting(results: list[EditionMetadata], detected: dict[str, Any]) -> list[EditionMetadata]:
    """The search hits with the folder's title, author, language and volume number."""
    language = wrong_asin.folder_language(detected)
    return [hit for hit in results if wrong_asin.fits(hit, detected, language)]


def sure_edition(hits: list[EditionMetadata], folder_minutes: int | None) -> EditionMetadata | None:
    """The one release of ``fitting`` hits the folder certainly holds, or None.

    Reading and drama, abridged and unabridged or two languages that fit equally well are a
    question for somebody who can look closer.
    """
    left = [hit for hit in hits if same_length(folder_minutes, hit.runtime_minutes)]
    kinds = {
        (hit.language, hit.kind is EditionKind.AUDIO_DRAMA, hit.abridged is True) for hit in left
    }
    return left[0] if len(kinds) == 1 else None


def by_length(
    results: list[EditionMetadata], detected: dict[str, Any], folder_minutes: int | None
) -> EditionMetadata | None:
    """The one hit under a longer or shorter title (``wrong_asin.resembles``) that is exactly as
    long as the folder, or None."""
    if not folder_minutes:
        return None
    close = [
        hit
        for hit in results
        if hit.runtime_minutes
        and abs(folder_minutes - hit.runtime_minutes)
        <= max(EXACT_MINUTES, hit.runtime_minutes * EXACT_SHARE)
        and wrong_asin.resembles(hit, detected)
    ]
    return sure_edition(close, folder_minutes)


def sure_part(parts: list[EditionMetadata], folder_minutes: int | None) -> EditionMetadata | None:
    """The one of ``split_books.folder_parts`` the folder holds, or None.

    Only the length tells the parts apart, and a part from the whole book, so it has to be known
    on both sides.
    """
    if not folder_minutes:
        return None
    close = [
        hit
        for hit in parts
        if hit.runtime_minutes and same_length(folder_minutes, hit.runtime_minutes)
    ]
    if len({split_books.edition_part(hit) for hit in close}) != 1:
        return None
    return sure_edition(close, folder_minutes)


async def unasked(session: AsyncSession) -> list[LibraryItem]:
    """Open folders the model has not judged yet, leaving out those whose ASIN comes first."""
    return [
        row for row in await open_folders(session) if not awaits_lookup(row) and not judged(row)
    ]


def note_checked(row: LibraryItem, language: str | None, guess: str | None) -> None:
    """Remember that the model's answer did not link this folder, and in which language it
    reads the folder. ``guess``: the edition it named without passing the checks. Then no book
    is created, a person has to look."""
    detected = {**(row.detected or {}), "ai_checked": REVISION, "ai_language": language}
    detected.pop("ai_failed", None)
    last = detected.get("auto_match") or {}
    if guess and last.get("waits"):
        why = f"Die KI hält es für „{guess}“ bei Audible, das ist aber nicht sicher"
        detected["auto_match"] = {**last, "waits": False, "why": why}
    row.detected = detected


def note_failure(row: LibraryItem, job_id: int) -> bool:
    """Count a check of the model that failed, once per job. After ``MAX_FAILURES`` the folder
    counts as judged, so that it does not wait for ever. True when somebody asked for another
    try since: then it is repeated now."""
    detected = dict(row.detected or {})
    noted = detected.get("ai_failed") or {}
    if noted.get("again"):
        noted = {"job": job_id, "count": 0}
    elif noted.get("job") != job_id:
        noted = {"job": job_id, "count": int(noted.get("count") or 0) + 1}
    row.detected = {**detected, "ai_failed": noted}
    if noted["count"] >= MAX_FAILURES:
        note_checked(row, None, None)
    return bool(noted["count"] == 0)


def note_search(
    row: LibraryItem, why: str | None = None, *, waits: bool = False, again: bool = False
) -> None:
    """Remember that the rules found nothing certain for this folder, and why. ``waits`` for the
    model; ``again``: the next run searches once more."""
    detected = dict(row.detected or {})
    note = search_note(detected) or {}
    if (detected.get("auto_match") or {}).get("revision") not in (None, REVISION):
        # New rules: what kept the model from answering before may be mended as well.
        detected["ai_failed"] = {"again": True}
    if why:
        note["why"] = why
    if waits:
        note["waits"] = True
    if again:
        note["revision"] = None
    detected["auto_match"] = note
    row.detected = detected


async def forget_searches(session: AsyncSession) -> None:
    """Search for every open folder again and let the model judge it again, for example
    because somebody pressed the button."""
    for row in await open_folders(session):
        detected = dict(row.detected or {})
        if detected.keys() & {"auto_match", "ai_checked", "ai_failed"}:
            detected.pop("auto_match", None)
            detected.pop("ai_checked", None)
            row.detected = {**detected, "ai_failed": {"again": True}}
    await session.flush()


# --- the model's answer -------------------------------------------------------------------


def _folder_authors(path: str, detected: dict[str, Any]) -> list[str]:
    server = detected.get("server") or {}
    named = [*(detected.get("authors") or []), *(server.get("authors") or []), path.split("/")[0]]
    return [str(name) for name in named if name and not is_placeholder_person(str(name))]


def _titles_agree(folder: list[str], candidate: list[str], authors: list[str]) -> bool:
    """Most words of the shorter title are in the other one, not counting the authors."""
    names = {word for author in authors for word in title_words(author)}
    for one in folder:
        mine = title_words(one) - names
        for other in candidate:
            theirs = title_words(other) - names
            if mine and theirs and 2 * len(mine & theirs) > min(len(mine), len(theirs)):
                return True
    return False


def _part(candidate: Candidate) -> split_books.Part | None:
    return split_books.part_of(candidate.subtitle, [candidate.position])


def _names(candidate: Candidate) -> set[str]:
    return split_books.names_of(candidate.title, candidate.subtitle, [candidate.series])


def _siblings(candidate: Candidate, others: list[Candidate]) -> list[Candidate]:
    """The other parts of the volume ``candidate`` is a part of, as far as they were found."""
    part = _part(candidate)
    if part is None:
        return []
    return [
        other
        for other in others
        if (theirs := _part(other)) is not None
        and theirs.volume == part.volume
        and theirs.number != part.number
        and _names(other) & _names(candidate)
    ]


def _trusted_part(
    candidate: Candidate, siblings: list[Candidate], advice: LibraryCheckAdvice, item: LibraryItem
) -> bool:
    """A part of a book is linked only when it is the folder's volume and the only part of it
    with the folder's length."""
    part = _part(candidate)
    detected = item.detected or {}
    if part is None or not split_books.is_folder_volume(part, _names(candidate), detected):
        return False
    wanted = split_books.named_part(str(detected.get("title") or ""), item.path.split("/")[-1])
    if wanted not in (None, part.number):
        return False
    minutes = advice.folder.duration_minutes
    if not minutes or not candidate.runtime_minutes:
        return False
    if not same_length(minutes, candidate.runtime_minutes):
        return False
    return wanted is not None or not any(
        other.runtime_minutes and same_length(minutes, other.runtime_minutes) for other in siblings
    )


def trusted(advice: LibraryCheckAdvice, item: LibraryItem) -> Candidate | None:
    """The edition of the model's answer, if it may be linked without a person."""
    if advice.verdict != "identified" or advice.confidence != "high":
        return None
    candidate = next((c for c in advice.candidates if c.asin == advice.best_asin), None)
    if candidate is None or candidate.language is None:
        return None
    detected = item.detected or {}
    read = advice.reading.language
    language = wrong_asin.spoken_language(detected, read) or read
    if language != candidate.language:
        return None
    authors = _folder_authors(item.path, detected)
    if not any(same_person(mine, theirs) for mine in authors for theirs in candidate.authors):
        return None
    if siblings := _siblings(candidate, advice.candidates):
        return candidate if _trusted_part(candidate, siblings, advice, item) else None
    if not same_length(advice.folder.duration_minutes, candidate.runtime_minutes):
        return None
    series = split_books.folder_series(detected)
    position = position_sort(candidate.position)
    if series and position is not None and position not in {sort for _name, sort in series}:
        return None
    if candidate.series and (series_key(candidate.series), position) in series:
        return candidate
    server = detected.get("server") or {}
    folder_titles = [
        str(title)
        for title in (
            detected.get("title"),
            server.get("title"),
            item.path.split("/")[-1],
            advice.folder.tags.get("album"),
            advice.folder.tags.get("title"),
        )
        if title
    ]
    titles = [candidate.title]
    if candidate.subtitle:
        titles.append(f"{candidate.title}: {candidate.subtitle}")
    return candidate if _titles_agree(folder_titles, titles, authors) else None


def _guess(advice: LibraryCheckAdvice, item: LibraryItem) -> str | None:
    """The title of the edition the model named although it may not be linked. None as well when
    neither title nor length are the folder's: then it is another book for certain."""
    best = next((c for c in advice.candidates if c.asin == advice.best_asin), None)
    if best is None:
        return None
    detected = item.detected or {}
    folder = [str(detected.get("title") or ""), item.path.split("/")[-1]]
    if same_length(advice.folder.duration_minutes, best.runtime_minutes) or _titles_agree(
        folder, [best.title], _folder_authors(item.path, detected)
    ):
        return best.title
    return None


# --- linking ------------------------------------------------------------------------------


async def link(
    session: AsyncSession, row: LibraryItem, found: EditionMetadata, *, by: LinkedBy
) -> list[int]:
    """Link a folder to the edition found for it. Returns the wishes fulfilled by that.

    Flushes, does not commit. Raises ``CatalogError``.
    """
    edition = await add_edition(session, found)
    row.book_id = edition.book_id
    row.edition_id = edition.id
    detected = dict(row.detected or {})
    for note in ("lookup_failed", "auto_match", "ai_failed"):
        detected.pop(note, None)
    row.detected = {**detected, "auto_linked": {"by": by, "asin": edition.asin}}
    record(
        session,
        "library.linked",
        f"Automatisch zugeordnet: {row.path} → „{found.title}“ ({edition.asin}), {SOURCE[by]}",
        book_id=edition.book_id,
        data={"library_item_id": row.id, "edition_id": edition.id},
    )
    await session.flush()
    await inventory.remember_item_folders(session, [row])
    return await inventory.settle_wishes(session, [row])


async def apply_advice(
    session: AsyncSession, advice: LibraryCheckAdvice, metadata: MetadataProvider
) -> bool:
    """Link the folder the model looked at, if ``trusted``, else remember that it was judged.
    ``True`` when linked. Commits."""
    if advice.catalog is not None:
        return False
    # The row as it is now: the answer of the model took a while.
    row = await session.get(LibraryItem, advice.library_item_id, populate_existing=True)
    if row is None or row.is_missing or row.book_id is not None or row.path != advice.path:
        return False
    candidate = trusted(advice, row)
    if candidate is None:
        note_checked(row, advice.reading.language, _guess(advice, row))
        await session.commit()
        return False
    try:
        found = await metadata.get_edition(candidate.asin)
        if found is None:
            return False
        await link(session, row, found, by="ai")
    except (IntegrationError, CatalogError):
        await session.rollback()
        return False
    await session.commit()
    return True


__all__ = [
    "REVISION",
    "apply_advice",
    "awaits_lookup",
    "by_length",
    "fitting",
    "forget_searches",
    "judged",
    "link",
    "note_checked",
    "note_failure",
    "note_search",
    "open_folders",
    "same_length",
    "search_note",
    "sure_edition",
    "sure_part",
    "trusted",
    "unasked",
    "unsearched",
    "waiting",
]
