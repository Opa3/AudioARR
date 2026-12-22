"""Persistent job queue with a worker in the same process.

Jobs are rows in SQLite. They survive restarts, are retried with a growing delay, respect
limits on how many run at once and can recur on an interval. See ``docs/jobs.md``.
"""

from audioarr.db.models import Job, JobSchedule, JobStatus
from audioarr.jobs.maintenance import register_backup_job, register_maintenance_jobs
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import (
    Backoff,
    JobContext,
    JobDefinition,
    JobHandler,
    JobRegistry,
    JobResult,
    PermanentJobError,
    RecurringJob,
    RetryLater,
    UnknownJobKindError,
)
from audioarr.jobs.worker import JobWorker

__all__ = [
    "Backoff",
    "Job",
    "JobContext",
    "JobDefinition",
    "JobHandler",
    "JobQueue",
    "JobRegistry",
    "JobResult",
    "JobSchedule",
    "JobStatus",
    "JobWorker",
    "PermanentJobError",
    "RecurringJob",
    "RetryLater",
    "UnknownJobKindError",
    "register_backup_job",
    "register_maintenance_jobs",
]
