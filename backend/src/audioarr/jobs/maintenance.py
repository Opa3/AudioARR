"""Housekeeping: the queue itself and the daily backup."""

import asyncio
from datetime import timedelta

from audioarr.backup import create_backup, prune_backups
from audioarr.config import Settings
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

PURGE_KIND = "jobs.purge"


def register_maintenance_jobs(
    registry: JobRegistry, queue: JobQueue, *, keep_finished: timedelta = timedelta(days=30)
) -> None:
    """Delete finished jobs after a while, so the table does not grow forever."""

    async def purge(_context: JobContext) -> JobResult:
        return {"deleted": await queue.purge(keep_finished)}

    registry.register(PURGE_KIND, purge, max_attempts=1)
    registry.add_recurring(PURGE_KIND, PURGE_KIND, every=timedelta(days=1))


BACKUP_KIND = "system.backup"


def register_backup_job(registry: JobRegistry, settings: Settings) -> None:
    """A full backup once a day; old daily ones are pruned (``audioarr.backup``)."""

    async def run(_context: JobContext) -> JobResult:
        backup = await asyncio.to_thread(create_backup, settings, label="daily")
        deleted = await asyncio.to_thread(prune_backups, settings)
        return {"backup": backup.name, "size": backup.size, "deleted": deleted}

    registry.register(BACKUP_KIND, run, max_attempts=2, concurrency=1)
    registry.add_recurring(BACKUP_KIND, BACKUP_KIND, every=timedelta(days=1))
