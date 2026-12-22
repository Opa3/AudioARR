"""What kinds of jobs exist and how they behave."""

import random
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

type JobResult = Mapping[str, Any] | None
type JobHandler = Callable[[JobContext], Awaitable[JobResult]]


class UnknownJobKindError(LookupError):
    """No handler is registered under this name."""


class RetryLater(Exception):
    """Raised by a handler that is not done yet, for example while a download is running.

    The job runs again after ``delay``. This does not use up an attempt.
    """

    def __init__(self, delay: timedelta, reason: str = "") -> None:
        super().__init__(reason or f"retry in {delay}")
        self.delay = delay


class PermanentJobError(Exception):
    """Raised by a handler when trying again cannot help (for example rejected credentials)."""


@dataclass(frozen=True)
class JobContext:
    """What a handler gets to know about the run."""

    job_id: int
    kind: str
    payload: Mapping[str, Any]
    attempt: int
    """1 for the first run."""
    max_attempts: int

    @property
    def is_last_attempt(self) -> bool:
        return self.attempt >= self.max_attempts


@dataclass(frozen=True)
class Backoff:
    """Waiting time between attempts: ``base``, then multiplied by ``factor`` each time."""

    base: timedelta = timedelta(seconds=30)
    factor: float = 2.0
    maximum: timedelta = timedelta(hours=1)
    jitter: float = 0.1
    """Random share added or removed, so that failed jobs do not all return at once."""

    def delay(self, failed_attempts: int, rng: random.Random) -> timedelta:
        exponent = max(failed_attempts - 1, 0)
        # Cap the exponent as well: 2.0 ** 2000 overflows long before the maximum applies.
        seconds = self.base.total_seconds() * self.factor ** min(exponent, 64)
        seconds = min(seconds, self.maximum.total_seconds())
        if self.jitter:
            seconds *= 1 + rng.uniform(-self.jitter, self.jitter)
        return timedelta(seconds=max(seconds, 0.0))


@dataclass(frozen=True)
class JobDefinition:
    kind: str
    handler: JobHandler
    max_attempts: int = 3
    backoff: Backoff = field(default_factory=Backoff)
    concurrency: int | None = None
    """How many jobs of this kind may run at the same time. ``None``: no own limit."""
    timeout: timedelta | None = None
    """A run that takes longer counts as failed."""


@dataclass(frozen=True)
class RecurringJob:
    name: str
    kind: str
    interval: timedelta
    payload: Mapping[str, Any] = field(default_factory=dict)
    run_at_start: bool = False
    """First run right after the first start instead of one interval later."""


class JobRegistry:
    """All job kinds and recurring jobs of the application.

    Filled while the application is assembled, before the worker starts: a queued job whose
    kind is unknown at that point is marked as failed.
    """

    def __init__(self) -> None:
        self._definitions: dict[str, JobDefinition] = {}
        self._recurring: dict[str, RecurringJob] = {}

    def register(
        self,
        kind: str,
        handler: JobHandler,
        *,
        max_attempts: int = 3,
        backoff: Backoff | None = None,
        concurrency: int | None = None,
        timeout: timedelta | None = None,
    ) -> JobDefinition:
        if kind in self._definitions:
            raise ValueError(f"job kind {kind!r} is already registered")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if concurrency is not None and concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        definition = JobDefinition(
            kind=kind,
            handler=handler,
            max_attempts=max_attempts,
            backoff=backoff or Backoff(),
            concurrency=concurrency,
            timeout=timeout,
        )
        self._definitions[kind] = definition
        return definition

    def add_recurring(
        self,
        name: str,
        kind: str,
        *,
        every: timedelta,
        payload: Mapping[str, Any] | None = None,
        run_at_start: bool = False,
    ) -> RecurringJob:
        if name in self._recurring:
            raise ValueError(f"recurring job {name!r} is already registered")
        if every <= timedelta(0):
            raise ValueError("the interval must be positive")
        self.require(kind)
        recurring = RecurringJob(
            name=name,
            kind=kind,
            interval=every,
            payload=dict(payload or {}),
            run_at_start=run_at_start,
        )
        self._recurring[name] = recurring
        return recurring

    def get(self, kind: str) -> JobDefinition | None:
        return self._definitions.get(kind)

    def require(self, kind: str) -> JobDefinition:
        definition = self._definitions.get(kind)
        if definition is None:
            raise UnknownJobKindError(f"no job handler registered for {kind!r}")
        return definition

    @property
    def kinds(self) -> tuple[str, ...]:
        return tuple(self._definitions)

    @property
    def recurring(self) -> tuple[RecurringJob, ...]:
        return tuple(self._recurring.values())
