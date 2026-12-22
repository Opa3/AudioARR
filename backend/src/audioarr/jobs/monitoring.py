"""Job ``monitor.check``: look for new books of monitored series and authors (AP-035).

monitor.check:  monitored series ──> all volumes from the provider ─┐
                monitored authors ─> newest books from the provider ─┼─> catalog ──> new books
                awaited books ─────> their release day, asked again ─┘             ──> wishes
                                                                                   ──> search

Runs at start, every six hours and when asked through the API. Each series and author is
asked at the provider at most once a day; a new book that was announced earlier is wished on
its release day without asking again. What counts as new is in ``core/monitoring.py``.

Announced books someone waits for (an open wish, a watchlist) are asked about again as well:
publishers move release days, and the search of a wish starts on that day
(``core/release_days.py``). The provider keeps an edition for a day, so this asks once a day.
Volumes that are only planned and have no day yet are looked for with their series.
"""

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core import monitoring
from audioarr.core.catalog import CatalogError, add_edition, add_series
from audioarr.core.release_days import awaited_editions, awaited_series
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import Author, Job, Series, SeriesFollow
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import MetadataProvider
from audioarr.jobs.kinds import MONITOR_CHECK, queue_search
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

__all__ = ["MONITOR_CHECK", "Monitor"]

CHECK_EVERY = timedelta(hours=6)
RECHECK = timedelta(hours=24)
"""How long a series or author counts as checked."""
SERIES_PER_RUN = 20
AUTHORS_PER_RUN = 10
WORKS_PER_AUTHOR = 50
"""Newest books asked for per author. Enough for every author who publishes less than 50
audiobooks between two checks."""
RELEASE_DAYS_PER_RUN = 50
"""Announced books whose release day is asked again per run, the soonest first."""


class Monitor:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        metadata: MetadataProvider,
        queue: JobQueue,
    ) -> None:
        self._sessions = session_factory
        self._metadata = metadata
        self._queue = queue

    def register(self, registry: JobRegistry) -> None:
        registry.register(MONITOR_CHECK, self.run, max_attempts=2, concurrency=1)
        registry.add_recurring(MONITOR_CHECK, MONITOR_CHECK, every=CHECK_EVERY, run_at_start=True)

    async def enqueue(self) -> Job:
        """Check soon. A check that is queued already is returned instead."""
        return await self._queue.enqueue(MONITOR_CHECK, {"manual": True}, dedupe_key=MONITOR_CHECK)

    async def run(self, context: JobContext) -> JobResult:
        now = utcnow()
        series_checked = await self._check_series(now)
        authors_checked = await self._check_authors(now)
        release_days_checked = await self._check_release_days(now)
        async with self._sessions() as session:
            wishes = await monitoring.wish_new_books(session, today=_today(now))
            # Same transaction: the searches exist exactly if the wishes do.
            await queue_search(self._queue, [wish.id for wish in wishes], session=session)
            await session.commit()
        if wishes:
            logger.info("Monitoring wished %d new books", len(wishes))
        return {
            "series_checked": series_checked,
            "authors_checked": authors_checked,
            "release_days_checked": release_days_checked,
            "wished": [wish.id for wish in wishes],
        }

    async def _check_series(self, now: datetime) -> int:
        """Fetch all volumes of monitored series, and of those with a planned volume someone
        waits for, not checked lately. Returns how many."""
        async with self._sessions() as session:
            due = list(
                await session.execute(
                    select(Series.id, Series.audible_id, Series.language)
                    .where(
                        # Followed series too: their new volumes go on watchlists (AP-182).
                        or_(
                            Series.monitored.is_(True),
                            Series.id.in_(select(SeriesFollow.series_id)),
                            # A planned volume someone waits for: the edition that comes out
                            # is a new entry of the series.
                            Series.id.in_(awaited_series()),
                        ),
                        Series.audible_id.is_not(None),
                        or_(
                            Series.volumes_checked_at.is_(None),
                            Series.volumes_checked_at <= now - RECHECK,
                        ),
                    )
                    .order_by(Series.volumes_checked_at.is_not(None), Series.volumes_checked_at)
                    .limit(SERIES_PER_RUN)
                )
            )
        done = 0
        for series_id, audible_id, language in due:
            try:
                found = await self._metadata.get_series(audible_id or "", language=language)
            except IntegrationError as exc:
                logger.warning("Monitoring: volumes of series %s not fetched: %s", audible_id, exc)
                break
            async with self._sessions() as session:
                if found is not None and found.language in {None, language}:
                    try:
                        await add_series(session, found)
                    except CatalogError as exc:
                        await session.rollback()
                        logger.info("Monitoring: series %s not taken over: %s", audible_id, exc)
                series = await session.get(Series, series_id)
                if series is not None:
                    series.volumes_checked_at = now
                await session.commit()
            done += 1
        return done

    async def _check_authors(self, now: datetime) -> int:
        """Fetch the newest books of monitored authors not checked lately. Returns how many.

        Only books released since monitoring started (or announced) are taken into the
        catalog, so an author's back list does not fill it.
        """
        async with self._sessions() as session:
            due = list(
                await session.execute(
                    select(Author.id, Author.name, Author.monitor_language)
                    .where(
                        Author.monitored.is_(True),
                        Author.monitor_language.is_not(None),
                        or_(
                            Author.works_checked_at.is_(None),
                            Author.works_checked_at <= now - RECHECK,
                        ),
                    )
                    .order_by(Author.works_checked_at.is_not(None), Author.works_checked_at)
                    .limit(AUTHORS_PER_RUN)
                )
            )
        done = 0
        for author_id, name, language in due:
            if not isinstance(language, Language):
                continue
            try:
                works = await self._metadata.author_works(
                    name, language=language, limit=WORKS_PER_AUTHOR
                )
            except IntegrationError as exc:
                logger.warning("Monitoring: books of %s not fetched: %s", name, exc)
                break
            async with self._sessions() as session:
                author = await session.get(Author, author_id)
                if author is None or not author.monitored or author.monitored_since is None:
                    continue
                since = author.monitored_since.date()
                for edition in works:
                    if (
                        edition.release_date is None
                        or edition.release_date < since
                        or not monitoring.names_author(edition, author)
                    ):
                        continue
                    try:
                        async with session.begin_nested():
                            await add_edition(session, edition)
                    except CatalogError as exc:
                        logger.info(
                            "Monitoring: %s of %s not taken over: %s", edition.title, name, exc
                        )
                author.works_checked_at = now
                await session.commit()
            done += 1
        return done

    async def _check_release_days(self, now: datetime) -> int:
        """Ask the provider again about announced books someone waits for. Returns how many.

        ``add_edition`` moves the release day of the book when the provider moved it.
        """
        today = _today(now)
        async with self._sessions() as session:
            due = await awaited_editions(session, today=today, limit=RELEASE_DAYS_PER_RUN)
        done = 0
        for asin, language in due:
            try:
                found = await self._metadata.get_edition(asin, language=language)
            except IntegrationError as exc:
                logger.warning("Monitoring: release day of %s not fetched: %s", asin, exc)
                break
            done += 1
            if found is None or found.language is not language:
                continue
            async with self._sessions() as session:
                try:
                    await add_edition(session, found, today=today)
                except CatalogError as exc:
                    logger.info("Monitoring: %s not taken over: %s", asin, exc)
                    continue
                await session.commit()
        return done


def _today(now: datetime) -> date:
    return now.date()
