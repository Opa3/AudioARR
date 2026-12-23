"""Upright covers for e-books.

The catalog AudioARR searches is one of audiobooks, so its covers are square. The upright cover
of the e-book comes from Apple Books (``integrations/metadata/apple_books.py``), switched off
with ``ebooks.portrait_covers``.

A whole page of books is asked for at once, with few calls: first the words of the search the
page shows, then each author who has several books on it, then book by book. What was found,
and what the store does not have, is kept in ``ebook_covers``. One lookup only takes a few
seconds; what is left then is ``pending`` and found by the next one. A cover counts only when
title and author are those of the book: no cover is better than a wrong one.
"""

import asyncio
import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.importer.naming import clean_title, name_key, split_people
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import EbookCover
from audioarr.integrations.base import IntegrationError, IntegrationRateLimitError
from audioarr.integrations.knowledge.names import (
    authors_only,
    matches_with_subtitle,
    person_key,
    same_person,
    title_key,
)
from audioarr.integrations.metadata.apple_books import EbookStore, StoreEbook
from audioarr.integrations.metadata.ratelimit import RateLimiter

logger = logging.getLogger(__name__)

CALLS_PER_MINUTE = 15
LOOKUP_SECONDS = 6.0
"""How long one lookup may ask the store."""
KEEP_FOUND = timedelta(days=180)
KEEP_MISSING = timedelta(days=30)
"""A book the store did not have is looked up again after this."""
PAUSE = timedelta(minutes=10)
"""No calls for this long after the store refused one or did not answer."""
MAX_KEY = 400
_PAGE = 100
_PER_AUTHOR = 200
_PER_BOOK = 10
_PARTS = re.compile(r"\s*[:\u2013\u2014|]\s+|\s+-\s+|(?<=\w)\.\s+")
_VOLUME = re.compile(r"^(?:(?:band|buch|teil|book|volume|vol|folge)\s*)?\d+$")

_SEVERAL = re.compile(
    r"\b\d+\s*[-\u2013]\s*\d+\b|\b(?:sammelband|gesamtausgabe|omnibus|box\s?set|bundle)\b",
    re.IGNORECASE,
)
"""Several books in one file: their cover is that of the bundle."""


@dataclass(frozen=True)
class CoverBook:
    """A book a cover is wanted for."""

    title: str
    authors: tuple[str, ...]
    language: Language
    series: str | None = None

    @property
    def clean(self) -> str:
        return clean_title(self.title, self.series)

    @property
    def key(self) -> str:
        """The same for every spelling of the book."""
        author = person_key(self.authors[0]) if self.authors else ""
        return f"{self.language.value}|{title_key(self.clean)}|{author}"[:MAX_KEY]

    @property
    def searchable(self) -> bool:
        return bool(title_key(self.clean) and self.authors and person_key(self.authors[0]))


@dataclass(frozen=True)
class CoverAnswer:
    urls: list[str | None]
    """One per book, in their order."""
    pending: bool
    """More may be found by asking again."""


def same_book(book: CoverBook, hit: StoreEbook) -> bool:
    """Whether the store's e-book is this one. Titles in the store often carry the series, its
    number or "Roman": "Das Rad der Zeit 2 - Die Jagd beginnt"."""
    if not any(
        same_person(author, theirs)
        for author in book.authors
        for theirs in split_people(hit.authors) or [hit.authors]
    ):
        return False
    if _SEVERAL.search(hit.title) and not _SEVERAL.search(book.title):
        return False
    wanted = title_key(book.clean)
    known = {wanted, title_key(book.title)}
    if title_key(hit.title) in known or title_key(clean_title(hit.title, book.series)) in known:
        return True
    if matches_with_subtitle(hit.title, known) or matches_with_subtitle(
        book.clean, {title_key(hit.title)}
    ):
        return True
    parts = [title_key(part) for part in _PARTS.split(hit.title) if title_key(part)]
    if wanted not in parts:
        return False
    series = title_key(book.series or "")
    rest = [part for part in parts if part != wanted]
    return bool(rest) and all(
        _VOLUME.match(part)
        or (series and part.startswith(series) and _is_volume(part.removeprefix(series)))
        for part in rest
    )


def _is_volume(text: str) -> bool:
    return not text.strip() or _VOLUME.match(text.strip()) is not None


class EbookCovers:
    """Finds covers and remembers them. One per application, closed with ``aclose``."""

    def __init__(
        self,
        store: EbookStore,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        limiter: RateLimiter | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._sessions = session_factory
        self._limiter = limiter or RateLimiter(CALLS_PER_MINUTE, 60)
        self._clock = clock
        self._asking = asyncio.Lock()
        self._paused_until = 0.0

    async def aclose(self) -> None:
        await self._store.aclose()

    async def find(
        self,
        books: Sequence[CoverBook],
        *,
        query: str | None = None,
        seconds: float = LOOKUP_SECONDS,
    ) -> CoverAnswer:
        """The covers of these books. ``query``: the words that led to them, if any."""
        known = await self._known({book.key for book in books})
        missing = {book.key: book for book in books if book.searchable and book.key not in known}
        pending = False
        if missing and not self._paused:
            deadline = self._clock() + seconds
            try:
                async with asyncio.timeout(seconds):
                    await self._asking.acquire()
            except TimeoutError:
                pending = True  # another page is being looked up
            else:
                try:
                    # The lookup before this one may have found some of them.
                    known |= await self._known(set(missing))
                    missing = {key: book for key, book in missing.items() if key not in known}
                    found = await self._ask(missing, query, deadline)
                finally:
                    self._asking.release()
                known |= found
                pending = len(found) < len(missing) and not self._paused
        return CoverAnswer([known.get(book.key) for book in books], pending)

    async def prune(self) -> None:
        """Forget what is too old to be used."""
        async with self._sessions() as session:
            await session.execute(
                delete(EbookCover).where(EbookCover.checked_at < utcnow() - KEEP_FOUND)
            )
            await session.commit()

    @property
    def _paused(self) -> bool:
        return self._clock() < self._paused_until

    async def _known(self, keys: set[str]) -> dict[str, str | None]:
        if not keys:
            return {}
        now = utcnow()
        async with self._sessions() as session:
            rows = await session.scalars(select(EbookCover).where(EbookCover.key.in_(keys)))
            return {
                row.key: row.url
                for row in rows
                if row.checked_at > now - (KEEP_FOUND if row.url else KEEP_MISSING)
            }

    async def _ask(
        self, missing: dict[str, CoverBook], query: str | None, deadline: float
    ) -> dict[str, str | None]:
        """Ask the store until everything is found or the time is up. A ``None`` in the answer:
        asked for the book itself, the store does not have it."""
        left = dict(missing)
        found: dict[str, str | None] = {}

        async def search(term: str, language: Language, limit: int) -> bool:
            """One call, all of its hits compared with every book. ``False``: stop here."""
            wait = deadline - self._clock()
            if wait <= 0 or not self._limiter.try_acquire():
                return False
            try:
                async with asyncio.timeout(wait):
                    hits = await self._store.search(term, language, limit=limit)
            except TimeoutError:
                return False
            except IntegrationError as exc:
                pause = exc.retry_after if isinstance(exc, IntegrationRateLimitError) else None
                self._paused_until = self._clock() + (pause or PAUSE).total_seconds()
                logger.info("No covers of e-books for now: %s", exc)
                return False
            matched = {
                key: hit.cover_url
                for key, book in left.items()
                if book.language is language
                and (hit := next((one for one in hits if same_book(book, one)), None))
            }
            for key in matched:
                del left[key]
            found.update(matched)
            await self._keep(dict(matched))
            return True

        if query and len(left) > 1:
            language = Counter(book.language for book in left.values()).most_common(1)[0][0]
            if not await search(query, language, _PAGE):
                return found
        authors = Counter((book.language, book.authors[0]) for book in left.values())
        for (language, author), count in authors.most_common():
            if count < 2:
                break
            if any(book.authors[0] == author for book in left.values()) and not await search(
                author, language, _PER_AUTHOR
            ):
                return found
        for key, book in list(left.items()):
            if key not in left:
                continue
            if not await search(f"{book.clean} {book.authors[0]}", book.language, _PER_BOOK):
                return found
            if key in left:
                del left[key]
                found[key] = None
                await self._keep({key: None})
        return found

    async def _keep(self, covers: dict[str, str | None]) -> None:
        if not covers:
            return
        async with self._sessions() as session:
            for key, url in covers.items():
                await session.merge(EbookCover(key=key, url=url, checked_at=utcnow()))
            await session.commit()


def cover_book(
    title: str, authors: Sequence[str], language: Language, series: str | None = None
) -> CoverBook:
    """The authors as the catalog lists them, without translators and other helpers."""
    names = [name for name in authors_only(list(authors)) if name_key(name)]
    return CoverBook(title=title, authors=tuple(names), language=language, series=series)
