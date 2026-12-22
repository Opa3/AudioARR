"""Sort the library: dry run, move, runs, undo (UP-25, AP-250 to AP-253).

``POST /library/moves/plan`` is the dry run and changes nothing. ``POST /library/moves`` plans
again on the server (never trusting what the page saw) and queues the moves that may go ahead as
one run. Only ``rename`` inside the library folder: hardlinks of seeding downloads and the items
in Audiobookshelf stay as they are. ``POST /library/moves/runs/{run_id}/undo`` moves a run back,
as a new run.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from audioarr.api.deps import CurrentUserDep, JobsDep, SessionDep, SettingsStoreDep
from audioarr.core.library import sorting
from audioarr.core.library.moves import MoveNote, MoveStep
from audioarr.core.library.sorting import MoveStatus
from audioarr.db.models import LibraryMove
from audioarr.jobs.kinds import queue_moves

router = APIRouter()

MAX_ITEMS = 1000


class MoveNoteOut(BaseModel):
    code: str
    detail: str


class MoveStepOut(BaseModel):
    library_item_id: int
    source: str
    target: str
    can_move: bool
    problems: list[MoveNoteOut]
    warnings: list[MoveNoteOut]
    create: list[str]
    """Folders the move creates (author, series)."""
    files: int
    linked_files: int
    """Hardlinks, usually of a download that is still seeding. A rename keeps them."""


class PlanRequest(BaseModel):
    item_ids: list[int] = Field(min_length=1, max_length=MAX_ITEMS)


class PlanOut(BaseModel):
    steps: list[MoveStepOut]
    movable: int
    refused: int


class MoveOut(BaseModel):
    id: int
    run_id: str
    library_item_id: int | None
    book_id: int | None
    from_path: str
    to_path: str
    status: str
    error_code: str | None
    error: str | None
    warnings: list[MoveNoteOut]
    created_dirs: list[str]
    removed_dirs: list[str]
    files: int
    linked_files: int
    abs_item_id: str | None
    abs_state: str | None
    undo_of: int | None
    auto: bool
    requested_by: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class RunSummaryOut(BaseModel):
    run_id: str
    requested_by: str
    auto: bool
    undo: bool
    """The run moves books back."""
    created_at: datetime
    finished_at: datetime | None
    """``None`` while moves are open."""
    total: int
    counts: dict[str, int]
    """Moves by status."""
    can_undo: int
    """Moves of the run that are done and can be moved back."""


class RunOut(RunSummaryOut):
    moves: list[MoveOut]
    refused: list[MoveStepOut] = Field(default_factory=list)
    """Books of the request that were not taken into the run, with the reason."""


class RunPage(BaseModel):
    runs: list[RunSummaryOut]
    total: int


class UndoRequest(BaseModel):
    move_ids: list[int] | None = Field(default=None, max_length=MAX_ITEMS)
    """Only these moves of the run. ``None``: all that are done."""


def _note(note: MoveNote) -> MoveNoteOut:
    return MoveNoteOut(code=note.code.value, detail=note.detail)


def step_out(step: MoveStep) -> MoveStepOut:
    return MoveStepOut(
        library_item_id=step.item_id,
        source=step.source,
        target=step.target,
        can_move=step.can_move,
        problems=[_note(note) for note in step.problems],
        warnings=[_note(note) for note in step.warnings],
        create=step.create,
        files=step.files,
        linked_files=step.linked_files,
    )


def move_out(move: LibraryMove) -> MoveOut:
    return MoveOut(
        id=move.id,
        run_id=move.run_id,
        library_item_id=move.library_item_id,
        book_id=move.book_id,
        from_path=move.from_path,
        to_path=move.to_path,
        status=move.status,
        error_code=move.error_code,
        error=move.error,
        warnings=[
            MoveNoteOut(code=str(note.get("code")), detail=str(note.get("detail") or ""))
            for note in move.warnings or []
        ],
        created_dirs=list(move.created_dirs or []),
        removed_dirs=list(move.removed_dirs or []),
        files=move.files,
        linked_files=move.linked_files,
        abs_item_id=move.abs_item_id,
        abs_state=move.abs_state,
        undo_of=move.undo_of,
        auto=move.auto,
        requested_by=move.requested_by,
        started_at=move.started_at,
        finished_at=move.finished_at,
        created_at=move.created_at,
    )


def _summary(moves: list[LibraryMove]) -> RunSummaryOut:
    counts: dict[str, int] = {}
    for move in moves:
        counts[move.status] = counts.get(move.status, 0) + 1
    open_moves = any(MoveStatus(move.status) in sorting.OPEN_MOVE for move in moves)
    finished = [move.finished_at for move in moves if move.finished_at is not None]
    first = moves[0]
    return RunSummaryOut(
        run_id=first.run_id,
        requested_by=first.requested_by,
        auto=first.auto,
        undo=all(move.undo_of is not None for move in moves),
        created_at=min(move.created_at for move in moves),
        finished_at=None if open_moves or not finished else max(finished),
        total=len(moves),
        counts=counts,
        can_undo=counts.get(MoveStatus.DONE.value, 0),
    )


def run_out(moves: list[LibraryMove], refused: list[MoveStep] | None = None) -> RunOut:
    return RunOut(
        **_summary(moves).model_dump(),
        moves=[move_out(move) for move in moves],
        refused=[step_out(step) for step in refused or []],
    )


@router.post("/plan")
async def plan_moves(body: PlanRequest, session: SessionDep, store: SettingsStoreDep) -> PlanOut:
    """Dry run: what would happen with these books. Changes nothing."""
    steps = await sorting.plan(session, store.current.library, body.item_ids)
    movable = sum(step.can_move for step in steps)
    return PlanOut(
        steps=[step_out(step) for step in steps], movable=movable, refused=len(steps) - movable
    )


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_moves(
    body: PlanRequest,
    session: SessionDep,
    store: SettingsStoreDep,
    queue: JobsDep,
    user: CurrentUserDep,
) -> RunOut:
    """Move these books to where the check puts them. Plans again first; books that may not be
    moved now are left out and listed under ``refused``."""
    steps = await sorting.plan(session, store.current.library, body.item_ids)
    run_id, rows = await sorting.start_run(session, steps, requested_by=user.name)
    if not rows:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Keins der Bücher kann jetzt verschoben werden"
        )
    await queue_moves(queue, run_id, session=session)
    await session.commit()
    return run_out(rows, [step for step in steps if not step.can_move])


@router.get("/runs")
async def list_runs(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunPage:
    """Runs, the newest first."""
    order = (
        select(LibraryMove.run_id, func.max(LibraryMove.id).label("last"))
        .group_by(LibraryMove.run_id)
        .subquery()
    )
    total = await session.scalar(select(func.count()).select_from(order)) or 0
    run_ids = list(
        await session.scalars(
            select(order.c.run_id).order_by(order.c.last.desc()).limit(limit).offset(offset)
        )
    )
    moves = await session.scalars(
        select(LibraryMove).where(LibraryMove.run_id.in_(run_ids)).order_by(LibraryMove.id)
    )
    by_run: dict[str, list[LibraryMove]] = {run_id: [] for run_id in run_ids}
    for move in moves:
        by_run[move.run_id].append(move)
    return RunPage(runs=[_summary(rows) for rows in by_run.values() if rows], total=total)


@router.get("/runs/{run_id}")
async def get_run(run_id: str, session: SessionDep) -> RunOut:
    moves = await sorting.run_moves(session, run_id)
    if not moves:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Lauf {run_id} gibt es nicht")
    return run_out(moves)


@router.post("/runs/{run_id}/undo", status_code=status.HTTP_202_ACCEPTED)
async def undo_run(
    run_id: str,
    body: UndoRequest,
    session: SessionDep,
    store: SettingsStoreDep,
    queue: JobsDep,
    user: CurrentUserDep,
) -> RunOut:
    """Move the books of a run back, as a new run. Checked like any other move first."""
    if not await sorting.run_moves(session, run_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Lauf {run_id} gibt es nicht")
    steps, undo_of = await sorting.plan_undo(session, store.current.library, run_id, body.move_ids)
    new_run, rows = await sorting.start_run(session, steps, requested_by=user.name, undo_of=undo_of)
    if not rows:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Keins der Bücher kann jetzt zurückverschoben werden"
        )
    await queue_moves(queue, new_run, session=session)
    await session.commit()
    return run_out(rows, [step for step in steps if not step.can_move])
