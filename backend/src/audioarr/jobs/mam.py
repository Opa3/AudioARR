"""Job ``mam.refresh``: read the MyAnonamouse account every 30 minutes (UP-21, AP-212)."""

from audioarr.core.mam import REFRESH_EVERY, MamGuard
from audioarr.jobs.registry import JobRegistry

MAM_REFRESH = "mam.refresh"


def register_mam_jobs(registry: JobRegistry, guard: MamGuard) -> None:
    """Without a session the job returns at once and asks nobody."""
    registry.register(MAM_REFRESH, guard.refresh, max_attempts=1, concurrency=1)
    registry.add_recurring(MAM_REFRESH, MAM_REFRESH, every=REFRESH_EVERY, run_at_start=True)
