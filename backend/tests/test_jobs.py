import asyncio
import logging
import random
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.db.models import Job, JobSchedule, JobStatus
from audioarr.jobs import (
    Backoff,
    JobContext,
    JobQueue,
    JobRegistry,
    JobResult,
    JobWorker,
    PermanentJobError,
    RetryLater,
    UnknownJobKindError,
    register_maintenance_jobs,
)
from audioarr.logging import register_secret

START = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
NO_JITTER = Backoff(base=timedelta(seconds=30), factor=2.0, jitter=0.0)


class FakeClock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def registry() -> JobRegistry:
    return JobRegistry()


@pytest.fixture
def queue(
    session_factory: async_sessionmaker[AsyncSession], registry: JobRegistry, clock: FakeClock
) -> JobQueue:
    return JobQueue(session_factory, registry, clock=clock)


@pytest.fixture
async def worker(queue: JobQueue) -> AsyncIterator[JobWorker]:
    job_worker = JobWorker(queue, concurrency=4, rng=random.Random(1))  # noqa: S311
    yield job_worker
    await job_worker.stop(grace=0)


async def _reload(queue: JobQueue, job: Job) -> Job:
    loaded = await queue.get(job.id)
    assert loaded is not None
    return loaded


# --------------------------------------------------------------------------- basics


async def test_a_job_runs_with_its_payload_and_keeps_its_result(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    seen: list[JobContext] = []

    async def scan(context: JobContext) -> JobResult:
        seen.append(context)
        return {"books": 37}

    registry.register("library.scan", scan)
    job = await queue.enqueue("library.scan", {"library_id": "lib_1"})
    assert job.status is JobStatus.QUEUED

    await worker.run_until_idle()

    done = await _reload(queue, job)
    assert done.status is JobStatus.SUCCEEDED
    assert done.result == {"books": 37}
    assert done.attempts == 1
    assert done.finished_at == START
    assert seen[0].payload == {"library_id": "lib_1"}
    assert seen[0].attempt == 1
    assert seen[0].job_id == job.id


async def test_unknown_kinds_are_refused_when_queueing(queue: JobQueue) -> None:
    with pytest.raises(UnknownJobKindError):
        await queue.enqueue("libary.scan")


async def test_a_payload_that_cannot_be_stored_is_refused_when_queueing(
    queue: JobQueue, registry: JobRegistry
) -> None:
    registry.register("noop", _noop)

    with pytest.raises(TypeError):
        await queue.enqueue("noop", {"when": START})


async def test_delayed_jobs_wait_for_their_time(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker, clock: FakeClock
) -> None:
    registry.register("noop", _noop)
    job = await queue.enqueue("noop", delay=timedelta(minutes=10))

    await worker.run_until_idle()
    assert (await _reload(queue, job)).status is JobStatus.QUEUED

    clock.advance(minutes=10)
    await worker.run_until_idle()
    assert (await _reload(queue, job)).status is JobStatus.SUCCEEDED


async def test_higher_priority_runs_first_then_oldest(
    queue: JobQueue, registry: JobRegistry
) -> None:
    order: list[str] = []

    async def record(context: JobContext) -> JobResult:
        order.append(context.payload["name"])
        return None

    registry.register("record", record)
    await queue.enqueue("record", {"name": "first normal"})
    await queue.enqueue("record", {"name": "second normal"})
    await queue.enqueue("record", {"name": "urgent"}, priority=10)

    one_at_a_time = JobWorker(queue, concurrency=1)
    await one_at_a_time.run_until_idle()

    assert order == ["urgent", "first normal", "second normal"]


async def test_a_job_can_be_queued_inside_the_callers_transaction(
    queue: JobQueue,
    registry: JobRegistry,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry.register("noop", _noop)

    async with session_factory() as session:
        await queue.enqueue("noop", session=session)
        await session.rollback()
    assert await queue.list() == []

    async with session_factory() as session:
        await queue.enqueue("noop", session=session)
        await session.commit()
    assert len(await queue.list()) == 1


# ---------------------------------------------------------------------------- retries


async def test_failed_jobs_are_retried_with_growing_delay(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker, clock: FakeClock
) -> None:
    attempts: list[int] = []

    async def flaky(context: JobContext) -> JobResult:
        attempts.append(context.attempt)
        if context.attempt < 3:
            raise ConnectionError("Prowlarr not reachable")
        return {"ok": True}

    registry.register("search", flaky, max_attempts=3, backoff=NO_JITTER)
    job = await queue.enqueue("search")

    await worker.run_until_idle()
    first = await _reload(queue, job)
    assert first.status is JobStatus.QUEUED
    assert first.run_at == START + timedelta(seconds=30)
    assert first.last_error == "ConnectionError: Prowlarr not reachable"

    # Not due yet: nothing happens.
    clock.advance(seconds=29)
    await worker.run_until_idle()
    assert attempts == [1]

    clock.advance(seconds=1)
    await worker.run_until_idle()
    second = await _reload(queue, job)
    assert second.run_at == clock.now + timedelta(seconds=60)

    clock.advance(seconds=60)
    await worker.run_until_idle()
    done = await _reload(queue, job)
    assert attempts == [1, 2, 3]
    assert done.status is JobStatus.SUCCEEDED
    assert done.last_error is None


async def test_a_job_fails_for_good_when_its_attempts_are_used_up(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker, clock: FakeClock
) -> None:
    async def broken(_context: JobContext) -> JobResult:
        raise RuntimeError("kaputt")

    registry.register("broken", broken, max_attempts=2, backoff=NO_JITTER)
    job = await queue.enqueue("broken")

    await worker.run_until_idle()
    clock.advance(seconds=30)
    await worker.run_until_idle()
    clock.advance(hours=5)
    await worker.run_until_idle()

    failed = await _reload(queue, job)
    assert failed.status is JobStatus.FAILED
    assert failed.attempts == 2
    assert failed.last_error == "RuntimeError: kaputt"
    assert failed.finished_at is not None


async def test_a_permanent_error_is_not_retried(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    async def rejected(_context: JobContext) -> JobResult:
        raise PermanentJobError("Prowlarr rejected the API key")

    registry.register("search", rejected, max_attempts=5)
    job = await queue.enqueue("search")

    await worker.run_until_idle()

    failed = await _reload(queue, job)
    assert failed.status is JobStatus.FAILED
    assert failed.attempts == 1
    assert failed.last_error == "PermanentJobError: Prowlarr rejected the API key"


async def test_retry_later_waits_without_using_up_attempts(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker, clock: FakeClock
) -> None:
    polls = 0

    async def watch_download(_context: JobContext) -> JobResult:
        nonlocal polls
        polls += 1
        if polls <= 5:
            raise RetryLater(timedelta(minutes=1), "still downloading")
        return {"state": "seeding"}

    registry.register("download.watch", watch_download, max_attempts=2)
    job = await queue.enqueue("download.watch")

    for _ in range(5):
        await worker.run_until_idle()
        waiting = await _reload(queue, job)
        assert waiting.status is JobStatus.QUEUED
        assert waiting.attempts == 0
        assert waiting.run_at == clock.now + timedelta(minutes=1)
        clock.advance(minutes=1)
    await worker.run_until_idle()

    assert (await _reload(queue, job)).status is JobStatus.SUCCEEDED
    assert polls == 6


async def test_a_job_that_takes_too_long_counts_as_failed(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    async def hangs(_context: JobContext) -> JobResult:
        await asyncio.sleep(60)
        return None

    registry.register("hangs", hangs, max_attempts=1, timeout=timedelta(milliseconds=20))
    job = await queue.enqueue("hangs")

    await worker.run_until_idle()

    failed = await _reload(queue, job)
    assert failed.status is JobStatus.FAILED
    assert failed.last_error == "TimeoutError"


async def test_known_secrets_never_end_up_in_the_stored_error(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    register_secret("mam-passkey-abcdef123456")

    async def leaks(_context: JobContext) -> JobResult:
        raise RuntimeError("GET https://tracker/download?passkey=mam-passkey-abcdef123456 failed")

    registry.register("leaks", leaks, max_attempts=1)
    job = await queue.enqueue("leaks")

    await worker.run_until_idle()

    error = (await _reload(queue, job)).last_error
    assert error is not None
    assert "mam-passkey" not in error
    assert "passkey=***" in error


async def test_the_backoff_grows_up_to_its_maximum() -> None:
    backoff = Backoff(base=timedelta(seconds=30), factor=2.0, maximum=timedelta(minutes=10))
    rng = random.Random(7)  # noqa: S311

    delays = [backoff.delay(attempt, rng).total_seconds() for attempt in (1, 2, 3, 4, 50, 5000)]

    assert 27 <= delays[0] <= 33
    assert 54 <= delays[1] <= 66
    assert 108 <= delays[2] <= 132
    assert 216 <= delays[3] <= 264
    assert 540 <= delays[4] <= 660
    assert 540 <= delays[5] <= 660


# ------------------------------------------------------------------------ concurrency


class _Gate:
    """Handlers block here until the test lets them go, and report how many run at once."""

    def __init__(self) -> None:
        self.running = 0
        self.peak = 0
        self.started = 0
        self._release = asyncio.Event()

    async def handler(self, _context: JobContext) -> JobResult:
        self.running += 1
        self.started += 1
        self.peak = max(self.peak, self.running)
        try:
            await self._release.wait()
        finally:
            self.running -= 1
        return None

    def release(self) -> None:
        self._release.set()


async def _settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_the_worker_never_runs_more_jobs_than_its_limit(
    queue: JobQueue, registry: JobRegistry
) -> None:
    gate = _Gate()
    registry.register("slow", gate.handler)
    for _ in range(5):
        await queue.enqueue("slow")
    two_at_a_time = JobWorker(queue, concurrency=2)

    assert await two_at_a_time.run_pending() == 2
    await _settle()
    assert await two_at_a_time.run_pending() == 0
    assert gate.running == 2

    gate.release()
    await two_at_a_time.run_until_idle()

    assert gate.started == 5
    assert gate.peak == 2


async def test_a_kind_can_be_limited_to_one_run_at_a_time(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    conversions = _Gate()
    scans = _Gate()
    registry.register("m4b.convert", conversions.handler, concurrency=1)
    registry.register("library.scan", scans.handler)
    for _ in range(3):
        await queue.enqueue("m4b.convert")
    await queue.enqueue("library.scan")

    # Four free slots, but the conversions must not take more than one of them, and the
    # waiting conversions must not keep the scan behind them from starting.
    assert await worker.run_pending() == 2
    await _settle()
    assert conversions.running == 1
    assert scans.running == 1

    conversions.release()
    scans.release()
    await worker.run_until_idle()

    assert conversions.started == 3
    assert conversions.peak == 1


# ------------------------------------------------------------------------- dedupe


async def test_the_same_work_is_not_queued_twice(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    registry.register("search", _noop)

    first = await queue.enqueue("search", {"wish_id": 7}, dedupe_key="search:wish:7")
    again = await queue.enqueue("search", {"wish_id": 7}, dedupe_key="search:wish:7")
    other = await queue.enqueue("search", {"wish_id": 8}, dedupe_key="search:wish:8")

    assert again.id == first.id
    assert other.id != first.id
    assert len(await queue.list()) == 2

    # Once the job is done, the same work can be queued again.
    await worker.run_until_idle()
    later = await queue.enqueue("search", {"wish_id": 7}, dedupe_key="search:wish:7")
    assert later.id != first.id


# ------------------------------------------------------------------- cancel and retry


async def test_a_queued_job_can_be_cancelled(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    ran = False

    async def handler(_context: JobContext) -> JobResult:
        nonlocal ran
        ran = True
        return None

    registry.register("noop", handler)
    job = await queue.enqueue("noop")

    assert await queue.cancel(job.id) is True
    await worker.run_until_idle()

    assert (await _reload(queue, job)).status is JobStatus.CANCELLED
    assert ran is False
    assert await queue.cancel(job.id) is False
    assert await queue.cancel(999) is False


async def test_a_queued_job_can_be_cancelled_by_its_dedupe_key(
    queue: JobQueue,
    registry: JobRegistry,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry.register("search", _noop)
    waiting = await queue.enqueue(
        "search", {"wish_id": 7}, dedupe_key="search:7", delay=timedelta(minutes=1)
    )
    other = await queue.enqueue("search", {"wish_id": 8}, dedupe_key="search:8")

    # In the caller's transaction: nothing changes without its commit.
    async with session_factory() as session:
        assert await queue.cancel_queued("search:7", session=session) == 1
        await session.rollback()
    assert (await _reload(queue, waiting)).status is JobStatus.QUEUED

    assert await queue.cancel_queued("search:7") == 1
    assert await queue.cancel_queued("search:7") == 0
    assert await queue.cancel_queued("search:9") == 0
    cancelled = await _reload(queue, waiting)
    assert (cancelled.status, cancelled.finished_at) == (JobStatus.CANCELLED, START)
    assert (await _reload(queue, other)).status is JobStatus.QUEUED


async def test_cancelling_by_dedupe_key_leaves_a_running_job_alone(
    queue: JobQueue, registry: JobRegistry
) -> None:
    gate = _Gate()
    registry.register("slow", gate.handler, max_attempts=3)
    job = await queue.enqueue("slow", dedupe_key="slow:1")
    worker = JobWorker(queue, poll_interval=0.01)
    await worker.start()
    try:
        await _wait_for(lambda: gate.running == 1)

        assert await queue.cancel_queued("slow:1") == 0
        assert (await _reload(queue, job)).status is JobStatus.RUNNING
    finally:
        await worker.stop(grace=0)


async def test_a_running_job_can_be_cancelled(queue: JobQueue, registry: JobRegistry) -> None:
    gate = _Gate()
    registry.register("slow", gate.handler, max_attempts=3)
    job = await queue.enqueue("slow")
    worker = JobWorker(queue, poll_interval=0.01)
    await worker.start()
    try:
        await _wait_for(lambda: gate.running == 1)

        assert await queue.cancel(job.id) is True
        await _wait_for(lambda: not worker.running_job_ids)

        cancelled = await _reload(queue, job)
        assert cancelled.status is JobStatus.CANCELLED
        assert cancelled.finished_at is not None
    finally:
        await worker.stop(grace=0)

    # Cancelled means cancelled: the job does not come back after the stop.
    assert (await _reload(queue, job)).status is JobStatus.CANCELLED


async def test_a_failed_job_can_be_queued_again(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    fail = True

    async def handler(_context: JobContext) -> JobResult:
        if fail:
            raise RuntimeError("kaputt")
        return None

    registry.register("import", handler, max_attempts=1)
    job = await queue.enqueue("import")
    await worker.run_until_idle()
    assert (await _reload(queue, job)).status is JobStatus.FAILED

    fail = False
    retried = await queue.retry(job.id)
    assert retried is not None
    await worker.run_until_idle()

    done = await _reload(queue, job)
    assert done.status is JobStatus.SUCCEEDED
    assert done.attempts == 1
    assert await queue.retry(job.id) is None


# ------------------------------------------------------------------------- restarts


async def test_queued_jobs_survive_a_restart(
    session_factory: async_sessionmaker[AsyncSession], clock: FakeClock
) -> None:
    def new_process() -> tuple[JobQueue, list[Any]]:
        seen: list[Any] = []

        async def handler(context: JobContext) -> JobResult:
            seen.append(context.payload)
            return None

        registry = JobRegistry()
        registry.register("import", handler)
        return JobQueue(session_factory, registry, clock=clock), seen

    before, _ = new_process()
    await before.enqueue("import", {"download_id": 1})
    await before.enqueue("import", {"download_id": 2}, delay=timedelta(hours=1))

    after, seen = new_process()
    worker = JobWorker(after)
    await worker.recover_interrupted()
    await worker.run_until_idle()
    assert seen == [{"download_id": 1}]

    clock.advance(hours=1)
    await worker.run_until_idle()
    assert seen == [{"download_id": 1}, {"download_id": 2}]


async def test_jobs_that_were_running_when_the_process_died_run_again(
    queue: JobQueue,
    registry: JobRegistry,
    session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    runs: list[int] = []

    async def handler(context: JobContext) -> JobResult:
        runs.append(context.attempt)
        return None

    registry.register("import", handler, max_attempts=3)
    registry.register("crasher", handler, max_attempts=1)
    interrupted = await queue.enqueue("import")
    out_of_attempts = await queue.enqueue("crasher")
    # What a killed process leaves behind: rows that still say "running".
    async with session_factory() as session:
        for job in (await session.scalars(select(Job))).all():
            job.status = JobStatus.RUNNING
            job.attempts = 1
            job.started_at = START
        await session.commit()

    worker = JobWorker(queue)
    with caplog.at_level(logging.WARNING):
        await worker.start()
    try:
        await _wait_for(lambda: bool(runs))
        await _wait_for(lambda: not worker.running_job_ids)
    finally:
        await worker.stop(grace=0)

    assert "interrupted by a restart" in caplog.text
    recovered = await _reload(queue, interrupted)
    assert recovered.status is JobStatus.SUCCEEDED
    assert recovered.attempts == 2
    assert runs == [2]
    # A job that takes the process down with it must not do that forever.
    failed = await _reload(queue, out_of_attempts)
    assert failed.status is JobStatus.FAILED
    assert failed.last_error == "Interrupted by a restart, no attempts left"


async def test_a_shutdown_puts_running_jobs_back_without_costing_an_attempt(
    queue: JobQueue, registry: JobRegistry
) -> None:
    gate = _Gate()
    registry.register("slow", gate.handler, max_attempts=1)
    job = await queue.enqueue("slow")
    worker = JobWorker(queue, poll_interval=0.01)
    await worker.start()
    await _wait_for(lambda: gate.running == 1)

    await worker.stop(grace=0)

    waiting = await _reload(queue, job)
    assert waiting.status is JobStatus.QUEUED
    assert waiting.attempts == 0

    gate.release()
    restarted = JobWorker(queue)
    await restarted.run_until_idle()
    assert (await _reload(queue, job)).status is JobStatus.SUCCEEDED


async def test_a_shutdown_lets_short_jobs_finish(queue: JobQueue, registry: JobRegistry) -> None:
    async def short(_context: JobContext) -> JobResult:
        await asyncio.sleep(0.05)
        return {"done": True}

    registry.register("short", short)
    job = await queue.enqueue("short")
    worker = JobWorker(queue, poll_interval=0.01)
    await worker.start()
    await _wait_for(lambda: bool(worker.running_job_ids))

    await worker.stop(grace=5)

    assert (await _reload(queue, job)).status is JobStatus.SUCCEEDED


async def test_jobs_of_a_kind_that_no_longer_exists_fail_visibly(
    queue: JobQueue,
    registry: JobRegistry,
    worker: JobWorker,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry.register("noop", _noop)
    async with session_factory() as session:
        session.add(Job(kind="removed.in.this.version", run_at=START))
        await session.commit()
    job = await queue.enqueue("noop")

    await worker.run_until_idle()

    assert (await _reload(queue, job)).status is JobStatus.SUCCEEDED
    orphan = (await queue.list(kind="removed.in.this.version"))[0]
    assert orphan.status is JobStatus.FAILED
    assert orphan.last_error is not None
    assert "removed.in.this.version" in orphan.last_error


# ------------------------------------------------------------------------ recurring


async def test_recurring_jobs_run_on_their_interval(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker, clock: FakeClock
) -> None:
    runs: list[datetime] = []

    async def scan(_context: JobContext) -> JobResult:
        runs.append(clock.now)
        return None

    registry.register("library.scan", scan)
    registry.add_recurring("library.scan", "library.scan", every=timedelta(hours=6))

    await worker.run_until_idle()
    assert runs == []

    clock.advance(hours=6)
    await worker.run_until_idle()
    clock.advance(hours=3)
    await worker.run_until_idle()
    clock.advance(hours=3)
    await worker.run_until_idle()

    assert runs == [START + timedelta(hours=6), START + timedelta(hours=12)]
    scheduled = await queue.list(kind="library.scan")
    assert {job.schedule_name for job in scheduled} == {"library.scan"}


async def test_a_recurring_job_can_run_right_at_the_first_start(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker
) -> None:
    runs = 0

    async def handler(context: JobContext) -> JobResult:
        nonlocal runs
        runs += 1
        assert context.payload == {"full": True}
        return None

    registry.register("downloads.sync", handler)
    registry.add_recurring(
        "downloads.sync",
        "downloads.sync",
        every=timedelta(minutes=1),
        payload={"full": True},
        run_at_start=True,
    )

    await worker.run_until_idle()

    assert runs == 1


async def test_schedules_keep_their_rhythm_across_restarts_and_skip_missed_runs(
    session_factory: async_sessionmaker[AsyncSession], clock: FakeClock
) -> None:
    runs = 0

    def new_process() -> JobWorker:
        async def handler(_context: JobContext) -> JobResult:
            nonlocal runs
            runs += 1
            return None

        registry = JobRegistry()
        registry.register("library.scan", handler)
        registry.add_recurring("library.scan", "library.scan", every=timedelta(hours=6))
        return JobWorker(JobQueue(session_factory, registry, clock=clock))

    await new_process().run_until_idle()

    # A restart five hours in must not push the first run to eleven hours.
    clock.advance(hours=5)
    restarted = new_process()
    await restarted.run_until_idle()
    assert runs == 0
    clock.advance(hours=1)
    await restarted.run_until_idle()
    assert runs == 1

    # Two days off: one run when it is back, not eight.
    clock.advance(days=2)
    back = new_process()
    await back.run_until_idle()
    await back.run_until_idle()
    assert runs == 2


async def test_a_recurring_job_does_not_pile_up_while_its_last_run_is_still_busy(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker, clock: FakeClock
) -> None:
    gate = _Gate()
    registry.register("slow.scan", gate.handler)
    registry.add_recurring("slow.scan", "slow.scan", every=timedelta(minutes=1), run_at_start=True)

    await worker.run_pending()
    await _settle()
    for _ in range(3):
        clock.advance(minutes=1)
        await worker.run_pending()
        await _settle()

    assert gate.started == 1
    assert len(await queue.list(kind="slow.scan")) == 1

    gate.release()
    await worker.run_until_idle()


async def test_a_schedule_can_be_disabled_or_slowed_down_in_the_database(
    queue: JobQueue,
    registry: JobRegistry,
    worker: JobWorker,
    clock: FakeClock,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    runs = 0

    async def handler(_context: JobContext) -> JobResult:
        nonlocal runs
        runs += 1
        return None

    registry.register("search.missing", handler)
    registry.add_recurring("search.missing", "search.missing", every=timedelta(hours=1))
    await worker.run_until_idle()

    async with session_factory() as session:
        schedule = await session.get_one(JobSchedule, "search.missing")
        schedule.interval_override_seconds = 4 * 3600
        await session.commit()
    clock.advance(hours=1)
    await worker.run_until_idle()
    assert runs == 1
    clock.advance(hours=3)
    await worker.run_until_idle()
    assert runs == 1
    clock.advance(hours=1)
    await worker.run_until_idle()
    assert runs == 2

    async with session_factory() as session:
        schedule = await session.get_one(JobSchedule, "search.missing")
        schedule.enabled = False
        await session.commit()
    clock.advance(days=1)
    await worker.run_until_idle()
    assert runs == 2


def test_registration_mistakes_are_caught_early(registry: JobRegistry) -> None:
    registry.register("noop", _noop)

    with pytest.raises(ValueError, match="already registered"):
        registry.register("noop", _noop)
    with pytest.raises(UnknownJobKindError):
        registry.add_recurring("typo", "nop", every=timedelta(hours=1))
    with pytest.raises(ValueError, match="positive"):
        registry.add_recurring("zero", "noop", every=timedelta(0))
    with pytest.raises(ValueError, match="max_attempts"):
        registry.register("never", _noop, max_attempts=0)


# ----------------------------------------------------------------------- maintenance


async def test_old_finished_jobs_are_purged_and_open_ones_kept(
    queue: JobQueue, registry: JobRegistry, worker: JobWorker, clock: FakeClock
) -> None:
    register_maintenance_jobs(registry, queue, keep_finished=timedelta(days=30))
    registry.register("noop", _noop)
    old = await queue.enqueue("noop")
    await worker.run_until_idle()
    waiting = await queue.enqueue("noop", delay=timedelta(days=365))

    clock.advance(days=31)
    recent = await queue.enqueue("noop")
    await worker.run_until_idle()

    assert await queue.get(old.id) is None
    assert await queue.get(recent.id) is not None
    assert await queue.get(waiting.id) is not None
    purge = (await queue.list(kind="jobs.purge"))[0]
    assert purge.status is JobStatus.SUCCEEDED
    assert purge.result == {"deleted": 1}


# ----------------------------------------------------------------------- application


async def test_the_application_runs_jobs_in_the_background(app: FastAPI) -> None:
    done = asyncio.Event()

    async def handler(_context: JobContext) -> JobResult:
        done.set()
        return None

    registry: JobRegistry = app.state.job_registry
    queue: JobQueue = app.state.jobs
    registry.register("test.ping", handler)

    job = await queue.enqueue("test.ping")

    # No waiting for the next poll: queueing wakes the worker.
    async with asyncio.timeout(1):
        await done.wait()
    await _wait_for(lambda: not app.state.job_worker.running_job_ids)
    assert (await _reload(queue, job)).status is JobStatus.SUCCEEDED
    assert "jobs.purge" in registry.kinds


# --------------------------------------------------------------------------- helpers


async def _noop(_context: JobContext) -> JobResult:
    return None


async def _wait_for(condition: Callable[[], bool]) -> None:
    """Wait for something a background task does. Fails instead of hanging."""
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110 - polls plain state of the code under test
            await asyncio.sleep(0.005)
