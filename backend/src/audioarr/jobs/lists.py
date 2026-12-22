"""Lists as jobs (UP-20, ``docs/listen.md``).

lists.check:  every 15 minutes ──> every list that is due (``interval_hours`` since the last
              sync, or never synced) ──> lists.sync
lists.sync:   source.entries() ──> merge ──> look up and act ──> search the new wishes
              Lookups left over (50 per sync) ──> lists.sync again in a few minutes

One sync at a time: the sources and the Audible catalog get one request after the other.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.crypto import SecretCipher
from audioarr.core.history import record
from audioarr.core.lists.sources import FETCHED, ListSourceError, build_source
from audioarr.core.lists.sync import SyncResult, merge_entries, process_items
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import ImportList, ListSourceKind, User
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.lists.base import ListEntry
from audioarr.integrations.metadata.base import MetadataProvider
from audioarr.jobs.kinds import queue_request_tags, queue_search
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

LISTS_CHECK = "lists.check"
LISTS_SYNC = "lists.sync"
CHECK_EVERY = timedelta(minutes=15)
CONTINUE_AFTER = timedelta(minutes=3)
"""Pause before a sync goes on with the entries the lookup budget left over."""


def is_due(import_list: ImportList, now: datetime) -> bool:
    if not import_list.enabled or import_list.source not in FETCHED:
        return False
    if import_list.source is ListSourceKind.AUDIBLE and not (import_list.config or {}).get(
        "connected_at"
    ):
        return False  # Waits for the login at Amazon.
    if import_list.synced_at is None:
        return True
    return import_list.synced_at + timedelta(hours=import_list.interval_hours) <= now


class ListRunner:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Callable[[], Adapters],
        cipher: SecretCipher,
        metadata: Callable[[], MetadataProvider],
        queue: JobQueue,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._cipher = cipher
        self._metadata = metadata
        self._queue = queue
        self.build_source = build_source
        """Builds the reader of a list; tests put fakes in its place."""

    def register(self, registry: JobRegistry) -> None:
        registry.register(LISTS_SYNC, self.sync, max_attempts=1, concurrency=1)
        registry.register(LISTS_CHECK, self.check, max_attempts=1, concurrency=1)
        registry.add_recurring(LISTS_CHECK, LISTS_CHECK, every=CHECK_EVERY, run_at_start=True)

    async def enqueue(
        self,
        list_id: int,
        *,
        fetch: bool = True,
        delay: timedelta | None = None,
        session: AsyncSession | None = None,
    ) -> None:
        """Sync this list soon. ``fetch=False``: only work on the entries it has (export)."""
        await self._queue.enqueue(
            LISTS_SYNC,
            {"list_id": list_id, "fetch": fetch},
            delay=delay,
            dedupe_key=f"{LISTS_SYNC}:{list_id}",
            session=session,
        )

    async def queue_follow_ups(self, result: SyncResult, *, session: AsyncSession) -> None:
        """The searches of the new wishes, and the tags of the books unlocked for the owner."""
        await queue_search(self._queue, result.searches, session=session)
        await queue_request_tags(self._queue, result.unlocked, session=session)

    async def check(self, context: JobContext) -> JobResult:
        now = utcnow()
        async with self._sessions() as session:
            lists = list(await session.scalars(select(ImportList).order_by(ImportList.id)))
        due = [found.id for found in lists if is_due(found, now)]
        for list_id in due:
            await self.enqueue(list_id)
        return {"due": due}

    async def sync(self, context: JobContext) -> JobResult:
        return await self.sync_list(
            int(context.payload["list_id"]), fetch=bool(context.payload.get("fetch", True))
        )

    async def sync_list(self, list_id: int, *, fetch: bool = True) -> JobResult:
        """Read the list (unless ``fetch`` is off or it has no source) and act on it."""
        settings = self._store.current
        now = utcnow()
        entries: list[ListEntry] | None = None
        async with self._sessions() as session:
            import_list = await session.get(ImportList, list_id)
            if import_list is None:
                return {"skipped": "list is gone"}
            owner = await session.get(User, import_list.user_id)
            if owner is None:
                return {"skipped": "owner is gone"}
            if fetch and import_list.source in FETCHED:
                try:
                    source = self.build_source(
                        import_list,
                        cipher=self._cipher,
                        settings=settings,
                        adapters=self._adapters(),
                    )
                    if source is not None:
                        try:
                            entries = await source.entries()
                        finally:
                            await source.aclose()
                except (ListSourceError, IntegrationError) as exc:
                    await self._failed(session, import_list, str(exc), now=now)
                    await session.commit()
                    return {"error": str(exc)}
            result = SyncResult()
            if entries is not None:
                await merge_entries(session, import_list, entries, now=now, result=result)
                import_list.synced_at = now
                import_list.sync_error = None
            await process_items(
                session,
                import_list,
                owner,
                metadata=self._metadata(),
                settings=settings,
                now=now,
                result=result,
            )
            # Same transaction: the searches exist exactly if the wishes do.
            await self.queue_follow_ups(result, session=session)
            if result.waiting:
                await self.enqueue(list_id, fetch=False, delay=CONTINUE_AFTER, session=session)
            await session.commit()
        if result.added or result.searches:
            logger.info(
                "List %d: %d new entries, %d wishes", list_id, result.added, len(result.searches)
            )
        return {"list_id": list_id, **result.summary()}

    async def _failed(
        self, session: AsyncSession, import_list: ImportList, message: str, *, now: datetime
    ) -> None:
        first = import_list.sync_error is None
        import_list.sync_error = message[:500]
        if first:
            # Once per failure, not at every attempt: the message is the same.
            record(
                session,
                "list.failed",
                f"Liste „{import_list.name}“ nicht lesbar: {message}",
                actor="system",
                data={"list_id": import_list.id},
            )
        logger.warning("List %d failed: %s", import_list.id, message)
