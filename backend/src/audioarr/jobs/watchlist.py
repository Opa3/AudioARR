"""Watchlists as a job (AP-182).

watchlist.check:  followed series ──> new volumes on the watchlists
                  watchlists ──> released today ──> wish in the person's name ──> search
                                                ──> history ``watchlist.released`` (message)

Runs at start and every hour. Reads the catalog only: the monitoring job (``monitor.check``)
fetches the volumes of followed series from the provider.
"""

import logging
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.auto_approval import should_search
from audioarr.core.settings import SettingsStore
from audioarr.core.watchlist import Outcome, collect_followed, request_released
from audioarr.db.base import utcnow
from audioarr.jobs.kinds import queue_request_tags, queue_search
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

WATCHLIST_CHECK = "watchlist.check"
CHECK_EVERY = timedelta(hours=1)


class WatchlistRunner:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        queue: JobQueue,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._queue = queue

    def register(self, registry: JobRegistry) -> None:
        registry.register(WATCHLIST_CHECK, self.run, max_attempts=2, concurrency=1)
        registry.add_recurring(
            WATCHLIST_CHECK, WATCHLIST_CHECK, every=CHECK_EVERY, run_at_start=True
        )

    async def run(self, context: JobContext) -> JobResult:
        now = utcnow()
        async with self._sessions() as session:
            added = await collect_followed(session, today=now.date())
            released = await request_released(
                session, self._store.current, today=now.date(), now=now
            )
            searches = [
                item.wish.id
                for item in released
                if item.created and item.wish and should_search(item.wish, self._store.current)
            ]
            # Same transaction: the searches exist exactly if the wishes do.
            await queue_search(self._queue, searches, session=session)
            # Unlocked on the release day: the person's account in Audiobookshelf shows it.
            await queue_request_tags(
                self._queue,
                [item.item.book_id for item in released if item.outcome is Outcome.OWNED],
                session=session,
            )
            await session.commit()
        if added or released:
            logger.info("Watchlists: %d volumes added, %d books released", added, len(released))
        return {
            "added": added,
            "released": [
                {"login": item.login, "book_id": item.item.book_id, "outcome": str(item.outcome)}
                for item in released
            ],
        }
