"""Live events for the web UI (AP-025): new history entries, as soon as they are written.

One loop per process reads the history after the last ID it has seen and hands every new entry
to all subscribers (the open ``/api/v1/events`` streams). The history stays the only source, so
nothing else in AudioARR has to announce changes.

A subscriber that cannot keep up gets ``RESET`` instead of the events it missed and reloads
everything it shows.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.db.models import HistoryEvent

logger = logging.getLogger(__name__)

POLL_EVERY = timedelta(seconds=1)
QUEUE_SIZE = 200
BATCH = 500


@dataclass(frozen=True, slots=True)
class LiveEvent:
    id: int
    occurred_at: datetime
    event_type: str
    actor: str
    message: str | None
    data: dict[str, Any]
    wish_id: int | None
    book_id: int | None
    series_id: int | None
    download_id: int | None
    import_job_id: int | None

    @classmethod
    def of(cls, event: HistoryEvent) -> "LiveEvent":
        return cls(
            id=event.id,
            occurred_at=event.occurred_at,
            event_type=event.event_type,
            actor=event.actor,
            message=event.message,
            data=dict(event.data or {}),
            wish_id=event.wish_id,
            book_id=event.book_id,
            series_id=event.series_id,
            download_id=event.download_id,
            import_job_id=event.import_job_id,
        )


class _Reset:
    def __repr__(self) -> str:
        return "RESET"


RESET: Final = _Reset()
"""Put into a subscription in place of events it missed."""


@dataclass(eq=False)
class Subscription:
    queue: asyncio.Queue[LiveEvent | _Reset] = field(
        default_factory=lambda: asyncio.Queue(QUEUE_SIZE)
    )
    start: int = 0
    """Last history ID before the subscription began."""

    def offer(self, event: LiveEvent) -> None:
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            # Too slow: drop what is waiting and tell the reader to reload.
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(RESET)


class LiveFeed:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        interval: timedelta = POLL_EVERY,
    ) -> None:
        self._session_factory = session_factory
        self._interval = interval
        self._subscribers: set[Subscription] = set()
        self._last = 0
        self._stopping = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    @property
    def position(self) -> int:
        """Last history ID handed out."""
        return self._last

    @property
    def subscribers(self) -> int:
        return len(self._subscribers)

    async def start(self) -> None:
        async with self._session_factory() as session:
            self._last = await session.scalar(select(func.max(HistoryEvent.id))) or 0
        self._stopping.clear()
        self._task = asyncio.create_task(self._run(), name="live-feed")

    async def stop(self) -> None:
        self._stopping.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    @contextlib.asynccontextmanager
    async def subscribe(self) -> AsyncIterator[Subscription]:
        subscription = Subscription(start=self._last)
        self._subscribers.add(subscription)
        try:
            yield subscription
        finally:
            self._subscribers.discard(subscription)

    async def since(self, after: int, *, limit: int) -> list[LiveEvent]:
        """Events after ``after`` up to the current position, oldest first."""
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(HistoryEvent)
                .where(HistoryEvent.id > after, HistoryEvent.id <= self._last)
                .order_by(HistoryEvent.id)
                .limit(limit)
            )
            return [LiveEvent.of(row) for row in rows]

    async def poll(self) -> int:
        """Hand new history entries to every subscriber. Returns how many there were."""
        async with self._session_factory() as session:
            rows = (
                await session.scalars(
                    select(HistoryEvent)
                    .where(HistoryEvent.id > self._last)
                    .order_by(HistoryEvent.id)
                    .limit(BATCH)
                )
            ).all()
            events = [LiveEvent.of(row) for row in rows]
        for event in events:
            self._last = event.id
            for subscription in list(self._subscribers):
                subscription.offer(event)
        return len(events)

    async def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                await self.poll()
            except Exception:
                logger.exception("Live events: reading the history failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), self._interval.total_seconds())
