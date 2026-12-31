"""Measure the disks a few times a day, for how they fill over time (statistics page)."""

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.imports import download_roots
from audioarr.core.settings import SettingsStore
from audioarr.core.stats import disk_figures, sample_disks
from audioarr.db.base import utcnow
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

SAMPLE_DISKS = "stats.disks"
SAMPLE_EVERY = timedelta(hours=6)


def register_stats_jobs(
    registry: JobRegistry,
    sessions: async_sessionmaker[AsyncSession],
    store: SettingsStore,
) -> None:
    async def sample(_context: JobContext) -> JobResult:
        settings = store.current
        disks = await disk_figures(settings.library.root, download_roots(settings.qbittorrent))
        async with sessions() as session:
            kept = await sample_disks(session, disks, utcnow().date())
            await session.commit()
        return {"disks": kept}

    registry.register(SAMPLE_DISKS, sample, max_attempts=2, concurrency=1)
    registry.add_recurring(SAMPLE_DISKS, SAMPLE_DISKS, every=SAMPLE_EVERY, run_at_start=True)
