"""The full check: what stands out about each book (``docs/bibliothek.md``).

A person starts it, the language model then looks at every book folder once more
(``jobs/full_check.py``). This module puts its answers next to what the other checks know:
the place in the library (``review.py``), the chapter marks (``core/chapters``) and the folders
that hold one book twice (``duplicates.py``). Database only, nothing here changes anything.
"""

from collections.abc import Collection, Mapping
from enum import StrEnum

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.ai.library_check import Doubt, PositionSuggestion, Verdict
from audioarr.core.chapters import store as chapter_store
from audioarr.core.library.duplicates import find_duplicates
from audioarr.core.library.layout import CheckStatus, LayoutCode
from audioarr.db.models import ChapterCheck, LibraryCheck, LibraryItem


class Code(StrEnum):
    """What stands out, the most serious first."""

    WRONG_BOOK = "wrong_book"
    """The model holds the linked book for another one."""
    UNSURE = "unsure"
    """The model cannot tell whether the linked book is the right one."""
    NO_BOOK = "no_book"
    RUNTIME = "runtime"
    """The folder is much shorter or longer than the edition at Audible."""
    LANGUAGE = "language"
    NARRATOR = "narrator"
    ABRIDGED = "abridged"
    DRAMATIZED = "dramatized"
    POSITION = "position"
    """The model names another volume number."""
    SORTING = "sorting"
    """Name, series or folder: the check of the library does not call the book fine."""
    CHAPTERS = "chapters"
    DUPLICATE = "duplicate"


_DOUBTS: dict[str, Code] = {
    "runtime": Code.RUNTIME,
    "language": Code.LANGUAGE,
    "narrator": Code.NARRATOR,
    "abridged": Code.ABRIDGED,
    "dramatized": Code.DRAMATIZED,
}
"""Doubts of the AI check that are findings here. ``sources`` is one of ``SORTING``."""


class Outcome(BaseModel):
    """What the check of one folder by the language model said, as far as it matters here."""

    path: str
    book_id: int | None
    """Path and linked book of the folder when it was checked."""
    error: str | None = None
    """The check did not work out; the rest is empty then."""
    verdict: Verdict | None = None
    reason: str | None = None
    doubts: list[Doubt] = Field(default_factory=list)
    position: PositionSuggestion | None = None
    other: str | None = None
    """Title of the edition the model picked instead, for a wrong or missing link."""
    linked_automatically: bool = False

    def fits(self, path: str, book_id: int | None) -> bool:
        """Still about the folder as it is now."""
        return self.path == path and self.book_id == book_id

    @property
    def noteworthy(self) -> bool:
        return bool(
            self.error
            or self.linked_automatically
            or self.verdict in ("wrong", "doubtful", "identified")
            or self.position
            or any(doubt.code in _DOUBTS for doubt in self.doubts)
        )


class Finding(BaseModel):
    code: Code
    detail: str | None = None
    """In German where it is a sentence of the model or of the check."""
    reasons: list[str] = Field(default_factory=list)
    """``sorting``: the codes of the check of the library (``LayoutCode``). ``chapters``:
    ``missing`` or ``broken``."""


class BookReport(BaseModel):
    library_item_id: int
    title: str
    path: str
    findings: list[Finding] = Field(default_factory=list)
    error: str | None = None
    """The model could not check this book; the other checks still count."""


class Report(BaseModel):
    """The checked books of a run."""

    checked: int = 0
    """Books the model looked at."""
    failed: int = 0
    """Books it could not check."""
    fine: int = 0
    """Checked books about which nothing stands out."""
    flagged: int = 0
    linked: int = 0
    """Folders without a book that the run linked on its own."""
    by_code: dict[Code, int] = Field(default_factory=dict)
    books: list[BookReport] = Field(default_factory=list)
    """Books with a finding or a failed check, by path."""


def ai_findings(outcome: Outcome) -> list[Finding]:
    found: list[Finding] = []
    if outcome.verdict == "wrong":
        found.append(Finding(code=Code.WRONG_BOOK, detail=outcome.other or outcome.reason))
    elif outcome.verdict == "doubtful":
        found.append(Finding(code=Code.UNSURE, detail=outcome.reason))
    for doubt in outcome.doubts:
        if code := _DOUBTS.get(doubt.code):
            found.append(Finding(code=code, detail=doubt.detail))
    if position := outcome.position:
        found.append(
            Finding(
                code=Code.POSITION,
                detail=f"{position.series}: {position.current or '?'} → {position.suggested}",
            )
        )
    return found


def findings(
    item: LibraryItem,
    outcome: Outcome | None,
    check: LibraryCheck | None,
    chapters: ChapterCheck | None,
    *,
    duplicate: bool,
) -> list[Finding]:
    """What stands out about one book now. An answer of the model about the folder as it was
    before (moved or linked anew since) no longer counts."""
    current = outcome if outcome and outcome.fits(item.path, item.book_id) else None
    found = ai_findings(current) if current and not current.error else []
    if item.book_id is None:
        found.append(Finding(code=Code.NO_BOOK, detail=current.other if current else None))
    if check is not None and check.status != CheckStatus.OK.value and not check.ignored:
        codes = [
            str(entry["code"]) for entry in check.findings or [] if entry.get("code") in LayoutCode
        ]
        # A second copy has its own finding below; it is not named a second time here.
        reasons = [code for code in codes if not (duplicate and code == LayoutCode.DUPLICATE)]
        if reasons or not codes:
            target = check.expected_path if check.expected_path != item.path else None
            found.append(Finding(code=Code.SORTING, detail=target, reasons=reasons))
    if chapters is not None and chapters.status in chapter_store.PROBLEMS and not chapters.ignored:
        found.append(Finding(code=Code.CHAPTERS, reasons=[chapters.status]))
    if duplicate:
        found.append(Finding(code=Code.DUPLICATE))
    order = list(Code)
    return sorted(found, key=lambda finding: order.index(finding.code))


async def report(
    session: AsyncSession,
    outcomes: Mapping[int, Outcome],
    item_ids: Collection[int],
) -> Report:
    """The books ``item_ids`` that are still there. ``outcomes``: what the model said, by
    folder; folders without one had nothing to say."""
    wanted = set(item_ids)
    items = [
        item
        for item in await session.scalars(
            select(LibraryItem)
            .where(LibraryItem.is_missing.is_(False))
            .options(selectinload(LibraryItem.book))
            .order_by(LibraryItem.path)
        )
        if item.id in wanted
    ]
    checks = {row.library_item_id: row for row in await session.scalars(select(LibraryCheck))}
    chapters = {row.library_item_id: row for row in await session.scalars(select(ChapterCheck))}
    duplicates = {item_id for group in await find_duplicates(session) for item_id in group.item_ids}

    result = Report()
    for item in items:
        outcome = outcomes.get(item.id)
        error = outcome.error if outcome else None
        found = findings(
            item,
            outcome,
            checks.get(item.id),
            chapters.get(item.id),
            duplicate=item.id in duplicates,
        )
        if error:
            result.failed += 1
        else:
            result.checked += 1
            result.fine += not found
        result.flagged += bool(found)
        result.linked += bool(outcome and outcome.linked_automatically)
        for code in {finding.code for finding in found}:
            result.by_code[code] = result.by_code.get(code, 0) + 1
        if found or error:
            result.books.append(
                BookReport(
                    library_item_id=item.id,
                    title=chapter_store.title_of(item),
                    path=item.path,
                    findings=found,
                    error=error,
                )
            )
    return result
