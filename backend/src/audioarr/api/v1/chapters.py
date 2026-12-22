"""Chapter marks of the library: what the check found, and repairs from Audible
(``docs/kapitel.md``).

Admin only. ``GET /library/chapters`` lists the stored result of the last check. A repair
changes the chapters Audiobookshelf keeps for a book, never a file, and can be taken back.
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from audioarr.api.deps import CurrentUserDep, SessionDep, SettingsStoreDep
from audioarr.connections import NotConfiguredError
from audioarr.core.chapters import store
from audioarr.core.chapters.check import ChapterCode, ChapterStatus
from audioarr.core.chapters.proposal import Fit
from audioarr.core.chapters.store import Summary, View
from audioarr.core.library.links import item_url, web_base
from audioarr.db.models import ChapterCheck, Job, JobStatus, LibraryItem
from audioarr.integrations.base import IntegrationError
from audioarr.jobs.chapters import (
    CHAPTERS_CHECK,
    CHAPTERS_LOOKUP,
    CHAPTERS_REPAIR,
    ChapterDoctor,
    ChapterError,
)

router = APIRouter()


def get_chapter_doctor(request: Request) -> ChapterDoctor:
    doctor: ChapterDoctor = request.app.state.chapters
    return doctor


DoctorDep = Annotated[ChapterDoctor, Depends(get_chapter_doctor)]


class FindingOut(BaseModel):
    code: ChapterCode
    count: int | None = None
    seconds: float | None = None


class ProposalOut(BaseModel):
    """What Audible offers, without the chapters themselves (``GET /{id}`` has them)."""

    asin: str | None
    fit: Fit
    chapters: int
    trimmed: bool
    """Shifted, because the audio lacks Audible's own clips at start and end."""
    difference: float | None
    """Seconds the audio is longer (positive) or shorter than Audible's."""
    source_runtime: float | None
    accurate: bool
    """Audible vouches for the times of its chapters."""
    named: bool
    """At least one chapter has a real name."""


class ChapterItem(BaseModel):
    library_item_id: int
    path: str
    title: str
    authors: list[str]
    series: str | None
    book_id: int | None
    library_url: str | None
    """The book's page in Audiobookshelf."""
    status: ChapterStatus
    findings: list[FindingOut]
    chapter_count: int
    duration: float | None
    asin_by_hand: str | None
    """An ASIN a person named for this book."""
    proposal: ProposalOut | None
    """``None``: Audible was not asked yet."""
    ignored: bool
    ignored_by: str | None
    repaired_at: datetime | None
    repaired_by: str | None
    can_undo: bool
    checked_at: datetime


class RunOut(BaseModel):
    status: JobStatus
    finished_at: datetime | None
    error: str | None
    result: dict[str, Any] | None


class ChapterPage(BaseModel):
    summary: Summary
    running: bool
    """A check or the lookups after it are queued or running."""
    repairing: bool
    last_run: RunOut | None
    auto_repair: bool
    """The setting ``library.chapters_auto_repair``."""
    items: list[ChapterItem]
    total: int


class ChapterOut(BaseModel):
    start: float
    end: float
    title: str


class ChapterDetail(BaseModel):
    item: ChapterItem
    current: list[ChapterOut] | None
    """What Audiobookshelf plays now. ``None``: Audiobookshelf did not answer."""
    proposed: list[ChapterOut]
    previous: list[ChapterOut] | None
    """What the book had before the repair."""


class LookupRequest(BaseModel):
    asin: str | None = Field(default=None, max_length=16)
    """Another edition at Audible to try. It is kept for this book."""
    forget_asin: bool = False
    """Forget an ASIN named before and use what the library knows."""


class RepairRequest(BaseModel):
    allow_close: bool = False
    """Also take chapters whose length fits only roughly. A person looked at them."""


class RepairAllRequest(BaseModel):
    statuses: list[ChapterStatus] = Field(
        default_factory=lambda: [ChapterStatus.MISSING, ChapterStatus.BROKEN], min_length=1
    )


class RepairAllOut(BaseModel):
    queued: int
    """Books whose chapters from Audible fit exactly."""


class IgnoreRequest(BaseModel):
    ignored: bool = True


def _item_out(row: ChapterCheck, item: LibraryItem, base: str | None) -> ChapterItem:
    proposal = store.proposal_of(row)
    return ChapterItem(
        library_item_id=item.id,
        path=item.path,
        title=store.title_of(item),
        authors=store.authors_of(item),
        series=store.series_of(item),
        book_id=item.book_id,
        library_url=item_url(base, item.abs_item_id) if base and item.abs_item_id else None,
        status=ChapterStatus(row.status),
        findings=[
            FindingOut.model_validate(finding)
            for finding in row.findings or []
            if finding.get("code") in ChapterCode
        ],
        chapter_count=row.chapter_count,
        duration=row.duration,
        asin_by_hand=row.asin_by_hand,
        proposal=ProposalOut(
            asin=proposal.asin,
            fit=proposal.fit,
            chapters=len(proposal.chapters),
            trimmed=proposal.trimmed,
            difference=proposal.difference,
            source_runtime=proposal.source_runtime,
            accurate=proposal.accurate,
            named=proposal.named,
        )
        if proposal is not None
        else None,
        ignored=row.ignored,
        ignored_by=row.ignored_by,
        repaired_at=row.repaired_at,
        repaired_by=row.repaired_by,
        can_undo=row.previous is not None and row.repaired_at is not None,
        checked_at=row.checked_at,
    )


async def _active(session: SessionDep, *kinds: str) -> bool:
    count = await session.scalar(
        select(func.count(Job.id)).where(
            Job.kind.in_(kinds), Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
        )
    )
    return bool(count)


@router.get("")
async def list_chapters(
    session: SessionDep,
    settings: SettingsStoreDep,
    view: View = View.PROBLEMS,
    fit: Annotated[Fit | None, Query(description="Only books Audible answers like this")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ChapterPage:
    """The last check, by path. ``POST /check`` checks again."""
    rows, total = await store.list_rows(
        session, view=view, query=q, fit=fit, limit=limit, offset=offset
    )
    last = await session.scalar(
        select(Job)
        .where(Job.kind == CHAPTERS_CHECK, Job.status.in_([JobStatus.SUCCEEDED, JobStatus.FAILED]))
        .order_by(Job.finished_at.desc(), Job.id.desc())
        .limit(1)
    )
    base = web_base(settings.current.audiobookshelf)
    return ChapterPage(
        summary=await store.summarize(session),
        running=await _active(session, CHAPTERS_CHECK, CHAPTERS_LOOKUP),
        repairing=await _active(session, CHAPTERS_REPAIR),
        last_run=RunOut(
            status=last.status,
            finished_at=last.finished_at,
            error=last.last_error,
            result=dict(last.result) if last.result else None,
        )
        if last is not None
        else None,
        auto_repair=settings.current.library.chapters_auto_repair,
        items=[_item_out(row, item, base) for row, item in rows],
        total=total,
    )


@router.post("/check", status_code=status.HTTP_202_ACCEPTED)
async def check_now(doctor: DoctorDep) -> dict[str, int]:
    """Check every book now. A check that is queued already is not queued twice."""
    job = await doctor.enqueue_check()
    return {"job_id": job.id}


@router.post("/repair", status_code=status.HTTP_202_ACCEPTED)
async def repair_all(
    body: RepairAllRequest, session: SessionDep, doctor: DoctorDep, user: CurrentUserDep
) -> RepairAllOut:
    """Repair every book of these states whose chapters from Audible fit exactly."""
    statuses = [state.value for state in body.statuses if state is not ChapterStatus.OK]
    if not statuses:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Nichts zu reparieren")
    queued = await session.scalar(
        select(func.count(ChapterCheck.library_item_id))
        .join(LibraryItem, LibraryItem.id == ChapterCheck.library_item_id)
        .where(store.present(), *store.sure(statuses))
    )
    if queued:
        await doctor.enqueue_repair(statuses, requested_by=user.name)
    return RepairAllOut(queued=int(queued or 0))


async def _found(session: SessionDep, item_id: int) -> tuple[ChapterCheck, LibraryItem]:
    found = await store.load(session, item_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {item_id} wurde nicht geprüft")
    return found


def _refused(exc: Exception) -> HTTPException:
    if isinstance(exc, NotConfiguredError):
        return HTTPException(status.HTTP_409_CONFLICT, "Audiobookshelf ist nicht eingerichtet")
    if isinstance(exc, IntegrationError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, f"Audiobookshelf antwortet nicht: {exc}")
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


@router.get("/{item_id}")
async def get_chapters(
    item_id: int, session: SessionDep, settings: SettingsStoreDep, doctor: DoctorDep
) -> ChapterDetail:
    """One book: the chapters it has now, and the ones Audible offers."""
    row, item = await _found(session, item_id)
    current: list[ChapterOut] | None
    try:
        current = [
            ChapterOut(start=chapter.start, end=chapter.end, title=chapter.title)
            for chapter in await doctor.current_chapters(item)
        ]
    except (ChapterError, NotConfiguredError, IntegrationError):
        current = None
    proposal = store.proposal_of(row)
    return ChapterDetail(
        item=_item_out(row, item, web_base(settings.current.audiobookshelf)),
        current=current,
        proposed=[
            ChapterOut(start=chapter.start, end=chapter.end, title=chapter.title)
            for chapter in (proposal.chapters if proposal is not None else [])
        ],
        previous=[ChapterOut.model_validate(chapter) for chapter in row.previous]
        if row.previous is not None
        else None,
    )


@router.post("/{item_id}/lookup")
async def look_up(
    item_id: int,
    body: LookupRequest,
    session: SessionDep,
    settings: SettingsStoreDep,
    doctor: DoctorDep,
) -> ChapterItem:
    """Read the book again and ask Audible now, optionally for another edition."""
    _row, item = await _found(session, item_id)
    try:
        row = await doctor.look_up(
            session, item_id, asin=body.asin or None, keep_asin=not body.forget_asin
        )
    except (ChapterError, NotConfiguredError, IntegrationError) as exc:
        raise _refused(exc) from exc
    return _item_out(row, item, web_base(settings.current.audiobookshelf))


@router.post("/{item_id}/repair")
async def repair(
    item_id: int,
    body: RepairRequest,
    session: SessionDep,
    settings: SettingsStoreDep,
    doctor: DoctorDep,
    user: CurrentUserDep,
) -> ChapterItem:
    """Give the book the chapters Audible offers. Changes Audiobookshelf, never a file."""
    _row, item = await _found(session, item_id)
    try:
        row = await doctor.repair(
            session, item_id, requested_by=user.name, allow_close=body.allow_close
        )
    except (ChapterError, NotConfiguredError, IntegrationError) as exc:
        raise _refused(exc) from exc
    return _item_out(row, item, web_base(settings.current.audiobookshelf))


@router.post("/{item_id}/undo")
async def undo(
    item_id: int,
    session: SessionDep,
    settings: SettingsStoreDep,
    doctor: DoctorDep,
    user: CurrentUserDep,
) -> ChapterItem:
    """Give the book back the chapters it had before the repair."""
    _row, item = await _found(session, item_id)
    try:
        row = await doctor.undo(session, item_id, requested_by=user.name)
    except (ChapterError, NotConfiguredError, IntegrationError) as exc:
        raise _refused(exc) from exc
    return _item_out(row, item, web_base(settings.current.audiobookshelf))


@router.post("/{item_id}/ignore")
async def ignore(
    item_id: int,
    body: IgnoreRequest,
    session: SessionDep,
    settings: SettingsStoreDep,
    doctor: DoctorDep,
    user: CurrentUserDep,
) -> ChapterItem:
    """Leave the chapters of a book as they are (``ignored: true``) or show it again."""
    _row, item = await _found(session, item_id)
    try:
        row = await doctor.ignore(session, item_id, ignored=body.ignored, requested_by=user.name)
    except ChapterError as exc:
        raise _refused(exc) from exc
    return _item_out(row, item, web_base(settings.current.audiobookshelf))
