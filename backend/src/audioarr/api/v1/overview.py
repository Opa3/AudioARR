"""The start page of the admin area (``docs/oberflaeche.md``). Admins only.

One answer with what waits for a person, what AudioARR works on right now, the space of the
library and the books that came in last. The state of the connections comes from
``/system/health``.
"""

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.api.deps import SessionDep, SettingsStoreDep
from audioarr.api.v1.schemas import WishOut
from audioarr.api.v1.views import book_summary, wish_load_options, wish_out
from audioarr.core.discover.rows import book_options
from audioarr.core.library import swipe
from audioarr.core.progress import request_progress
from audioarr.core.stats import disk_figures, library_size
from audioarr.db.base import utcnow
from audioarr.db.models import (
    LibraryItem,
    ProblemReport,
    ReportReason,
    ReportStatus,
    Wish,
    WishStatus,
)

router = APIRouter()

RUNNING_SHOWN = 5
ADDED_SHOWN = 3
PEOPLE_NAMED = 3

_RUNNING = (
    WishStatus.CONVERTING,
    WishStatus.IMPORTING,
    WishStatus.DOWNLOADING,
    WishStatus.SEARCHING,
    WishStatus.PENDING,
)
"""Statuses in which AudioARR works on its own, the ones closest to the end first."""


class Approvals(BaseModel):
    count: int
    oldest_at: datetime | None
    """Since when the one that waits longest does."""
    people: list[str]
    """Who asked, the one waiting longest first. At most ``PEOPLE_NAMED`` logins."""


class ReportRef(BaseModel):
    id: int
    title: str
    reason: ReportReason
    reported_by: str


class Reports(BaseModel):
    count: int
    latest: ReportRef | None
    """The open report that changed last."""


class Waiting(BaseModel):
    approvals: Approvals
    attention: int
    """Wishes (volumes of series included) whose download or import needs a decision."""
    reports: Reports
    proposals: int
    """Proposals of the library check nobody decided on."""


class Running(BaseModel):
    total: int
    wishes: list[WishOut]
    """The first ``RUNNING_SHOWN``, without the volumes of series."""


class Storage(BaseModel):
    path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    audiobook_bytes: int
    """The audiobooks of the library, as the last scan measured them. Part of ``used_bytes``."""


class AddedBook(BaseModel):
    book_id: int
    title: str
    cover_url: str | None
    added_at: datetime


class Overview(BaseModel):
    waiting: Waiting
    running: Running
    storage: Storage | None
    """``None`` when the library folder cannot be measured."""
    added: list[AddedBook]
    """Books that came into the library last, the newest first."""


@router.get("")
async def overview(session: SessionDep, store: SettingsStoreDep) -> Overview:
    settings = store.current

    waiting_wishes = (
        await session.execute(
            select(Wish.requested_by, Wish.created_at)
            .where(Wish.parent_id.is_(None), Wish.status == WishStatus.AWAITING_APPROVAL)
            .order_by(Wish.created_at, Wish.id)
        )
    ).all()
    people = list(dict.fromkeys(login for login, _ in waiting_wishes if login))
    # As the wishes page counts its view "Eingriff nötig": a series wish stands for its volumes.
    attention = await session.scalar(
        select(func.count(Wish.id)).where(
            Wish.parent_id.is_(None),
            Wish.status.in_((WishStatus.NEEDS_ATTENTION, WishStatus.FAILED)),
        )
    )
    open_reports = await session.scalar(
        select(func.count(ProblemReport.id)).where(ProblemReport.status == ReportStatus.OPEN)
    )
    latest = await session.scalar(
        select(ProblemReport)
        .where(ProblemReport.status == ReportStatus.OPEN)
        .order_by(ProblemReport.updated_at.desc(), ProblemReport.id.desc())
        .limit(1)
    )

    running = list(
        await session.scalars(
            select(Wish)
            .where(Wish.parent_id.is_(None), Wish.status.in_(_RUNNING))
            .options(*wish_load_options())
        )
    )
    running.sort(key=lambda wish: wish.id, reverse=True)
    running.sort(key=lambda wish: _RUNNING.index(wish.status))
    shown = running[:RUNNING_SHOWN]
    progress = await request_progress(session, shown, settings=settings, now=utcnow())

    disks = await disk_figures(settings.library.root, [])
    library = disks[0] if disks else None
    storage = None
    if (
        library is not None
        and library.total_bytes is not None
        and library.used_bytes is not None
        and library.free_bytes is not None
    ):
        storage = Storage(
            path=settings.library.root,
            total_bytes=library.total_bytes,
            used_bytes=library.used_bytes,
            free_bytes=library.free_bytes,
            audiobook_bytes=await library_size(session),
        )

    return Overview(
        waiting=Waiting(
            approvals=Approvals(
                count=len(waiting_wishes),
                oldest_at=waiting_wishes[0][1] if waiting_wishes else None,
                people=people[:PEOPLE_NAMED],
            ),
            attention=attention or 0,
            reports=Reports(
                count=open_reports or 0,
                latest=ReportRef.model_validate(latest, from_attributes=True) if latest else None,
            ),
            proposals=len(await swipe.waiting(session)),
        ),
        running=Running(
            total=len(running),
            wishes=[wish_out(wish, with_volumes=False, progress=progress) for wish in shown],
        ),
        storage=storage,
        added=await _added(session),
    )


async def _added(session: AsyncSession) -> list[AddedBook]:
    """The books of the newest folders, each book once."""
    items = await session.scalars(
        select(LibraryItem)
        .where(LibraryItem.is_missing.is_(False), LibraryItem.book_id.is_not(None))
        .options(selectinload(LibraryItem.book).options(*book_options()))
        .order_by(LibraryItem.created_at.desc(), LibraryItem.id.desc())
        .limit(ADDED_SHOWN * 4)
    )
    found: dict[int, AddedBook] = {}
    for item in items:
        book = item.book
        if book is None or book.id in found:
            continue
        found[book.id] = AddedBook(
            book_id=book.id,
            title=book.title,
            cover_url=book_summary(book).cover_url,
            added_at=item.created_at,
        )
        if len(found) == ADDED_SHOWN:
            break
    return list(found.values())
