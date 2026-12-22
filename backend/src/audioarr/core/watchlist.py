"""Watchlist with a wish on the release day, and following a series (AP-182).

- Anyone who may request puts books on their watchlist ("Merken"). A book that is announced
  when it is put there gets a wish in its person's name on its release day; their permissions
  decide whether it waits for approval, and it counts for their limits from then on.
- A book kept in mind only ("Für später merken", ``request_on_release`` false) gets no wish:
  the release day leaves it alone.
- A book that is out already just stays on the list until its person requests it.
- Following a series (permission ``request_series``) puts its volumes that come out from
  then on on the watchlist; the monitoring job fetches the volumes of followed series. A
  series wish can start it in the same step ("Neue Bände automatisch anfragen"). Omnibus
  editions ("1-3") and volumes that are in the library as another release stay off the list.
  Such a volume the person only kept in mind before is requested on its release day too, as
  long as they follow; after that it is kept in mind only again.
- On the release day the history gets ``watchlist.released`` with the logins in
  ``data.logins``, which sends the personal message (AP-192).

Admin monitoring of series and authors (AP-035) stays as it is.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import is_omnibus_position
from audioarr.core.history import record
from audioarr.core.library.unlocks import UnlockReason, unlock
from audioarr.core.notifications.personal import set_notify
from audioarr.core.permissions import Permission
from audioarr.core.settings import AppSettings
from audioarr.core.users import user_can
from audioarr.core.wishes import (
    AlreadyOwnedError,
    AlreadyWishedError,
    open_wish_for_book,
    owned_elsewhere,
    owned_item,
    wish_book,
)
from audioarr.db.models import Book, Series, SeriesBook, SeriesFollow, User, WatchlistItem, Wish

MAX_ITEMS = 500
MAX_FOLLOWS = 100


class WatchlistError(Exception):
    pass


class Outcome(StrEnum):
    REQUESTED = "requested"
    """A wish in the person's name."""
    WISHED = "wished"
    """Someone had wished it already; the person follows that wish."""
    OWNED = "owned"
    NOT_ALLOWED = "not_allowed"
    """The person may no longer request."""


class State(StrEnum):
    """Where a book on the watchlist stands, for the profile."""

    UPCOMING = "upcoming"
    """Announced, comes out later."""
    RELEASED = "released"
    """Out, not requested: the person can request it."""
    REQUESTED = "requested"
    """There is an open wish for it."""
    OWNED = "owned"
    """In the library."""


def awaits_release(item: WatchlistItem, today: date) -> bool:
    """``True`` while the book is announced and was announced when it was put on the list."""
    released = item.book.release_date
    return released is not None and released > today


async def add_book(
    session: AsyncSession,
    user: User,
    book: Book,
    *,
    series_id: int | None = None,
    request_on_release: bool = True,
) -> WatchlistItem:
    """Put ``book`` on the watchlist. Twice keeps the first entry. Flushes.

    ``request_on_release`` false: only kept in mind, the release day asks for nothing.
    """
    existing = await session.scalar(
        select(WatchlistItem).where(
            WatchlistItem.user_id == user.id, WatchlistItem.book_id == book.id
        )
    )
    if existing is not None:
        return existing
    count = await session.scalar(
        select(func.count(WatchlistItem.id)).where(WatchlistItem.user_id == user.id)
    )
    if (count or 0) >= MAX_ITEMS:
        raise WatchlistError(f"Höchstens {MAX_ITEMS} Bücher auf der Merkliste")
    item = WatchlistItem(
        user_id=user.id,
        book_id=book.id,
        series_id=series_id,
        request_on_release=request_on_release,
        book=book,
    )
    session.add(item)
    await session.flush()
    return item


async def remove_item(session: AsyncSession, user: User, item_id: int) -> bool:
    """Take a book off the list. ``False`` if it is not on this person's list."""
    result = await session.execute(
        delete(WatchlistItem).where(WatchlistItem.id == item_id, WatchlistItem.user_id == user.id)
    )
    return bool(getattr(result, "rowcount", 0))


async def find_follow(session: AsyncSession, user: User, series_id: int) -> SeriesFollow | None:
    """How ``user`` follows the series, ``None``: not at all."""
    return await session.scalar(
        select(SeriesFollow).where(
            SeriesFollow.user_id == user.id, SeriesFollow.series_id == series_id
        )
    )


async def follow_series(
    session: AsyncSession, user: User, series: Series, *, today: date
) -> SeriesFollow:
    """Follow ``series``; its announced volumes go on the watchlist at once. Flushes."""
    existing = await find_follow(session, user, series.id)
    if existing is not None:
        return existing
    count = await session.scalar(
        select(func.count(SeriesFollow.id)).where(SeriesFollow.user_id == user.id)
    )
    if (count or 0) >= MAX_FOLLOWS:
        raise WatchlistError(f"Höchstens {MAX_FOLLOWS} Serien")
    follow = SeriesFollow(user_id=user.id, series_id=series.id, series=series)
    session.add(follow)
    await session.flush()
    await _collect(session, follow, user, today=today)
    return follow


async def unfollow_series(
    session: AsyncSession, user: User, follow_id: int, *, today: date
) -> bool:
    """Stop following. Volumes it put on the list that are not out yet go with it; those the
    person kept in mind before stay kept in mind only."""
    follow = await session.get(SeriesFollow, follow_id)
    if follow is None or follow.user_id != user.id:
        return False
    waiting = await session.scalars(
        select(WatchlistItem)
        .join(Book, Book.id == WatchlistItem.book_id)
        .where(
            WatchlistItem.user_id == user.id,
            WatchlistItem.series_id == follow.series_id,
            WatchlistItem.handled_at.is_(None),
            Book.release_date > today,
        )
    )
    await _let_go(session, follow, waiting)
    await session.flush()
    return True


async def undo_follow(session: AsyncSession, follow: SeriesFollow) -> None:
    """Take back a follow that was just started (``core.undo``): the follow goes, with the
    volumes it put on the list that the release day has not acted on yet. Flushes."""
    added = await session.scalars(
        select(WatchlistItem).where(
            WatchlistItem.user_id == follow.user_id,
            WatchlistItem.series_id == follow.series_id,
            WatchlistItem.handled_at.is_(None),
        )
    )
    await _let_go(session, follow, added)
    await session.flush()


async def _let_go(
    session: AsyncSession, follow: SeriesFollow, items: Iterable[WatchlistItem]
) -> None:
    """End ``follow`` with these entries of its series: what it put on the list goes, what the
    person only kept in mind before it began (``_collect``) is kept in mind only again."""
    for item in items:
        if item.created_at < follow.created_at:
            item.series_id = None
            item.request_on_release = False
        else:
            await session.delete(item)
    await session.delete(follow)


async def collect_followed(session: AsyncSession, *, today: date) -> int:
    """Put the new volumes of every followed series on the watchlists. Returns how many."""
    follows = await session.scalars(select(SeriesFollow).options(selectinload(SeriesFollow.series)))
    added = 0
    for follow in follows:
        user = await session.get(User, follow.user_id)
        if user is not None:
            added += await _collect(session, follow, user, today=today)
    return added


async def _collect(session: AsyncSession, follow: SeriesFollow, user: User, *, today: date) -> int:
    """Volumes of ``follow.series`` that come out from the day of following on, or later.

    Left out is what a series wish leaves out too: omnibus editions ("1-3"), which repeat
    volumes, and volumes that are in the library, also as another release.
    """
    since = min(follow.created_at.date(), today) if follow.created_at else today
    rows = await session.execute(
        select(Book, SeriesBook.position)
        .join(SeriesBook, SeriesBook.book_id == Book.id)
        .where(SeriesBook.series_id == follow.series_id, Book.release_date >= since)
        .order_by(SeriesBook.position_sort.is_(None), SeriesBook.position_sort, Book.id)
    )
    books = [book for book, position in rows if not is_omnibus_position(position)]
    present = {
        item.book_id: item
        for item in await session.scalars(
            select(WatchlistItem).where(WatchlistItem.user_id == user.id)
        )
    }
    for book in books:
        kept = present.get(book.id)
        if kept is not None and kept.handled_at is None and _kept_in_mind_only(kept):
            # Following asks for every new volume, also one the person only kept in mind.
            kept.series_id = follow.series_id
            kept.request_on_release = True
    books = [book for book in books if book.id not in present]
    elsewhere = await owned_elsewhere(session, books)
    added = 0
    for book in books:
        if book.id in elsewhere or await owned_item(session, book.id) is not None:
            continue
        try:
            await add_book(session, user, book, series_id=follow.series_id)
        except WatchlistError:
            break
        added += 1
    return added


def _kept_in_mind_only(item: WatchlistItem) -> bool:
    """Put there by hand to be kept in mind ("Für später merken"), not by a follow."""
    return not item.request_on_release and item.series_id is None


@dataclass(slots=True)
class Released:
    item: WatchlistItem
    login: str
    outcome: Outcome
    wish: Wish | None
    created: bool
    """``wish`` was made now (and needs a search unless it waits for approval)."""


async def request_released(
    session: AsyncSession, settings: AppSettings, *, today: date, now: datetime
) -> list[Released]:
    """Act on every book that came out: a wish in the person's name, or the wish that is
    there. Books that were out already when they were put on the list stay as they are, as
    do books only kept in mind (``request_on_release`` false).

    Flushes, does not commit. The caller queues the searches of new wishes that do not wait.
    """
    items = await session.scalars(
        select(WatchlistItem)
        .join(Book, Book.id == WatchlistItem.book_id)
        .where(
            WatchlistItem.handled_at.is_(None),
            WatchlistItem.request_on_release.is_(True),
            Book.release_date.is_not(None),
            Book.release_date <= today,
        )
        .options(selectinload(WatchlistItem.book))
        .order_by(WatchlistItem.id)
    )
    done: list[Released] = []
    for item in items:
        released = item.book.release_date
        if released is None or released < await _watched_since(session, item):
            continue  # Out before it was watched: the person requests it.
        user = await session.get(User, item.user_id)
        if user is None:
            continue
        outcome, wish, created = await _act(session, settings, user, item)
        item.handled_at = now
        item.outcome = outcome
        item.wish_id = wish.id if wish else None
        record(
            session,
            "watchlist.released",
            f"{item.book.title} ist erschienen (Merkliste von {user.login}, {_OUTCOME[outcome]})",
            actor="system",
            book_id=item.book_id,
            wish_id=wish.id if wish else None,
            data={"logins": [user.login], "outcome": str(outcome)},
        )
        done.append(Released(item, user.login, outcome, wish, created))
    await session.flush()
    return done


async def _watched_since(session: AsyncSession, item: WatchlistItem) -> date:
    """Since when ``item`` is watched: for a volume of a followed series, since following."""
    if item.series_id is not None:
        followed = await session.scalar(
            select(SeriesFollow.created_at).where(
                SeriesFollow.user_id == item.user_id, SeriesFollow.series_id == item.series_id
            )
        )
        if followed is not None:
            return min(followed.date(), item.created_at.date())
    return item.created_at.date()


_OUTCOME = {
    Outcome.REQUESTED: "angefragt",
    Outcome.WISHED: "war schon gewünscht",
    Outcome.OWNED: "schon in der Bibliothek",
    Outcome.NOT_ALLOWED: "darf nicht mehr anfragen",
}


async def _act(
    session: AsyncSession, settings: AppSettings, user: User, item: WatchlistItem
) -> tuple[Outcome, Wish | None, bool]:
    if not user_can(user, Permission.REQUEST, settings):
        return Outcome.NOT_ALLOWED, None, False
    needs_approval = (
        user.role != "admin"
        and settings.portal.require_approval
        and not user_can(user, Permission.AUTO_APPROVE, settings)
    )
    try:
        async with session.begin_nested():
            wish = await wish_book(
                session,
                item.book,
                requested_by=user.login,
                needs_approval=needs_approval,
                reason="von der Merkliste",
            )
    except AlreadyOwnedError:
        # With ``audiobookshelf.only_own_books`` the person's account sees it from now on.
        await unlock(session, user.id, [item.book_id], UnlockReason.WATCHLIST)
        return Outcome.OWNED, None, False
    except AlreadyWishedError as exc:
        existing = await session.get(Wish, exc.wish_id)
        if existing is None:
            return Outcome.WISHED, None, False
        if existing.requested_by == user.login:
            return Outcome.REQUESTED, existing, False
        root = await session.get(Wish, existing.parent_id) if existing.parent_id else None
        await set_notify(session, user, root or existing, notify=True)
        # Following a series request does not tag its volumes; this one is the person's.
        await unlock(session, user.id, [item.book_id], UnlockReason.WATCHLIST)
        return Outcome.WISHED, existing, False
    return Outcome.REQUESTED, wish, True


async def state_of(
    session: AsyncSession, item: WatchlistItem, login: str, *, today: date
) -> tuple[State, Wish | None]:
    """Where ``item`` stands now, with the open wish for its book if there is one."""
    if await owned_item(session, item.book_id) is not None:
        return State.OWNED, None
    wish = await open_wish_for_book(session, item.book_id)
    if wish is not None:
        return State.REQUESTED, wish
    if awaits_release(item, today):
        return State.UPCOMING, None
    return State.RELEASED, None
