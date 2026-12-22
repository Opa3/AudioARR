"""Sort the library: move book folders to where the check puts them (UP-25, AP-250 to AP-254).

The check (``review.py``) proposes a place for every book folder. Here those proposals become
moves:

1. ``plan`` is the dry run. It takes the books a person picked, refuses what is busy or not
   proposed, and asks ``moves.plan_moves`` what the disk says. Nothing changes.
2. ``start_run`` writes the moves that may go ahead as one run (``library_moves``). The job
   ``library.move`` carries them out one by one with ``moves.execute_move`` (only ``rename``).
3. ``finish_move`` brings the database in line: the path of the library item, the folder names
   of the catalog (so the next volume lands next to this one), the history.
4. ``plan_undo`` plans the way back for a run, as a new run.

Nothing is moved without a person starting the run, except new folders whose identity is certain,
when the setting ``library.auto_sort_new`` is on (``auto_candidates``).
"""

import asyncio
import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.history import record
from audioarr.core.importer.naming import same_person, series_key
from audioarr.core.library.layout import CheckStatus
from audioarr.core.library.moves import (
    MoveCode,
    MoveNote,
    MoveOutcome,
    MoveStep,
    MoveWarning,
    plan_moves,
)
from audioarr.core.library.review import is_new
from audioarr.core.library.scanner import parse_folder_names
from audioarr.core.settings.schema import LibrarySettings
from audioarr.db.models import (
    Book,
    BookAuthor,
    ImportJob,
    LibraryCheck,
    LibraryItem,
    LibraryMove,
    SeriesBook,
)
from audioarr.db.models.enums import ImportStatus
from audioarr.db.models.m4b import ACTIVE_M4B_STATUSES, M4bConversion


class MoveStatus(StrEnum):
    PENDING = "pending"
    MOVING = "moving"
    """The rename is about to happen or happened. A job that finds such a row after a restart
    looks at the disk to tell which (``recover``)."""
    DONE = "done"
    FAILED = "failed"
    UNDONE = "undone"
    """Moved back by a later run (the row with ``undo_of`` pointing here)."""


OPEN_MOVE = frozenset({MoveStatus.PENDING, MoveStatus.MOVING})


class AbsState(StrEnum):
    SCAN = "scan"
    """Moved; the scan in Audiobookshelf is still to be started."""
    WAITING = "waiting"
    """Scan started, waiting until Audiobookshelf shows the folder at its new place."""
    KEPT = "kept"
    """Audiobookshelf shows the same item at the new place: listening progress stays."""
    FOUND = "found"
    """The folder had no Audiobookshelf item before; now it has one."""
    NEW_ITEM = "new_item"
    """Audiobookshelf shows the book under a new id: progress may have to be checked."""
    NOT_FOUND = "not_found"
    NOT_CHECKED = "not_checked"
    """Audiobookshelf is not set up."""


OPEN_IMPORT = frozenset(
    {
        ImportStatus.PENDING,
        ImportStatus.ANALYZING,
        ImportStatus.IMPORTING,
        ImportStatus.VERIFYING,
        ImportStatus.CONVERTING,
    }
)
"""Imports that may still write into their book folder or look for it."""

MOVABLE = frozenset({CheckStatus.MISPLACED, CheckStatus.REVIEW})


# --- dry run ------------------------------------------------------------------------------


async def busy_items(
    session: AsyncSession, item_ids: Iterable[int], *, run_id: str | None = None
) -> dict[int, str]:
    """Items something else works on right now, with the reason in German.

    ``run_id``: the moves of this run do not count (the run that asks).
    """
    ids = list(set(item_ids))
    if not ids:
        return {}
    busy: dict[int, str] = {}
    rows = await session.execute(
        select(LibraryItem.id, ImportJob.status)
        .join(ImportJob, ImportJob.id == LibraryItem.import_job_id)
        .where(LibraryItem.id.in_(ids))
    )
    for item_id, import_status in rows:
        if import_status in OPEN_IMPORT:
            busy[item_id] = "Der Import des Buchs läuft noch"
    converting = await session.scalars(
        select(M4bConversion.library_item_id).where(
            M4bConversion.library_item_id.in_(ids),
            M4bConversion.status.in_(list(ACTIVE_M4B_STATUSES)),
        )
    )
    for converted_id in converting:
        if converted_id is not None:
            busy.setdefault(converted_id, "Eine M4B-Umwandlung läuft")
    open_moves = select(LibraryMove.library_item_id).where(
        LibraryMove.library_item_id.in_(ids),
        LibraryMove.status.in_([status.value for status in OPEN_MOVE]),
    )
    if run_id is not None:
        open_moves = open_moves.where(LibraryMove.run_id != run_id)
    moving = await session.scalars(open_moves)
    for moved_id in moving:
        if moved_id is not None:
            busy.setdefault(moved_id, "Wird schon verschoben")
    return busy


async def plan(
    session: AsyncSession, settings: LibrarySettings, item_ids: Sequence[int]
) -> list[MoveStep]:
    """Dry run for these books, in the given order. Changes nothing."""
    ids = list(dict.fromkeys(item_ids))
    found = {
        item.id: (check, item)
        for check, item in await session.execute(
            select(LibraryCheck, LibraryItem)
            .join(LibraryItem, LibraryItem.id == LibraryCheck.library_item_id)
            .where(LibraryItem.id.in_(ids))
        )
    }
    busy = await busy_items(session, ids)
    others = await _present_paths(session)

    steps: list[MoveStep] = []
    on_disk: list[tuple[int, str, str]] = []
    for item_id in ids:
        pair = found.get(item_id)
        if pair is None:
            steps.append(_refused(item_id, "", "", MoveCode.NOT_PROPOSED, "nicht geprüft"))
            continue
        check, item = pair
        target = check.expected_path or ""
        step = MoveStep(item_id=item.id, source=item.path, target=target)
        steps.append(step)
        if item.is_missing:
            step.problems.append(MoveNote(MoveCode.SOURCE_MISSING))
        elif CheckStatus(check.status) not in MOVABLE or not target or target == item.path:
            step.problems.append(MoveNote(MoveCode.NOT_PROPOSED))
        elif item.id in busy:
            step.problems.append(MoveNote(MoveCode.BUSY, busy[item.id]))
        elif note := _shelf_conflict(item.id, item.path, target, others):
            step.problems.append(note)
        if not check.sure:
            step.warnings.append(MoveNote(MoveWarning.UNSURE))
        if check.ignored:
            step.warnings.append(MoveNote(MoveWarning.IGNORED, check.ignored_by or ""))
        if not step.problems:
            on_disk.append((item.id, item.path, target))
    await _ask_disk(settings, steps, on_disk)
    return steps


async def _ask_disk(
    settings: LibrarySettings, steps: Sequence[MoveStep], moves: Sequence[tuple[int, str, str]]
) -> None:
    """Add what ``plan_moves`` finds on the disk to ``steps``."""
    if not moves:
        return
    checked = await asyncio.to_thread(plan_moves, Path(settings.root), moves)
    by_id = {step.item_id: step for step in checked}
    for step in steps:
        disk = by_id.get(step.item_id)
        if disk is None:
            continue
        step.problems.extend(disk.problems)
        step.warnings = [*disk.warnings, *step.warnings]
        step.create = disk.create
        step.files = disk.files
        step.linked_files = disk.linked_files


def _refused(item_id: int, source: str, target: str, code: MoveCode, detail: str) -> MoveStep:
    return MoveStep(
        item_id=item_id, source=source, target=target, problems=[MoveNote(code, detail)]
    )


async def _present_paths(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(
        select(LibraryItem.path, LibraryItem.id).where(LibraryItem.is_missing.is_(False))
    )
    return {path.casefold(): item_id for path, item_id in rows}


def _shelf_conflict(
    item_id: int, source: str, target: str, others: dict[str, int]
) -> MoveNote | None:
    """A target inside another book folder, or other books inside this one."""
    parts = target.split("/")
    for depth in range(1, len(parts)):
        owner = others.get("/".join(parts[:depth]).casefold())
        if owner is not None and owner != item_id:
            return MoveNote(MoveCode.UNSAFE_PATH, "Ziel liegt in einem anderen Buchordner")
    prefix = source.casefold() + "/"
    if any(path.startswith(prefix) for path in others):
        return MoveNote(MoveCode.UNSAFE_PATH, "Im Buchordner liegen weitere Bücher")
    return None


async def auto_candidates(session: AsyncSession, *, now: datetime) -> list[int]:
    """New folders that may be moved without a person (setting ``library.auto_sort_new``).

    Misplaced, certain, not left as they are, found in the last seven days and not created by
    AudioARR.
    """
    rows = await session.execute(
        select(LibraryCheck, LibraryItem)
        .join(LibraryItem, LibraryItem.id == LibraryCheck.library_item_id)
        .where(
            LibraryCheck.status == CheckStatus.MISPLACED.value,
            LibraryCheck.sure.is_(True),
            LibraryCheck.ignored.is_(False),
            LibraryItem.is_missing.is_(False),
            LibraryItem.managed.is_(False),
        )
        .order_by(LibraryItem.path)
    )
    return [item.id for _check, item in rows if is_new(item, now)]


# --- runs ---------------------------------------------------------------------------------


async def start_run(
    session: AsyncSession,
    steps: Sequence[MoveStep],
    *,
    requested_by: str,
    auto: bool = False,
    undo_of: dict[int, int] | None = None,
) -> tuple[str, list[LibraryMove]]:
    """Write the steps that may go ahead as one run. Flushes, does not commit; the caller
    queues ``library.move`` in the same transaction.

    ``undo_of``: item id to the move this one takes back.
    """
    run_id = uuid.uuid4().hex
    movable = [step for step in steps if step.can_move]
    items = {
        item.id: item
        for item in await session.scalars(
            select(LibraryItem).where(LibraryItem.id.in_([step.item_id for step in movable]))
        )
    }
    rows: list[LibraryMove] = []
    for step in movable:
        item = items.get(step.item_id)
        if item is None:
            continue
        row = LibraryMove(
            run_id=run_id,
            library_item_id=item.id,
            book_id=item.book_id,
            from_path=step.source,
            to_path=step.target,
            status=MoveStatus.PENDING.value,
            warnings=[{"code": note.code.value, "detail": note.detail} for note in step.warnings],
            created_dirs=[],
            removed_dirs=[],
            files=step.files,
            linked_files=step.linked_files,
            abs_item_id=item.abs_item_id,
            undo_of=(undo_of or {}).get(item.id),
            auto=auto,
            requested_by=requested_by,
        )
        session.add(row)
        rows.append(row)
    await session.flush()
    return run_id, rows


async def run_moves(session: AsyncSession, run_id: str) -> list[LibraryMove]:
    return list(
        await session.scalars(
            select(LibraryMove).where(LibraryMove.run_id == run_id).order_by(LibraryMove.id)
        )
    )


async def load_item(session: AsyncSession, item_id: int | None) -> LibraryItem | None:
    """The item with what ``finish_move`` needs of its book."""
    if item_id is None:
        return None
    return await session.scalar(
        select(LibraryItem)
        .where(LibraryItem.id == item_id)
        .options(
            selectinload(LibraryItem.book)
            .selectinload(Book.author_links)
            .selectinload(BookAuthor.author),
            selectinload(LibraryItem.book)
            .selectinload(Book.series_links)
            .selectinload(SeriesBook.series),
        )
        .execution_options(populate_existing=True)
    )


async def finish_move(
    session: AsyncSession,
    move: LibraryMove,
    item: LibraryItem | None,
    outcome: MoveOutcome,
    *,
    now: datetime,
) -> None:
    """The folder is at its new place: bring the database in line. Flushes, does not commit."""
    move.status = MoveStatus.DONE.value
    move.created_dirs = list(outcome.created)
    move.removed_dirs = list(outcome.removed)
    move.error_code = move.error = None
    move.finished_at = now
    if item is not None:
        item.path = move.to_path
        if item.book is not None:
            follow_folders(item.book, move.to_path.split("/"))
    if move.undo_of is not None:
        original = await session.get(LibraryMove, move.undo_of)
        if original is not None:
            original.status = MoveStatus.UNDONE.value
    verb = "Zurückverschoben" if move.undo_of is not None else "Verschoben"
    record(
        session,
        "library.moved",
        f"{verb}: {move.from_path} → {move.to_path}",
        actor=move.requested_by,
        data={
            "move_id": move.id,
            "run_id": move.run_id,
            "from": move.from_path,
            "to": move.to_path,
            "undo_of": move.undo_of,
            "auto": move.auto,
        },
        book_id=move.book_id,
    )
    await session.flush()


def fail_move(move: LibraryMove, code: MoveCode, message: str, *, now: datetime) -> None:
    move.status = MoveStatus.FAILED.value
    move.error_code = code.value
    move.error = message
    move.finished_at = now


def follow_folders(book: Book, folders: Sequence[str]) -> None:
    """Folder names of the catalog after a move, so the next volume lands next to this one.

    Unlike ``catalog.remember_folders`` this replaces names chosen before: the folder is where
    the person wanted it now. The author folder only for books with one author, so a shared
    folder ("A & B") does not become the folder of each of them. ``book`` needs its authors and
    series loaded.

    Only names that belong to them: a book kept in the series folder metadata.json names
    ("The Witcher" while the catalog says "The Witcher Prequel"), or in the folder of the
    series' author ("Die drei ???"), leaves the catalog's series and author as they are.
    """
    primary = next((link for link in book.series_links if link.is_primary), None)
    if primary is not None and len(folders) == 3:
        series = parse_folder_names(tuple(folders)).series or folders[1]
        if series_key(series) == series_key(primary.series.name):
            primary.series.folder_name = folders[1]
    elif not (primary is None and len(folders) == 2):
        return
    if len(book.author_links) == 1:
        author = book.author_links[0].author
        if same_person(folders[0], author.name):
            author.folder_name = folders[0]
    book.folder_name = folders[-1]


# --- undo ---------------------------------------------------------------------------------


async def plan_undo(
    session: AsyncSession,
    settings: LibrarySettings,
    run_id: str,
    move_ids: Sequence[int] | None = None,
) -> tuple[list[MoveStep], dict[int, int]]:
    """Dry run for moving the books of a run back. Returns the steps and, per item, the move
    each step takes back."""
    done = [
        move
        for move in await run_moves(session, run_id)
        if move.status == MoveStatus.DONE.value and (move_ids is None or move.id in move_ids)
    ]
    ids = [move.library_item_id for move in done if move.library_item_id is not None]
    items = {
        item.id: item
        for item in await session.scalars(select(LibraryItem).where(LibraryItem.id.in_(ids)))
    }
    busy = await busy_items(session, ids)
    others = await _present_paths(session)

    steps: list[MoveStep] = []
    on_disk: list[tuple[int, str, str]] = []
    undo_of: dict[int, int] = {}
    for move in done:
        item = items.get(move.library_item_id or -1)
        if item is None:
            continue
        step = MoveStep(item_id=item.id, source=item.path, target=move.from_path)
        steps.append(step)
        if item.is_missing:
            step.problems.append(MoveNote(MoveCode.SOURCE_MISSING))
        elif item.path != move.to_path:
            step.problems.append(MoveNote(MoveCode.NOT_PROPOSED, "seitdem woanders hin verschoben"))
        elif item.id in busy:
            step.problems.append(MoveNote(MoveCode.BUSY, busy[item.id]))
        elif note := _shelf_conflict(item.id, item.path, move.from_path, others):
            step.problems.append(note)
        if not step.problems:
            on_disk.append((item.id, item.path, move.from_path))
            undo_of[item.id] = move.id
    await _ask_disk(settings, steps, on_disk)
    return steps, undo_of


__all__ = [
    "OPEN_IMPORT",
    "OPEN_MOVE",
    "AbsState",
    "MoveStatus",
    "auto_candidates",
    "busy_items",
    "fail_move",
    "finish_move",
    "follow_folders",
    "load_item",
    "plan",
    "plan_undo",
    "run_moves",
    "start_run",
]
