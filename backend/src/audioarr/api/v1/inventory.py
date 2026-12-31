"""The existing library: read it, see what was found, and which volumes of series are missing
(AP-060, AP-061).

The lists of owned books per author live in ``library.py``. This module is about the reading
itself and about gaps.
"""

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from audioarr.api.deps import (
    CurrentUserDep,
    LibraryMoverDep,
    LibrarySyncDep,
    MetadataDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.core.catalog import CatalogError, add_edition
from audioarr.core.history import record
from audioarr.core.library import automatch, trash
from audioarr.core.library.inventory import (
    SeriesGaps,
    Volume,
    item_asin,
    link_by_hand,
    lookup_failed_now,
    series_gaps,
    unmatched_asins,
)
from audioarr.core.library.moves import MoveError
from audioarr.core.library.review import check_library
from audioarr.core.library.scanner import ScanIssueCode
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import Book, Edition, Job, JobStatus, LibraryItem
from audioarr.integrations.base import IntegrationError
from audioarr.jobs.kinds import LIBRARY_LOOKUP, LIBRARY_MATCH_AI, LIBRARY_SYNC

router = APIRouter()

ISSUE_TEXT = {
    ScanIssueCode.LOOSE_AUDIO_FILE: "Audiodatei direkt im Bibliotheksordner",
    ScanIssueCode.UNEXPECTED_DEPTH: "Buchordner tiefer als Autor/Serie/Titel",
    ScanIssueCode.METADATA_UNREADABLE: "metadata.json nicht lesbar",
    ScanIssueCode.DIRECTORY_UNREADABLE: "Ordner nicht lesbar",
}


class ScanIssueOut(BaseModel):
    code: ScanIssueCode
    text: str
    rel_path: str
    detail: str


class InventorySummary(BaseModel):
    """What one run found. Counts refer to book folders."""

    books: int
    added: int
    missing: int
    """Folders that vanished in this run."""
    returned: int
    in_audiobookshelf: int
    missing_kept: bool
    """No folder found at all although some were known: nothing marked missing (unmounted
    share?)."""
    audiobookshelf: str
    """"gelesen", "nicht eingerichtet" or "nicht erreichbar: …"."""
    looked_up: int
    """ASINs looked up at Audible in this run."""
    linked: int
    """Folders linked to the catalog in this run."""
    wishes_fulfilled: list[int]
    """Open wishes closed because the book is in the library already."""
    series_refreshed: int
    unmatched: int
    """Present folders not linked to a book after the run."""
    issues: list[ScanIssueOut]


class InventoryRun(BaseModel):
    job_id: int
    status: JobStatus
    manual: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    summary: InventorySummary | None


class InventoryState(BaseModel):
    present: int
    """Book folders in the library."""
    managed: int
    """Of those, created by AudioARR."""
    linked: int
    """Of those, linked to a book in the catalog."""
    missing: int
    """Folders known from earlier runs that are gone."""
    running: bool
    """A run is queued or running."""
    last_run: InventoryRun | None
    """The latest finished run."""


class UnmatchedItem(BaseModel):
    id: int
    path: str
    title: str | None
    authors: list[str]
    series: list[dict[str, Any]]
    language: Language | None
    asin: str | None
    lookup_failed: str | None
    """Why looking up the ASIN failed, if it did."""
    open_reason: str | None = None
    """Why the automatic matching left the folder open, if it did."""
    other_language: bool = False
    """Audible knows the book only in another language than German or English."""
    abs_item_id: str | None


class TrashedItem(BaseModel):
    """A book folder in the trash of the library."""

    id: int
    path: str
    """Where the folder was and goes back to."""
    trash_path: str
    """Where it lies now, relative to the library folder."""
    title: str | None
    authors: list[str]
    trashed_at: datetime | None
    trashed_by: str | None
    reason: str | None = None
    """``duplicate``: put away as a duplicate of another folder (``kept_path``). ``deleted``:
    the book was deleted through the chat agent (``core/library/deletion.py``)."""
    kept_path: str | None = None
    """The folder that stayed instead, for a duplicate."""


class LookupResult(BaseModel):
    """What the last lookup of ASINs did."""

    looked_up: int
    linked: int
    remaining: int
    """ASINs still not looked up after the run."""
    stopped: str | None
    """Why the run stopped early (Audible not reachable), if it did."""
    finished_at: datetime | None


class LookupState(BaseModel):
    """Looking up the ASINs of folders without a book at Audible."""

    pending: int
    """ASINs of folders without a book that were not looked up yet."""
    failed: int
    """Folders whose lookup failed, for example because Audible does not know the ASIN."""
    auto_match: bool
    """The setting ``library.auto_match``: folders are also searched by title and author, and
    the language model looks at what is left."""
    open: int
    """Folders the button can do something about: with ``auto_match`` every folder without a
    book (other languages and ignored ones aside), else those with an ASIN."""
    ai_running: bool
    """The language model is looking at folders (``ai.library_match``)."""
    running: bool
    """A lookup is queued or running."""
    last: LookupResult | None


class LookupRequest(BaseModel):
    retry_failed: bool = True
    """Also try the folders whose lookup failed before."""


class LinkRequest(BaseModel):
    """The book a folder holds: a book of the catalog, or an Audible edition by its ASIN."""

    book_id: int | None = None
    edition_id: int | None = None
    edition_asin: str | None = Field(default=None, min_length=10, max_length=10)

    @model_validator(mode="after")
    def _book_or_asin(self) -> "LinkRequest":
        if (self.book_id is None) == (self.edition_asin is None):
            raise ValueError("exactly one of book_id and edition_asin is required")
        return self


class LinkResult(BaseModel):
    id: int
    path: str
    book_id: int
    edition_id: int | None
    wishes_fulfilled: list[int]


class VolumeOut(BaseModel):
    book_id: int
    position: str | None
    title: str
    owned: bool
    wish_id: int | None
    omnibus: bool
    other_edition: bool = False
    """Owned as another release of the same work (same title, language and author)."""


class SeriesGapsOut(BaseModel):
    series_id: int
    name: str
    language: Language
    author: str
    audible_id: str | None
    volumes_checked_at: datetime | None
    """When all volumes were last fetched from Audible. ``None``: only volumes the catalog
    happened to know."""
    owned: int
    wished: int
    missing: list[VolumeOut]
    """Volumes a series wish would ask for. ``POST /api/v1/wishes`` with ``series_id``
    wishes all of them, with ``book_id`` a single one."""
    unknown_positions: list[str]
    """Volume numbers no known volume has, for example because Audible does not sell it."""
    volumes: list[VolumeOut]


def _run_out(job: Job) -> InventoryRun:
    summary = None
    if job.result:
        result = dict(job.result)
        result["issues"] = [
            ScanIssueOut(
                code=ScanIssueCode(issue["code"]),
                text=ISSUE_TEXT.get(ScanIssueCode(issue["code"]), issue["code"]),
                rel_path=issue["rel_path"],
                detail=issue.get("detail", ""),
            )
            for issue in result.get("issues", [])
            if issue.get("code") in ScanIssueCode
        ]
        summary = InventorySummary.model_validate(result)
    return InventoryRun(
        job_id=job.id,
        status=job.status,
        manual=bool((job.payload or {}).get("manual")),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        error=job.last_error,
        summary=summary,
    )


def _volume_out(volume: Volume) -> VolumeOut:
    return VolumeOut(
        book_id=volume.book_id,
        position=volume.position,
        title=volume.title,
        owned=volume.owned,
        wish_id=volume.wish_id,
        omnibus=volume.omnibus,
        other_edition=volume.other_edition,
    )


def _gaps_out(gaps: SeriesGaps) -> SeriesGapsOut:
    return SeriesGapsOut(
        series_id=gaps.series_id,
        name=gaps.name,
        language=Language(gaps.language),
        author=gaps.author,
        audible_id=gaps.audible_id,
        volumes_checked_at=gaps.volumes_checked_at,
        owned=gaps.owned,
        wished=gaps.wished,
        missing=[_volume_out(volume) for volume in gaps.missing],
        unknown_positions=gaps.unknown_positions,
        volumes=[_volume_out(volume) for volume in gaps.volumes],
    )


async def _count(session: SessionDep, *conditions: Any) -> int:
    return await session.scalar(select(func.count(LibraryItem.id)).where(*conditions)) or 0


@router.get("")
async def inventory_state(session: SessionDep) -> InventoryState:
    present = LibraryItem.is_missing.is_(False)
    last = await session.scalar(
        select(Job)
        .where(
            Job.kind == LIBRARY_SYNC,
            Job.status.in_([JobStatus.SUCCEEDED, JobStatus.FAILED]),
        )
        .order_by(Job.finished_at.desc(), Job.id.desc())
        .limit(1)
    )
    running = await session.scalar(
        select(func.count(Job.id)).where(
            Job.kind == LIBRARY_SYNC, Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
        )
    )
    return InventoryState(
        present=await _count(session, present),
        managed=await _count(session, present, LibraryItem.managed.is_(True)),
        linked=await _count(session, present, LibraryItem.book_id.is_not(None)),
        missing=await _count(session, LibraryItem.is_missing.is_(True)),
        running=bool(running),
        last_run=_run_out(last) if last is not None else None,
    )


@router.post("/scan", status_code=status.HTTP_202_ACCEPTED)
async def scan_now(sync: LibrarySyncDep) -> InventoryRun:
    """Read the library now. A run that is already queued is not queued twice."""
    return _run_out(await sync.enqueue())


@router.get("/unmatched")
async def unmatched(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    other_language: Annotated[
        bool, Query(description="Only folders Audible knows in another language")
    ] = False,
) -> list[UnmatchedItem]:
    """Folders in the library that are not linked to a book in the catalog, by path."""
    query = select(LibraryItem).where(
        LibraryItem.book_id.is_(None), LibraryItem.is_missing.is_(False)
    )
    if other_language:
        query = query.where(LibraryItem.detected["other_language"].as_boolean().is_(True))
    rows = await session.scalars(query.order_by(LibraryItem.path).limit(limit).offset(offset))
    return [_unmatched_out(row) for row in rows]


def _unmatched_out(row: LibraryItem) -> UnmatchedItem:
    detected = row.detected or {}
    server = detected.get("server") or {}
    language = str(detected.get("language") or "")
    return UnmatchedItem(
        id=row.id,
        path=row.path,
        title=detected.get("title") or server.get("title"),
        authors=list(detected.get("authors") or server.get("authors") or []),
        series=list(detected.get("series") or server.get("series") or []),
        language=Language(language) if language in Language else None,
        # A wrong ASIN (it names another book) is not offered for linking.
        asin=item_asin(row),
        lookup_failed=detected.get("lookup_failed"),
        open_reason=(detected.get("auto_match") or {}).get("why"),
        other_language=bool(detected.get("other_language")),
        abs_item_id=row.abs_item_id,
    )


def _in_trash(row: LibraryItem) -> bool:
    """Put away and not emptied since (``jobs/trash.py``)."""
    trashed = (row.detected or {}).get("trashed")
    return bool(trashed and not trashed.get("emptied_at"))


def _trashed_out(row: LibraryItem, kept_path: str | None = None) -> TrashedItem:
    detected = row.detected or {}
    trashed = detected.get("trashed") or {}
    at = trashed.get("at")
    return TrashedItem(
        id=row.id,
        path=row.path,
        trash_path=trashed.get("path") or trash.trash_path(row.path),
        title=detected.get("title"),
        authors=list(detected.get("authors") or []),
        trashed_at=datetime.fromisoformat(at) if at else None,
        trashed_by=trashed.get("by"),
        reason=trashed.get("reason"),
        kept_path=kept_path,
    )


@router.post("/items/{item_id}/trash")
async def trash_item(
    item_id: int,
    session: SessionDep,
    mover: LibraryMoverDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> TrashedItem:
    """Put a folder without a book into the trash of the library (rename only).

    Meant for books AudioARR does not manage, such as other languages. The folder can be
    brought back with ``POST /inventory/trash/{id}/restore``.
    """
    item = await session.get(LibraryItem, item_id)
    if item is None or item.is_missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Ordner {item_id} gibt es nicht")
    if item.book_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Nur Ordner ohne Buch können in den Papierkorb"
        )
    settings = store.current.library
    async with mover.lock:
        try:
            target = await asyncio.to_thread(
                trash.move_to_trash,
                Path(settings.root),
                item.path,
                folder_mode=int(settings.folder_mode, 8),
            )
        except MoveError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, trash.describe(exc)) from None
        item.is_missing = True
        item.detected = {
            **(item.detected or {}),
            "trashed": {"path": target, "at": utcnow().isoformat(), "by": user.name},
        }
        record(
            session,
            "library.trashed",
            f"In den Papierkorb: {item.path}",
            actor=f"user:{user.name}",
            data={"library_item_id": item.id, "trash_path": target},
        )
        await session.commit()
    return _trashed_out(item)


@router.get("/trash")
async def list_trash(session: SessionDep) -> list[TrashedItem]:
    """Folders in the trash of the library, newest first."""
    rows = [
        row
        for row in await session.scalars(
            select(LibraryItem).where(LibraryItem.is_missing.is_(True))
        )
        if _in_trash(row)
    ]
    # Duplicates name the folder that stayed instead of them.
    kept_ids = {row.detected["trashed"].get("kept_item_id") for row in rows} - {None}
    kept_paths: dict[int, str] = {}
    if kept_ids:
        for item_id, path in await session.execute(
            select(LibraryItem.id, LibraryItem.path).where(LibraryItem.id.in_(kept_ids))
        ):
            kept_paths[item_id] = path
    found = [
        _trashed_out(row, kept_paths.get(row.detected["trashed"].get("kept_item_id")))
        for row in rows
    ]
    found.sort(key=lambda entry: entry.trashed_at or datetime.min, reverse=True)
    return found


@router.post("/trash/{item_id}/restore")
async def restore_item(
    item_id: int,
    session: SessionDep,
    mover: LibraryMoverDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> UnmatchedItem:
    """Bring a folder back from the trash to where it was."""
    item = await session.get(LibraryItem, item_id)
    if item is not None and (item.detected or {}).get("trashed", {}).get("emptied_at"):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Ordner {item_id} wurde endgültig gelöscht und lässt sich nicht zurückholen",
        )
    if item is None or not _in_trash(item):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Ordner {item_id} liegt nicht im Papierkorb"
        )
    settings = store.current.library
    async with mover.lock:
        try:
            await asyncio.to_thread(
                trash.restore,
                Path(settings.root),
                item.path,
                folder_mode=int(settings.folder_mode, 8),
            )
        except MoveError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, trash.describe(exc)) from None
        detected = dict(item.detected or {})
        detected.pop("trashed", None)
        item.detected = detected
        item.is_missing = False
        record(
            session,
            "library.restored",
            f"Aus dem Papierkorb zurück: {item.path}",
            actor=f"user:{user.name}",
            data={"library_item_id": item.id},
        )
        # The folder is back: where it belongs, and whether it lies there twice (UP-24).
        await session.flush()
        await check_library(session, settings, now=utcnow())
        await session.commit()
    return _unmatched_out(item)


async def _lookup_state(session: SessionDep, *, auto_match: bool) -> LookupState:
    rows = await session.scalars(
        select(LibraryItem).where(LibraryItem.book_id.is_(None), LibraryItem.is_missing.is_(False))
    )
    failed = sum(1 for row in rows if lookup_failed_now(row.detected))
    running = await session.scalar(
        select(func.count(Job.id)).where(
            Job.kind == LIBRARY_LOOKUP, Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
        )
    )
    ai_running = await session.scalar(
        select(func.count(Job.id)).where(
            Job.kind == LIBRARY_MATCH_AI, Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
        )
    )
    last_job = await session.scalar(
        select(Job)
        .where(Job.kind == LIBRARY_LOOKUP, Job.status == JobStatus.SUCCEEDED)
        .order_by(Job.finished_at.desc(), Job.id.desc())
        .limit(1)
    )
    last = None
    if last_job is not None and isinstance(last_job.result, dict):
        result = last_job.result
        last = LookupResult(
            looked_up=int(result.get("looked_up") or 0) + int(result.get("searched") or 0),
            linked=int(result.get("linked") or 0),
            remaining=int(result.get("remaining") or 0),
            stopped=result.get("stopped"),
            finished_at=last_job.finished_at,
        )
    pending = len(await unmatched_asins(session))
    return LookupState(
        pending=pending,
        failed=failed,
        auto_match=auto_match,
        open=len(await automatch.open_folders(session)) if auto_match else pending + failed,
        ai_running=bool(ai_running),
        running=bool(running),
        last=last,
    )


@router.get("/unmatched/lookup")
async def lookup_state(session: SessionDep, store: SettingsStoreDep) -> LookupState:
    """How many folders without a book there are, and whether they are being matched."""
    return await _lookup_state(session, auto_match=store.current.library.auto_match)


@router.post("/unmatched/lookup", status_code=status.HTTP_202_ACCEPTED)
async def lookup_now(
    session: SessionDep,
    sync: LibrarySyncDep,
    store: SettingsStoreDep,
    body: LookupRequest | None = None,
) -> LookupState:
    """Look up every unknown ASIN now and link the folders; the scan does 25 per run. With
    ``library.auto_match`` the folders still open are searched by title and author, and the
    language model looks at the rest.

    Linking by ASIN is what the scan does too: a folder whose ``metadata.json`` or
    Audiobookshelf names an ASIN that Audible knows counts as certain.
    """
    request = body or LookupRequest()
    await sync.enqueue_lookup(retry_failed=request.retry_failed)
    session.expire_all()
    return await _lookup_state(session, auto_match=store.current.library.auto_match)


@router.get("/gaps")
async def gaps(
    session: SessionDep,
    language: Language | None = None,
    complete: Annotated[bool, Query(description="Also series without missing volumes")] = False,
) -> list[SeriesGapsOut]:
    """Series with at least one owned volume, sorted by author and name.

    By default only series with missing volumes or unknown volume numbers.
    """
    result = []
    for entry in await series_gaps(session):
        if language is not None and entry.language != language.value:
            continue
        if not complete and not entry.missing and not entry.unknown_positions:
            continue
        result.append(_gaps_out(entry))
    return result


@router.post(
    "/items/{item_id}/link",
    responses={status.HTTP_502_BAD_GATEWAY: {"description": "Audible failed"}},
)
async def link_item(
    item_id: int,
    body: LinkRequest,
    session: SessionDep,
    metadata: MetadataDep,
    user: CurrentUserDep,
    store: SettingsStoreDep,
) -> LinkResult:
    """Say which book a folder of the library holds. Also corrects a wrong link."""
    item = await session.get(LibraryItem, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Ordner {item_id} gibt es nicht")
    if body.edition_asin is not None:
        try:
            found = await metadata.get_edition(body.edition_asin.upper())
        except IntegrationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
        if found is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"Audible kennt {body.edition_asin} nicht"
            )
        try:
            edition = await add_edition(session, found)
        except CatalogError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
        book_id: int = edition.book_id
        edition_id: int | None = edition.id
    else:
        book = await session.get(Book, body.book_id)
        if book is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {body.book_id} gibt es nicht")
        book_id, edition_id = book.id, body.edition_id
        if edition_id is not None:
            chosen = await session.get(Edition, edition_id)
            if chosen is None or chosen.book_id != book.id:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "Die Ausgabe gehört nicht zu diesem Buch",
                )
    fulfilled = await link_by_hand(session, item, book_id, edition_id, by=user.name)
    # The book is known now: where it belongs may have changed (UP-24).
    await check_library(session, store.current.library, now=utcnow())
    await session.commit()
    return LinkResult(
        id=item.id,
        path=item.path,
        book_id=book_id,
        edition_id=edition_id,
        wishes_fulfilled=fulfilled,
    )
