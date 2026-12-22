"""Job ``upgrades.scan``: replace books below the cutoff of their profile on its own.

upgrades.scan:  folders below the cutoff ──> a few per day ──> ask the indexers (no wish yet)
                                                                  │ better release
                                                                  └─> upgrade wish ──> search.wish

Runs every hour while ``upgrades.automatic`` is on, and when asked through the API. What is
below the cutoff, what the automatic leaves alone and what counts as better is in
``core/upgrades.py``.

Sparing by design, because every look costs a search at the tracker and every upgrade a
download of a book that is there already:

- At most ``upgrades.books_per_day`` folders in 24 hours, spread over the day.
- Never more than half of the hourly search limit: the wishes keep their share.
- Nothing while Prowlarr refuses searches, and nothing while ``search.automatic`` is off.
- A folder nothing better was found for waits ``upgrades.recheck_days``.
- Only a folder with a better release gets a wish. Its download goes through the usual
  checks: the daily download limit and the protection of the MyAnonamouse account (UP-21).
"""

import logging
import math
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from audioarr.connections import Adapters, NotConfiguredError, search_settings, usenet_active
from audioarr.core.search import (
    SearchBudget,
    SearchLimitReachedError,
    load_book,
    probe_upgrade,
)
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.core.upgrades import (
    CheckOutcome,
    below_cutoff,
    due_for_check,
    item_profile,
    unabridged_edition,
    upgrade_check,
    upgrade_rules,
    wish_upgrade,
)
from audioarr.core.wishes import WishError
from audioarr.db.base import utcnow
from audioarr.db.models import Job, LibraryItem, UpgradeCheck
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.indexers.base import Indexer
from audioarr.jobs.kinds import UPGRADES_SCAN, queue_search
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

__all__ = ["UPGRADES_SCAN", "UpgradeScanner", "checked_since"]

SCAN_EVERY = timedelta(hours=1)
DAY = timedelta(hours=24)
REASON = "Qualität nachrüsten"
"""In the history of an upgrade wish the automatic made."""


async def checked_since(session: AsyncSession, since: datetime) -> int:
    """How many folders the automatic looked up at the indexers since then."""
    count = await session.scalar(
        select(func.count())
        .select_from(UpgradeCheck)
        .where(UpgradeCheck.checked_at.is_not(None), UpgradeCheck.checked_at > since)
    )
    return count or 0


def portion(books_per_day: int, left_today: int, *, manual: bool) -> int:
    """How many folders one run looks at: an hourly run its share of the day, a run a person
    asked for all that is left of the day."""
    if manual:
        return left_today
    return min(left_today, math.ceil(books_per_day * SCAN_EVERY / DAY))


@dataclass(frozen=True)
class _Looked:
    wish_id: int | None = None
    skipped: bool = False
    """The folder changed since it was listed: not counted, the next one is looked at."""


class UpgradeScanner:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Callable[[], Adapters],
        budget: SearchBudget,
        queue: JobQueue,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        """``adapters`` is read when a run starts, so tests can swap them on ``app.state``."""
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._budget = budget
        self._queue = queue
        self._clock = clock

    def register(self, registry: JobRegistry) -> None:
        registry.register(UPGRADES_SCAN, self.run, max_attempts=1, concurrency=1)
        registry.add_recurring(UPGRADES_SCAN, UPGRADES_SCAN, every=SCAN_EVERY)

    async def enqueue(self) -> Job:
        """Look now, as far as the day allows. A run that is queued already is returned."""
        return await self._queue.enqueue(
            UPGRADES_SCAN, {"manual": True}, dedupe_key=f"{UPGRADES_SCAN}:manual"
        )

    async def run(self, context: JobContext) -> JobResult:
        settings = self._store.current
        manual = bool(context.payload.get("manual"))
        if not settings.upgrades.automatic and not manual:
            return {"skipped": "off"}
        if not settings.search.automatic:
            # Nothing would be downloaded: a look would only cost a search.
            return {"skipped": "automatic search is off"}
        if self._budget.blocked() is not None:
            return {"skipped": "indexer blocked"}
        now = self._clock()
        async with self._sessions() as session:
            due = due_for_check(
                await below_cutoff(session),
                now=now,
                recheck=timedelta(days=settings.upgrades.recheck_days),
            )
            item_ids = [entry.item.id for entry in due]
            left = max(settings.upgrades.books_per_day - await checked_since(session, now - DAY), 0)
        todo = portion(settings.upgrades.books_per_day, left, manual=manual)
        if not item_ids or todo <= 0:
            return {"checked": 0, "wished": [], "due": len(item_ids), "left_today": left}

        checked = 0
        wished: list[int] = []
        stopped: str | None = None
        try:
            indexer = self._adapters().indexer(search_settings(settings))
        except NotConfiguredError:
            return {"skipped": "not configured"}
        async with aclosing(indexer):
            for item_id in item_ids:
                if checked >= todo:
                    break
                limit = settings.search.max_searches_per_hour
                if self._budget.remaining(limit) <= limit // 2:
                    stopped = "search limit"
                    break
                # Outside the session: no transaction stays open while waiting.
                await self._budget.pace()
                try:
                    looked = await self._look(item_id, indexer, settings)
                except SearchLimitReachedError:
                    stopped = "search limit"
                    break
                except IntegrationError as exc:
                    # Also a refusal of Prowlarr (HTTP 429): the next run asks again.
                    logger.warning("Upgrades: the indexers did not answer: %s", exc)
                    stopped = str(exc)
                    break
                if looked.skipped:
                    continue
                checked += 1
                if looked.wish_id is not None:
                    wished.append(looked.wish_id)
        if wished:
            logger.info("Upgrades: better releases for %d books", len(wished))
        return {
            "checked": checked,
            "wished": wished,
            "due": len(item_ids) - checked,
            "left_today": left - checked,
            **({"stopped": stopped} if stopped else {}),
        }

    async def _look(self, item_id: int, indexer: Indexer, settings: AppSettings) -> _Looked:
        """Ask the indexers about one folder, and wish the upgrade if there is a better
        release. The look is remembered either way."""
        async with self._sessions() as session:
            item = await session.get(
                LibraryItem, item_id, options=[selectinload(LibraryItem.edition)]
            )
            if item is None or item.is_missing or item.book_id is None:
                return _Looked(skipped=True)
            book = await load_book(session, item.book_id)
            if book is None:
                return _Looked(skipped=True)
            profile = await item_profile(session, item)
            rules = upgrade_rules(profile)
            edition = (
                unabridged_edition(book.editions, item.edition, profile)
                if rules.prefer_unabridged
                else None
            )
            probe = await probe_upgrade(
                session,
                book,
                item,
                indexer,
                profile=profile,
                settings=settings.search,
                budget=self._budget,
                edition=edition,
                usenet=usenet_active(settings),
                free_only=settings.upgrades.only_free,
            )
            wish_id: int | None = None
            if probe.better:
                try:
                    wish = await wish_upgrade(session, book, reason=REASON, item=item)
                except WishError as exc:
                    # Wished or replaced in the meantime.
                    logger.info("Upgrades: no wish for %s: %s", item.path, exc)
                else:
                    wish_id = wish.id
                    # Same transaction: the search exists exactly if the wish does.
                    await queue_search(self._queue, [wish.id], session=session)
            check = await upgrade_check(session, item.id)
            check.checked_at = self._clock()
            check.hits = probe.hits
            check.outcome = (
                CheckOutcome.WISHED if wish_id is not None else CheckOutcome.NOTHING
            ).value
            await session.commit()
            return _Looked(wish_id=wish_id)
