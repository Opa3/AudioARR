"""The statistics page (UP-22, ``docs/statistik.md``). Admins only: it shows logins.

The numbers from the database come at once; the listening and the space per person ask
Audiobookshelf and have routes of their own, so the page does not wait for them.
"""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from audioarr.api.deps import AdaptersDep, ListeningStatsDep, SessionDep, SettingsStoreDep
from audioarr.core.imports import download_roots
from audioarr.core.stats import (
    DiskFigures,
    DiskTrend,
    DownloadFigures,
    ImportFigures,
    LibraryFigures,
    ListeningFigures,
    RequestFigures,
    SpaceFigures,
    TransferFigures,
    disk_figures,
    disk_trends,
    download_figures,
    import_figures,
    library_figures,
    listening_figures,
    request_figures,
    space_figures,
    transfer_figures,
)
from audioarr.db.base import utcnow

router = APIRouter()


class StatsOut(BaseModel):
    generated_at: datetime
    library: LibraryFigures
    disks: list[DiskFigures]
    """Library folder and download folders, each file system once."""
    requests: RequestFigures
    downloads: DownloadFigures
    imports: ImportFigures
    transfers: TransferFigures
    """Upload and download over time."""
    storage: list[DiskTrend]
    """Growth of each file system of ``disks``."""


@router.get("")
async def stats(session: SessionDep, store: SettingsStoreDep) -> StatsOut:
    """Library, disks, requests, downloads and imports in numbers (AP-220, AP-221)."""
    now = utcnow()
    settings = store.current
    disks = await disk_figures(settings.library.root, download_roots(settings.qbittorrent))
    return StatsOut(
        generated_at=now,
        library=await library_figures(session),
        disks=disks,
        transfers=await transfer_figures(session, now.date()),
        storage=await disk_trends(session, disks, now.date()),
        requests=await request_figures(session, now),
        downloads=await download_figures(session, now),
        imports=await import_figures(session, now),
    )


@router.get("/listening")
async def listening(
    session: SessionDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    cache: ListeningStatsDep,
    refresh: bool = False,
) -> ListeningFigures:
    """What is heard in Audiobookshelf (AP-222). Kept ten minutes; ``refresh`` asks now.

    Never an error because of Audiobookshelf: ``status`` says why there are no numbers.
    """
    return await listening_figures(
        session,
        cache,
        lambda: adapters.library_accounts(store.current.audiobookshelf),
        refresh=refresh,
    )


@router.get("/space")
async def space(
    session: SessionDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    cache: ListeningStatsDep,
    refresh: bool = False,
) -> SpaceFigures:
    """Space per person who asked, and how much of it nobody has heard. Uses the same answers
    of Audiobookshelf as ``/listening``; without them only the sizes."""
    return await space_figures(
        session,
        cache,
        lambda: adapters.library_accounts(store.current.audiobookshelf),
        refresh=refresh,
    )
