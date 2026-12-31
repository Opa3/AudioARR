"""Count what AudioARR's own downloads move, as the download poll sees it (statistics page).

The clients report running totals per download. Each poll adds what is new to the total of the
day (``transfer_days``). Only downloads AudioARR started are read, so nothing else in the client
counts, and nothing of another application that shares it.

A total never goes back here: if a client reports less than before (SABnzbd between queue and
history), nothing is counted until it is above the highest reading again.
"""

from datetime import datetime

from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.db.models import Download, Release, TransferDay
from audioarr.integrations.download_clients.base import DownloadStatus


def advance(counted: int | None, reading: int | None) -> tuple[int, int | None]:
    """How much is new in ``reading``, and what is counted afterwards.

    ``counted`` is ``None`` for a download from before the counting: the first reading is its
    starting point, what it moved until then belongs to no day.
    """
    if reading is None:
        return 0, counted
    if counted is None:
        return 0, reading
    return max(reading - counted, 0), max(reading, counted)


async def count_transfer(
    session: AsyncSession,
    download: Download,
    status: DownloadStatus,
    *,
    category: str,
    now: datetime,
) -> None:
    """Add what ``download`` moved since the last poll to today. Flushes nothing by itself."""
    down, download.counted_downloaded_bytes = advance(
        download.counted_downloaded_bytes, status.downloaded_bytes
    )
    up, download.counted_uploaded_bytes = advance(
        download.counted_uploaded_bytes, status.uploaded_bytes
    )
    if not down and not up:
        return
    release = await session.get(Release, download.release_id) if download.release_id else None
    statement = insert(TransferDay).values(
        day=now.date(),
        client=download.client,
        category=category,
        indexer=release.indexer_name if release else "",
        downloaded_bytes=down,
        uploaded_bytes=up,
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["day", "client", "category", "indexer"],
            set_={
                "downloaded_bytes": TransferDay.downloaded_bytes
                + statement.excluded["downloaded_bytes"],
                "uploaded_bytes": TransferDay.uploaded_bytes + statement.excluded["uploaded_bytes"],
            },
        )
    )
