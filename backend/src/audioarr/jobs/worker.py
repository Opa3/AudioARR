"""Runs queued jobs inside the application process."""

import asyncio
import json
import logging
import random
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from audioarr.db.models import Job, JobSchedule, JobStatus
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import (
    JobContext,
    JobDefinition,
    PermanentJobError,
    RecurringJob,
    RetryLater,
)
from audioarr.logging import redact

logger = logging.getLogger(__name__)

_MAX_ERROR_LENGTH = 4000
_FINISH_ATTEMPTS = 3


@dataclass
class _Running:
    task: asyncio.Task[None]
    kind: str
    cancel_requested: bool = False
    """Cancelled by a person. Without this flag a cancellation means shutdown."""
    cancelling: bool = False

    def cancel(self) -> None:
        # Only once: a second cancellation would hit the code that records the outcome.
        if not self.cancelling:
            self.cancelling = True
            self.task.cancel()


class JobWorker:
    """Picks up due jobs, runs their handlers and records the outcome.

    One worker per process. It starts as many jobs at once as ``concurrency`` allows, and per
    kind as many as the kind's own limit allows. Failed jobs return to the queue with a
    growing delay until their attempts are used up.
    """

    def __init__(
        self,
        queue: JobQueue,
        *,
        concurrency: int = 4,
        poll_interval: float = 2.0,
        rng: random.Random | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        self._queue = queue
        self._registry = queue.registry
        self._session_factory = queue.session_factory
        self._clock = queue.clock
        self._concurrency = concurrency
        self._poll_interval = poll_interval
        self._rng = rng or random.Random()  # noqa: S311 - jitter, not cryptography
        self._running: dict[int, _Running] = {}
        self._wakeup = asyncio.Event()
        self._loop_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._known_schedules: frozenset[str] = frozenset()
        self._finished = 0

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        """Take over what an earlier run left behind and start working in the background."""
        if self._loop_task is not None:
            raise RuntimeError("the job worker is already running")
        self._stopping = False
        await self.recover_interrupted()
        self._queue.attach_worker(on_enqueue=self.wake, cancel_running=self._cancel_running)
        self._loop_task = asyncio.create_task(self._loop(), name="audioarr-job-worker")

    async def stop(self, grace: float = 5.0) -> None:
        """Stop taking jobs. Running jobs get ``grace`` seconds, then go back to the queue."""
        self._stopping = True
        self._queue.detach_worker()
        self._wakeup.set()
        if self._loop_task is not None:
            await self._loop_task
            self._loop_task = None

        tasks = [running.task for running in self._running.values()]
        if not tasks:
            return
        if grace > 0:
            await asyncio.wait(tasks, timeout=grace)
        for running in list(self._running.values()):
            running.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def wake(self) -> None:
        """Look for work now instead of at the next poll."""
        self._wakeup.set()

    @property
    def running_job_ids(self) -> frozenset[int]:
        return frozenset(self._running)

    async def _loop(self) -> None:
        while not self._stopping:
            # Clear before looking: a wake-up that arrives while we look is not lost.
            self._wakeup.clear()
            try:
                await self.run_pending()
            except Exception:
                logger.exception("Job worker could not look for work, trying again")
            try:
                async with asyncio.timeout(self._poll_interval):
                    await self._wakeup.wait()
            except TimeoutError:
                pass

    # ------------------------------------------------------------------- recovery

    async def recover_interrupted(self) -> int:
        """Handle jobs that were running when the process died.

        They return to the queue. The interrupted run counts as an attempt, so a job that
        takes the whole process down cannot do so forever.
        """
        now = self._clock()
        async with self._session_factory() as session:
            interrupted = (
                await session.scalars(select(Job).where(Job.status == JobStatus.RUNNING))
            ).all()
            for job in interrupted:
                if job.id in self._running:
                    continue
                if job.attempts >= job.max_attempts:
                    job.status = JobStatus.FAILED
                    job.finished_at = now
                    job.last_error = "Interrupted by a restart, no attempts left"
                else:
                    job.status = JobStatus.QUEUED
                    job.run_at = now
                    job.last_error = "Interrupted by a restart"
            await session.commit()
        if interrupted:
            logger.warning("Recovered %d job(s) interrupted by a restart", len(interrupted))
        return len(interrupted)

    # ------------------------------------------------------------------ scheduling

    async def run_pending(self) -> int:
        """Queue due recurring jobs and start as many due jobs as the limits allow.

        Returns the number of jobs started. Called by the background loop; tests call it
        directly to stay in control of time.
        """
        now = self._clock()
        await self._enqueue_recurring(now)

        started = 0
        while not self._stopping and len(self._running) < self._concurrency:
            progressed = False
            for job in await self._due_jobs(now, limit=self._concurrency - len(self._running)):
                definition = self._registry.get(job.kind)
                if definition is None:
                    await self._fail_unknown(job, now)
                    progressed = True
                elif self._has_capacity(definition) and await self._claim(job, now):
                    self._start(job, definition)
                    started += 1
                    progressed = True
            if not progressed:
                break
        return started

    async def run_until_idle(self) -> None:
        """Run everything that is due now, including what those jobs queue. For tests."""
        while True:
            finished_before = self._finished
            started = await self.run_pending()
            tasks = [running.task for running in self._running.values()]
            if tasks:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            elif not started and self._finished == finished_before:
                # Nothing started, nothing running, and nothing ended while we looked (a job
                # that ends during the look can free a slot the look did not see).
                return

    def _has_capacity(self, definition: JobDefinition) -> bool:
        if len(self._running) >= self._concurrency:
            return False
        if definition.concurrency is None:
            return True
        running = sum(1 for entry in self._running.values() if entry.kind == definition.kind)
        return running < definition.concurrency

    def _saturated_kinds(self) -> list[str]:
        counts = Counter(entry.kind for entry in self._running.values())
        saturated = []
        for kind, count in counts.items():
            definition = self._registry.get(kind)
            limit = definition.concurrency if definition is not None else None
            if limit is not None and count >= limit:
                saturated.append(kind)
        return saturated

    async def _due_jobs(self, now: datetime, *, limit: int) -> list[Job]:
        statement = (
            select(Job)
            .where(Job.status == JobStatus.QUEUED, Job.run_at <= now)
            .order_by(Job.priority.desc(), Job.run_at, Job.id)
            .limit(limit)
        )
        # Kinds at their limit must not occupy the window and starve everything behind them.
        saturated = self._saturated_kinds()
        if saturated:
            statement = statement.where(Job.kind.not_in(saturated))
        async with self._session_factory() as session:
            return list((await session.scalars(statement)).all())

    async def _claim(self, job: Job, now: datetime) -> bool:
        """Mark the job as running. ``False`` if it was cancelled in the meantime."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(Job)
                .where(Job.id == job.id, Job.status == JobStatus.QUEUED)
                .values(
                    status=JobStatus.RUNNING,
                    attempts=Job.attempts + 1,
                    started_at=now,
                    finished_at=None,
                    updated_at=now,
                )
            )
            await session.commit()
        if result.rowcount != 1:  # type: ignore[attr-defined]
            return False
        job.attempts += 1
        return True

    async def _fail_unknown(self, job: Job, now: datetime) -> None:
        logger.error("Job %d has unknown kind %r and cannot run", job.id, job.kind)
        await self._record(
            job.id,
            status=JobStatus.FAILED,
            finished_at=now,
            last_error=f"No handler registered for job kind {job.kind!r}",
        )

    def _start(self, job: Job, definition: JobDefinition) -> None:
        context = JobContext(
            job_id=job.id,
            kind=job.kind,
            payload=dict(job.payload),
            attempt=job.attempts,
            max_attempts=job.max_attempts,
        )
        task = asyncio.create_task(
            self._execute(definition, context), name=f"audioarr-job-{job.id}-{job.kind}"
        )
        self._running[job.id] = _Running(task=task, kind=job.kind)

    def _cancel_running(self, job_id: int) -> bool:
        running = self._running.get(job_id)
        if running is None:
            return False
        running.cancel_requested = True
        running.cancel()
        return True

    # ------------------------------------------------------------------- execution

    async def _execute(self, definition: JobDefinition, context: JobContext) -> None:
        try:
            changes = await self._run_handler(definition, context)
            await self._record(context.job_id, **changes)
        finally:
            self._running.pop(context.job_id, None)
            self._finished += 1
            self._wakeup.set()

    async def _run_handler(self, definition: JobDefinition, context: JobContext) -> dict[str, Any]:
        """Run the handler and translate what happened into changes of the job row."""
        job = f"Job {context.job_id} ({context.kind})"
        try:
            if definition.timeout is None:
                result = await definition.handler(context)
            else:
                async with asyncio.timeout(definition.timeout.total_seconds()):
                    result = await definition.handler(context)
        except asyncio.CancelledError:
            now = self._clock()
            running = self._running.get(context.job_id)
            if running is not None and running.cancel_requested:
                logger.info("%s cancelled", job)
                return {"status": JobStatus.CANCELLED, "finished_at": now}
            # Shutdown: not the job's fault, so it keeps its attempt and runs after the restart.
            logger.info("%s interrupted by shutdown, back in the queue", job)
            return {"status": JobStatus.QUEUED, "run_at": now, "attempts": context.attempt - 1}
        except RetryLater as signal:
            return {
                "status": JobStatus.QUEUED,
                "run_at": self._clock() + signal.delay,
                "attempts": context.attempt - 1,
            }
        except PermanentJobError as exc:
            logger.error("%s failed for good: %s", job, exc)
            return {
                "status": JobStatus.FAILED,
                "finished_at": self._clock(),
                "last_error": _describe(exc),
            }
        except Exception as exc:
            now = self._clock()
            if context.is_last_attempt:
                logger.exception("%s failed, no attempts left", job)
                return {
                    "status": JobStatus.FAILED,
                    "finished_at": now,
                    "last_error": _describe(exc),
                }
            delay = definition.backoff.delay(context.attempt, self._rng)
            logger.warning(
                "%s failed (attempt %d of %d), next try in %ds: %s",
                job,
                context.attempt,
                context.max_attempts,
                delay.total_seconds(),
                _describe(exc),
            )
            return {
                "status": JobStatus.QUEUED,
                "run_at": now + delay,
                "last_error": _describe(exc),
            }
        else:
            logger.debug("%s done", job)
            return {
                "status": JobStatus.SUCCEEDED,
                "finished_at": self._clock(),
                "result": _storable(result, job),
                "last_error": None,
            }

    async def _record(self, job_id: int, **changes: Any) -> None:
        """Write the outcome. Tried a few times: a lost outcome would leave the job stuck."""
        for attempt in range(1, _FINISH_ATTEMPTS + 1):
            try:
                async with self._session_factory() as session:
                    await session.execute(
                        update(Job)
                        .where(Job.id == job_id)
                        .values(updated_at=self._clock(), **changes)
                    )
                    await session.commit()
                return
            except SQLAlchemyError:
                if attempt == _FINISH_ATTEMPTS:
                    # The row stays "running" and is picked up again after the next restart.
                    logger.exception("Could not record the outcome of job %d", job_id)
                    return
                await asyncio.sleep(0.5 * attempt)

    # ------------------------------------------------------------------- recurring

    async def _enqueue_recurring(self, now: datetime) -> None:
        recurring = {job.name: job for job in self._registry.recurring}
        if not recurring:
            return
        if frozenset(recurring) != self._known_schedules:
            await self._create_schedules(recurring, now)
            self._known_schedules = frozenset(recurring)

        async with self._session_factory() as session:
            due = (
                await session.scalars(
                    select(JobSchedule).where(
                        JobSchedule.enabled,
                        JobSchedule.next_run_at <= now,
                        JobSchedule.name.in_(recurring),
                    )
                )
            ).all()
            for schedule in due:
                definition = recurring[schedule.name]
                # If the previous run is still queued or running, this adds nothing. Missed
                # runs are not made up for: after a long downtime the job runs once.
                await self._queue.enqueue(
                    definition.kind,
                    definition.payload,
                    dedupe_key=f"schedule:{schedule.name}",
                    schedule_name=schedule.name,
                    session=session,
                )
                schedule.last_run_at = now
                schedule.next_run_at = now + _interval(schedule, definition)
            if due:
                await session.commit()

    async def _create_schedules(self, recurring: dict[str, RecurringJob], now: datetime) -> None:
        async with self._session_factory() as session:
            existing = set(
                (
                    await session.scalars(
                        select(JobSchedule.name).where(JobSchedule.name.in_(recurring))
                    )
                ).all()
            )
            for name, definition in recurring.items():
                if name in existing:
                    continue
                first_run = now if definition.run_at_start else now + definition.interval
                session.add(JobSchedule(name=name, next_run_at=first_run))
            await session.commit()


def _interval(schedule: JobSchedule, definition: RecurringJob) -> timedelta:
    if schedule.interval_override_seconds:
        return timedelta(seconds=schedule.interval_override_seconds)
    return definition.interval


def _describe(exc: BaseException) -> str:
    """Error text for the job row. It is shown in the UI, so known secrets are masked."""
    text = redact(f"{type(exc).__name__}: {exc}".rstrip(": "))
    return text[:_MAX_ERROR_LENGTH]


def _storable(result: Any, job: str) -> dict[str, Any] | None:
    if result is None:
        return None
    try:
        stored: dict[str, Any] = json.loads(json.dumps(dict(result)))
    except (TypeError, ValueError):
        logger.warning("%s returned a result that cannot be stored as JSON, dropped", job)
        return None
    return stored
