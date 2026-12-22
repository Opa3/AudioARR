"""The recap "Seit deinem letzten Besuch" of the request app (``core/recap.py``).

``GET /me/recap`` says what happened to the own requests since the person last looked,
``POST /me/recap/seen`` moves that point on, and ``POST /me/recap/offers/{book_id}/dismiss``
turns a new volume down ("Nein, danke"). Only for people who log in.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.api.deps import CurrentUserDep, SessionDep, SettingsStoreDep
from audioarr.api.roles import for_users
from audioarr.api.v1.catalog import mark_asking
from audioarr.api.v1.personal import own_user
from audioarr.api.v1.schemas import (
    BookSummary,
    QuestionOut,
    RequestProgressOut,
    SeriesRefOut,
    WishRef,
)
from audioarr.api.v1.views import (
    book_load_options,
    book_summary,
    pinned_edition,
    question_out,
    question_output_options,
    wish_load_options,
)
from audioarr.core.ai.recommendations import dismiss_book
from audioarr.core.catalog import page_asin
from audioarr.core.notifications.messages import wish_title
from audioarr.core.permissions import Permission
from audioarr.core.recap import Recap, RecapEntry, RecapKind, build_recap, mark_seen, recap_since
from audioarr.core.recap import step_of as recap_step
from audioarr.db.base import utcnow
from audioarr.db.models import Book, Edition, Series, Wish, WishQuestion, WishStatus

router = APIRouter()

_REFUSAL = "Den Rückblick gibt es nur für angemeldete Personen"


class RecapOfferOut(BaseModel):
    series: SeriesRefOut
    position: str | None
    requested: str
    """What the person requested from the series, a book title or the series name: "Du hast
    „…“ angefragt. Möchtest du auch Band …?"."""


class RecapItemOut(BaseModel):
    key: str
    """Stable while the item means the same thing: for "seen" in the app."""
    kind: RecapKind
    occurred_at: datetime
    """The newest event behind the item; for a question when it was asked, for an offer the
    release day."""
    title: str
    """Book title or series name."""
    wish: WishRef | None
    """The request; for a series its series wish. ``None`` for an offer. ``mine`` false: a
    request of someone else the person follows."""
    book: BookSummary | None
    """The book to show: the volume that arrived or moved, the book offered."""
    series: SeriesRefOut | None
    """For a series request and for an offer."""
    progress: RequestProgressOut | None
    step: int | None
    """1 Du fragst an, 2 Ein Admin gibt frei, 3 AudioARR besorgt es, 4 Du hörst es."""
    question: QuestionOut | None
    offer: RecapOfferOut | None


class RecapOut(BaseModel):
    since: datetime
    """The last visit (at most 30 days back)."""
    until: datetime
    """Now; sent back to ``/me/recap/seen`` once the person saw the items."""
    items: list[RecapItemOut]
    """Empty: nothing new, the app shows no circles."""


class SeenIn(BaseModel):
    until: datetime


@router.get("/me/recap")
@for_users
async def get_recap(session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep) -> RecapOut:
    """What happened to the own requests since the last visit: ready, questions, progress,
    nothing found yet, new volumes; one item per request, at most 20."""
    person = await own_user(session, user, refusal=_REFUSAL)
    now = utcnow()
    since = recap_since(person, now=now)
    recap = await build_recap(session, person, settings=store.current, since=since, now=now)
    items = await _items(session, recap, manager=user.can(Permission.MANAGE_REQUESTS), now=now)
    return RecapOut(since=since, until=now, items=items)


@router.post("/me/recap/seen", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def recap_seen(body: SeenIn, session: SessionDep, user: CurrentUserDep) -> Response:
    """The person saw the recap up to ``until`` (from ``GET /me/recap``): the next one starts
    there. Open questions come back all the same until they are answered."""
    person = await own_user(session, user, refusal=_REFUSAL)
    until = body.until if body.until.tzinfo else body.until.replace(tzinfo=UTC)
    mark_seen(person, until, now=utcnow())
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/recap/offers/{book_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def dismiss_offer(book_id: int, session: SessionDep, user: CurrentUserDep) -> Response:
    """ "Nein, danke" to a new volume: it is not offered again, and the AI row does not
    suggest it either (like "Nicht interessiert")."""
    person = await own_user(session, user, refusal=_REFUSAL)
    book = await session.scalar(
        select(Book).where(Book.id == book_id).options(*book_load_options())
    )
    asin = page_asin(book.editions) if book is not None else None
    if book is None or asin is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {book_id} gibt es nicht")
    authors = [link.author.name for link in book.author_links]
    await dismiss_book(session, person.id, asin=asin, title=book.title, authors=authors)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _items(
    session: AsyncSession, recap: Recap, *, manager: bool, now: datetime
) -> list[RecapItemOut]:
    entries = recap.entries
    requests = {
        wish.id: wish
        for wish in await session.scalars(
            select(Wish)
            .where(Wish.id.in_({entry.wish.id for entry in entries if entry.wish is not None}))
            .options(*wish_load_options())
        )
    }
    books = {
        book.id: book
        for book in await session.scalars(
            select(Book)
            .where(Book.id.in_({entry.book_id for entry in entries if entry.book_id}))
            .options(*book_load_options())
        )
    }
    questions = {
        question.id: question
        for question in await session.scalars(
            select(WishQuestion)
            .where(
                WishQuestion.id.in_(
                    {entry.question.id for entry in entries if entry.question is not None}
                )
            )
            .options(*question_output_options())
        )
    }
    items: list[RecapItemOut] = []
    for entry in entries:
        request = requests.get(entry.wish.id) if entry.wish is not None else None
        book = _shown_book(entry, request, books)
        found = recap.progress.get(request.id) if request is not None else None
        question = questions.get(entry.question.id) if entry.question is not None else None
        items.append(
            RecapItemOut(
                key=entry.key,
                kind=entry.kind,
                occurred_at=entry.occurred_at,
                title=_title(entry, request, book),
                wish=(
                    WishRef(id=request.id, status=request.status, mine=entry.mine)
                    if request is not None
                    else None
                ),
                book=(
                    book_summary(book, pinned=_pinned(request, book)) if book is not None else None
                ),
                series=_series(entry, request),
                progress=RequestProgressOut.model_validate(found) if found is not None else None,
                step=recap_step(found),
                question=(
                    await question_out(session, question, manager=manager, today=now.date())
                    if question is not None
                    else None
                ),
                offer=(
                    RecapOfferOut(
                        series=_series_ref(entry.offer.series),
                        position=entry.offer.position,
                        requested=entry.offer.requested,
                    )
                    if entry.offer is not None
                    else None
                ),
            )
        )
    await mark_asking(session, (item.wish for item in items))
    return items


_ON_THE_WAY = frozenset({WishStatus.DOWNLOADING, WishStatus.IMPORTING, WishStatus.CONVERTING})


def _shown_book(entry: RecapEntry, request: Wish | None, books: dict[int, Book]) -> Book | None:
    """The book of the entry; for a series request without one the first volume that fits the
    entry (on its way for progress, else not found yet), else the first volume."""
    if entry.book_id is not None and entry.book_id in books:
        return books[entry.book_id]
    if request is None:
        return None
    if request.book is not None:
        return request.book
    volumes = sorted(request.children, key=lambda child: child.id)
    fitting = _ON_THE_WAY if entry.kind is RecapKind.PROGRESS else {WishStatus.NOT_FOUND}
    first = [child for child in volumes if child.status in fitting]
    return next((child.book for child in (*first, *volumes) if child.book is not None), None)


def _pinned(request: Wish | None, book: Book) -> Edition | None:
    if request is None:
        return None
    wish = request if request.book_id == book.id else None
    if wish is None:
        wish = next((child for child in request.children if child.book_id == book.id), None)
    return pinned_edition(wish) if wish is not None else None


def _title(entry: RecapEntry, request: Wish | None, book: Book | None) -> str:
    if request is not None:
        return wish_title(request)
    if book is not None:
        return book.title
    return ""


def _series(entry: RecapEntry, request: Wish | None) -> SeriesRefOut | None:
    if entry.offer is not None:
        return _series_ref(entry.offer.series)
    if request is not None and request.series is not None:
        return _series_ref(request.series)
    return None


def _series_ref(series: Series) -> SeriesRefOut:
    return SeriesRefOut(id=series.id, name=series.name, language=series.language)
