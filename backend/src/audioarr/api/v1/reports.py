"""Problem reports (AP-174): report, talk, resolve, search again.

Rights (AP-180): ``report_issues`` reports a problem with a book; everyone sees and answers
their own reports. ``manage_issues`` sees all of them, answers as the team and searches again.
Admins may everything.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.strategy_options import _AbstractLoad

from audioarr.api.deps import CurrentUserDep, PipelineDep, SessionDep, SettingsStoreDep
from audioarr.api.roles import allow, for_users
from audioarr.api.v1.schemas import BookSummary
from audioarr.api.v1.views import book_load_options, book_summary
from audioarr.core.auth import Principal
from audioarr.core.library.links import book_links
from audioarr.core.library.unlocks import locked_books
from audioarr.core.permissions import Permission
from audioarr.core.reports import (
    ReportError,
    add_message,
    create_report,
    reopen_report,
    resolve_report,
    search_again,
)
from audioarr.core.settings import SettingsStore
from audioarr.core.users import can_request
from audioarr.db.models import (
    Book,
    ProblemReport,
    ReportReason,
    ReportStatus,
    Wish,
)

router = APIRouter()

Text = Annotated[str, Field(max_length=4000)]


class ReportIn(BaseModel):
    book_id: int
    wish_id: int | None = None
    """The request the report is made from, if any."""
    reason: ReportReason
    text: Text = ""


class MessageIn(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=4000)]


class ResolveIn(BaseModel):
    text: Text = ""
    """Optional last message."""


class MessageOut(BaseModel):
    id: int
    author: str
    from_admin: bool
    text: str
    created_at: datetime


class ReportOut(BaseModel):
    id: int
    book_id: int | None
    title: str
    book: BookSummary | None
    wish_id: int | None
    reason: ReportReason
    text: str
    status: ReportStatus
    reported_by: str
    resolved_by: str | None
    resolved_at: datetime | None
    replacement_wish_id: int | None
    library_url: str | None
    """The book in Audiobookshelf (AP-191)."""
    message_count: int
    created_at: datetime
    updated_at: datetime
    messages: list[MessageOut] | None = None
    """Only in the answer for one report."""


class ReportCounts(BaseModel):
    open: int
    resolved: int


def _options() -> list[_AbstractLoad]:
    return [selectinload(ProblemReport.messages)]


async def _outs(
    session: AsyncSession,
    store: SettingsStore,
    reports: list[ProblemReport],
    user: Principal,
    *,
    with_messages: bool = False,
) -> list[ReportOut]:
    book_ids = {report.book_id for report in reports if report.book_id is not None}
    books = {
        book.id: book
        for book in await session.scalars(
            select(Book).where(Book.id.in_(book_ids)).options(*book_load_options())
        )
    }
    links = await book_links(session, store.current.audiobookshelf, book_ids)
    # No link to a book the own account in Audiobookshelf does not show.
    for book_id in await locked_books(
        session, user.name, set(links), lock=can_request(store.current)
    ):
        links.pop(book_id, None)
    return [
        ReportOut(
            id=report.id,
            book_id=report.book_id,
            title=report.title,
            book=book_summary(books[report.book_id]) if report.book_id in books else None,
            wish_id=report.wish_id,
            reason=report.reason,
            text=report.text,
            status=report.status,
            reported_by=report.reported_by,
            resolved_by=report.resolved_by,
            resolved_at=report.resolved_at,
            replacement_wish_id=report.replacement_wish_id,
            library_url=links.get(report.book_id) if report.book_id is not None else None,
            message_count=len(report.messages),
            created_at=report.created_at,
            updated_at=report.updated_at,
            messages=(
                [
                    MessageOut(
                        id=message.id,
                        author=message.author,
                        from_admin=message.from_admin,
                        text=message.text,
                        created_at=message.created_at,
                    )
                    for message in report.messages
                ]
                if with_messages
                else None
            ),
        )
        for report in reports
    ]


def _manages(user: Principal) -> bool:
    """Handles the reports of everyone (``manage_issues``; admins too)."""
    return user.can(Permission.MANAGE_ISSUES)


async def _load(session: AsyncSession, report_id: int, user: Principal) -> ProblemReport:
    """The report; without ``manage_issues`` only the own ones (others answer 404)."""
    report = await session.scalar(
        select(ProblemReport)
        .where(ProblemReport.id == report_id)
        .options(*_options())
        .execution_options(populate_existing=True)
    )
    if report is None or not (_manages(user) or report.reported_by == user.name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Meldung {report_id} gibt es nicht")
    return report


async def _one(
    session: AsyncSession, store: SettingsStore, report_id: int, user: Principal
) -> ReportOut:
    report = await _load(session, report_id, user)
    return (await _outs(session, store, [report], user, with_messages=True))[0]


@router.post("", status_code=status.HTTP_201_CREATED)
@allow(Permission.REPORT_ISSUES)
async def report_problem(
    body: ReportIn, session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> ReportOut:
    book = await session.get(Book, body.book_id)
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {body.book_id} gibt es nicht")
    wish = await session.get(Wish, body.wish_id) if body.wish_id is not None else None
    if wish is not None and not (_manages(user) or wish.requested_by == user.name):
        wish = None
    report = await create_report(
        session, book, reason=body.reason, text=body.text, by=user.name, wish=wish
    )
    await session.commit()
    return await _one(session, store, report.id, user)


@router.get("")
@for_users
async def list_reports(
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    status_filter: Annotated[ReportStatus | None, Query(alias="status")] = None,
    book_id: int | None = None,
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ReportOut]:
    """Newest change first. Without ``manage_issues`` only the own ones."""
    query = select(ProblemReport).options(*_options())
    if not _manages(user) or mine:
        query = query.where(ProblemReport.reported_by == user.name)
    if status_filter is not None:
        query = query.where(ProblemReport.status == status_filter)
    if book_id is not None:
        query = query.where(ProblemReport.book_id == book_id)
    query = query.order_by(ProblemReport.updated_at.desc(), ProblemReport.id.desc()).limit(limit)
    return await _outs(session, store, list(await session.scalars(query)), user)


@router.get("/counts")
@for_users
async def count_reports(session: SessionDep, user: CurrentUserDep) -> ReportCounts:
    """Open and resolved reports (with ``manage_issues`` all, else the own ones)."""
    query = select(ProblemReport.status, func.count()).group_by(ProblemReport.status)
    if not _manages(user):
        query = query.where(ProblemReport.reported_by == user.name)
    counts = {row[0]: row[1] for row in (await session.execute(query)).all()}
    return ReportCounts(
        open=counts.get(ReportStatus.OPEN, 0), resolved=counts.get(ReportStatus.RESOLVED, 0)
    )


@router.get("/{report_id}")
@for_users
async def get_report(
    report_id: int, session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> ReportOut:
    return await _one(session, store, report_id, user)


@router.post("/{report_id}/messages", status_code=status.HTTP_201_CREATED)
@for_users
async def answer_report(
    report_id: int,
    body: MessageIn,
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> ReportOut:
    report = await _load(session, report_id, user)
    await add_message(session, report, by=user.name, text=body.text, from_admin=_manages(user))
    await session.commit()
    return await _one(session, store, report_id, user)


@router.post("/{report_id}/resolve")
@for_users
async def resolve(
    report_id: int,
    body: ResolveIn,
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> ReportOut:
    """The reporter and whoever handles reports mark a report as done."""
    report = await _load(session, report_id, user)
    await resolve_report(session, report, by=user.name, text=body.text)
    await session.commit()
    return await _one(session, store, report_id, user)


@router.post("/{report_id}/reopen")
@for_users
async def reopen(
    report_id: int, session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> ReportOut:
    report = await _load(session, report_id, user)
    await reopen_report(session, report, by=user.name)
    await session.commit()
    return await _one(session, store, report_id, user)


@router.post(
    "/{report_id}/search-again",
    responses={status.HTTP_409_CONFLICT: {"description": "not possible"}},
)
@allow(Permission.MANAGE_ISSUES)
async def search_report_again(
    report_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    pipeline: PipelineDep,
    user: CurrentUserDep,
) -> ReportOut:
    """``manage_issues``: block the reported release and search a replacement for the folder."""
    report = await _load(session, report_id, user)
    try:
        wish = await search_again(session, report, by=user.name)
    except ReportError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    await pipeline.enqueue_search([wish.id], session=session)
    await session.commit()
    return await _one(session, store, report_id, user)
