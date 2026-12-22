"""Language model: usage, the log of all calls, and the AI features (AP-100 to AP-105).

A feature runs as a job (``jobs/ai.py``): ``POST`` queues it and answers with the task, the web
UI then asks ``GET /ai/tasks/{id}`` until it is done. Every result is a suggestion; it is
applied through the normal endpoints (download a release, create a wish), never here.
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from audioarr.api.deps import AiDep, CurrentUserDep, JobsDep, SessionDep
from audioarr.core.ai.library_check import MAX_ITEMS as LIBRARY_CHECK_ITEMS
from audioarr.core.ai.wish_intent import MAX_TEXT
from audioarr.core.settings import AiProvider
from audioarr.core.types import Language
from audioarr.db.models import AiCall, Job, JobStatus, LibraryItem, M4bConversion, Series, Wish
from audioarr.jobs import ai as ai_jobs

router = APIRouter()


class AiUsageOut(BaseModel):
    provider: AiProvider
    model: str
    configured: bool
    tokens_24h: int
    """Input and output tokens in the last 24 hours."""
    calls_24h: int
    max_tokens_per_day: int | None
    cost_month_usd: float
    """Estimated cost since the start of the month (UTC). Only providers with a known price."""
    max_cost_per_month_usd: float | None
    month_started: datetime


class AiCallOut(BaseModel):
    id: int
    created_at: datetime
    feature: str
    actor: str
    provider: str
    model: str
    status: str
    """``ok``, ``invalid``, ``refused``, ``truncated``, ``error`` or ``limit``."""
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    duration_ms: int
    error: str | None
    wish_id: int | None
    book_id: int | None
    series_id: int | None


class AiCallDetail(AiCallOut):
    prompt: str
    response: str


def _out(call: AiCall) -> AiCallOut:
    return AiCallOut.model_validate(call, from_attributes=True)


@router.get("/usage")
async def usage(ai: AiDep) -> AiUsageOut:
    """Tokens and estimated cost used so far, with the limits from the settings."""
    current = await ai.usage()
    return AiUsageOut(
        provider=current.provider,
        model=current.model,
        configured=ai.configured,
        tokens_24h=current.tokens_24h,
        calls_24h=current.calls_24h,
        max_tokens_per_day=current.max_tokens_per_day,
        cost_month_usd=current.cost_month_usd,
        max_cost_per_month_usd=current.max_cost_per_month_usd,
        month_started=current.month_started,
    )


@router.get("/calls")
async def list_calls(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: Annotated[int | None, Query(description="Only calls with a smaller id.")] = None,
    feature: str | None = None,
) -> list[AiCallOut]:
    """Calls to the language model, newest first. Kept for 90 days."""
    query = select(AiCall).order_by(AiCall.id.desc()).limit(limit)
    if before is not None:
        query = query.where(AiCall.id < before)
    if feature:
        query = query.where(AiCall.feature == feature)
    return [_out(call) for call in await session.scalars(query)]


@router.get("/calls/{call_id}")
async def get_call(call_id: int, session: SessionDep) -> AiCallDetail:
    """One call with the full prompt and answer (credentials are masked)."""
    call = await session.get(AiCall, call_id)
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"KI-Aufruf {call_id} gibt es nicht")
    return AiCallDetail.model_validate(call, from_attributes=True)


# --- Features ------------------------------------------------------------------------------


class AiTaskOut(BaseModel):
    """A queued or finished AI feature."""

    id: int
    kind: str
    """``ai.release_match``, ..."""
    status: JobStatus
    created_at: datetime
    finished_at: datetime | None
    ok: bool | None
    """``None`` until it is done. ``false``: the model could not help, see ``error``."""
    error: str | None
    value: dict[str, Any] | None
    """The suggestion, shaped per feature (``ReleaseAdvice`` for ``ai.release_match``)."""


def task_out(job: Job) -> AiTaskOut:
    result = job.result or {}
    ok: bool | None = None
    error: str | None = None
    if job.status is JobStatus.SUCCEEDED:
        ok = bool(result.get("ok"))
        error = None if ok else str(result.get("error") or "")
    elif job.status in (JobStatus.FAILED, JobStatus.CANCELLED):
        ok = False
        error = "Die KI-Anfrage ist fehlgeschlagen, Details im Protokoll der Jobs"
    return AiTaskOut(
        id=job.id,
        kind=job.kind,
        status=job.status,
        created_at=job.created_at,
        finished_at=job.finished_at,
        ok=ok,
        error=error,
        value=result.get("value") if ok else None,
    )


def _require_configured(ai: AiDep) -> None:
    if not ai.configured:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Es ist kein KI-Anbieter eingerichtet (Einstellungen, KI und Websuche)",
        )


@router.get("/tasks/{task_id}")
async def get_task(task_id: int, session: SessionDep) -> AiTaskOut:
    """State and, once done, result of an AI feature."""
    job = await session.get(Job, task_id)
    if job is None or job.kind not in ai_jobs.FEATURE_KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"KI-Aufgabe {task_id} gibt es nicht")
    return task_out(job)


@router.post(
    "/wishes/{wish_id}/release-advice",
    status_code=status.HTTP_202_ACCEPTED,
    responses={status.HTTP_409_CONFLICT: {"description": "no AI provider configured"}},
)
async def ask_release_advice(
    wish_id: int, session: SessionDep, ai: AiDep, jobs: JobsDep, user: CurrentUserDep
) -> AiTaskOut:
    """Ask the model which search hit of the wish is the book (AP-101). Downloads nothing.

    A request while one runs for the same wish returns the running one.
    """
    if await session.get(Wish, wish_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Wunsch {wish_id} gibt es nicht")
    _require_configured(ai)
    job = await jobs.enqueue(
        ai_jobs.RELEASE_MATCH,
        {"wish_id": wish_id, "actor": user.name},
        dedupe_key=ai_jobs.dedupe_key(ai_jobs.RELEASE_MATCH, wish_id),
    )
    return task_out(job)


async def _last(session: SessionDep, kind: str, subject: int) -> AiTaskOut | None:
    job = await session.scalar(
        select(Job)
        .where(Job.dedupe_key == ai_jobs.dedupe_key(kind, subject))
        .order_by(Job.id.desc())
        .limit(1)
    )
    return task_out(job) if job is not None else None


@router.get("/wishes/{wish_id}/release-advice")
async def last_release_advice(wish_id: int, session: SessionDep) -> AiTaskOut | None:
    """The newest advice for the wish, running or done; ``null`` if none was asked for."""
    return await _last(session, ai_jobs.RELEASE_MATCH, wish_id)


@router.post(
    "/series/{series_id}/metadata",
    status_code=status.HTTP_202_ACCEPTED,
    responses={status.HTTP_409_CONFLICT: {"description": "no AI provider configured"}},
)
async def ask_metadata_advice(
    series_id: int, session: SessionDep, ai: AiDep, jobs: JobsDep, user: CurrentUserDep
) -> AiTaskOut:
    """Ask for volume numbers and missing book fields of a series (AP-103). Changes nothing.

    The result (``MetadataAdvice``) lists suggestions per book with sources; the web UI applies
    the confirmed ones through ``PATCH /books/{id}`` and ``PATCH /series/{id}/books/{id}``.
    """
    if await session.get(Series, series_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Serie {series_id} gibt es nicht")
    _require_configured(ai)
    job = await jobs.enqueue(
        ai_jobs.METADATA,
        {"series_id": series_id, "actor": user.name},
        dedupe_key=ai_jobs.dedupe_key(ai_jobs.METADATA, series_id),
    )
    return task_out(job)


@router.get("/series/{series_id}/metadata")
async def last_metadata_advice(series_id: int, session: SessionDep) -> AiTaskOut | None:
    """The newest metadata advice for the series, running or done; ``null`` if none."""
    return await _last(session, ai_jobs.METADATA, series_id)


class WishText(BaseModel):
    text: str = Field(min_length=3, max_length=MAX_TEXT)
    """The wish in the person's own words."""
    language: Language | None = None
    """Language to assume when the text names none, e.g. the language the person searches in."""


@router.post(
    "/wish-intent",
    status_code=status.HTTP_202_ACCEPTED,
    responses={status.HTTP_409_CONFLICT: {"description": "no AI provider configured"}},
)
async def ask_wish_intent(
    body: WishText, ai: AiDep, jobs: JobsDep, user: CurrentUserDep
) -> AiTaskOut:
    """Understand a wish written in one's own words (AP-104). Wishes nothing.

    The result (``WishSuggestion``) names a series at Audible or a catalog search; the web UI
    shows the matching volumes and wishes them through ``POST /api/v1/wishes``.
    """
    _require_configured(ai)
    job = await jobs.enqueue(
        ai_jobs.WISH_INTENT,
        {"text": body.text, "language": body.language, "actor": user.name},
        dedupe_key=ai_jobs.dedupe_key(ai_jobs.WISH_INTENT, user.name),
    )
    return task_out(job)


@router.post(
    "/m4b/{conversion_id}/chapter-names",
    status_code=status.HTTP_202_ACCEPTED,
    responses={status.HTTP_409_CONFLICT: {"description": "no AI provider configured"}},
)
async def ask_chapter_names(
    conversion_id: int, session: SessionDep, ai: AiDep, jobs: JobsDep, user: CurrentUserDep
) -> AiTaskOut:
    """Ask for names of the chapters that say nothing (AP-102). Changes nothing.

    The result (``ChapterNamesAdvice``) goes into the chapter editor of the web UI; the names
    are stored only when a person saves them (``PUT /api/v1/m4b/conversions/{id}/chapters``).
    """
    if await session.get(M4bConversion, conversion_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Umwandlung {conversion_id} gibt es nicht")
    _require_configured(ai)
    job = await jobs.enqueue(
        ai_jobs.CHAPTER_NAMES,
        {"conversion_id": conversion_id, "actor": user.name},
        dedupe_key=ai_jobs.dedupe_key(ai_jobs.CHAPTER_NAMES, conversion_id),
    )
    return task_out(job)


@router.get("/m4b/{conversion_id}/chapter-names")
async def last_chapter_names(conversion_id: int, session: SessionDep) -> AiTaskOut | None:
    """The newest suggestion of chapter names for the conversion, running or done; ``null``."""
    return await _last(session, ai_jobs.CHAPTER_NAMES, conversion_id)


class LibraryCheckRequest(BaseModel):
    item_ids: list[int] = Field(min_length=1, max_length=LIBRARY_CHECK_ITEMS)
    """Book folders (library items) to check, at most ten at a time (AP-263)."""


@router.post(
    "/library/check",
    status_code=status.HTTP_202_ACCEPTED,
    responses={status.HTTP_409_CONFLICT: {"description": "no AI provider configured"}},
)
async def ask_library_check(
    body: LibraryCheckRequest,
    session: SessionDep,
    ai: AiDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> list[AiTaskOut]:
    """Check book folders with the model (UP-26): which book each holds, whether the linked
    catalog entry is right, candidates from Audible. Changes nothing; one folder after the
    other.

    The result per folder (``LibraryCheckAdvice``) is applied through
    ``POST /inventory/items/{id}/link`` and ``PATCH /series/{id}/books/{id}``.
    """
    ids = list(dict.fromkeys(body.item_ids))
    present = set(
        await session.scalars(
            select(LibraryItem.id).where(LibraryItem.id.in_(ids), LibraryItem.is_missing.is_(False))
        )
    )
    unknown = [item_id for item_id in ids if item_id not in present]
    if unknown:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Ordner {', '.join(map(str, unknown))} gibt es nicht in der Bibliothek",
        )
    _require_configured(ai)
    tasks = []
    for item_id in ids:
        job = await jobs.enqueue(
            ai_jobs.LIBRARY_CHECK,
            {"library_item_id": item_id, "actor": user.name},
            dedupe_key=ai_jobs.dedupe_key(ai_jobs.LIBRARY_CHECK, item_id),
        )
        tasks.append(task_out(job))
    return tasks


@router.get("/library/checks")
async def last_library_checks(
    session: SessionDep,
    item_ids: Annotated[list[int], Query(alias="item_id", max_length=500)],
) -> dict[int, AiTaskOut]:
    """The newest check per folder, running or done. Folders never checked are left out."""
    keys = {ai_jobs.dedupe_key(ai_jobs.LIBRARY_CHECK, item_id): item_id for item_id in item_ids}
    found: dict[int, AiTaskOut] = {}
    for job in await session.scalars(
        select(Job).where(Job.dedupe_key.in_(list(keys))).order_by(Job.id.desc())
    ):
        item_id = keys[job.dedupe_key or ""]
        if item_id not in found:
            found[item_id] = task_out(job)
    return found
