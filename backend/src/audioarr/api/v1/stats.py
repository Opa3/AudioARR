"""The statistics page (UP-22, ``docs/statistik.md``). Admins only: it shows logins.

Two routes, so the page shows the numbers from the database at once and the listening from
Audiobookshelf when it has answered.
"""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from audioarr.api.deps import AdaptersDep, ListeningStatsDep, SessionDep, SettingsStoreDep
from audioarr.core.imports import download_roots
from audioarr.core.stats import (
    DiskFigures,
    DownloadFigures,
    ImportFigures,
    LibraryFigures,
    ListeningFigures,
    RequestFigures,
    disk_figures,
    download_figures,
    import_figures,
    library_figures,
    listening_figures,
    request_figures,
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


@router.get("")
async def stats(session: SessionDep, store: SettingsStoreDep) -> StatsOut:
    """Library, disks, requests, downloads and imports in numbers (AP-220, AP-221)."""
    now = utcnow()
    settings = store.current
    return StatsOut(
        generated_at=now,
        library=await library_figures(session),
        disks=await disk_figures(settings.library.root, download_roots(settings.qbittorrent)),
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
