"""Check the library against the name templates (UP-24, AP-243).

``GET /library/review`` lists the stored result of the last check, ``POST /library/review/check``
checks again (database only, the folders were read by the last reading of the library), and
``POST /library/review/{id}/ignore`` leaves a book as it is. Nothing here changes the library.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from audioarr.api.deps import CurrentUserDep, SessionDep, SettingsStoreDep
from audioarr.core.library.layout import CheckStatus, LayoutCode
from audioarr.core.library.review import (
    NEW_FOR,
    ReviewSummary,
    check_library,
    is_new,
    summarize,
)
from audioarr.core.library.swipe import clear_approval, clear_ignored, set_ignored
from audioarr.db.base import utcnow
from audioarr.db.models import LibraryCheck, LibraryItem
from audioarr.db.text import fold

router = APIRouter()


class FindingOut(BaseModel):
    code: LayoutCode
    detail: str


class IdentityOut(BaseModel):
    source: Literal["catalog", "metadata", "audiobookshelf"]
    title: str
    authors: list[str]
    series: str | None
    position: str | None
    language: str | None
    asin: str | None
    sure: bool


class ReviewItem(BaseModel):
    library_item_id: int
    path: str
    expected_path: str | None
    status: CheckStatus
    sure: bool
    findings: list[FindingOut]
    identity: IdentityOut | None
    book_id: int | None
    managed: bool
    new: bool
    """Found in the last seven days and not created by AudioARR, e.g. added by hand."""
    abs_item_id: str | None
    ignored: bool
    ignored_by: str | None
    approved: bool
    """A person approved the move in the swipe mode; it waits for the run."""
    checked_at: datetime


class ReviewSummaryOut(BaseModel):
    checked: int
    ok: int
    misplaced: int
    sure: int
    review: int
    unidentified: int
    ignored: int
    new: int
    by_code: dict[str, int]
    checked_at: datetime | None


class ReviewPage(BaseModel):
    summary: ReviewSummaryOut
    items: list[ReviewItem]
    total: int


class IgnoreRequest(BaseModel):
    ignored: bool = True


def _summary_out(summary: ReviewSummary, checked_at: datetime | None) -> ReviewSummaryOut:
    return ReviewSummaryOut(**summary.as_dict(), checked_at=checked_at)


def item_out(row: LibraryCheck, item: LibraryItem, now: datetime) -> ReviewItem:
    identity: dict[str, Any] = row.identity or {}
    return ReviewItem(
        library_item_id=item.id,
        path=item.path,
        expected_path=row.expected_path,
        status=CheckStatus(row.status),
        sure=row.sure,
        findings=[
            FindingOut(code=LayoutCode(finding["code"]), detail=str(finding.get("detail") or ""))
            for finding in row.findings or []
            if finding.get("code") in LayoutCode
        ],
        identity=IdentityOut.model_validate(identity) if identity.get("source") else None,
        book_id=item.book_id,
        managed=item.managed,
        new=is_new(item, now),
        abs_item_id=item.abs_item_id,
        ignored=row.ignored,
        ignored_by=row.ignored_by,
        approved=row.approved,
        checked_at=row.checked_at,
    )


@router.get("")
async def list_review(
    session: SessionDep,
    state: Annotated[
        CheckStatus | Literal["problems", "ignored", "all"],
        Query(alias="status", description="problems: everything but ok, without ignored"),
    ] = "problems",
    code: LayoutCode | None = None,
    new: Annotated[bool, Query(description="Only folders found in the last seven days")] = False,
    sure: Annotated[bool | None, Query(description="Only (not) certain moves")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReviewPage:
    """The last check, by path. Run ``POST /check`` to check again."""
    now = utcnow()
    query = select(LibraryCheck, LibraryItem).join(
        LibraryItem, LibraryItem.id == LibraryCheck.library_item_id
    )
    if state == "problems":
        query = query.where(
            LibraryCheck.status != CheckStatus.OK.value, LibraryCheck.ignored.is_(False)
        )
    elif state == "ignored":
        query = query.where(LibraryCheck.ignored.is_(True))
    elif state != "all":
        query = query.where(LibraryCheck.status == state.value, LibraryCheck.ignored.is_(False))
    if sure is not None:
        query = query.where(LibraryCheck.sure.is_(sure))
    if new:
        query = query.where(LibraryItem.managed.is_(False), LibraryItem.created_at >= now - NEW_FOR)
    if q and q.strip():
        pattern = f"%{fold(q.strip())}%"
        query = query.where(
            or_(
                func.fold(LibraryItem.path).like(pattern),
                func.fold(LibraryCheck.expected_path).like(pattern),
            )
        )
    rows = [
        (row, item)
        for row, item in await session.execute(query.order_by(func.lower(LibraryItem.path)))
    ]
    if code is not None:
        # Findings are JSON; filtering them here keeps the query portable.
        rows = [
            (row, item)
            for row, item in rows
            if any(finding.get("code") == code.value for finding in row.findings or [])
        ]
    summary, checked_at = await summarize(session, now=now)
    return ReviewPage(
        summary=_summary_out(summary, checked_at),
        items=[item_out(row, item, now) for row, item in rows[offset : offset + limit]],
        total=len(rows),
    )


@router.post("/check")
async def check_now(session: SessionDep, store: SettingsStoreDep) -> ReviewSummaryOut:
    """Check every book folder again. Uses what the last reading of the library found."""
    now = utcnow()
    summary = await check_library(session, store.current.library, now=now)
    await session.commit()
    return _summary_out(summary, now)


@router.post("/{item_id}/ignore")
async def ignore(
    item_id: int, body: IgnoreRequest, session: SessionDep, user: CurrentUserDep
) -> ReviewItem:
    """Leave a book as it is (``ignored: true``) or show it again (``false``).

    A book left as it is shows up again when a later check proposes something else.
    """
    row = await session.get(LibraryCheck, item_id)
    item = await session.get(LibraryItem, item_id)
    if row is None or item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Ordner {item_id} wurde nicht geprüft")
    if body.ignored:
        clear_approval(row)
        set_ignored(row, user=user.name, now=utcnow())
    else:
        clear_ignored(row)
    await session.commit()
    return item_out(row, item, utcnow())
