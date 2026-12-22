"""Downloads AudioARR started, as it last saw them in qBittorrent or SABnzbd (AP-051, AP-084)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from audioarr.api.deps import PipelineDep, SessionDep, SettingsStoreDep
from audioarr.core.downloads import CLIENT_NAMES, QBITTORRENT, SABNZBD
from audioarr.core.seeding import seed_deadline
from audioarr.core.settings import MamSettings
from audioarr.db.models import Book, Download, DownloadStage, Wish, WishStatus
from audioarr.integrations.download_clients.base import ConnectionStatus
from audioarr.jobs.pipeline import ClientHealth

router = APIRouter()


class DownloadOut(BaseModel):
    id: int
    wish_id: int | None
    wish_status: WishStatus | None
    book_id: int | None
    book_title: str | None
    release_id: int | None
    client: str
    """``qbittorrent`` or ``sabnzbd`` (Usenet)."""
    name: str
    stage: DownloadStage
    progress: float
    """0 to 1."""
    size_bytes: int | None
    ratio: float | None
    seeding_seconds: int | None
    min_seed_seconds: int | None
    """Never removed before it seeded this long."""
    seed_satisfied_at: datetime | None
    """When it reached ``min_seed_seconds``. Until then it is unsatisfied (UP-21)."""
    seed_deadline: datetime | None
    """By when ``min_seed_seconds`` must be reached (MyAnonamouse: 30 days)."""
    seed_warning: str | None
    """Why the minimum seed time is in danger (hit and run), ``None`` if it is not."""
    freeleech_wedge: bool
    """A freeleech wedge of MyAnonamouse was spent on it."""
    error: str | None
    created_at: datetime
    completed_at: datetime | None
    removed_at: datetime | None
    last_checked_at: datetime | None
    missing_since: datetime | None
    """The client does not show it since then. After ten minutes it counts as gone."""


class ClientHealthOut(BaseModel):
    """What the last poll of a download client found. ``checked_at`` is empty until a download
    is tracked: without downloads AudioARR does not ask the client."""

    client: str = QBITTORRENT
    name: str = CLIENT_NAMES[QBITTORRENT]
    reachable: bool
    error: str | None
    unreachable_since: datetime | None
    connection: ConnectionStatus
    """``disconnected``: qBittorrent has no network, for example the VPN is down."""
    checked_at: datetime | None


def download_out(
    download: Download,
    wish: Wish | None,
    book_title: str | None = None,
    mam: MamSettings | None = None,
) -> DownloadOut:
    return DownloadOut(
        id=download.id,
        wish_id=download.wish_id,
        wish_status=wish.status if wish else None,
        book_id=wish.book_id if wish else None,
        book_title=book_title,
        release_id=download.release_id,
        client=download.client,
        name=download.name,
        stage=download.stage,
        progress=download.progress,
        size_bytes=download.size_bytes,
        ratio=download.ratio,
        seeding_seconds=download.seeding_seconds,
        min_seed_seconds=download.min_seed_seconds,
        seed_satisfied_at=download.seed_satisfied_at,
        seed_deadline=seed_deadline(download, mam or MamSettings()),
        seed_warning=download.seed_warning,
        freeleech_wedge=download.freeleech_wedge,
        error=download.error,
        created_at=download.created_at,
        completed_at=download.completed_at,
        removed_at=download.removed_at,
        last_checked_at=download.last_checked_at,
        missing_since=download.missing_since,
    )


@router.get("")
async def list_downloads(
    session: SessionDep,
    store: SettingsStoreDep,
    include_removed: bool = False,
    wish_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DownloadOut]:
    """Newest first. Without ``include_removed`` only downloads still in qBittorrent."""
    query = (
        select(Download, Wish, Book.title)
        .outerjoin(Wish, Download.wish_id == Wish.id)
        .outerjoin(Book, Wish.book_id == Book.id)
    )
    if not include_removed:
        query = query.where(Download.removed_at.is_(None))
    if wish_id is not None:
        query = query.where(Download.wish_id == wish_id)
    query = query.order_by(Download.created_at.desc(), Download.id.desc()).limit(limit)
    rows = await session.execute(query.offset(offset))
    mam = store.current.myanonamouse
    return [download_out(download, wish, title, mam) for download, wish, title in rows]


@router.get("/client")
async def client_health(pipeline: PipelineDep) -> ClientHealthOut:
    """Whether qBittorrent answers and has a network connection."""
    return _health_out(pipeline.client_health)


@router.get("/clients")
async def client_healths(pipeline: PipelineDep) -> list[ClientHealthOut]:
    """qBittorrent and SABnzbd: whether they answer and have a network connection.

    SABnzbd is only listed once AudioARR followed a download there."""
    healths = pipeline.client_healths
    return [_health_out(healths[key]) for key in (QBITTORRENT, SABNZBD) if key in healths]


def _health_out(health: ClientHealth) -> ClientHealthOut:
    return ClientHealthOut(
        client=health.client,
        name=CLIENT_NAMES.get(health.client, health.client),
        reachable=health.reachable,
        error=health.error,
        unreachable_since=health.unreachable_since,
        connection=health.connection,
        checked_at=health.checked_at,
    )
