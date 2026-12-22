"""Taking back a request right after it was made, or a withdrawal right after it was done
(``docs/portal.md``: "Rückgängig").

- For ``UNDO_WINDOW`` after a request, the person who asked can take it back as if it had
  never been made (``undo_request``): the wish goes with its volumes and their history, a
  series follow the request started stops again, and so do the volumes it unlocked for the
  person (``core/library/unlocks.py``). The caller cancels the queued searches. So that nothing
  has happened by then, a request made with ``undoable`` waits ``UNDO_GRACE`` for its first
  search, for tagging the volumes it unlocked and for the messages about it (``held_until``).
- For ``UNDO_WINDOW`` after withdrawing their own wish (``cancel_wish``), the person can put
  it back where it stood (``restore_wish``).

The messages of ``UndoError`` are in the words of the request portal.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.downloads import active_download
from audioarr.core.history import record
from audioarr.core.library.unlocks import UnlockReason
from audioarr.core.users import Limits, check_limits, find_user
from audioarr.core.watchlist import find_follow, undo_follow
from audioarr.core.wishes import (
    AWAITING_MESSAGE,
    OPEN_STATUSES,
    WITHDRAWABLE,
    WishError,
    open_wish_for_book,
    owned_item,
    refresh_parent,
)
from audioarr.db.models import BookUnlock, Download, HistoryEvent, Release, Wish, WishStatus

UNDO_WINDOW = timedelta(seconds=30)
"""How long after a request or a withdrawal "Rückgängig" works, by the clock of the server."""
UNDO_GRACE = timedelta(seconds=40)
"""How long the first search of an ``undoable`` request and the messages about it wait: a
little longer than ``UNDO_WINDOW``, so that an undo always comes first."""

UNDOABLE = frozenset({WishStatus.AWAITING_APPROVAL, WishStatus.PENDING})
"""A request in these has only waited so far."""
_WITHDRAWABLE_VALUES = frozenset(status.value for status in WITHDRAWABLE)

CREATED = "wish.created"

TOO_LATE = "Das lässt sich nicht mehr rückgängig machen"
NOT_YOURS = "Rückgängig machen kann nur, wer angefragt hat"
REQUESTED_MEANWHILE = "Das ist inzwischen schon angefragt"
OWNED_MEANWHILE = "Das Hörbuch ist inzwischen in der Bibliothek"


class UndoError(WishError):
    """The request or the withdrawal cannot be taken back (any more)."""


async def note_created(session: AsyncSession, wish_id: int, data: dict[str, object]) -> None:
    """Add ``data`` to the ``wish.created`` event of a wish created in this transaction."""
    event = await _created_event(session, wish_id)
    if event is not None:
        # A new dict: the JSON column notices a change only when it gets another object.
        event.data = {**(event.data or {}), **data}


def held_until(event: HistoryEvent) -> datetime | None:
    """When the messages about ``event`` may go out, ``None``: at once. Those about a request
    that can still be taken back wait for ``UNDO_GRACE``."""
    if event.event_type == CREATED and (event.data or {}).get("undoable") is True:
        return event.occurred_at + UNDO_GRACE
    return None


async def undo_request(session: AsyncSession, wish: Wish, *, by: str, now: datetime) -> list[int]:
    """Take back a request right after it was made. Flushes, does not commit.

    Only the person who asked (``by``, not for a request someone made on their behalf), only
    within ``UNDO_WINDOW`` of the request, and only while the wish and every volume still wait
    (``UNDOABLE``) and nothing was downloaded.
    Deletes the wish with its volumes and their history: a request taken back leaves no trace,
    so the messages still waiting for it find nothing to send. A series follow the request
    started stops again, and the volumes it unlocked are locked again (``unlocked`` of its
    ``wish.created``). Returns the IDs of the wish and its volumes; the caller cancels their
    queued searches.
    """
    if wish.requested_by != by:
        raise UndoError(NOT_YOURS)
    if wish.parent_id is not None or now - wish.created_at > UNDO_WINDOW:
        raise UndoError(TOO_LATE)
    created = await _created_event(session, wish.id)
    if created is not None and created.actor != f"user:{by}":
        # Someone else asked on the person's behalf: that leaves a trace, the person withdraws.
        raise UndoError(NOT_YOURS)
    volumes = list(await session.scalars(select(Wish).where(Wish.parent_id == wish.id)))
    targets = [wish, *volumes]
    if any(target.status not in UNDOABLE for target in targets):
        raise UndoError(TOO_LATE)
    ids = [target.id for target in targets]
    if await _downloaded(session, ids):
        raise UndoError(TOO_LATE)
    if created is not None and created.data.get("follow_created") is True and wish.series_id:
        await _stop_following(session, by, wish.series_id)
    unlocked = created.data.get("unlocked") if created is not None else None
    if isinstance(unlocked, list) and unlocked:
        await _lock_again(session, by, [int(book_id) for book_id in unlocked])
    await session.execute(delete(HistoryEvent).where(HistoryEvent.wish_id.in_(ids)))
    # The volumes go with it (``Wish.children``); releases and "notify me" by cascade.
    await session.delete(wish)
    await session.flush()
    return ids


async def _lock_again(session: AsyncSession, login: str, book_ids: list[int]) -> None:
    """The volumes a series request unlocked for its person (``UnlockReason.SERIES``)."""
    person = await find_user(session, login)
    if person is None:
        return
    await session.execute(
        delete(BookUnlock).where(
            BookUnlock.user_id == person.id,
            BookUnlock.book_id.in_(book_ids),
            BookUnlock.reason == UnlockReason.SERIES.value,
        )
    )


async def restore_wish(
    session: AsyncSession, wish: Wish, *, by: str, limits: Limits | None, now: datetime
) -> list[int]:
    """Put back a wish its person withdrew. Flushes, does not commit.

    Only the person who asked, only within ``UNDO_WINDOW`` of their own withdrawal, and only
    a withdrawal before anything was downloaded (``WITHDRAWABLE``, as for people without
    ``manage_requests``). The wish and the volumes the withdrawal cancelled go back where they
    stood (``wish.cancelled``, ``data.from``): what waited for approval waits again,
    everything else is pending and is searched again. Returns those book wishes; the caller
    queues their searches.

    ``limits`` (``None``: none, as for admins) apply as to a new request: the withdrawal freed
    the room, which may be taken meanwhile. Raises ``LimitReachedError`` after the flush, so
    the caller rolls back.
    """
    if wish.requested_by != by:
        raise UndoError(NOT_YOURS)
    if wish.parent_id is not None or wish.status is not WishStatus.CANCELLED:
        raise UndoError(TOO_LATE)
    cancelled = await session.scalar(
        select(HistoryEvent)
        .where(HistoryEvent.wish_id == wish.id, HistoryEvent.event_type == "wish.cancelled")
        .order_by(HistoryEvent.id.desc())
        .limit(1)
    )
    if (
        cancelled is None
        or cancelled.actor != f"user:{by}"
        or now - cancelled.occurred_at > UNDO_WINDOW
        or not _before_download(cancelled.data)
    ):
        raise UndoError(TOO_LATE)
    previous = [(wish, WishStatus(cancelled.data["from"]))]
    volumes_from = cancelled.data.get("volumes_from") or {}
    if volumes_from:
        for volume in await session.scalars(select(Wish).where(Wish.parent_id == wish.id)):
            status = volumes_from.get(str(volume.id))
            if status is not None and volume.status is WishStatus.CANCELLED:
                previous.append((volume, WishStatus(status)))
    for target, _ in previous:
        # Handed to the download client just before the withdrawal took effect.
        if await active_download(session, target.id) is not None:
            raise UndoError(TOO_LATE)
    await _check_free(session, wish, [target for target, _ in previous])

    to_search: list[int] = []
    for target, status in previous:
        if status is WishStatus.AWAITING_APPROVAL:
            target.status = WishStatus.AWAITING_APPROVAL
            target.status_message = AWAITING_MESSAGE
        else:
            target.status = WishStatus.PENDING
            target.status_message = "Wiederhergestellt, wartet auf die Suche"
            if target.book_id is not None:
                to_search.append(target.id)
    if wish.series_id is not None and previous[0][1] is not WishStatus.AWAITING_APPROVAL:
        # The series wish stands where its volumes stand now.
        await refresh_parent(session, wish.id)
    record(
        session,
        "wish.restored",
        "Wunsch wiederhergestellt",
        actor=f"user:{by}",
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data={"requested_by": wish.requested_by},
    )
    await session.flush()
    if limits is not None:
        books = sum(target.book_id is not None for target, _ in previous)
        await check_limits(session, by, limits, added=books, now=now)
    return to_search


def _before_download(data: dict[str, Any]) -> bool:
    """The withdrawal (``wish.cancelled``, ``data``) came while nothing was downloaded: the
    wish and every volume it cancelled stood in ``WITHDRAWABLE``."""
    stood = [data.get("from"), *(data.get("volumes_from") or {}).values()]
    return all(status in _WITHDRAWABLE_VALUES for status in stood)


async def _check_free(session: AsyncSession, wish: Wish, targets: list[Wish]) -> None:
    """Refuse if what the wish asks for came into the library or was requested again
    meanwhile: there is only one open wish per book and per series."""
    for target in targets:
        if target.book_id is None:
            continue
        if await owned_item(session, target.book_id) is not None:
            raise UndoError(OWNED_MEANWHILE)
        other = await open_wish_for_book(session, target.book_id)
        if other is not None and other.id != target.id:
            raise UndoError(REQUESTED_MEANWHILE)
    if wish.series_id is not None:
        other_series = await session.scalar(
            select(Wish.id).where(
                Wish.series_id == wish.series_id,
                Wish.status.in_(OPEN_STATUSES),
                Wish.id != wish.id,
            )
        )
        if other_series is not None:
            raise UndoError(REQUESTED_MEANWHILE)


async def _created_event(session: AsyncSession, wish_id: int) -> HistoryEvent | None:
    return await session.scalar(
        select(HistoryEvent)
        .where(HistoryEvent.wish_id == wish_id, HistoryEvent.event_type == CREATED)
        .order_by(HistoryEvent.id)
        .limit(1)
    )


async def _downloaded(session: AsyncSession, wish_ids: list[int]) -> bool:
    """A download was started for one of these wishes or one of their releases."""
    releases = select(Release.id).where(Release.wish_id.in_(wish_ids))
    found = await session.scalar(
        select(Download.id)
        .where(or_(Download.wish_id.in_(wish_ids), Download.release_id.in_(releases)))
        .limit(1)
    )
    return found is not None


async def _stop_following(session: AsyncSession, login: str, series_id: int) -> None:
    user = await find_user(session, login)
    follow = await find_follow(session, user, series_id) if user is not None else None
    if follow is not None:
        await undo_follow(session, follow)
