"""Carry out the moves of a run and check them in Audiobookshelf (UP-25, AP-251, AP-252).

library.move:          for each move of the run: still free? ──> rename ──> path, catalog,
                       history ──> check the library again ──> library.verify_moves
library.verify_moves:  scan in Audiobookshelf ──> is the item at its new place, with its id?

Moves wait while an import runs: an import writes into the library and the planner of the next
import reads it. Reading the library (``library.sync``) and moving share a lock, so a scan never
sees a library halfway through a run.
"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import aclosing
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.library import sorting
from audioarr.core.library.moves import MoveCode, MoveError, MoveOutcome, execute_move
from audioarr.core.library.review import check_library
from audioarr.core.library.sorting import AbsState, MoveStatus
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import ImportJob, Job, LibraryItem, LibraryMove
from audioarr.db.models.enums import ImportStatus, JobStatus
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import normalize_rel_path
from audioarr.jobs.kinds import (
    IMPORT_RUN,
    LIBRARY_MOVE,
    LIBRARY_VERIFY_MOVES,
    queue_request_tags,
)
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult, RetryLater

logger = logging.getLogger(__name__)

__all__ = ["LIBRARY_MOVE", "LIBRARY_VERIFY_MOVES", "LibraryMover"]

WAIT_FOR_IMPORTS = timedelta(seconds=30)
VERIFY_EVERY = timedelta(seconds=20)
VERIFY_GIVE_UP = timedelta(minutes=10)

type Mover = Callable[..., MoveOutcome]


class LibraryMover:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        queue: JobQueue,
        lock: asyncio.Lock | None = None,
        mover: Mover = execute_move,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._queue = queue
        self.lock = lock or asyncio.Lock()
        """Shared with ``library.sync``."""
        self._move = mover

    def register(self, registry: JobRegistry) -> None:
        registry.register(LIBRARY_MOVE, self.run, max_attempts=3, concurrency=1)
        registry.register(LIBRARY_VERIFY_MOVES, self.verify, max_attempts=5, concurrency=1)

    # --- library.move ----------------------------------------------------------------------

    async def run(self, context: JobContext) -> JobResult:
        run_id = str(context.payload["run_id"])
        async with self._sessions() as session:
            if await _imports_running(session):
                raise RetryLater(WAIT_FOR_IMPORTS, "waiting for running imports")
        settings = self._store.current.library
        root = Path(settings.root)
        folder_mode = int(settings.folder_mode, 8)
        counts: dict[str, int] = {}
        async with self.lock, self._sessions() as session:
            for move in await sorting.run_moves(session, run_id):
                if move.status == MoveStatus.MOVING.value:
                    await self._recover(session, root, move)
                if move.status == MoveStatus.PENDING.value:
                    await self._carry_out(session, root, move, folder_mode, run_id)
                counts[move.status] = counts.get(move.status, 0) + 1
            review = await check_library(session, settings, now=utcnow())
            await session.commit()
            moved = [
                move
                for move in await sorting.run_moves(session, run_id)
                if move.status == MoveStatus.DONE.value and move.abs_state is None
            ]
            if moved:
                await self._start_verify(session, run_id, moved)
            await session.commit()
        logger.info("Library run %s: %s", run_id, counts)
        return {"run_id": run_id, **counts, "review": review.as_dict()}

    async def _carry_out(
        self,
        session: AsyncSession,
        root: Path,
        move: LibraryMove,
        folder_mode: int,
        run_id: str,
    ) -> None:
        item = await sorting.load_item(session, move.library_item_id)
        problem = await _problem(session, move, item, run_id)
        if problem is not None:
            sorting.fail_move(move, problem[0], problem[1], now=utcnow())
            await session.commit()
            return
        move.status = MoveStatus.MOVING.value
        move.started_at = utcnow()
        await session.commit()
        try:
            outcome = await asyncio.to_thread(
                self._move, root, move.from_path, move.to_path, folder_mode=folder_mode
            )
        except MoveError as exc:
            sorting.fail_move(move, exc.code, str(exc), now=utcnow())
        except OSError as exc:
            sorting.fail_move(move, MoveCode.IO_ERROR, str(exc), now=utcnow())
        else:
            await sorting.finish_move(session, move, item, outcome, now=utcnow())
        await session.commit()

    async def _recover(self, session: AsyncSession, root: Path, move: LibraryMove) -> None:
        """A run stopped between ``moving`` and the end (restart): the disk tells which."""
        source, target = await asyncio.to_thread(
            lambda: (_exists(root, move.from_path), _exists(root, move.to_path))
        )
        if target and not source:
            item = await sorting.load_item(session, move.library_item_id)
            await sorting.finish_move(
                session, move, item, MoveOutcome(created=[], removed=[]), now=utcnow()
            )
        elif source and not target:
            move.status = MoveStatus.PENDING.value
        else:
            sorting.fail_move(
                move,
                MoveCode.IO_ERROR,
                "Nach einem Neustart unklar, ob verschoben wurde. Bitte die Ordner ansehen.",
                now=utcnow(),
            )
        await session.commit()

    async def _start_verify(
        self, session: AsyncSession, run_id: str, moved: list[LibraryMove]
    ) -> None:
        settings = self._store.current.audiobookshelf
        try:
            self._adapters.library_target(settings)
            configured = bool(settings.library_id)
        except NotConfiguredError:
            configured = False
        for move in moved:
            move.abs_state = (AbsState.SCAN if configured else AbsState.NOT_CHECKED).value
        if configured:
            await self._queue.enqueue(
                LIBRARY_VERIFY_MOVES,
                {"run_id": run_id, "since": utcnow().isoformat()},
                dedupe_key=f"{LIBRARY_VERIFY_MOVES}:{run_id}",
                session=session,
            )

    # --- library.verify_moves --------------------------------------------------------------

    async def verify(self, context: JobContext) -> JobResult:
        """Ask Audiobookshelf to scan, then wait until it shows each folder at its new place."""
        run_id = str(context.payload["run_id"])
        since = context.payload.get("since")
        waited = utcnow() - datetime.fromisoformat(since) if since else VERIFY_GIVE_UP
        settings = self._store.current.audiobookshelf
        async with self._sessions() as session:
            open_moves = [
                move
                for move in await sorting.run_moves(session, run_id)
                if move.status == MoveStatus.DONE.value
                and move.abs_state in {AbsState.SCAN.value, AbsState.WAITING.value}
            ]
            if not open_moves:
                return {"skipped": True}
            try:
                target_client = self._adapters.library_target(settings)
                if not settings.library_id:
                    raise NotConfiguredError("Audiobookshelf", ["library_id"])
            except NotConfiguredError:
                _settle(open_moves, AbsState.NOT_CHECKED)
                await session.commit()
                return {"verified": False}
            try:
                async with aclosing(target_client) as target:
                    if any(move.abs_state == AbsState.SCAN.value for move in open_moves):
                        await target.scan(settings.library_id)
                        _settle(open_moves, AbsState.WAITING)
                        await session.commit()
                        raise RetryLater(VERIFY_EVERY, "waiting for the library scan")
                    shown = {
                        normalize_rel_path(entry.rel_path): entry
                        for entry in await target.list_items(settings.library_id)
                        if entry.rel_path and not entry.is_missing
                    }
            except IntegrationError as exc:
                if not context.is_last_attempt:
                    raise
                logger.warning("Moves of run %s not checked in Audiobookshelf: %s", run_id, exc)
                _settle(open_moves, AbsState.NOT_CHECKED)
                await session.commit()
                return {"verified": False}

            states: dict[str, int] = {}
            new_items: set[int] = set()
            for move in open_moves:
                found = shown.get(normalize_rel_path(move.to_path))
                if found is None:
                    continue
                if move.abs_item_id is None:
                    move.abs_state = AbsState.FOUND.value
                elif found.id == move.abs_item_id:
                    move.abs_state = AbsState.KEPT.value
                else:
                    move.abs_state = AbsState.NEW_ITEM.value
                item = await session.get(LibraryItem, move.library_item_id or -1)
                if item is not None and item.path == move.to_path:
                    if item.abs_item_id != found.id and item.book_id is not None:
                        new_items.add(item.book_id)
                    item.abs_item_id = found.id
                    item.abs_library_id = found.library_id
            # A new item in Audiobookshelf has none of the old one's tags.
            await queue_request_tags(self._queue, sorted(new_items), session=session)
            waiting = [move for move in open_moves if move.abs_state == AbsState.WAITING.value]
            if waiting and waited < VERIFY_GIVE_UP:
                await session.commit()
                raise RetryLater(VERIFY_EVERY, f"{len(waiting)} folders not shown yet")
            _settle(waiting, AbsState.NOT_FOUND)
            await session.commit()
            for move in await sorting.run_moves(session, run_id):
                if move.abs_state is not None:
                    states[move.abs_state] = states.get(move.abs_state, 0) + 1
        return {"run_id": run_id, **states}


async def _imports_running(session: AsyncSession) -> bool:
    running = await session.scalar(
        select(Job.id).where(Job.kind == IMPORT_RUN, Job.status == JobStatus.RUNNING).limit(1)
    )
    if running is not None:
        return True
    importing = await session.scalar(
        select(ImportJob.id).where(ImportJob.status == ImportStatus.IMPORTING).limit(1)
    )
    return importing is not None


async def _problem(
    session: AsyncSession, move: LibraryMove, item: LibraryItem | None, run_id: str
) -> tuple[MoveCode, str] | None:
    """What speaks against the move now, between the dry run and this run."""
    if item is None or item.is_missing:
        return MoveCode.SOURCE_MISSING, "Der Buchordner ist nicht mehr in der Bibliothek"
    if item.path != move.from_path:
        return MoveCode.NOT_PROPOSED, f"Liegt inzwischen unter {item.path}"
    busy = await sorting.busy_items(session, [item.id], run_id=run_id)
    if item.id in busy:
        return MoveCode.BUSY, busy[item.id]
    return None


def _settle(moves: list[LibraryMove], state: AbsState) -> None:
    for move in moves:
        move.abs_state = state.value


def _exists(root: Path, rel_path: str) -> bool:
    return (root / rel_path).exists() or (root / rel_path).is_symlink()
