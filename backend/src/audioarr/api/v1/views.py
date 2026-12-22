"""Turn ORM rows into the output models. Relationships must be loaded by the query."""

from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import LoaderOption
from sqlalchemy.orm.strategy_options import _AbstractLoad

from audioarr.api.v1.schemas import (
    AuthorRef,
    BookRef,
    BookSummary,
    EditionOut,
    QuestionOut,
    ReplacedItem,
    RequestProgressOut,
    SeriesRefOut,
    WishFallbackOut,
    WishOut,
)
from audioarr.core.catalog import page_asin, rank_editions
from audioarr.core.notifications.messages import wish_title
from audioarr.core.progress import RequestProgress
from audioarr.core.question_state import still_open
from audioarr.core.questions import (
    asked_by_kind,
    can_change,
    change_refusal,
    state_of,
    undo_until,
)
from audioarr.core.upgrades import item_quality
from audioarr.core.wishes import next_actions
from audioarr.db.models import (
    Book,
    BookAuthor,
    Edition,
    FallbackState,
    LibraryItem,
    QuestionState,
    SeriesBook,
    Wish,
    WishQuestion,
    WishStatus,
)


def book_load_options() -> list[_AbstractLoad]:
    """Loader options a ``Book`` query needs for ``book_summary``."""
    return [
        selectinload(Book.author_links).selectinload(BookAuthor.author),
        selectinload(Book.series_links).selectinload(SeriesBook.series),
        selectinload(Book.editions),
    ]


def wish_load_options() -> list[LoaderOption]:
    book_options = [
        selectinload(Book.author_links).selectinload(BookAuthor.author),
        selectinload(Book.series_links).selectinload(SeriesBook.series),
        selectinload(Book.editions),
    ]
    return [
        selectinload(Wish.book).options(*book_options),
        selectinload(Wish.series),
        selectinload(Wish.replaces_item).selectinload(LibraryItem.edition),
        selectinload(Wish.fallback_book),
        selectinload(Wish.preferred_book),
        selectinload(Wish.children).selectinload(Wish.book).options(*book_options),
        selectinload(Wish.children).selectinload(Wish.fallback_book),
        selectinload(Wish.children).selectinload(Wish.preferred_book),
        selectinload(Wish.children).selectinload(Wish.series),
        selectinload(Wish.children).selectinload(Wish.children),
    ]


def book_summary(book: Book, *, pinned: Edition | None = None) -> BookSummary:
    """``pinned``: the edition a wish asks for, which gives ``asin``."""
    links = sorted(book.series_links, key=lambda link: not link.is_primary)
    best = rank_editions(book.editions)
    return BookSummary(
        id=book.id,
        title=book.title,
        subtitle=book.subtitle,
        language=book.language,
        authors=[AuthorRef(id=link.author.id, name=link.author.name) for link in book.author_links],
        series=[
            SeriesRefOut(
                id=link.series.id,
                name=link.series.name,
                language=link.series.language,
                position=link.position,
                is_primary=link.is_primary,
            )
            for link in links
        ],
        cover_url=next((edition.cover_url for edition in best if edition.cover_url), None),
        asin=page_asin(book.editions, pinned),
    )


def pinned_edition(wish: Wish) -> Edition | None:
    """The edition the wish asks for, among the loaded editions of its book: the ``pinned``
    of ``book_summary`` for the book of a wish."""
    if wish.edition_id is None or wish.book is None:
        return None
    return next((edition for edition in wish.book.editions if edition.id == wish.edition_id), None)


_USER_MESSAGES = frozenset({WishStatus.AWAITING_APPROVAL, WishStatus.REJECTED})
"""Statuses whose message portal users see: it carries no release names, but the reason of a
rejection."""


def wish_out(
    wish: Wish,
    *,
    with_volumes: bool = True,
    admin: bool = True,
    viewer: str | None = None,
    progress: Mapping[int, RequestProgress] | None = None,
    notify: Mapping[int, bool] | None = None,
    questions: Mapping[int, QuestionOut] | None = None,
) -> WishOut:
    """``admin`` false: the actions a portal user has (withdraw the own wish while nothing is
    downloaded; ``viewer`` is their login), and a status message only in ``_USER_MESSAGES``.
    ``progress`` from ``core.progress.request_progress``, ``notify`` from
    ``core.notifications.personal.notify_flags``, ``questions`` from ``wish_questions``, all
    by wish id."""
    volumes: Sequence[Wish] = []
    if with_volumes and wish.series_id is not None:
        volumes = sorted(wish.children, key=_reading_order(wish.series_id))
    own_progress = progress.get(wish.id) if progress is not None else None
    return WishOut(
        id=wish.id,
        status=wish.status,
        status_message=wish.status_message if admin or wish.status in _USER_MESSAGES else None,
        language=wish.language,
        book=(
            book_summary(wish.book, pinned=pinned_edition(wish)) if wish.book is not None else None
        ),
        series=(
            SeriesRefOut(id=wish.series.id, name=wish.series.name, language=wish.series.language)
            if wish.series is not None
            else None
        ),
        edition_id=wish.edition_id,
        parent_id=wish.parent_id,
        quality_profile_id=wish.quality_profile_id,
        requested_by=wish.requested_by,
        last_searched_at=wish.last_searched_at,
        fulfilled_at=wish.fulfilled_at,
        created_at=wish.created_at,
        updated_at=wish.updated_at,
        actions=list(next_actions(wish, admin=admin, viewer=viewer)),
        volumes=[
            wish_out(
                child,
                with_volumes=False,
                admin=admin,
                viewer=viewer,
                progress=progress,
                questions=questions,
            )
            for child in volumes
        ],
        replaces=_replaced(wish),
        progress=(
            RequestProgressOut.model_validate(own_progress) if own_progress is not None else None
        ),
        notify_me=notify.get(wish.id) if notify is not None else None,
        fallback=_fallback(wish) if admin else None,
        preferred_book=(
            BookRef.model_validate(wish.preferred_book) if wish.preferred_book is not None else None
        ),
        note=wish.note,
        wanted_version=wish.wanted_version,
        wanted_narrator=wish.wanted_narrator,
        fallback_language=wish.fallback_choice,
        question=questions.get(wish.id) if questions is not None else None,
    )


def question_output_options() -> list[Any]:
    """Loader options a ``WishQuestion`` query needs for ``question_out``."""
    return [
        selectinload(WishQuestion.wish).options(*cast(list[_AbstractLoad], wish_load_options())),
        selectinload(WishQuestion.wish).selectinload(Wish.parent),
        selectinload(WishQuestion.offer_book).options(*book_load_options()),
        selectinload(WishQuestion.offer_edition),
    ]


async def question_out(
    session: AsyncSession, question: WishQuestion, *, manager: bool, today: date
) -> QuestionOut:
    """Output of a question; ``question.wish`` with its book and ``offer_*`` must be loaded.
    ``manager``: the caller manages requests and sees which admin asked."""
    wish = question.wish
    offer = question.offer_book
    changeable = (
        question.state is QuestionState.ANSWERED and await change_refusal(session, question) is None
    )
    return QuestionOut(
        id=question.id,
        wish_id=wish.id,
        request_id=wish.parent_id or wish.id,
        reason=question.reason,
        state=state_of(question, wish, today=today),
        asked_by="admin" if asked_by_kind(question) == "admin" else "audioarr",
        asked_by_login=question.asked_by if manager else None,
        text=question.text,
        params=dict(question.params or {}),
        title=wish_title(wish),
        book=(
            book_summary(wish.book, pinned=pinned_edition(wish)) if wish.book is not None else None
        ),
        offer=book_summary(offer) if offer is not None else None,
        offer_edition=(
            EditionOut.model_validate(question.offer_edition)
            if question.offer_edition is not None
            else None
        ),
        answer=question.answer,
        answer_text=question.answer_text,
        asked_at=question.asked_at,
        answered_at=question.answered_at,
        reminded=question.reminder_sent_at is not None,
        undo_until=undo_until(question),
        can_change=changeable,
    )


async def wish_questions(
    session: AsyncSession, wishes: Sequence[Wish], *, manager: bool, today: date
) -> dict[int, QuestionOut]:
    """``WishOut.question`` of ``wishes`` and their loaded volumes, by wish id: the open
    question that still has its reason, else the latest answered one while its answer can be
    changed (also while a search runs, so that it does not come and go with each search). The
    wishes must be loaded with ``wish_load_options``."""
    by_id = {wish.id: wish for wish in wishes}
    for wish in wishes:
        if wish.series_id is not None:
            by_id.update((child.id, child) for child in wish.children)
    if not by_id:
        return {}
    rows = await session.scalars(
        select(WishQuestion)
        .where(
            WishQuestion.wish_id.in_(list(by_id)),
            WishQuestion.state.in_((QuestionState.OPEN, QuestionState.ANSWERED)),
        )
        .options(
            selectinload(WishQuestion.wish),
            selectinload(WishQuestion.offer_book).options(*book_load_options()),
            selectinload(WishQuestion.offer_edition),
        )
        .order_by(WishQuestion.id.desc())
    )
    asking: dict[int, WishQuestion] = {}
    answered: dict[int, WishQuestion] = {}
    for question in rows:
        wish = by_id[question.wish_id]
        if question.state is QuestionState.OPEN:
            if question.wish_id not in asking and still_open(question, wish, today=today):
                asking[question.wish_id] = question
        elif question.wish_id not in answered:
            answered[question.wish_id] = question  # the latest answer
    shown = dict(answered) | asking
    found: dict[int, QuestionOut] = {}
    for wish_id, question in shown.items():
        wish = by_id[wish_id]
        if question.state is QuestionState.ANSWERED and not (
            wish.status is WishStatus.SEARCHING or can_change(question, wish)
        ):
            continue
        found[wish_id] = await question_out(session, question, manager=manager, today=today)
    return found


_OFFERED_FALLBACK = frozenset({FallbackState.SUGGESTED, FallbackState.READY})


def _fallback(wish: Wish) -> WishFallbackOut | None:
    state, book = wish.fallback_state, wish.fallback_book
    if state not in _OFFERED_FALLBACK or book is None or wish.preferred_book_id is not None:
        return None
    return WishFallbackOut(state=state, book=BookRef.model_validate(book))


def _replaced(wish: Wish) -> ReplacedItem | None:
    # Volumes of a series wish are never upgrades: their item is not loaded and not needed.
    if wish.replaces_item_id is None or wish.replaces_item is None:
        return None
    item = wish.replaces_item
    return ReplacedItem(
        library_item_id=item.id,
        path=item.path,
        quality=item_quality(item, item.edition).describe(),
    )


def _reading_order(series_id: int) -> Callable[[Wish], tuple[bool, float, int]]:
    def key(child: Wish) -> tuple[bool, float, int]:
        links = child.book.series_links if child.book is not None else []
        link = next((link for link in links if link.series_id == series_id), None)
        position = link.position_sort if link is not None else None
        return (position is None, position or 0.0, child.id)

    return key
