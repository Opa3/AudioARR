"""M4B: merging books into one file with Audiobookshelf's encoder or AudioARR's own ffmpeg
pipeline (UP-07, ``docs/m4b.md``).

Admin only. The chapter routes are the interface for better chapter names, by hand or as an AI
suggestion a person confirms (AP-102). The ``/library`` routes merge books of the existing
library: list, dry run, then start one or a small group (AP-078).
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from audioarr.api.deps import CurrentUserDep, SessionDep
from audioarr.connections import NotConfiguredError
from audioarr.core.m4b import conversions, existing
from audioarr.core.m4b.chapters import ChapterPlan, ChapterSource
from audioarr.core.m4b.existing import MAX_GROUP, Candidate
from audioarr.core.settings import M4bEngine
from audioarr.core.types import Language
from audioarr.db.models import AudioFormat, LibraryItem, M4bConversion, M4bStatus
from audioarr.integrations.base import IntegrationError
from audioarr.jobs.m4b import M4bRequestError, M4bRunner, engine_of

router = APIRouter()


def get_m4b_runner(request: Request) -> M4bRunner:
    runner: M4bRunner = request.app.state.m4b
    return runner


M4bRunnerDep = Annotated[M4bRunner, Depends(get_m4b_runner)]


class ConversionOut(BaseModel):
    id: int
    status: M4bStatus
    message: str | None
    """Current state in German."""
    error: str | None
    abs_item_id: str
    import_job_id: int | None
    library_item_id: int | None
    book_id: int | None
    rel_path: str | None
    engine: M4bEngine
    """Which encoder merges: Audiobookshelf's or AudioARR's own ffmpeg pipeline."""
    mode: str | None
    """``copy`` (AAC joined without encoding) or ``encode``."""
    encode_options: dict[str, Any] | None
    progress: float | None
    """Percent while encoding, if the encoder reports it."""
    chapter_count: int | None
    chapter_source: ChapterSource | None
    chapters_confirmed: bool
    allow_reencode: bool
    requested_by: str
    steps: list[dict[str, Any]]
    result: dict[str, Any] | None
    wait_until: datetime | None
    created_at: datetime
    started_at: datetime | None
    encode_started_at: datetime | None
    finished_at: datetime | None


class StartRequest(BaseModel):
    library_item_id: int | None = None
    book_id: int | None = None
    """Instead of ``library_item_id``: the book's folder in the library that Audiobookshelf
    knows, AudioARR's own first."""
    allow_reencode: bool = False
    """Also encode MP3 and other formats again, whatever the profile says."""
    engine: M4bEngine | None = None
    """``None``: as the setting ``m4b.engine`` says."""


class RetryRequest(BaseModel):
    allow_reencode: bool | None = None
    engine: M4bEngine | None = None
    """For example ``ffmpeg`` after Audiobookshelf's encoder failed."""


class GroupRequest(BaseModel):
    """A few books of the library, for the dry run or the start (AP-078)."""

    library_item_ids: list[int] = Field(min_length=1, max_length=MAX_GROUP)
    allow_reencode: bool = False
    engine: M4bEngine | None = None


class PlanEntry(BaseModel):
    """What a merge would do with one book. The dry run changes nothing."""

    library_item_id: int
    rel_path: str
    title: str
    engine: M4bEngine
    action: str
    """``copy`` (joined without encoding), ``encode`` (encoded again to AAC), ``skip`` (nothing to
    merge or not allowed by the profile) or ``blocked`` (cannot start, ``reason`` says why)."""
    reason: str
    files: int
    codecs: list[str]
    source_bytes: int
    needed_bytes: int
    """Space the merge needs in the library, with the copy of a linked first file."""
    linked_files: int
    """Audio files that share their data with another file (usually a seeded download)."""
    copies_first: bool
    """Audiobookshelf's encoder: the first file gets its own copy first (AP-077)."""
    chapters: int | None
    chapter_source: ChapterSource | None
    all_generic: bool | None
    active_conversion_id: int | None


class PlanOut(BaseModel):
    entries: list[PlanEntry]
    free_bytes: int | None
    """Free space in the library folder now."""
    needed_bytes: int
    """For all books that would be merged, one after the other."""
    fits: bool


class GroupOut(BaseModel):
    started: list[ConversionOut]
    refused: list[dict[str, Any]]
    """``library_item_id`` and ``reason`` of books not started."""


class ChapterOut(BaseModel):
    index: int
    """From 1."""
    start: float
    """Seconds from the start of the book."""
    end: float
    title: str
    generic: bool
    """The name says nothing beyond a number ("Kapitel 3", "Track 03")."""


class BookContext(BaseModel):
    """What the chapter names may refer to."""

    title: str | None
    subtitle: str | None
    authors: list[str]
    narrators: list[str]
    series: str | None
    position: str | None
    language: Language | None
    asin: str | None


class ChaptersOut(BaseModel):
    conversion_id: int
    status: M4bStatus
    source: ChapterSource
    confirmed: bool
    editable: bool
    """Names can be changed now (not while Audiobookshelf encodes)."""
    duration: float
    language: Language | None
    all_generic: bool
    chapters: list[ChapterOut]
    book: BookContext


class ChapterNames(BaseModel):
    titles: list[str] = Field(min_length=1, max_length=2000)
    """One name per chapter, in order. The timing stays."""


def conversion_out(conversion: M4bConversion, runner: M4bRunner | None = None) -> ConversionOut:
    """``runner``: with the live progress of a running encode."""
    plan = ChapterPlan.model_validate(conversion.chapters) if conversion.chapters else None
    return ConversionOut(
        id=conversion.id,
        status=conversion.status,
        message=conversion.message,
        error=conversion.error,
        abs_item_id=conversion.abs_item_id,
        import_job_id=conversion.import_job_id,
        library_item_id=conversion.library_item_id,
        book_id=conversion.book_id,
        rel_path=conversion.rel_path,
        engine=engine_of(conversion),
        mode=conversion.mode,
        encode_options=conversion.encode_options,
        progress=runner.live_progress(conversion) if runner else conversion.progress,
        chapter_count=len(plan.chapters) if plan else None,
        chapter_source=plan.source if plan else None,
        chapters_confirmed=conversion.chapters_confirmed,
        allow_reencode=conversion.allow_reencode,
        requested_by=conversion.requested_by,
        steps=list(conversion.steps or []),
        result=conversion.result,
        wait_until=conversion.wait_until,
        created_at=conversion.created_at,
        started_at=conversion.started_at,
        encode_started_at=conversion.encode_started_at,
        finished_at=conversion.finished_at,
    )


def _actor(user: Any) -> str:
    return f"user:{user.name}"


async def _load(session: SessionDep, conversion_id: int) -> M4bConversion:
    conversion = await conversions.load(session, conversion_id)
    if conversion is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "conversion not found")
    return conversion


def _conflict(error: M4bRequestError) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, str(error))


def _unavailable(error: IntegrationError) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, str(error))


@router.get("/conversions", response_model=list[ConversionOut])
async def list_conversions(
    session: SessionDep,
    runner: M4bRunnerDep,
    import_job_id: int | None = None,
    library_item_id: int | None = None,
    book_id: int | None = None,
    status_filter: Annotated[list[M4bStatus] | None, Query(alias="status")] = None,
    by_hand: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ConversionOut]:
    """Newest first. ``by_hand``: only those started by a person (or only automatic ones)."""
    query = select(M4bConversion).order_by(M4bConversion.id.desc()).limit(limit)
    if import_job_id is not None:
        query = query.where(M4bConversion.import_job_id == import_job_id)
    if library_item_id is not None:
        query = query.where(M4bConversion.library_item_id == library_item_id)
    if book_id is not None:
        query = query.where(M4bConversion.book_id == book_id)
    if status_filter:
        query = query.where(M4bConversion.status.in_(status_filter))
    if by_hand is not None:
        automatic = M4bConversion.requested_by == "system"
        query = query.where(~automatic if by_hand else automatic)
    return [conversion_out(conversion, runner) for conversion in await session.scalars(query)]


@router.post("/conversions", response_model=ConversionOut, status_code=status.HTTP_202_ACCEPTED)
async def start_conversion(
    body: StartRequest, session: SessionDep, runner: M4bRunnerDep, user: CurrentUserDep
) -> ConversionOut:
    """Merge a book of the library now, whatever the timing setting says."""
    item: LibraryItem | None = None
    if body.library_item_id is not None:
        item = await session.get(LibraryItem, body.library_item_id)
    elif body.book_id is not None:
        item = await session.scalar(
            select(LibraryItem)
            .where(
                LibraryItem.book_id == body.book_id,
                LibraryItem.abs_item_id.is_not(None),
                LibraryItem.is_missing.is_(False),
            )
            .order_by(LibraryItem.managed.desc(), LibraryItem.id.desc())
        )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "library item not found")
    try:
        conversion = await runner.start(
            session,
            item,
            requested_by=_actor(user),
            allow_reencode=body.allow_reencode,
            engine=body.engine,
        )
    except M4bRequestError as exc:
        raise _conflict(exc) from exc
    return conversion_out(conversion, runner)


@router.get("/conversions/{conversion_id}", response_model=ConversionOut)
async def get_conversion(
    conversion_id: int, session: SessionDep, runner: M4bRunnerDep
) -> ConversionOut:
    return conversion_out(await _load(session, conversion_id), runner)


@router.post("/conversions/{conversion_id}/retry", response_model=ConversionOut)
async def retry_conversion(
    conversion_id: int,
    session: SessionDep,
    runner: M4bRunnerDep,
    user: CurrentUserDep,
    body: RetryRequest | None = None,
) -> ConversionOut:
    """Again, now: failed, cancelled, skipped, or waiting for the end of seeding."""
    conversion = await _load(session, conversion_id)
    try:
        await runner.retry(
            session,
            conversion,
            requested_by=_actor(user),
            allow_reencode=body.allow_reencode if body else None,
            engine=body.engine if body else None,
        )
    except M4bRequestError as exc:
        raise _conflict(exc) from exc
    return conversion_out(await _load(session, conversion_id), runner)


@router.post("/conversions/{conversion_id}/cancel", response_model=ConversionOut)
async def cancel_conversion(
    conversion_id: int, session: SessionDep, runner: M4bRunnerDep, user: CurrentUserDep
) -> ConversionOut:
    conversion = await _load(session, conversion_id)
    try:
        await runner.cancel(session, conversion, requested_by=_actor(user))
    except M4bRequestError as exc:
        raise _conflict(exc) from exc
    except IntegrationError as exc:
        raise _unavailable(exc) from exc
    return conversion_out(await _load(session, conversion_id), runner)


async def _chapters_out(session: SessionDep, conversion: M4bConversion) -> ChaptersOut:
    if not conversion.chapters:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no chapters prepared yet")
    plan = ChapterPlan.model_validate(conversion.chapters)
    details = await conversions.details_for(session, conversion)
    return ChaptersOut(
        conversion_id=conversion.id,
        status=conversion.status,
        source=plan.source,
        confirmed=conversion.chapters_confirmed,
        editable=conversion.status not in {M4bStatus.ENCODING, M4bStatus.VERIFYING},
        duration=plan.duration,
        language=plan.language,
        all_generic=plan.all_generic,
        chapters=[
            ChapterOut(
                index=index,
                start=chapter.start,
                end=chapter.end,
                title=chapter.title,
                generic=chapter.generic,
            )
            for index, chapter in enumerate(plan.chapters, start=1)
        ],
        book=BookContext(
            title=details.title if details else None,
            subtitle=details.subtitle if details else None,
            authors=details.authors if details else [],
            narrators=details.narrators if details else [],
            series=details.series if details else None,
            position=details.position if details else None,
            language=details.language if details else None,
            asin=details.asin if details else None,
        ),
    )


@router.get("/conversions/{conversion_id}/chapters", response_model=ChaptersOut)
async def get_chapters(conversion_id: int, session: SessionDep) -> ChaptersOut:
    """The prepared chapters with their source and which names say nothing."""
    return await _chapters_out(session, await _load(session, conversion_id))


@router.put("/conversions/{conversion_id}/chapters", response_model=ChaptersOut)
async def rename_chapters(
    conversion_id: int,
    body: ChapterNames,
    session: SessionDep,
    runner: M4bRunnerDep,
    user: CurrentUserDep,
) -> ChaptersOut:
    """Confirmed names. Before the encode they go into the M4B, a conversion waiting for the
    review continues. After it, Audiobookshelf gets them, and the M4B too unless it shares its
    data with the download."""
    conversion = await _load(session, conversion_id)
    try:
        await runner.rename_chapters(session, conversion, body.titles, requested_by=_actor(user))
    except M4bRequestError as exc:
        raise _conflict(exc) from exc
    except IntegrationError as exc:
        raise _unavailable(exc) from exc
    return await _chapters_out(session, await _load(session, conversion_id))


class AudiobookshelfCheck(BaseModel):
    ok: bool
    message: str = ""
    version: str | None = None


class LibraryCheck(BaseModel):
    root: str
    exists: bool
    writable: bool
    free_bytes: int | None


class PrerequisitesOut(BaseModel):
    """AP-071. Not checkable from here: the /metadata volume of Audiobookshelf."""

    audiobookshelf: AudiobookshelfCheck
    library: LibraryCheck
    ffprobe: bool
    ffmpeg: bool
    """Needed for the own pipeline (AP-079) only."""


@router.get("/check", response_model=PrerequisitesOut)
async def check_prerequisites(runner: M4bRunnerDep) -> PrerequisitesOut:
    return PrerequisitesOut.model_validate(await runner.prerequisites())


# --- the existing library (AP-078) ---------------------------------------------------------


class CandidatesOut(BaseModel):
    total: int
    """All books with more than one audio file and no running or finished conversion."""
    items: list[Candidate]
    max_group: int
    """At most this many per dry run or start."""


@router.get("/library", response_model=CandidatesOut)
async def list_candidates(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    audio_format: Annotated[AudioFormat | None, Query(alias="format")] = None,
    managed: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CandidatesOut:
    """Books of the library with several audio files, by folder."""
    return CandidatesOut(
        total=await existing.count_candidates(session),
        items=await existing.candidates(
            session,
            query=q,
            audio_format=audio_format,
            managed=managed,
            limit=limit,
            offset=offset,
        ),
        max_group=MAX_GROUP,
    )


async def _group(session: SessionDep, body: GroupRequest) -> list[LibraryItem]:
    items = await existing.load_items(session, body.library_item_ids)
    if not items:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "library items not found")
    return items


@router.post("/library/plan", response_model=PlanOut)
async def plan_group(body: GroupRequest, session: SessionDep, runner: M4bRunnerDep) -> PlanOut:
    """Dry run: what would happen to each book. Changes nothing, starts nothing."""
    items = await _group(session, body)
    try:
        entries = await runner.plan(
            session, items, allow_reencode=body.allow_reencode, engine=body.engine
        )
    except NotConfiguredError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except IntegrationError as exc:
        raise _unavailable(exc) from exc
    planned = [PlanEntry.model_validate(entry) for entry in entries]
    needed = sum(entry.needed_bytes for entry in planned if entry.action in {"copy", "encode"})
    free = await runner.free_bytes()
    return PlanOut(
        entries=planned,
        free_bytes=free,
        needed_bytes=needed,
        fits=free is None or free >= needed,
    )


@router.post("/library/convert", response_model=GroupOut, status_code=status.HTTP_202_ACCEPTED)
async def convert_group(
    body: GroupRequest, session: SessionDep, runner: M4bRunnerDep, user: CurrentUserDep
) -> GroupOut:
    """Start one book or a small group. They run one after the other."""
    items = await _group(session, body)
    started, refused = await runner.start_many(
        session,
        items,
        requested_by=_actor(user),
        allow_reencode=body.allow_reencode,
        engine=body.engine,
    )
    loaded = [await _load(session, conversion_id) for conversion_id in started]
    return GroupOut(
        started=[conversion_out(conversion, runner) for conversion in loaded], refused=refused
    )
