"""Persistent job queue."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from audioarr.db.base import Base, TimestampMixin, utcnow
from audioarr.db.columns import StrEnumType, UTCDateTime
from audioarr.db.models.enums import JobStatus


class Job(TimestampMixin, Base):
    """One unit of background work. Managed by ``audioarr.jobs``."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(100), index=True)
    """Name of the registered handler, for example ``library.scan``."""
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """Arguments for the handler. Must never contain credentials."""
    status: Mapped[JobStatus] = mapped_column(StrEnumType(JobStatus), default=JobStatus.QUEUED)
    priority: Mapped[int] = mapped_column(default=0)
    """Higher runs first."""
    run_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    """Earliest start. Moved into the future for delayed jobs and for retries."""
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    dedupe_key: Mapped[str | None] = mapped_column(String(255))
    """At most one queued or running job per key."""
    schedule_name: Mapped[str | None] = mapped_column(String(100))
    """Set for runs that a recurring schedule created."""
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        Index("ix_jobs_status_run_at", "status", "run_at"),
        Index(
            "uq_jobs_active_dedupe_key",
            "dedupe_key",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
        ),
    )

    def __repr__(self) -> str:
        return f"<Job {self.id} {self.kind} {self.status}>"


class JobSchedule(Base):
    """State of a recurring job. The schedule itself is defined in code."""

    __tablename__ = "job_schedules"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    interval_override_seconds: Mapped[int | None] = mapped_column()
    """Interval chosen by the user. ``None``: the interval from the code applies."""
    next_run_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    def __repr__(self) -> str:
        return f"<JobSchedule {self.name} next={self.next_run_at}>"
