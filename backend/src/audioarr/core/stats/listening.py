"""What is heard in Audiobookshelf, for the statistics page (AP-222).

Audiobookshelf counts every listening session per account. AudioARR reads the sums with its
admin token (``GET /api/users`` and ``GET /api/users/{id}/listening-stats``), all accounts at
once, and keeps the answer in memory for ``SNAPSHOT_TTL``: the page asks on every visit, and
Audiobookshelf reads all sessions of an account for each answer.

Rankings count books only. The total and the months take Audiobookshelf's own sums, podcasts
included, so they match what Audiobookshelf shows.
"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.connections import NotConfiguredError
from audioarr.core.stats.figures import last_months
from audioarr.db.base import utcnow
from audioarr.db.models import LibraryItem, User
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import AbsUser, LibraryAccounts, ListeningStats
from audioarr.integrations.metadata.cache import TTLCache

logger = logging.getLogger(__name__)

SNAPSHOT_TTL = 10 * 60.0
FAILED_TTL = 60.0
"""A failing Audiobookshelf is asked again after a minute, not on every visit."""
PARALLEL = 4
"""Accounts read at the same time."""
TOP = 10
RECENT_DAYS = 30

_KEY = "accounts"


@dataclass(frozen=True)
class AccountListening:
    account: AbsUser
    stats: ListeningStats


@dataclass(frozen=True)
class Snapshot:
    """The answers of Audiobookshelf at ``loaded_at``."""

    loaded_at: datetime
    accounts: tuple[AccountListening, ...] = ()
    failed_accounts: int = 0
    """Accounts whose listening could not be read."""
    error: str | None = None
    """Audiobookshelf did not list its accounts. Safe to show: names system and status only."""


class Listener(BaseModel):
    abs_user_id: str
    username: str
    """Name of the account in Audiobookshelf."""
    login: str | None
    """The AudioARR login linked with the account (AP-173), ``None`` without a link."""
    name: str | None
    seconds: float
    recent_seconds: float
    """Of those, in the last ``RECENT_DAYS`` days."""
    books: int


class RankedName(BaseModel):
    """An author or narrator, by listening time over all accounts."""

    name: str
    seconds: float
    books: int
    listeners: int


class RankedBook(BaseModel):
    library_item_id: str
    """The item in Audiobookshelf."""
    book_id: int | None
    """The book in AudioARR's catalog, if the item is matched."""
    title: str
    authors: list[str]
    seconds: float
    listeners: int


class MonthSeconds(BaseModel):
    month: str
    """``YYYY-MM``."""
    seconds: float = 0.0


class ListeningFigures(BaseModel):
    status: Literal["ok", "not_configured", "unavailable"]
    message: str | None = None
    """German, why nothing could be read."""
    loaded_at: datetime | None = None
    """When Audiobookshelf was asked. Answers are kept for ten minutes."""
    total_seconds: float = 0.0
    listeners: list[Listener] = Field(default_factory=list)
    authors: list[RankedName] = Field(default_factory=list)
    narrators: list[RankedName] = Field(default_factory=list)
    books: list[RankedBook] = Field(default_factory=list)
    months: list[MonthSeconds] = Field(default_factory=list)
    failed_accounts: int = 0


class ListeningStatsCache:
    """The listening of all Audiobookshelf accounts, ``SNAPSHOT_TTL`` in memory."""

    def __init__(self) -> None:
        self._cache = TTLCache(max_entries=1)

    def forget(self) -> None:
        self._cache.clear()

    async def snapshot(self, accounts: Callable[[], LibraryAccounts]) -> Snapshot:
        """Read all accounts, or take what was read in the last minutes.

        ``accounts`` builds the client and raises ``NotConfiguredError`` without one; that is
        passed on and not kept, so the page shows the numbers as soon as it is set up.
        """
        return await self._cache.get_or_load(
            _KEY,
            lambda: _load(accounts),
            ttl=lambda found: FAILED_TTL if found.error is not None else SNAPSHOT_TTL,
        )


async def _load(accounts: Callable[[], LibraryAccounts]) -> Snapshot:
    async with aclosing(accounts()) as target:
        try:
            users = await target.list_users()
        except IntegrationError as exc:
            logger.warning("Accounts of Audiobookshelf not listed for the statistics: %s", exc)
            return Snapshot(loaded_at=utcnow(), error=str(exc))
        gate = asyncio.Semaphore(PARALLEL)

        async def one(user: AbsUser) -> AccountListening | None:
            async with gate:
                try:
                    return AccountListening(user, await target.listening_stats(user.id))
                except IntegrationError as exc:
                    logger.warning("Listening of an Audiobookshelf account not read: %s", exc)
                    return None

        found = await asyncio.gather(*(one(user) for user in users))
    read = tuple(entry for entry in found if entry is not None)
    return Snapshot(loaded_at=utcnow(), accounts=read, failed_accounts=len(found) - len(read))


@dataclass
class _Rank:
    seconds: float = 0.0
    books: set[str] = field(default_factory=set)
    listeners: set[str] = field(default_factory=set)


async def listening_figures(
    session: AsyncSession,
    cache: ListeningStatsCache,
    accounts: Callable[[], LibraryAccounts],
    *,
    now: datetime | None = None,
    refresh: bool = False,
) -> ListeningFigures:
    """The figures for the page. Never fails because of Audiobookshelf: ``status`` says why
    there are none."""
    status, message, snapshot = await listening_snapshot(cache, accounts, refresh=refresh)
    if snapshot is None or status != "ok":
        return ListeningFigures(
            status=status,
            message=message,
            loaded_at=snapshot.loaded_at if snapshot else None,
        )
    return await _figures(session, snapshot, now or utcnow())


async def listening_snapshot(
    cache: ListeningStatsCache,
    accounts: Callable[[], LibraryAccounts],
    *,
    refresh: bool = False,
) -> tuple[Literal["ok", "not_configured", "unavailable"], str | None, Snapshot | None]:
    """What Audiobookshelf says, or why it says nothing (status and German message). The
    snapshot is ``None`` only when Audiobookshelf is not set up."""
    if refresh:
        cache.forget()
    try:
        snapshot = await cache.snapshot(accounts)
    except NotConfiguredError:
        message = "Audiobookshelf ist nicht eingerichtet (Adresse und Admin-Token fehlen)"
        return "not_configured", message, None
    if snapshot.error is not None:
        return "unavailable", f"Audiobookshelf antwortet nicht: {snapshot.error}", snapshot
    return "ok", None, snapshot


async def _figures(session: AsyncSession, snapshot: Snapshot, now: datetime) -> ListeningFigures:
    entries = [entry for entry in snapshot.accounts if entry.stats.total_seconds > 0]
    ids = [entry.account.id for entry in entries]
    linked: dict[str | None, tuple[str | None, str | None]] = {
        abs_id: (login, name)
        for abs_id, login, name in await session.execute(
            select(User.abs_user_id, User.login, User.display_name).where(User.abs_user_id.in_(ids))
        )
    }
    item_ids = {book.library_item_id for entry in entries for book in entry.stats.books}
    book_ids: dict[str | None, int | None] = dict(
        (
            await session.execute(
                select(LibraryItem.abs_item_id, LibraryItem.book_id).where(
                    LibraryItem.abs_item_id.in_(item_ids), LibraryItem.book_id.is_not(None)
                )
            )
        ).all()
    )

    recent_from = (now - timedelta(days=RECENT_DAYS - 1)).date().isoformat()
    months = {month: MonthSeconds(month=month) for month in last_months(now)}
    authors: dict[str, _Rank] = {}
    narrators: dict[str, _Rank] = {}
    books: dict[str, tuple[RankedBook, set[str]]] = {}
    listeners: list[Listener] = []
    for entry in entries:
        account, stats = entry.account, entry.stats
        for day, seconds in stats.days.items():
            if (bucket := months.get(day[:7])) is not None:
                bucket.seconds += seconds
        for book in stats.books:
            if book.seconds <= 0:
                continue
            for names, ranks in ((book.authors, authors), (book.narrators, narrators)):
                for person in dict.fromkeys(names):
                    rank = ranks.setdefault(person, _Rank())
                    rank.seconds += book.seconds
                    rank.books.add(book.library_item_id)
                    rank.listeners.add(account.id)
            ranked, heard_by = books.setdefault(
                book.library_item_id,
                (
                    RankedBook(
                        library_item_id=book.library_item_id,
                        book_id=book_ids.get(book.library_item_id),
                        title=book.title,
                        authors=book.authors,
                        seconds=0.0,
                        listeners=0,
                    ),
                    set(),
                ),
            )
            ranked.seconds += book.seconds
            heard_by.add(account.id)
            ranked.listeners = len(heard_by)
        login, name = linked.get(account.id, (None, None))
        listeners.append(
            Listener(
                abs_user_id=account.id,
                username=account.username,
                login=login,
                name=name,
                seconds=stats.total_seconds,
                recent_seconds=sum(
                    seconds for day, seconds in stats.days.items() if day >= recent_from
                ),
                books=sum(1 for book in stats.books if book.seconds > 0),
            )
        )

    return ListeningFigures(
        status="ok",
        loaded_at=snapshot.loaded_at,
        total_seconds=sum(listener.seconds for listener in listeners),
        listeners=sorted(listeners, key=lambda listener: -listener.seconds),
        authors=_top(authors),
        narrators=_top(narrators),
        books=sorted((ranked for ranked, _ in books.values()), key=lambda b: -b.seconds)[:TOP],
        months=list(months.values()),
        failed_accounts=snapshot.failed_accounts,
    )


def _top(ranks: dict[str, _Rank]) -> list[RankedName]:
    ranked = [
        RankedName(
            name=name, seconds=rank.seconds, books=len(rank.books), listeners=len(rank.listeners)
        )
        for name, rank in ranks.items()
    ]
    return sorted(ranked, key=lambda entry: (-entry.seconds, entry.name))[:TOP]
