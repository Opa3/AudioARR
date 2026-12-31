"""The full check of the library, started by a person (``docs/bibliothek.md``).

library.full_check:  waits for the reading of the library queued with it ──> one ai.library_check
                     per book folder, a few in the queue at a time (``jobs/ai.py`` runs three
                     of them at once) ──> the check of the library once more; what the model said
                     is kept in the result of the run

The run has no table of its own: it is the newest ``library.full_check`` job, and its checks are
the ``ai.library_check`` jobs queued after it. So it goes on after a restart. It waits at a limit
of the AI settings and while the checks only fail, and tries a failed folder again at the end.
"""

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.ai import AiService
from audioarr.core.library.full_check import Outcome, Report, report
from audioarr.core.library.review import check_library
from audioarr.core.settings.schema import LibrarySettings
from audioarr.db.base import utcnow
from audioarr.db.models import AiCall, Job, JobStatus, LibraryItem
from audioarr.jobs.ai import LIBRARY_CHECK, queue_library_check
from audioarr.jobs.chapters import ChapterDoctor
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.queue import ACTIVE_STATUSES, JobQueue
from audioarr.jobs.registry import (
    JobContext,
    JobRegistry,
    JobResult,
    PermanentJobError,
    RetryLater,
)

logger = logging.getLogger(__name__)

FULL_CHECK = "library.full_check"
QUEUED_AT_ONCE = 6
"""Checks of the run that run or wait at most, so that a single check somebody asks for does not
wait behind hundreds."""
TICK = timedelta(seconds=5)
LIMIT_PAUSE = timedelta(minutes=10)
ERROR_PAUSE = timedelta(minutes=1)
"""How often a run that is paused because of errors looks again."""
ATTEMPTS = 3
"""Checks of one folder within one run."""
FAILING = 5
FAILING_FOR = timedelta(minutes=15)
"""This many checks of the run failing in a row within this time pause it: the provider is down
or refuses."""
TOKENS_PER_CHECK = 5_000
"""Estimate while no check of the last 30 days says better."""
LIMIT_MESSAGE = "Grenze erreicht"
"""Start of the message of a check that a limit of the AI settings refused."""


class RunState(StrEnum):
    NEVER = "never"
    RUNNING = "running"
    DONE = "done"
    CANCELLED = "cancelled"
    FAILED = "failed"


class Phase(StrEnum):
    """What a running check does right now."""

    READING = "reading"
    """The library is read first."""
    CHECKING = "checking"
    PAUSED_LIMIT = "paused_limit"
    """A limit of the AI settings is reached. It goes on by itself once there is room."""
    PAUSED_ERRORS = "paused_errors"
    """The last checks all failed. It tries again by itself."""


class FullCheckStatus(BaseModel):
    state: RunState
    phase: Phase | None = None
    note: str | None = None
    """German: why the run is paused or failed."""
    started_at: datetime | None = None
    started_by: str | None = None
    finished_at: datetime | None = None
    total: int = 0
    """Books of the run."""
    done: int = 0
    """Books the run is through with."""
    report: Report = Field(default_factory=Report)
    configured: bool
    """An AI provider is set up."""
    books: int
    """Books in the library now: what a new run would check."""
    tokens_per_check: int
    max_tokens_per_day: int | None
    tokens_24h: int


@dataclass
class FolderRun:
    """What the run did with one folder so far."""

    active: bool = False
    """A check of it waits or runs."""
    tries: int = 0
    """Finished checks; one refused by a limit does not count."""
    outcome: Outcome | None = None
    """Of the newest finished check."""
    job_id: int = 0
    finished_at: datetime | None = None

    def settled(self, path: str, book_id: int | None) -> bool:
        """Nothing more to do for this folder: a check of it as it is now worked out, or the
        run gave up."""
        if self.active or self.outcome is None:
            return False
        if self.tries >= ATTEMPTS:
            return True
        return self.outcome.error is None and self.outcome.fits(path, book_id)


def _json(value: Any) -> Any:
    """``json_extract`` hands objects and lists out as JSON text."""
    return json.loads(value) if isinstance(value, str) else value


async def folder_runs(session: AsyncSession, run_id: int) -> dict[int, FolderRun]:
    """The checks queued since the run started, by folder. Without the large parts of their
    results that nothing here needs."""

    def field(path: str) -> Any:
        return func.json_extract(Job.result, path)

    rows = await session.execute(
        select(
            Job.id,
            Job.status,
            Job.finished_at,
            Job.last_error,
            func.json_extract(Job.payload, "$.library_item_id"),
            field("$.ok"),
            field("$.error"),
            field("$.value.path"),
            field("$.value.catalog.book_id"),
            field("$.value.verdict"),
            field("$.value.reason"),
            field("$.value.doubts"),
            field("$.value.position"),
            field("$.value.candidates"),
            field("$.value.best_asin"),
            field("$.value.linked_automatically"),
        )
        .where(Job.kind == LIBRARY_CHECK, Job.id > run_id)
        .order_by(Job.id)
    )
    found: dict[int, FolderRun] = {}
    for row in rows:
        (job_id, status, finished_at, last_error, item_id, ok, error, path, book_id) = row[:9]
        (verdict, reason, doubts, position, candidates, best_asin, linked) = row[9:]
        run = found.setdefault(int(item_id), FolderRun())
        if status in ACTIVE_STATUSES:
            run.active = True
            continue
        if status is JobStatus.CANCELLED:
            continue
        run.job_id, run.finished_at = job_id, finished_at
        if status is JobStatus.SUCCEEDED and ok:
            other = next(
                (
                    str(entry.get("title"))
                    for entry in _json(candidates) or []
                    if best_asin and entry.get("asin") == best_asin
                ),
                None,
            )
            try:
                run.outcome = Outcome(
                    path=path,
                    book_id=book_id,
                    verdict=verdict,
                    reason=reason,
                    doubts=_json(doubts) or [],
                    position=_json(position),
                    other=other,
                    linked_automatically=bool(linked),
                )
                run.tries += 1
                continue
            except ValidationError:
                error = "Die Antwort der Prüfung ist unlesbar"
        message = str(error or last_error or "Die Prüfung ist fehlgeschlagen")
        run.outcome = Outcome(path="", book_id=None, error=message)
        run.tries += not message.startswith(LIMIT_MESSAGE)
    return found


def failing(runs: Sequence[FolderRun], now: datetime) -> str | None:
    """The message of the newest failure, if the newest checks all failed just now."""
    finished = sorted(
        (run for run in runs if run.finished_at is not None),
        key=lambda run: run.job_id,
        reverse=True,
    )[:FAILING]
    if len(finished) < FAILING:
        return None
    for run in finished:
        if (
            run.outcome is None
            or run.outcome.error is None
            or run.finished_at is None
            or now - run.finished_at >= FAILING_FOR
        ):
            return None
    return finished[0].outcome.error if finished[0].outcome else None


class FullCheck:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        queue: JobQueue,
        ai: AiService,
        library_sync: LibrarySync,
        chapters: ChapterDoctor,
        library_settings: Callable[[], LibrarySettings],
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = session_factory
        self._queue = queue
        self._ai = ai
        self._sync = library_sync
        self._chapters = chapters
        self._library_settings = library_settings
        self._now = clock

    def register(self, registry: JobRegistry) -> None:
        registry.register(FULL_CHECK, self.run, max_attempts=3, concurrency=1)

    # --- actions of a person (API) -----------------------------------------------------------

    async def start(self, *, actor: str) -> Job:
        """Check every book once more. A run that waits or runs already is returned."""
        async with self._sessions() as session:
            last = await self._last_run(session)
        if last is not None and last.status in ACTIVE_STATUSES:
            return last
        sync = await self._sync.enqueue()
        chapters = await self._chapters.enqueue_check()
        return await self._queue.enqueue(
            FULL_CHECK,
            {"actor": actor, "sync_job": sync.id, "chapters_job": chapters.id},
            dedupe_key=FULL_CHECK,
        )

    async def cancel(self) -> None:
        """Stop the run. Checks that run already are finished, the waiting ones are dropped."""
        async with self._sessions() as session:
            last = await self._last_run(session)
        if last is None or last.status not in ACTIVE_STATUSES:
            return
        await self._queue.cancel(last.id)
        async with self._sessions() as session:
            waiting = list(
                await session.scalars(
                    select(Job.id).where(
                        Job.kind == LIBRARY_CHECK,
                        Job.id > last.id,
                        Job.status == JobStatus.QUEUED,
                    )
                )
            )
        for job_id in waiting:
            await self._queue.cancel(job_id)

    async def status(self) -> FullCheckStatus:
        """The newest run with what it found, and what a new one would cost."""
        usage = await self._ai.usage()
        async with self._sessions() as session:
            present = await self._present(session)
            status = FullCheckStatus(
                state=RunState.NEVER,
                configured=self._ai.configured,
                books=len(present),
                tokens_per_check=await self._tokens_per_check(session),
                max_tokens_per_day=usage.max_tokens_per_day,
                tokens_24h=usage.tokens_24h,
            )
            run = await self._last_run(session)
            if run is None:
                return status
            status.started_at = run.created_at
            status.started_by = str(run.payload.get("actor") or "") or None
            status.finished_at = run.finished_at
            if run.status is JobStatus.SUCCEEDED and run.result is not None:
                status.state = RunState.DONE
                ids = [int(item_id) for item_id in run.result["items"]]
                outcomes = {
                    int(item_id): Outcome.model_validate(outcome)
                    for item_id, outcome in run.result["outcomes"].items()
                }
                status.total = status.done = len(set(ids) & {item_id for item_id, *_ in present})
                status.report = await report(session, outcomes, ids)
                return status

            runs = await folder_runs(session, run.id)
            settled = [
                item_id
                for item_id, path, book_id in present
                if item_id in runs and runs[item_id].settled(path, book_id)
            ]
            status.total, status.done = len(present), len(settled)
            outcomes = {
                item_id: outcome
                for item_id in settled
                if (outcome := runs[item_id].outcome) is not None
            }
            status.report = await report(session, outcomes, settled)
            if run.status is JobStatus.CANCELLED:
                status.state = RunState.CANCELLED
            elif run.status is JobStatus.FAILED:
                status.state = RunState.FAILED
                status.note = run.last_error
            else:
                status.state = RunState.RUNNING
                status.phase = Phase.CHECKING
                if await self._active(session, run.payload.get("sync_job")):
                    status.phase = Phase.READING
                elif len(settled) < len(present):
                    if reason := await self._ai.limit_reason():
                        status.phase, status.note = Phase.PAUSED_LIMIT, reason
                    elif error := failing(list(runs.values()), self._now()):
                        status.phase, status.note = Phase.PAUSED_ERRORS, error
            return status

    # --- library.full_check ------------------------------------------------------------------

    async def run(self, context: JobContext) -> JobResult:
        """One step of the run: queue the next checks, or finish it."""
        payload = context.payload
        async with self._sessions() as session:
            if await self._active(session, payload.get("sync_job")):
                raise RetryLater(TICK, "the library is being read")
        if not self._ai.configured:
            raise PermanentJobError("Es ist kein KI-Anbieter eingerichtet")
        async with self._sessions() as session:
            present = await self._present(session)
            runs = await folder_runs(session, context.job_id)
        open_ = [
            item_id
            for item_id, path, book_id in present
            if item_id not in runs or not runs[item_id].settled(path, book_id)
        ]
        if not open_:
            async with self._sessions() as session:
                if await self._active(session, payload.get("chapters_job")):
                    raise RetryLater(TICK, "the chapters are being checked")
            return await self._finish(present, runs)
        if reason := await self._ai.limit_reason():
            raise RetryLater(LIMIT_PAUSE, reason)
        if error := failing(list(runs.values()), self._now()):
            raise RetryLater(ERROR_PAUSE, error)
        active = sum(run.active for run in runs.values())
        due = [item_id for item_id in open_ if item_id not in runs or not runs[item_id].active]
        # Folders not tried yet first, those that failed at the end.
        due.sort(key=lambda item_id: (runs[item_id].tries if item_id in runs else 0, item_id))
        actor = str(payload.get("actor", "system"))
        for item_id in due[: max(QUEUED_AT_ONCE - active, 0)]:
            await queue_library_check(self._queue, item_id, actor=actor)
        raise RetryLater(TICK, f"{len(open_)} folders left to check")

    async def _finish(
        self, present: Sequence[tuple[int, str, int | None]], runs: dict[int, FolderRun]
    ) -> dict[str, Any]:
        async with self._sessions() as session:
            # Checks that ran side by side may each have missed what another one decided.
            await check_library(session, self._library_settings(), now=self._now())
            await session.commit()
        outcomes = {
            str(item_id): outcome.model_dump(mode="json")
            for item_id, _path, _book_id in present
            if (outcome := runs[item_id].outcome) is not None and outcome.noteworthy
        }
        logger.info("Full check of the library done: %d books", len(present))
        return {"items": [item_id for item_id, _path, _book_id in present], "outcomes": outcomes}

    # --- shared ------------------------------------------------------------------------------

    @staticmethod
    async def _last_run(session: AsyncSession) -> Job | None:
        found: Job | None = await session.scalar(
            select(Job).where(Job.kind == FULL_CHECK).order_by(Job.id.desc()).limit(1)
        )
        return found

    @staticmethod
    async def _present(session: AsyncSession) -> list[tuple[int, str, int | None]]:
        rows = await session.execute(
            select(LibraryItem.id, LibraryItem.path, LibraryItem.book_id)
            .where(LibraryItem.is_missing.is_(False))
            .order_by(LibraryItem.id)
        )
        return [(item_id, path, book_id) for item_id, path, book_id in rows]

    @staticmethod
    async def _active(session: AsyncSession, job_id: Any) -> bool:
        if job_id is None:
            return False
        job = await session.get(Job, int(job_id))
        return job is not None and job.status in ACTIVE_STATUSES

    async def _tokens_per_check(self, session: AsyncSession) -> int:
        since = self._now() - timedelta(days=30)
        tokens = await session.scalar(
            select(func.sum(AiCall.input_tokens + AiCall.output_tokens)).where(
                AiCall.feature == "library_check", AiCall.created_at >= since
            )
        )
        checks = await session.scalar(
            select(func.count(Job.id)).where(
                Job.kind == LIBRARY_CHECK,
                Job.status == JobStatus.SUCCEEDED,
                Job.finished_at >= since,
                func.json_extract(Job.result, "$.ok"),
            )
        )
        if not tokens or not checks:
            return TOKENS_PER_CHECK
        return int(round(int(tokens) / checks, -2))
