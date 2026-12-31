"""Which tags the books in Audiobookshelf should carry for the people who requested them.

Every book a person requested gets the tag ``audiobookshelf.requester_tag`` with their login,
"Angefragt von anna" by default, as soon as the book is in the library. The job
``library.tag_requesters`` (``jobs/request_tags.py``) compares this with what Audiobookshelf
shows and adds what is missing.

Who counts as having requested an item, once its wish is fulfilled:

- the person of a book wish (``wishes.requested_by``), also of a volume of a series wish, for
  every present item of the wish's book;
- the same person for the item the wish's import brought while that item is still the book the
  import put there: an import corrected to another book fulfils the wish of the first one;
- everyone who follows the request of a single book (``wish_followers`` with ``notify``), for
  the same items. Followers of a series request do not count: watching one volume makes a
  person follow the whole series, and nothing says which volume they meant. While each person
  sees only their own books, a follower counts only if they may request: following needs no
  such right, and the tag would show them the book;
- and, without any wish, while each person sees only their own books in Audiobookshelf
  (``audiobookshelf.only_own_books``), the person of a ``book_unlocks`` row for every present
  item of its book (``core/library/unlocks.py``): unlocked in the request app, a volume their
  series request skipped, a book of their watchlist or list, a book they listened to. Without
  that setting the rows wait. Tags written for them while it was on stay, like every tag.

A finished e-book request counts the same way for its entry in the library of the e-books
(``ebook_requests.abs_item_id``): for the person who asked and everyone who asked after them
(``core/ebooks/people.py``).

Only logins of people in ``users`` count: wishes made with the API key or by AudioARR itself
tag nothing. Upgrade wishes tag nothing either, the wish of the book already does: a wish
counts as an upgrade while it replaces an item and also afterwards, by the ``upgrade_of`` its
creation wrote into the history (the import forgets the replaced item when the better release
lands in another folder).

Tags are only ever added. A tag nobody wants any more (a request deleted, the template changed,
a folder matched to the wrong book and corrected) stays until someone removes it in
Audiobookshelf; tags AudioARR did not set are never touched.
"""

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.ebooks.people import readers
from audioarr.db.models import (
    BookUnlock,
    EbookRequest,
    EbookStatus,
    HistoryEvent,
    ImportJob,
    LibraryItem,
    User,
    Wish,
    WishFollower,
    WishStatus,
)

NAME = "{name}"

type MayRequest = Callable[[User], bool]
"""Whether a person may request books (``core.users.can_request``). Passed as ``lock`` while
each person sees only their own books in Audiobookshelf: then the ``book_unlocks`` count, and
a follower counts only if they may request."""


def tag_text(template: str, login: str) -> str:
    """The tag for one person: the template with ``{name}`` replaced by their login."""
    return template.replace(NAME, login).strip()


def merged_tags(current: Sequence[str], wanted: Iterable[str]) -> list[str] | None:
    """The item's tags with the missing ones appended, ``None`` when none is missing.

    The tags the item has stay as they are and in their order: Audiobookshelf replaces the
    whole list, so dropping one here would remove it there.
    """
    have = set(current)
    missing = sorted({tag for tag in wanted if tag and tag not in have})
    if not missing:
        return None
    return [*current, *missing]


_CREATED_AS_UPGRADE = select(HistoryEvent.wish_id).where(
    HistoryEvent.event_type == "wish.created",
    # NOT IN with a NULL in the list would match nothing at all.
    HistoryEvent.wish_id.is_not(None),
    func.json_extract(HistoryEvent.data, "$.upgrade_of").is_not(None),
)
"""Wishes created to replace a book in the library (``core.upgrades.wish_upgrade``)."""


async def _requesters(
    session: AsyncSession, book_ids: Collection[int] | None, *, lock: MayRequest | None
) -> list[tuple[int, str | None, int, set[str]]]:
    """Each present item linked to a book (its id, its identifier in Audiobookshelf, its book),
    with the logins of the people who requested it. ``lock``: as while each person sees only their
    own books (``MayRequest``)."""
    item_query = (
        select(
            LibraryItem.id,
            LibraryItem.abs_item_id,
            LibraryItem.book_id,
            ImportJob.wish_id,
            ImportJob.book_id,
        )
        .outerjoin(ImportJob, ImportJob.id == LibraryItem.import_job_id)
        .where(LibraryItem.book_id.is_not(None), LibraryItem.is_missing.is_(False))
    )
    if book_ids is not None:
        item_query = item_query.where(LibraryItem.book_id.in_(book_ids))
    items: list[tuple[int, str | None, int, int | None]] = [
        (item_id, abs_item_id, book_id, import_wish if import_book == book_id else None)
        for item_id, abs_item_id, book_id, import_wish, import_book in await session.execute(
            item_query
        )
        if book_id is not None
    ]
    if not items:
        return []

    wish_query = select(Wish.id, Wish.book_id, Wish.parent_id, Wish.requested_by).where(
        Wish.book_id.is_not(None),
        Wish.status == WishStatus.FULFILLED,
        Wish.replaces_item_id.is_(None),
        Wish.id.not_in(_CREATED_AS_UPGRADE),
    )
    if book_ids is not None:
        import_wishes = {wish_id for _, _, _, wish_id in items if wish_id is not None}
        wish_query = wish_query.where(or_(Wish.book_id.in_(book_ids), Wish.id.in_(import_wishes)))
    people: dict[int, set[str]] = {}
    """Logins of each wish that counts."""
    by_book: dict[int, set[int]] = defaultdict(set)
    """The wishes that count, by their book."""
    single_books: set[int] = set()
    """Wishes of their own, not volumes of a series wish: their followers count."""
    for wish_id, book_id, parent_id, login in await session.execute(wish_query):
        if book_id is None:
            continue
        by_book[book_id].add(wish_id)
        # A wish without a person still counts for its followers.
        people[wish_id] = {login} if login else set()
        if parent_id is None:
            single_books.add(wish_id)

    if single_books:
        follower_query = (
            select(WishFollower.wish_id, User)
            .join(User, User.id == WishFollower.user_id)
            .join(Wish, Wish.id == WishFollower.wish_id)
            .where(
                WishFollower.notify.is_(True),
                Wish.parent_id.is_(None),
                Wish.book_id.is_not(None),
                Wish.status == WishStatus.FULFILLED,
            )
        )
        if book_ids is not None:
            follower_query = follower_query.where(WishFollower.wish_id.in_(single_books))
        for wish_id, follower in await session.execute(follower_query):
            if wish_id in single_books and (lock is None or lock(follower)):
                people[wish_id].add(follower.login)

    logins = {login for names in people.values() for login in names}
    known = (
        set(await session.scalars(select(User.login).where(User.login.in_(logins))))
        if logins
        else set()
    )
    unlocked: dict[int, set[str]] = defaultdict(set)
    if lock is not None:
        unlock_query = select(BookUnlock.book_id, User.login).join(
            User, User.id == BookUnlock.user_id
        )
        if book_ids is not None:
            unlock_query = unlock_query.where(BookUnlock.book_id.in_(book_ids))
        for book_id, login in await session.execute(unlock_query):
            unlocked[book_id].add(login)

    found: list[tuple[int, str | None, int, set[str]]] = []
    for item_id, abs_item_id, book_id, import_wish in items:
        wishes = set(by_book.get(book_id, ()))
        if import_wish is not None and import_wish in people:
            wishes.add(import_wish)
        names = set(unlocked.get(book_id, ()))
        for wish_id in wishes:
            names |= people[wish_id] & known
        if names:
            found.append((item_id, abs_item_id, book_id, names))
    return found


async def requesters_by_item(
    session: AsyncSession,
    book_ids: Collection[int] | None = None,
    *,
    lock: MayRequest | None = None,
) -> dict[str, set[str]]:
    """Logins of the people who requested each item, by its identifier in Audiobookshelf, as
    the module docstring says.

    ``book_ids`` limits the answer to the items of these books; ``None`` looks at all items,
    e-books included.
    Items whose folder is missing or that Audiobookshelf does not show (no identifier) are left
    out. ``lock``: as while each person sees only their own books (``MayRequest``).
    """
    by_item: dict[str, set[str]] = defaultdict(set)
    for _, abs_item_id, _, names in await _requesters(session, book_ids, lock=lock):
        if abs_item_id:
            by_item[abs_item_id] |= names
    if book_ids is None:
        ebooks = list(
            await session.scalars(
                select(EbookRequest).where(
                    EbookRequest.status == EbookStatus.DONE, EbookRequest.abs_item_id.is_not(None)
                )
            )
        )
        people = await readers(session, ebooks)
        for ebook in ebooks:
            if ebook.abs_item_id and ebook.id in people:
                by_item[ebook.abs_item_id] |= people[ebook.id]
    return dict(by_item)


async def requesters_by_library_item(session: AsyncSession) -> dict[int, set[str]]:
    """Logins of the people who requested each audiobook in the library, by ``library_items.id``,
    whether Audiobookshelf shows it or not (the statistics page)."""
    return {item_id: names for item_id, _, _, names in await _requesters(session, None, lock=None)}


async def requested_books(
    session: AsyncSession, login: str, book_ids: Collection[int], *, lock: MayRequest
) -> set[int]:
    """Those of these books in the library whose items carry the tag of ``login`` while each
    person sees only their own books, or will once Audiobookshelf shows them."""
    if not book_ids:
        return set()
    return {
        book_id
        for _, _, book_id, names in await _requesters(session, book_ids, lock=lock)
        if login in names
    }


async def wanted_tags(
    session: AsyncSession,
    template: str,
    book_ids: Collection[int] | None = None,
    *,
    lock: MayRequest | None = None,
) -> dict[str, set[str]]:
    """The tags each Audiobookshelf item should carry, by its identifier there. ``lock``: as
    while each person sees only their own books (``MayRequest``)."""
    return {
        abs_item_id: {tag_text(template, login) for login in logins}
        for abs_item_id, logins in (await requesters_by_item(session, book_ids, lock=lock)).items()
    }
