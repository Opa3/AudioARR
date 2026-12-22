"""When a question of a request is still open, and how many wait (``core/questions.py``).

Apart from ``core/questions.py``, which reaches the watchlist and the notifications: the
weekly summary (``core/notifications/summary.py``) counts with these too.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.db.models import (
    FallbackState,
    QuestionReason,
    QuestionState,
    User,
    Wish,
    WishQuestion,
    WishStatus,
    WishVersion,
)

ADMIN_REASONS = frozenset(
    {
        QuestionReason.AUDIO_DRAMA_ONLY,
        QuestionReason.OTHER_NARRATOR,
        QuestionReason.COLLECTION_ONLY,
        QuestionReason.OWN_QUESTION,
        QuestionReason.NOT_POSSIBLE,
    }
)
"""What an admin asks instead of rejecting, while the wish waits for approval."""

AUTOMATIC_REASONS = frozenset(QuestionReason) - ADMIN_REASONS
"""What AudioARR asks by itself while it looks for the book."""

SEARCHING_STATUSES = frozenset({WishStatus.PENDING, WishStatus.SEARCHING, WishStatus.NOT_FOUND})
"""A wish AudioARR still looks for, nothing downloaded yet."""


def still_open(question: WishQuestion, wish: Wish, *, today: date) -> bool:
    """``True`` while an open question still has its reason. ``wish`` is the wish asked about."""
    if question.state is not QuestionState.OPEN:
        return False
    reason = question.reason
    if reason is QuestionReason.NOT_POSSIBLE:
        return wish.status is WishStatus.REJECTED
    if reason in ADMIN_REASONS:
        return wish.status is WishStatus.AWAITING_APPROVAL
    if wish.status not in SEARCHING_STATUSES:
        return False
    if reason is QuestionReason.ABRIDGED_ONLY:
        return wish.wanted_version not in (WishVersion.ANY, WishVersion.ABRIDGED)
    if reason is QuestionReason.OTHER_LANGUAGE:
        return (
            wish.fallback_state is FallbackState.SUGGESTED
            and wish.fallback_book_id is not None
            and wish.fallback_book_id == question.offer_book_id
        )
    if reason is QuestionReason.NOT_RELEASED:
        released = date_param(question, "release_date")
        return released is not None and released > today
    if reason is QuestionReason.IN_LIBRARY:
        return question.offer_book_id is not None
    return True


def date_param(question: WishQuestion, name: str) -> date | None:
    return iso_date((question.params or {}).get(name))


def iso_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


async def answerers(session: AsyncSession, *, agent: str | None) -> set[str]:
    """The logins AudioARR asks by itself, and whose questions count as waiting: everyone who
    logged in once and sees the question in the request app, and ``agent``, the login the chat
    agent answers for (``hermes.follow.answering_login``). Nobody else could answer, for
    example requests made with the API key."""
    logins = set(await session.scalars(select(User.login)))
    if agent:
        logins.add(agent)
    return logins


def mine(login: str) -> Any:
    """Questions of wishes ``login`` asked for, also about the volumes of their series."""
    parent = select(Wish.id).where(Wish.requested_by == login)
    return WishQuestion.wish_id.in_(
        select(Wish.id).where(or_(Wish.requested_by == login, Wish.parent_id.in_(parent)))
    )


@dataclass(frozen=True, slots=True)
class AdminCounts:
    """For the navigation of the admin area."""

    asked: int
    """Requests (books and series, a series once) with a question that waits for the person
    who asked, without "Geht gerade nicht"."""
    answered: int
    """Requests waiting for approval whose question in own words the person answered: an
    admin decides now."""
    to_decide: int
    """Requests waiting for approval that wait for an admin, not for an answer of the person:
    the number next to "Wünsche" in the navigation."""


async def asked_requests(
    session: AsyncSession, *, today: date, login: str | None = None, agent: str | None = None
) -> set[int]:
    """Requests (top wishes) with a question that waits for an answer, without "Geht gerade
    nicht". ``login``: only the requests of this person. Without it only questions someone
    can still answer (``answerers``, ``agent`` as there): one the chat agent can no longer
    answer, for example, waits for nobody."""
    query = (
        select(WishQuestion)
        .where(
            WishQuestion.state == QuestionState.OPEN,
            WishQuestion.reason != QuestionReason.NOT_POSSIBLE,
        )
        .options(selectinload(WishQuestion.wish))
    )
    if login is not None:
        query = query.where(mine(login))
    waiting = [
        question
        for question in await session.scalars(query)
        if still_open(question, question.wish, today=today)
    ]
    if login is None and waiting:
        people = await answerers(session, agent=agent)
        waiting = [question for question in waiting if question.wish.requested_by in people]
    return {question.wish.parent_id or question.wish.id for question in waiting}


async def admin_counts(
    session: AsyncSession, *, today: date, agent: str | None = None
) -> AdminCounts:
    """``agent``: the login the chat agent answers for (``asked_requests``)."""
    asked = await asked_requests(session, today=today, agent=agent)
    answered = set(
        await session.scalars(
            select(WishQuestion.wish_id)
            .join(Wish, Wish.id == WishQuestion.wish_id)
            .where(
                WishQuestion.state == QuestionState.ANSWERED,
                WishQuestion.reason == QuestionReason.OWN_QUESTION,
                Wish.status == WishStatus.AWAITING_APPROVAL,
            )
        )
    )
    awaiting = set(
        await session.scalars(
            select(Wish.id).where(
                Wish.parent_id.is_(None), Wish.status == WishStatus.AWAITING_APPROVAL
            )
        )
    )
    return AdminCounts(
        asked=len(asked), answered=len(answered - asked), to_decide=len(awaiting - asked)
    )
