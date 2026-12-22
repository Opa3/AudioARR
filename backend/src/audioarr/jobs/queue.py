"""Adding, inspecting and cancelling jobs."""

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.db.base import utcnow
from audioarr.db.models import Job, JobStatus
from audioarr.jobs.registry import JobRegistry

ACTIVE_STATUSES = (JobStatus.QUEUED, JobStatus.RUNNING)
FINISHED_STATUSES = (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED)

# Must match the partial unique index uq_jobs_active_dedupe_key.
_ACTIVE_DEDUPE_INDEX = text("status IN ('queued', 'running')")


class JobQueue:
    """The persistent queue. Jobs are rows, so they survive a restart.

    This class only stores and reads. Running the jobs is the worker's part.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        registry: JobRegistry,
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.session_factory = session_factory
        self.registry = registry
        self.clock = clock
        self._on_enqueue: Callable[[], None] | None = None
        self._cancel_running: Callable[[int], bool] | None = None

    def attach_worker(
        self, *, on_enqueue: Callable[[], None], cancel_running: Callable[[int], bool]
    ) -> None:
        self._on_enqueue = on_enqueue
        self._cancel_running = cancel_running

    def detach_worker(self) -> None:
        self._on_enqueue = None
        self._cancel_running = None

    async def enqueue(
        self,
        kind: str,
        payload: Mapping[str, Any] | None = None,
        *,
        delay: timedelta | None = None,
        run_at: datetime | None = None,
        priority: int = 0,
        dedupe_key: str | None = None,
        max_attempts: int | None = None,
        schedule_name: str | None = None,
        session: AsyncSession | None = None,
    ) -> Job:
        """Add a job and return it.

        ``dedupe_key``: if a queued or running job with the same key exists, nothing is added
        and that job is returned.

        ``session``: add the job as part of the caller's transaction, so that the job exists
        exactly if the caller's change is committed. The caller commits.
        """
        definition = self.registry.require(kind)
        if delay is not None and run_at is not None:
            raise ValueError("pass either delay or run_at, not both")
        payload = dict(payload or {})
        json.dumps(payload)  # fail here, with a clear traceback, and not at commit time

        now = self.clock()
        values = {
            "kind": kind,
            "payload": payload,
            "status": JobStatus.QUEUED,
            "priority": priority,
            "run_at": run_at or now + (delay or timedelta(0)),
            "max_attempts": max_attempts or definition.max_attempts,
            "dedupe_key": dedupe_key,
            "schedule_name": schedule_name,
        }

        if session is not None:
            return await self._insert(session, values)
        async with self.session_factory() as own_session:
            job = await self._insert(own_session, values)
            await own_session.commit()
        if self._on_enqueue is not None:
            self._on_enqueue()
        return job

    async def _insert(self, session: AsyncSession, values: dict[str, Any]) -> Job:
        insert = sqlite_insert(Job).values(**values)
        dedupe_key = values["dedupe_key"]
        if dedupe_key is not None:
            insert = insert.on_conflict_do_nothing(
                index_elements=[Job.dedupe_key], index_where=_ACTIVE_DEDUPE_INDEX
            )
        statement = insert.returning(Job.id)
        job_id = (await session.execute(statement)).scalar_one_or_none()
        if job_id is not None:
            return await session.get_one(Job, job_id)
        existing = await session.scalars(
            select(Job).where(Job.dedupe_key == dedupe_key, Job.status.in_(ACTIVE_STATUSES))
        )
        return existing.one()

    async def get(self, job_id: int) -> Job | None:
        async with self.session_factory() as session:
            return await session.get(Job, job_id)

    async def list(
        self,
        *,
        status: JobStatus | Sequence[JobStatus] | None = None,
        kind: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Job]:
        """Newest first."""
        statement = select(Job).order_by(Job.id.desc()).limit(limit).offset(offset)
        if isinstance(status, JobStatus):
            statement = statement.where(Job.status == status)
        elif status is not None:
            statement = statement.where(Job.status.in_(status))
        if kind is not None:
            statement = statement.where(Job.kind == kind)
        async with self.session_factory() as session:
            return list((await session.scalars(statement)).all())

    async def cancel(self, job_id: int) -> bool:
        """Cancel a queued or running job. ``False`` if it was already finished or unknown."""
        now = self.clock()
        async with self.session_factory() as session:
            result = await session.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == JobStatus.QUEUED)
                .values(status=JobStatus.CANCELLED, finished_at=now, updated_at=now)
            )
            await session.commit()
        if result.rowcount == 1:  # type: ignore[attr-defined]
            return True
        return self._cancel_running is not None and self._cancel_running(job_id)

    async def cancel_queued(self, dedupe_key: str, *, session: AsyncSession | None = None) -> int:
        """Cancel the queued job with this ``dedupe_key``; one that runs already goes on.
        Returns how many were cancelled (0 or 1).

        ``session``: as part of the caller's transaction, which commits.
        """
        now = self.clock()
        statement = (
            update(Job)
            .where(Job.dedupe_key == dedupe_key, Job.status == JobStatus.QUEUED)
            .values(status=JobStatus.CANCELLED, finished_at=now, updated_at=now)
        )
        if session is not None:
            result = await session.execute(statement)
            return int(result.rowcount)  # type: ignore[attr-defined]
        async with self.session_factory() as own_session:
            result = await own_session.execute(statement)
            await own_session.commit()
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def retry(self, job_id: int) -> Job | None:
        """Queue a failed or cancelled job again, with all attempts available."""
        now = self.clock()
        async with self.session_factory() as session:
            job = await session.get(Job, job_id)
            if job is None or job.status not in (JobStatus.FAILED, JobStatus.CANCELLED):
                return None
            job.status = JobStatus.QUEUED
            job.attempts = 0
            job.run_at = now
            job.finished_at = None
            await session.commit()
        if self._on_enqueue is not None:
            self._on_enqueue()
        return job

    async def purge(self, older_than: timedelta) -> int:
        """Delete finished jobs that ended more than ``older_than`` ago."""
        cutoff = self.clock() - older_than
        async with self.session_factory() as session:
            result = await session.execute(
                delete(Job).where(Job.status.in_(FINISHED_STATUSES), Job.finished_at < cutoff)
            )
            await session.commit()
        return int(result.rowcount)  # type: ignore[attr-defined]
