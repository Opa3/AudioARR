"""How much space the books take that each person asked for (statistics page).

Who asked for a book is what the tags in Audiobookshelf say too (``core/library/request_tags``):
the person of the request or of the series request, and whoever follows a single request. A book
two people asked for counts for both. "Never heard" means nobody on the server has listened to
it, by any account: those could go without anybody missing something.
"""

from collections import defaultdict
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.library.request_tags import requesters_by_library_item
from audioarr.core.stats.listening import ListeningStatsCache, listening_snapshot
from audioarr.db.models import LibraryItem, User
from audioarr.integrations.library.base import LibraryAccounts


class PersonSpace(BaseModel):
    login: str
    name: str | None
    books: int
    size_bytes: int
    unheard_books: int | None
    """``None``: Audiobookshelf could not be asked."""
    unheard_bytes: int | None


class SpaceFigures(BaseModel):
    status: Literal["ok", "not_configured", "unavailable"]
    """Of the listening: without it there are sizes, but no "never heard"."""
    message: str | None = None
    """German, why nothing could be read."""
    failed_accounts: int = 0
    """Accounts whose listening is missing: a book of theirs may count as never heard."""
    people: list[PersonSpace] = Field(default_factory=list)
    """The most space first."""


async def space_figures(
    session: AsyncSession,
    cache: ListeningStatsCache,
    accounts: Callable[[], LibraryAccounts],
    *,
    refresh: bool = False,
) -> SpaceFigures:
    """Never fails because of Audiobookshelf: ``status`` says what is missing."""
    status, message, snapshot = await listening_snapshot(cache, accounts, refresh=refresh)
    heard: set[str] | None = None
    if snapshot is not None and status == "ok":
        heard = {
            book.library_item_id
            for entry in snapshot.accounts
            for book in entry.stats.books
            if book.seconds > 0
        }

    requesters = await requesters_by_library_item(session)
    items = {
        item_id: (size or 0, abs_item_id)
        for item_id, size, abs_item_id in await session.execute(
            select(LibraryItem.id, LibraryItem.size_bytes, LibraryItem.abs_item_id).where(
                LibraryItem.id.in_(requesters)
            )
        )
    }
    owned: defaultdict[str, list[tuple[int, str | None]]] = defaultdict(list)
    for item_id, logins in requesters.items():
        for login in logins:
            owned[login].append(items[item_id])
    names = dict(
        (
            await session.execute(
                select(User.login, User.display_name).where(User.login.in_(owned))
            )
        ).all()
    )

    people = []
    for login, books in owned.items():
        # A book Audiobookshelf does not show yet cannot have been heard or not: left out.
        unheard = (
            None
            if heard is None
            else [size for size, abs_id in books if abs_id is not None and abs_id not in heard]
        )
        people.append(
            PersonSpace(
                login=login,
                name=names.get(login),
                books=len(books),
                size_bytes=sum(size for size, _ in books),
                unheard_books=None if unheard is None else len(unheard),
                unheard_bytes=None if unheard is None else sum(unheard),
            )
        )
    return SpaceFigures(
        status=status,
        message=message,
        failed_accounts=snapshot.failed_accounts if snapshot else 0,
        people=sorted(people, key=lambda person: (-person.size_bytes, person.login)),
    )
