"""Deleting a book of the library, only after a confirmation that says what goes.

"Deleting" puts the folders of the book into the trash of the library (``trash.py``), like a
duplicate: a rename inside the library folder, so a mistake is undone with "Zurückholen" on the
page "Ordner ohne Buch". The disk gets its space back once the trash is emptied
(``emptying.py``). Deleting a book itself removes nothing from the disk.

It takes two steps. ``plan`` says which folders the book has now and hands out a code
(``Plan.confirm``), valid for ``CONFIRM_FOR``. ``delete`` takes that code and moves exactly those
folders. A code of another book or person, an old one or one used already is refused; so is a
plan whose folders changed meanwhile: then it has to be looked at again.

A folder something else works on (an import, an M4B conversion, a move, a search for a better
release) stays, and so does everything while the library is being read
(``duplicates.blocked``, the lock of ``LibraryMover``).

Whoever deleted a book does not want it back by itself: monitoring a series or an author leaves
it alone (``was_deleted``). Asking for it again works as for any other book.
"""

import asyncio
import logging
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from audioarr.core.history import record
from audioarr.core.library import trash
from audioarr.core.library.duplicates import blocked
from audioarr.core.library.moves import MoveError
from audioarr.core.library.review import check_library
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import Book, BookAuthor, HistoryEvent, LibraryItem

logger = logging.getLogger(__name__)

CONFIRM_FOR = timedelta(minutes=10)
"""How long a plan can be confirmed."""
DELETED_EVENT = "library.deleted"
DELETE_REASON = "deleted"
"""``detected.trashed.reason`` of a folder deleted here (``duplicate`` for a duplicate)."""


class DeletionError(Exception):
    """A deletion that was not done.

    ``code``: ``unknown_book``, ``not_there`` (the library has no folder of it), ``confirm``
    (no valid code for this plan: look again), ``changed`` (the folders changed since the plan:
    look again), ``busy`` (something else works on the folder, or the library is being read),
    ``failed`` (the disk refused). The message is German, like every text about the library.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Folder:
    item_id: int
    path: str
    """Relative to the library folder."""
    file_count: int
    size_bytes: int


@dataclass(frozen=True, slots=True)
class Plan:
    """What a deletion takes out of the library, as AudioARR knows it now."""

    book_id: int
    title: str
    authors: tuple[str, ...]
    folders: tuple[Folder, ...]
    by: str
    """Who asked: only they can confirm it."""
    confirm: str
    """The code ``delete`` wants for exactly this plan."""
    expires_at: datetime

    @property
    def file_count(self) -> int:
        return sum(folder.file_count for folder in self.folders)

    @property
    def size_bytes(self) -> int:
        return sum(folder.size_bytes for folder in self.folders)


@dataclass(frozen=True, slots=True)
class Deleted:
    plan: Plan
    moved: tuple[Folder, ...]
    failed: tuple[tuple[Folder, str], ...] = ()
    """Folders that stayed, with the reason in German."""


class Deletions:
    """Plans and deletions. One per application: it keeps the codes of the plans."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        lock: Callable[[], asyncio.Lock],
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        """``lock``: held by whoever reads the library or moves folders in it."""
        self._sessions = session_factory
        self._store = settings_store
        self._lock = lock
        self._clock = clock
        self._plans: dict[str, Plan] = {}

    async def plan(self, book_id: int, *, by: str) -> Plan:
        """What deleting the book would take away now, with the code to confirm it."""
        async with self._sessions() as session:
            book, items = await _book(session, book_id)
            await _refuse_blocked(session, items)
        now = self._clock()
        self._prune(now)
        plan = Plan(
            book_id=book.id,
            title=book.title,
            authors=tuple(link.author.name for link in book.author_links),
            folders=_folders(items),
            by=by,
            confirm=secrets.token_hex(8),
            expires_at=now + CONFIRM_FOR,
        )
        self._plans[plan.confirm] = plan
        return plan

    async def deleted_lately(self, *, within: timedelta) -> int:
        """How many books went to the trash this way in this span, as the history has it."""
        query = select(func.count(HistoryEvent.book_id.distinct())).where(
            HistoryEvent.event_type == DELETED_EVENT,
            HistoryEvent.occurred_at > self._clock() - within,
        )
        async with self._sessions() as session:
            return await session.scalar(query) or 0

    async def delete(self, book_id: int, *, confirm: str, by: str) -> Deleted:
        """Do what the plan with the code ``confirm`` said."""
        self._prune(self._clock())
        plan = self._plans.get(confirm)
        if plan is None or plan.book_id != book_id or plan.by != by:
            raise DeletionError("confirm", "Keine gültige Bestätigung für dieses Buch")
        lock = self._lock()
        if lock.locked():
            # Reading a large library takes minutes. The code stays valid for another try.
            raise DeletionError("busy", "Die Bibliothek wird gerade eingelesen oder verschoben")
        async with lock:
            self._plans.pop(confirm, None)
            return await self._delete(plan)

    async def _delete(self, plan: Plan) -> Deleted:
        settings = self._store.current.library
        root = Path(settings.root)
        folder_mode = int(settings.folder_mode, 8)
        moved: list[Folder] = []
        failed: list[tuple[Folder, str]] = []
        async with self._sessions() as session:
            _found, items = await _book(session, plan.book_id)
            folders = _folders(items)
            if folders != plan.folders:
                raise DeletionError("changed", "Die Ordner haben sich seit der Nachfrage geändert")
            await _refuse_blocked(session, items)
            for item, folder in zip(items, folders, strict=True):
                try:
                    target = await asyncio.to_thread(
                        trash.move_to_trash, root, item.path, folder_mode=folder_mode
                    )
                except MoveError as exc:
                    failed.append((folder, trash.describe(exc)))
                    continue
                item.is_missing = True
                item.detected = {
                    **(item.detected or {}),
                    "trashed": {
                        "path": target,
                        "at": self._clock().isoformat(),
                        "by": plan.by,
                        "reason": DELETE_REASON,
                    },
                }
                record(
                    session,
                    DELETED_EVENT,
                    f"Gelöscht, in den Papierkorb: {item.path}",
                    actor=f"user:{plan.by}",
                    book_id=plan.book_id,
                    data={"library_item_id": item.id, "trash_path": target},
                )
                moved.append(folder)
            if not moved:
                raise DeletionError("failed", "; ".join(reason for _folder, reason in failed))
            # What is left may be filed right now, or no duplicate any more (UP-24).
            await session.flush()
            await check_library(session, settings, now=self._clock())
            await session.commit()
        logger.info("Book %d: %d folders put into the trash", plan.book_id, len(moved))
        return Deleted(plan=plan, moved=tuple(moved), failed=tuple(failed))

    def _prune(self, now: datetime) -> None:
        for code in [code for code, plan in self._plans.items() if plan.expires_at <= now]:
            del self._plans[code]


async def _book(session: AsyncSession, book_id: int) -> tuple[Book, list[LibraryItem]]:
    """The book and its folders in the library, by path."""
    book = await session.scalar(
        select(Book)
        .where(Book.id == book_id)
        .options(selectinload(Book.author_links).selectinload(BookAuthor.author))
    )
    if book is None:
        raise DeletionError("unknown_book", f"Ein Buch {book_id} gibt es nicht")
    items = list(
        await session.scalars(
            select(LibraryItem)
            .where(LibraryItem.book_id == book.id, LibraryItem.is_missing.is_(False))
            .order_by(LibraryItem.path)
        )
    )
    if not items:
        raise DeletionError("not_there", f"„{book.title}“ ist nicht in der Bibliothek")
    return book, items


def _folders(items: Iterable[LibraryItem]) -> tuple[Folder, ...]:
    return tuple(
        Folder(
            item_id=item.id,
            path=item.path,
            file_count=item.file_count or 0,
            size_bytes=item.size_bytes or 0,
        )
        for item in items
    )


async def _refuse_blocked(session: AsyncSession, items: Iterable[LibraryItem]) -> None:
    reasons = await blocked(session, [item.id for item in items])
    if reasons:
        raise DeletionError("busy", "; ".join(sorted(set(reasons.values()))))


def _deleted() -> ColumnElement[bool]:
    """Folders put into the trash here that nobody brought back."""
    return and_(
        LibraryItem.is_missing.is_(True),
        LibraryItem.detected["trashed"]["reason"].as_string() == DELETE_REASON,
    )


async def deleted_books(session: AsyncSession, book_ids: Iterable[int]) -> set[int]:
    """Those of ``book_ids`` a person deleted from the library and that did not come back."""
    ids = set(book_ids)
    if not ids:
        return set()
    gone = await session.scalars(
        select(LibraryItem.book_id).where(LibraryItem.book_id.in_(ids), _deleted())
    )
    found = {book_id for book_id in gone if book_id is not None}
    there = await session.scalars(
        select(LibraryItem.book_id).where(
            LibraryItem.book_id.in_(found), LibraryItem.is_missing.is_(False)
        )
    )
    return found - set(there)


async def was_deleted(session: AsyncSession, book_id: int) -> bool:
    return bool(await deleted_books(session, [book_id]))


__all__ = [
    "CONFIRM_FOR",
    "DELETED_EVENT",
    "DELETE_REASON",
    "Deleted",
    "DeletionError",
    "Deletions",
    "Folder",
    "Plan",
    "deleted_books",
    "was_deleted",
]
