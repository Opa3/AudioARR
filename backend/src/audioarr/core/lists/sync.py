"""Compare a list with what AudioARR saw before, and act on its new books (AP-200, AP-204).

source.entries() ──> merge_entries: new entries ``pending`` (or ``skipped`` at the first sync
                     of a list that only takes new ones), gone ones get ``removed_at``
                 ──> process_items: pending ──> Audible edition (ASIN of the source, else a
                     search) ──> book in the catalog ──> act:
                         in the library             ──> ``owned``
                         person may not request     ──> ``not_allowed`` (again next time)
                         list only watches, or the
                         book is not out yet        ──> watchlist (``watched``, AP-182)
                         else                       ──> wish in the person's name
                                                        (``requested``), or the open wish
                                                        of someone else (``wished``)
                         limit of the person        ──> ``limit`` (again next time)

A wish from a list is like any wish of the person: their permissions decide about approval,
their limits count. An entry that leaves the list keeps its wish.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.auto_approval import should_search
from audioarr.core.catalog import CatalogError, add_edition
from audioarr.core.library.unlocks import UnlockReason, unlock
from audioarr.core.lists.matching import Match, choose, search_query
from audioarr.core.notifications.personal import set_notify
from audioarr.core.permissions import Permission
from audioarr.core.settings import AppSettings
from audioarr.core.types import Language
from audioarr.core.users import LimitReachedError, check_limits, limits_for, user_can
from audioarr.core.watchlist import WatchlistError, add_book
from audioarr.core.wishes import (
    AlreadyOwnedError,
    AlreadyWishedError,
    owned_elsewhere,
    owned_item,
    wish_book,
)
from audioarr.db.models import (
    Book,
    ImportList,
    ImportListItem,
    LibraryItem,
    ListAction,
    ListItemState,
    User,
    Wish,
)
from audioarr.db.models.lists import RETRY_STATES
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.lists.base import ListEntry
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

logger = logging.getLogger(__name__)

LOOKUPS_PER_SYNC = 50
"""Audible catalog requests a sync may make; the rest waits for the next one."""


class LookupBudget:
    def __init__(self, calls: int = LOOKUPS_PER_SYNC) -> None:
        self.left = calls

    def take(self) -> bool:
        if self.left <= 0:
            return False
        self.left -= 1
        return True


@dataclass(slots=True)
class SyncResult:
    added: int = 0
    removed: int = 0
    states: dict[str, int] = field(default_factory=dict)
    """What became of the entries worked on now, by state."""
    searches: list[int] = field(default_factory=list)
    """New wishes that do not wait for approval: the caller queues their search."""
    unlocked: list[int] = field(default_factory=list)
    """Books of the library unlocked for the owner now (``core/library/unlocks.py``): the
    caller queues their tags."""
    waiting: int = 0
    """Entries left for the next sync (lookup budget used up)."""

    def count(self, state: ListItemState) -> None:
        self.states[str(state)] = self.states.get(str(state), 0) + 1

    def summary(self) -> dict[str, object]:
        return {
            "added": self.added,
            "removed": self.removed,
            "states": dict(sorted(self.states.items())),
            "waiting": self.waiting,
        }


def list_language(import_list: ImportList, owner: User, settings: AppSettings) -> Language:
    """The list's own language, else the person's search language, else the general one."""
    return import_list.language or owner.default_language or settings.general.default_language


async def merge_entries(
    session: AsyncSession,
    import_list: ImportList,
    entries: Sequence[ListEntry],
    *,
    now: datetime,
    result: SyncResult | None = None,
) -> SyncResult:
    """Take the list as it is now. Flushes, does not commit."""
    result = result or SyncResult()
    items = {
        item.external_id: item
        for item in await session.scalars(
            select(ImportListItem).where(ImportListItem.list_id == import_list.id)
        )
    }
    first = import_list.synced_at is None and not items
    seen: set[str] = set()
    for entry in entries:
        if entry.external_id in seen:
            continue
        seen.add(entry.external_id)
        item = items.get(entry.external_id)
        if item is None:
            skip = first and import_list.only_new
            item = ImportListItem(
                list_id=import_list.id,
                external_id=entry.external_id,
                state=ListItemState.SKIPPED if skip else ListItemState.PENDING,
                detail="Stand schon vor dem Verbinden auf der Liste" if skip else None,
            )
            session.add(item)
            result.added += 1
        item.title = entry.title[:500]
        item.authors = list(entry.authors)
        item.isbn = entry.isbn
        item.source_asin = entry.asin
        item.source_editions = [
            {"asin": found.asin, "language": str(found.language) if found.language else None}
            for found in entry.editions
        ] or None
        item.url = entry.url
        item.cover_url = entry.cover_url
        item.added_at = entry.added_at
        item.seen_at = now
        item.removed_at = None
    for external_id, item in items.items():
        if external_id not in seen and item.removed_at is None:
            item.removed_at = now
            result.removed += 1
    await session.flush()
    return result


async def process_items(
    session: AsyncSession,
    import_list: ImportList,
    owner: User,
    *,
    metadata: MetadataProvider,
    settings: AppSettings,
    now: datetime,
    budget: LookupBudget | None = None,
    result: SyncResult | None = None,
    only: Sequence[int] | None = None,
) -> SyncResult:
    """Work on the entries that wait (``RETRY_STATES``), oldest first. Flushes, does not
    commit. ``only``: just these items, whatever their state (a decision by hand)."""
    result = result or SyncResult()
    budget = budget or LookupBudget()
    query = select(ImportListItem).where(ImportListItem.list_id == import_list.id)
    if only is not None:
        query = query.where(ImportListItem.id.in_(only))
    else:
        query = query.where(
            ImportListItem.state.in_(RETRY_STATES), ImportListItem.removed_at.is_(None)
        )
    items = list(await session.scalars(query.order_by(ImportListItem.id)))
    language = list_language(import_list, owner, settings)
    for item in items:
        if item.book_id is None and not budget.left:
            result.waiting += 1
            continue
        book = await _book_of(session, item, metadata, language, budget)
        if book is None:
            if item.state is ListItemState.PENDING:
                result.waiting += 1  # The budget ran out in the middle of the lookup.
            else:
                result.count(item.state)
            continue
        await _act(session, settings, import_list, owner, item, book, now=now, result=result)
        result.count(item.state)
    await session.flush()
    return result


async def _book_of(
    session: AsyncSession,
    item: ImportListItem,
    metadata: MetadataProvider,
    language: Language,
    budget: LookupBudget,
) -> Book | None:
    """The catalog book of ``item``, looked up if needed. ``None`` leaves ``item`` in the state
    it got: ``unmatched``, ``failed``, or ``pending`` when the budget is used up."""
    if item.book_id is not None:
        book = await session.get(Book, item.book_id)
        if book is not None:
            return book
    try:
        if item.edition_asin is not None:
            if not budget.take():
                return None
            found = await metadata.get_edition(item.edition_asin, language=language)
            if found is None:
                _unmatched(item, Match(None, reason=f"Audible kennt {item.edition_asin} nicht"))
                item.edition_asin = None
                return None
        else:
            match = await _match(item, metadata, language, budget)
            if match is None:
                return None
            if match.edition is None:
                _unmatched(item, match)
                return None
            found = match.edition
            item.edition_asin = found.asin or found.provider_id
        edition = await add_edition(session, found)
    except IntegrationError as exc:
        item.state = ListItemState.FAILED
        item.detail = str(exc)[:300]
        return None
    except CatalogError as exc:
        _unmatched(item, Match(None, reason=str(exc)))
        return None
    item.book_id = edition.book_id
    item.candidates = None
    return await session.get(Book, edition.book_id)


async def _match(
    item: ImportListItem, metadata: MetadataProvider, language: Language, budget: LookupBudget
) -> Match | None:
    """``None`` when the budget is used up before a decision."""
    if item.source_asin:
        if not budget.take():
            return None
        found = await metadata.get_edition(item.source_asin, language=language)
        if found is not None:
            item.matched_by = "source"
            return Match(edition=found)
    for listed in item.source_editions or []:
        if listed.get("language") not in (None, str(language)):
            continue
        if not budget.take():
            return None
        found = await metadata.get_edition(str(listed["asin"]), language=language)
        if found is not None and found.language in (None, language):
            item.matched_by = "source"
            return Match(edition=found)
    if not budget.take():
        return None
    query = search_query(item.title, item.authors)
    hits = await metadata.search(query, language=language, limit=10)
    match = choose(item.title, item.authors, hits, language=language)
    if match.edition is None and not any(hit.language is language for hit in hits):
        # Nothing in the list's language: show what there is in others to choose from.
        if not budget.take():
            return None
        others = await metadata.search(query, language=None, limit=10)
        match = choose(item.title, item.authors, others, language=language)
    if match.edition is not None:
        item.matched_by = "search"
    return match


def _unmatched(item: ImportListItem, match: Match) -> None:
    item.state = ListItemState.UNMATCHED
    item.detail = (match.reason or "Kein Treffer bei Audible")[:300]
    item.candidates = [candidate_of(edition) for edition in match.candidates] or None


def candidate_of(edition: EditionMetadata) -> dict[str, object]:
    """What the review list shows of a hit."""
    return {
        "asin": edition.asin or edition.provider_id,
        "title": edition.title,
        "subtitle": edition.subtitle,
        "authors": edition.authors[:3],
        "narrators": edition.narrators[:2],
        "language": str(edition.language) if edition.language else None,
        "abridged": edition.abridged,
        "runtime_minutes": edition.runtime_minutes,
        "release_date": edition.release_date.isoformat() if edition.release_date else None,
        "cover_url": edition.cover_url,
        "series": [{"name": ref.name, "position": ref.position} for ref in edition.series[:1]],
    }


async def _act(
    session: AsyncSession,
    settings: AppSettings,
    import_list: ImportList,
    owner: User,
    item: ImportListItem,
    book: Book,
    *,
    now: datetime,
    result: SyncResult,
) -> None:
    item.handled_at = now
    item.detail = None
    item.wish_id = None
    may_request = user_can(owner, Permission.REQUEST, settings)
    present = await _present_books(session, book)
    if present:
        item.state = ListItemState.OWNED
        if may_request:
            # With ``audiobookshelf.only_own_books`` the owner's account sees it from now on.
            result.unlocked += await unlock(session, owner.id, present, UnlockReason.LIST)
        return
    if not may_request:
        item.state = ListItemState.NOT_ALLOWED
        item.detail = f"{owner.login} darf nicht anfragen"
        return
    if import_list.action is ListAction.WATCH or _announced(book, now.date()):
        try:
            await add_book(session, owner, book)
        except WatchlistError as exc:
            item.state = ListItemState.LIMIT
            item.detail = str(exc)
            return
        item.state = ListItemState.WATCHED
        if import_list.action is ListAction.REQUEST:
            item.detail = "Erscheint später, wird dann angefragt"
        return
    needs_approval = (
        owner.role != "admin"
        and settings.portal.require_approval
        and not user_can(owner, Permission.AUTO_APPROVE, settings)
    )
    try:
        async with session.begin_nested():
            wish = await wish_book(
                session,
                book,
                profile_id=import_list.quality_profile_id,
                requested_by=owner.login,
                needs_approval=needs_approval,
                reason=f"aus der Liste „{import_list.name}“",
            )
            if owner.role != "admin":
                limits = limits_for(owner, settings.portal)
                await check_limits(session, owner.login, limits, added=1, now=now)
    except LimitReachedError as exc:
        item.state = ListItemState.LIMIT
        item.detail = str(exc)[:300]
        return
    except AlreadyOwnedError:
        item.state = ListItemState.OWNED
        result.unlocked += await unlock(session, owner.id, [book.id], UnlockReason.LIST)
        return
    except AlreadyWishedError as exc:
        existing = await session.get(Wish, exc.wish_id)
        item.wish_id = exc.wish_id
        if existing is not None and existing.requested_by == owner.login:
            item.state = ListItemState.REQUESTED
            return
        if existing is not None:
            root = await session.get(Wish, existing.parent_id) if existing.parent_id else None
            await set_notify(session, owner, root or existing, notify=True)
        # Following a series request does not tag its volumes; this one is the owner's.
        await unlock(session, owner.id, [book.id], UnlockReason.LIST)
        item.state = ListItemState.WISHED
        return
    item.state = ListItemState.REQUESTED
    item.wish_id = wish.id
    if should_search(wish, settings):
        result.searches.append(wish.id)


async def _present_books(session: AsyncSession, book: Book) -> list[int]:
    """The book and the catalog book in the library for it, if it is there; else nothing.

    The list may name another Audible edition than the one in the library: Audible lists some
    books twice, under another ASIN (``owned_elsewhere``). An Audible library holds the ASIN
    that was bought, the folder may carry the newer one. That counts as there, otherwise the
    list would request a book that is in the library already.
    """
    if await owned_item(session, book.id) is not None:
        return [book.id]
    item_id = (await owned_elsewhere(session, [book])).get(book.id)
    if item_id is None:
        return []
    item = await session.get(LibraryItem, item_id)
    other = item.book_id if item is not None else None
    return [book.id] if other is None or other == book.id else [book.id, other]


def _announced(book: Book, today: date) -> bool:
    return book.release_date is not None and book.release_date > today
