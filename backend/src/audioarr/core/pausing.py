"""Hold AudioARR's own downloads for a while and let them go on (``docs/hermes.md``).

As everywhere AudioARR touches only downloads it started itself (rows in ``downloads``), and
only those that are not complete yet: a torrent that seeds keeps seeding, its minimum seed time
runs on. What the client says right now counts, not what the last poll saw.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.downloads import ACTIVE_STAGES
from audioarr.db.models import Download, DownloadStage
from audioarr.integrations.download_clients.base import (
    DownloadClient,
    DownloadState,
    DownloadStatus,
)

_LOADING = frozenset(
    {
        DownloadState.QUEUED,
        DownloadState.DOWNLOADING,
        DownloadState.STALLED,
        DownloadState.CHECKING,
    }
)


@dataclass(frozen=True, slots=True)
class Switched:
    """What became of the downloads of one client."""

    client: str
    """``downloads.client``."""
    count: int = 0
    error: str | None = None
    """The client did not answer: how many it switched before is ``count``."""


async def unfinished(session: AsyncSession, client_key: str) -> list[Download]:
    """AudioARR's own downloads in this client that are not complete."""
    return list(
        await session.scalars(
            select(Download)
            .where(
                Download.client == client_key,
                Download.client_id.is_not(None),
                Download.removed_at.is_(None),
                Download.stage.in_(ACTIVE_STAGES),
            )
            .order_by(Download.id)
        )
    )


async def switch_download(
    download: Download,
    status: DownloadStatus | None,
    client: DownloadClient,
    *,
    pause: bool,
    now: datetime,
) -> bool:
    """Pause or resume one download. ``status``: what the client says about it. Returns whether
    there was something to switch. Does not commit."""
    if status is None or not status.category or download.client_id is None:
        return False
    if pause:
        if status.state not in _LOADING or status.progress >= 1.0:
            return False
        await client.pause(download.client_id, category=status.category)
        download.stage = DownloadStage.PAUSED
        return True
    if status.state is not DownloadState.PAUSED:
        return False
    await client.resume(download.client_id, category=status.category)
    download.stage = DownloadStage.QUEUED
    # The pause was no standstill: the clock for stuck downloads starts again.
    download.progress_changed_at = now
    return True
