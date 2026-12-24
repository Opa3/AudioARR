"""Which requests the agent follows.

A request made through the agent, or one it was asked about again, gets the history event
``hermes.follow``. That event is the whole memory: no column, no table. Reports go out for a
followed request and for the volumes of a followed series request. E-book requests are followed
the same way (``follow_ebook``).
"""

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.history import record
from audioarr.core.settings import HermesSettings
from audioarr.db.models import EbookRequest, HistoryEvent, Wish

FOLLOW_EVENT = "hermes.follow"
DEFAULT_LOGIN = "hermes"
"""Requests of the agent count for this login while the settings name no person."""


def login_of(settings: HermesSettings) -> str:
    """The login the requests of the agent count for."""
    return settings.user or DEFAULT_LOGIN


def answering_login(settings: HermesSettings) -> str | None:
    """The login the agent answers questions for (``core/questions.py``): while it serves its
    tools and hears reports, else ``None``."""
    return login_of(settings) if settings.enabled and settings.webhook_enabled else None


def root_id(wish: Wish) -> int:
    """The request a wish belongs to: the series request for a volume, else the wish."""
    return wish.parent_id if wish.parent_id is not None else wish.id


async def followed_ids(session: AsyncSession, wish_ids: Iterable[int]) -> set[int]:
    """Those of ``wish_ids`` the agent follows."""
    ids = list(set(wish_ids))
    if not ids:
        return set()
    found = await session.scalars(
        select(HistoryEvent.wish_id)
        .where(HistoryEvent.event_type == FOLLOW_EVENT, HistoryEvent.wish_id.in_(ids))
        .distinct()
    )
    return {wish_id for wish_id in found if wish_id is not None}


async def is_followed(session: AsyncSession, wish: Wish) -> bool:
    """Whether the agent follows ``wish`` or, for a volume, its series request."""
    return bool(await followed_ids(session, [root_id(wish)]))


async def follow(session: AsyncSession, wish: Wish, *, by: str, created: bool) -> bool:
    """Let the agent follow ``wish`` from now on. Returns ``False`` if it already did.

    ``created``: the request was made through the agent just now; otherwise someone asked the
    agent for something that was requested before. Does not commit.
    """
    target = root_id(wish)
    if await followed_ids(session, [target]):
        return False
    record(
        session,
        FOLLOW_EVENT,
        "Über den Chat-Agenten angefragt"
        if created
        else "Der Chat-Agent meldet, was aus der Anfrage wird",
        actor=f"user:{by}",
        wish_id=target,
        book_id=wish.book_id if wish.parent_id is None else None,
        series_id=wish.series_id if wish.parent_id is None else None,
        data={"created": created},
    )
    return True


async def followed_ebooks(session: AsyncSession, request_ids: Iterable[int]) -> set[int]:
    """Those e-book requests the agent follows. They are no wishes: the event names them in
    ``data.ebook_request_id``, like every event about an e-book (``core/ebooks/people.py``)."""
    ids = list(set(request_ids))
    if not ids:
        return set()
    number = HistoryEvent.data["ebook_request_id"].as_integer()
    found = await session.scalars(
        select(number).where(HistoryEvent.event_type == FOLLOW_EVENT, number.in_(ids)).distinct()
    )
    return {request_id for request_id in found if request_id is not None}


async def follow_ebook(
    session: AsyncSession, request: EbookRequest, *, by: str, created: bool
) -> bool:
    """``follow`` for an e-book request."""
    if await followed_ebooks(session, [request.id]):
        return False
    record(
        session,
        FOLLOW_EVENT,
        "E-Book über den Chat-Agenten angefragt"
        if created
        else "Der Chat-Agent meldet, was aus der E-Book-Anfrage wird",
        actor=f"user:{by}",
        data={"created": created, "ebook_request_id": request.id, "title": request.title},
    )
    return True
