"""Tag books in Audiobookshelf with the people who requested them, as a job.

library.tag_requesters:  wishes + users ──> core.library.request_tags.wanted_tags
                         ──> POST /api/items/batch/get (tags now) ──> PATCH .../media (added)

Runs at start, every 30 minutes and after each reading of the library: without a payload it
looks at all books, which also tags the books of requests made before this job existed. After
an import, a lookup that found wishes in the library and a move after which Audiobookshelf
shows a new item it runs with ``{"book_ids": [...]}`` and looks at these books only.

Setting ``audiobookshelf.tag_requesters`` switches it off, ``audiobookshelf.requester_tag`` is
the text ("Angefragt von {name}"). With ``audiobookshelf.only_own_books`` the books unlocked for
a person (``book_unlocks``) get their tag too, and a follower only if they may request. Only
adds tags, never removes one. A tag that was removed in Audiobookshelf comes back at the next
run while the request exists; a quick match that overwrites details (and with them the tags)
is healed the same way.

Audiobookshelf replaces the whole list of an item's tags, so each item is read again right
before it is written (``add_tags``): a tag added there while the job runs is kept.
"""

import logging
from collections.abc import Mapping, Set
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.library.request_tags import merged_tags, wanted_tags
from audioarr.core.settings import SettingsStore
from audioarr.core.users import can_request
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationUnavailableError,
)
from audioarr.integrations.library.base import LibraryTags
from audioarr.jobs.kinds import LIBRARY_TAG_REQUESTERS
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

__all__ = ["LIBRARY_TAG_REQUESTERS", "RequesterTags", "TagRun", "add_tags"]

TAG_EVERY = timedelta(minutes=30)


@dataclass(slots=True)
class TagRun:
    tagged: int = 0
    """Items that got at least one tag."""
    tags_added: int = 0
    unknown: int = 0
    """Items Audiobookshelf does not show (any more)."""
    failed: list[str] = field(default_factory=list)
    """Items that could not be written; after an unreachable server, none was tried after it."""


async def add_tags(target: LibraryTags, wanted: Mapping[str, Set[str]]) -> TagRun:
    """Give each item the tags it is missing of ``wanted``; all others stay as they are.

    Raises the ``IntegrationError`` of the first reading. Audiobookshelf replaces the whole
    list, so an item is read again right before it is written: a tag set there in the meantime
    is kept.
    """
    run = TagRun()
    current = await target.item_tags(list(wanted))
    for item_id, tags in sorted(wanted.items()):
        if item_id not in current:
            # Gone in Audiobookshelf since the last library sync.
            run.unknown += 1
            continue
        if merged_tags(current[item_id], tags) is None:
            continue
        try:
            # Read again right before writing: the list above may be minutes old.
            fresh = (await target.item_tags([item_id])).get(item_id)
            new = merged_tags(fresh, tags) if fresh is not None else None
            if new is not None:
                await target.set_item_tags(item_id, new)
        except (IntegrationAuthError, IntegrationUnavailableError) as exc:
            # The next item would fail the same way; the next run tries again.
            logger.warning("Audiobookshelf tags: stopped at %s: %s", item_id, exc)
            run.failed.append(item_id)
            break
        except IntegrationError as exc:
            logger.warning("Audiobookshelf tags: %s not tagged: %s", item_id, exc)
            run.failed.append(item_id)
            continue
        if fresh is None:
            run.unknown += 1  # gone since the first read
        elif new is not None:
            run.tagged += 1
            run.tags_added += len(new) - len(fresh)
    return run


class RequesterTags:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        queue: JobQueue,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._queue = queue

    def register(self, registry: JobRegistry) -> None:
        registry.register(LIBRARY_TAG_REQUESTERS, self.run, max_attempts=3, concurrency=1)
        registry.add_recurring(
            LIBRARY_TAG_REQUESTERS, LIBRARY_TAG_REQUESTERS, every=TAG_EVERY, run_at_start=True
        )

    async def run(self, context: JobContext) -> JobResult:
        settings = self._store.current.audiobookshelf
        if not settings.tag_requesters:
            return {"skipped": "ausgeschaltet"}
        raw_ids = context.payload.get("book_ids")
        book_ids = [int(book_id) for book_id in raw_ids] if raw_ids is not None else None
        lock = can_request(self._store.current) if settings.limits_accounts else None
        async with self._sessions() as session:
            wanted = await wanted_tags(session, settings.requester_tag, book_ids, lock=lock)
        summary: dict[str, Any] = {"items": len(wanted), "tagged": 0, "tags_added": 0}
        if not wanted:
            return summary
        try:
            client = self._adapters.library_tags(settings)
        except NotConfiguredError:
            return {**summary, "skipped": "Audiobookshelf ist nicht eingerichtet"}

        async with aclosing(client) as target:
            try:
                run = await add_tags(target, wanted)
            except IntegrationError as exc:
                if isinstance(exc, IntegrationUnavailableError) and not context.is_last_attempt:
                    raise
                return {**summary, "skipped": f"Audiobookshelf: {exc}"}
        summary["tagged"] = run.tagged
        summary["tags_added"] = run.tags_added
        if run.tagged:
            logger.info(
                "Audiobookshelf tags: %d items tagged with %d tags", run.tagged, run.tags_added
            )
        if run.unknown:
            summary["unknown"] = run.unknown
        if run.failed:
            summary["failed"] = len(run.failed)
        return summary
