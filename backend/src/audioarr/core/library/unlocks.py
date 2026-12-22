"""Books a person may see in Audiobookshelf without a request of their own (``BookUnlock``).

With ``audiobookshelf.only_own_books`` the linked accounts in Audiobookshelf see only the books
with their own tag "Angefragt von …" (``core/library/abs_access.py``). A requested book gets the
tag once it arrives (``core/library/request_tags.py``); these rows give it to books a person
wants without a wish of their own:

- ``button``: unlocked in the request app ("Freischalten", ``POST /api/v1/unlocks``);
- ``series``: a volume the person's series request skipped because it was in the library
  or someone else had wished it;
- ``watchlist`` and ``list``: in the library when the release day or a list of the person
  asked for it, or wished by someone else then (the tag follows once it arrives);
- ``listened``: started or finished in Audiobookshelf, before AudioARR limited the account or
  since (an admin may let it see more).

While each person sees only their own books, a row counts like a request for the tag
"Angefragt von …"; without that setting the rows wait. The tags written for them while it was
on stay on the books, like every tag.

A row needs no approval: the book is there, or someone else's request brings it. Rows are only
added, like the tags; only taking a request back right after it was made (``core/undo.py``)
takes back the volumes it unlocked.
"""

from collections.abc import Collection, Iterable
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.library.request_tags import MayRequest, requested_books
from audioarr.db.base import utcnow
from audioarr.db.models import BookUnlock, User


class UnlockReason(StrEnum):
    BUTTON = "button"
    SERIES = "series"
    WATCHLIST = "watchlist"
    LIST = "list"
    LISTENED = "listened"


async def unlock(
    session: AsyncSession, user_id: int, book_ids: Iterable[int], reason: UnlockReason
) -> list[int]:
    """Record these books for the person. Returns the ones that were not recorded yet."""
    wanted = set(book_ids)
    if not wanted:
        return []
    have = set(
        await session.scalars(
            select(BookUnlock.book_id).where(
                BookUnlock.user_id == user_id, BookUnlock.book_id.in_(wanted)
            )
        )
    )
    new = sorted(wanted - have)
    if new:
        now = utcnow()
        await session.execute(
            insert(BookUnlock)
            .values(
                [
                    {
                        "user_id": user_id,
                        "book_id": book_id,
                        "reason": reason.value,
                        "created_at": now,
                        "updated_at": now,
                    }
                    for book_id in new
                ]
            )
            # Another request of the same person may have recorded it in the meantime.
            .on_conflict_do_nothing(index_elements=["user_id", "book_id"])
        )
    return new


async def unlock_for(
    session: AsyncSession, login: str | None, book_ids: Iterable[int], reason: UnlockReason
) -> list[int]:
    """The same by login (``wishes.requested_by``). Nothing for the API key or AudioARR itself,
    which are nobody in ``users``."""
    if not login:
        return []
    user_id = await session.scalar(select(User.id).where(User.login == login))
    if user_id is None:
        return []
    return await unlock(session, user_id, book_ids, reason)


async def locked_books(
    session: AsyncSession, login: str | None, book_ids: Collection[int], *, lock: MayRequest
) -> set[int]:
    """Those of these books in the library that the account of ``login`` in Audiobookshelf
    does not show: AudioARR limits the account to the person's books (``users.abs_limited_tag``)
    and none of them carries their tag, nor will once Audiobookshelf shows it. A limit an admin
    set in Audiobookshelf is not known here. Pass only books that are in the library; ``lock``
    is ``core.users.can_request``."""
    if not login or not book_ids:
        return set()
    limited = await session.scalar(select(User.abs_limited_tag).where(User.login == login))
    if limited is None:
        return set()
    return set(book_ids) - await requested_books(session, login, book_ids, lock=lock)
