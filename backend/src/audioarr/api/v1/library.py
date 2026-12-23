"""Library view: authors, series and books with their state (AP-081), the calendar of
releases and the wanted list (AP-087). Read only.

A book is *owned* when a library item points at it and is not missing (as in
``core.wishes.owned_item``), *wished* when an open wish asks for it, otherwise *missing*.
"""

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, selectinload

from audioarr.api.deps import SessionDep, SettingsStoreDep
from audioarr.api.v1.monitoring import MonitoringOut, author_monitoring
from audioarr.api.v1.schemas import BookSummary, WishRef
from audioarr.api.v1.views import book_load_options, book_summary
from audioarr.core.catalog import is_omnibus_position
from audioarr.core.library.links import author_link, book_links
from audioarr.core.monitoring import is_watched
from audioarr.core.settings import AudiobookshelfSettings
from audioarr.core.types import UNKNOWN_DAY_FROM, Language, known_day
from audioarr.core.upgrades import upgradable_books
from audioarr.core.wishes import OPEN_STATUSES, owned_elsewhere
from audioarr.db.base import utcnow
from audioarr.db.models import Author, Book, BookAuthor, LibraryItem, Series, Wish, WishStatus
from audioarr.db.text import fold

router = APIRouter()


class BookState(StrEnum):
    OWNED = "owned"
    WISHED = "wished"
    MISSING = "missing"


class BookSort(StrEnum):
    TITLE = "title"
    ADDED = "added"
    """The newest folder first, books without one last."""
    AUTHOR = "author"
    """By the first author, then by title."""
    RELEASED = "released"
    """The latest release day first, announced books before it, books without a day last."""


class LibraryBook(BookSummary):
    state: BookState
    wish: WishRef | None
    """The open wish for the book."""
    library_item_id: int | None
    """The library item that makes the book owned."""
    upgradable: bool = False
    """Owned, without an open wish, and below its quality profile: a better release could
    replace it (``POST /wishes`` with ``upgrade``)."""
    library_url: str | None = None
    """The book in Audiobookshelf under its public address (AP-191), once it is there."""
    added_at: datetime | None = None
    """When the newest folder of the book came into the library. ``None`` for a volume that is
    only there as another release: the book of that release has the day."""
    release_date: date | None = None
    """``None`` also for announced books without a day."""


class Counts(BaseModel):
    books: int = 0
    owned: int = 0
    wished: int = 0
    missing: int = 0


class AuthorSummary(Counts):
    id: int
    name: str
    image_url: str | None
    monitored: bool
    """New books of the author are wished on their own."""
    series: int
    """Series of this author in the catalog."""
    added_at: datetime | None = None
    """When the newest book of the author came into the library."""


class SeriesSummary(Counts):
    id: int
    name: str
    language: Language
    monitored: bool
    wish: WishRef | None
    """The open series wish."""
    gaps: int
    """Volumes neither owned nor wished, without omnibus editions and volumes without a
    position. What a series wish would ask for."""


class AuthorDetail(AuthorSummary):
    description: str | None
    monitoring: MonitoringOut | None
    """Whether new books are wished on their own. ``None``: never switched on."""
    series_list: list[SeriesSummary]
    """In name order."""
    standalone: list[LibraryBook]
    """Books of the author outside any series, in title order."""
    library_url: str | None = None
    """The author in Audiobookshelf, once a scan saw one of their books there (AP-191)."""


class _State:
    """Owned items and open wishes of a set of books, looked up once."""

    def __init__(
        self,
        items: dict[int, int],
        wishes: dict[int, WishRef],
        upgradable: set[int] | None = None,
        links: dict[int, str] | None = None,
        added: dict[int, datetime] | None = None,
    ) -> None:
        self.items = items
        self.wishes = wishes
        self.upgradable = upgradable or set()
        self.links = links or {}
        self.added = added or {}

    def of(self, book_id: int) -> BookState:
        if book_id in self.items:
            return BookState.OWNED
        if book_id in self.wishes:
            return BookState.WISHED
        return BookState.MISSING

    def count(self, book_ids: Iterable[int]) -> Counts:
        counts = Counts()
        for book_id in book_ids:
            counts.books += 1
            state = self.of(book_id)
            if state is BookState.OWNED:
                counts.owned += 1
            elif state is BookState.WISHED:
                counts.wished += 1
            else:
                counts.missing += 1
        return counts

    def last_added(self, book_ids: Iterable[int]) -> datetime | None:
        """When the newest folder of these books came into the library."""
        days = [self.added[book_id] for book_id in book_ids if book_id in self.added]
        return max(days, default=None)

    def book(self, book: Book) -> LibraryBook:
        return LibraryBook(
            **book_summary(book).model_dump(),
            state=self.of(book.id),
            wish=self.wishes.get(book.id),
            library_item_id=self.items.get(book.id),
            upgradable=book.id in self.upgradable and book.id not in self.wishes,
            library_url=self.links.get(book.id),
            added_at=self.added.get(book.id),
            release_date=known_day(book.release_date),
        )


def _owned_items() -> Select[int | None, int, datetime]:
    return (
        select(LibraryItem.book_id, LibraryItem.id, LibraryItem.created_at)
        .where(LibraryItem.book_id.is_not(None), LibraryItem.is_missing.is_(False))
        .order_by(LibraryItem.id)
    )


def _open_book_wishes() -> Select[Wish]:
    return (
        select(Wish)
        .where(Wish.book_id.is_not(None), Wish.status.in_(OPEN_STATUSES))
        .order_by(Wish.id)
    )


async def _state(
    session: AsyncSession,
    book_ids: Iterable[int] | None = None,
    abs_settings: AudiobookshelfSettings | None = None,
) -> _State:
    """State of the given books, or of all books. With ``abs_settings`` also the links of the
    owned books into Audiobookshelf."""
    items_query = _owned_items()
    wishes_query = _open_book_wishes()
    if book_ids is not None:
        ids = list(set(book_ids))
        if not ids:
            return _State({}, {})
        items_query = items_query.where(LibraryItem.book_id.in_(ids))
        wishes_query = wishes_query.where(Wish.book_id.in_(ids))
    items: dict[int, int] = {}
    added: dict[int, datetime] = {}
    for book_id, item_id, created_at in await session.execute(items_query):
        if book_id is not None:
            items.setdefault(book_id, item_id)
            added[book_id] = max(created_at, added.get(book_id, created_at))
    wishes: dict[int, WishRef] = {}
    for wish in await session.scalars(wishes_query):
        if wish.book_id is not None:
            wishes.setdefault(wish.book_id, WishRef(id=wish.id, status=wish.status))
    upgradable = await upgradable_books(session, None if book_ids is None else items)
    # A volume present as another release (own ASIN at Audible) is owned, in that folder.
    others = select(Book).where(Book.id.not_in(items)) if items else select(Book)
    if book_ids is not None:
        others = others.where(Book.id.in_(ids))
    for book_id, item_id in (
        await owned_elsewhere(session, list(await session.scalars(others)))
    ).items():
        items.setdefault(book_id, item_id)
    links = await book_links(session, abs_settings, items) if abs_settings is not None else {}
    return _State(items, wishes, upgradable, links, added)


def _series_summary(series: Series, state: _State, wish: WishRef | None) -> SeriesSummary:
    links = series.book_links
    gaps = sum(
        1
        for link in links
        if state.of(link.book_id) is BookState.MISSING
        and link.position
        and not is_omnibus_position(link.position)
    )
    return SeriesSummary(
        **state.count(link.book_id for link in links).model_dump(),
        id=series.id,
        name=series.name,
        language=series.language,
        monitored=series.monitored,
        wish=wish,
        gaps=gaps,
    )


async def _series_wishes(session: AsyncSession, series_ids: list[int]) -> dict[int, WishRef]:
    if not series_ids:
        return {}
    wishes = await session.scalars(
        select(Wish)
        .where(Wish.series_id.in_(series_ids), Wish.status.in_(OPEN_STATUSES))
        .order_by(Wish.id)
    )
    found: dict[int, WishRef] = {}
    for wish in wishes:
        if wish.series_id is not None:
            found.setdefault(wish.series_id, WishRef(id=wish.id, status=wish.status))
    return found


def _holds(
    column: InstrumentedAttribute[str] | InstrumentedAttribute[str | None], term: str
) -> ColumnElement[bool]:
    """``term`` stands somewhere in the text, whatever its capitals and umlauts."""
    return func.instr(func.fold(column), fold(term)) > 0


def _book_order(sort: BookSort) -> list[ColumnElement[Any]]:
    """What ``GET /library/books`` orders by. Books that are equal in it follow by title."""
    first: list[ColumnElement[Any]] = []
    if sort is BookSort.ADDED:
        added = (
            select(func.max(LibraryItem.created_at))
            .where(LibraryItem.book_id == Book.id, LibraryItem.is_missing.is_(False))
            .correlate(Book)
            .scalar_subquery()
        )
        first = [added.desc().nulls_last()]
    elif sort is BookSort.AUTHOR:
        author = (
            select(func.fold(Author.name))
            .join(BookAuthor, BookAuthor.author_id == Author.id)
            .where(BookAuthor.book_id == Book.id)
            .order_by(BookAuthor.position)
            .limit(1)
            .correlate(Book)
            .scalar_subquery()
        )
        first = [author.asc().nulls_last()]
    elif sort is BookSort.RELEASED:
        day = case((Book.release_date < UNKNOWN_DAY_FROM, Book.release_date))
        first = [day.desc().nulls_last()]
    return [*first, func.fold(Book.title), Book.id.asc()]


@router.get("/authors")
async def list_authors(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> list[AuthorSummary]:
    """All authors of the catalog in name order, with the state of their books."""
    query = select(Author).options(selectinload(Author.book_links), selectinload(Author.series))
    if q and q.strip():
        query = query.where(_holds(Author.name, q.strip()))
    authors = list(await session.scalars(query))
    state = await _state(session)
    summaries = [
        AuthorSummary(
            **state.count(link.book_id for link in author.book_links).model_dump(),
            id=author.id,
            name=author.name,
            image_url=author.image_url,
            monitored=author.monitored,
            series=len(author.series),
            added_at=state.last_added(link.book_id for link in author.book_links),
        )
        for author in authors
    ]
    return sorted(summaries, key=lambda author: (author.name.casefold(), author.id))


@router.get("/authors/{author_id}")
async def get_author(author_id: int, session: SessionDep, store: SettingsStoreDep) -> AuthorDetail:
    author = await session.scalar(
        select(Author)
        .where(Author.id == author_id)
        .options(
            selectinload(Author.series).selectinload(Series.book_links),
            selectinload(Author.book_links)
            .selectinload(BookAuthor.book)
            .options(*book_load_options()),
        )
    )
    if author is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Autor {author_id} gibt es nicht")
    books = [link.book for link in author.book_links]
    series_book_ids = [link.book_id for series in author.series for link in series.book_links]
    state = await _state(
        session, [book.id for book in books] + series_book_ids, store.current.audiobookshelf
    )
    series_wishes = await _series_wishes(session, [series.id for series in author.series])
    standalone = sorted(
        (book for book in books if not book.series_links),
        key=lambda book: (book.title.casefold(), book.id),
    )
    return AuthorDetail(
        **state.count(book.id for book in books).model_dump(),
        id=author.id,
        name=author.name,
        image_url=author.image_url,
        description=author.description,
        monitored=author.monitored,
        monitoring=author_monitoring(author),
        series=len(author.series),
        added_at=state.last_added(book.id for book in books),
        series_list=sorted(
            (
                _series_summary(series, state, series_wishes.get(series.id))
                for series in author.series
            ),
            key=lambda series: (series.name.casefold(), series.language, series.id),
        ),
        standalone=[state.book(book) for book in standalone],
        library_url=await author_link(session, store.current.audiobookshelf, author),
    )


@router.get("/books")
async def list_books(
    session: SessionDep,
    store: SettingsStoreDep,
    state: BookState | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    language: Language | None = None,
    sort: BookSort = BookSort.TITLE,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[LibraryBook]:
    """Books of the catalog, by title unless ``sort`` says otherwise. ``q`` matches title,
    subtitle and author."""
    query = select(Book).options(*book_load_options())
    if q and q.strip():
        term = q.strip()
        by_author = (
            select(BookAuthor.book_id)
            .join(Author, BookAuthor.author_id == Author.id)
            .where(_holds(Author.name, term))
        )
        query = query.where(
            _holds(Book.title, term) | _holds(Book.subtitle, term) | Book.id.in_(by_author)
        )
    if language is not None:
        query = query.where(Book.language == language)
    owned = _owned_items().with_only_columns(LibraryItem.book_id).order_by(None)
    wished = _open_book_wishes().with_only_columns(Wish.book_id).order_by(None)
    if state is BookState.OWNED:
        query = query.where(Book.id.in_(owned))
    elif state is BookState.WISHED:
        query = query.where(Book.id.in_(wished), Book.id.not_in(owned))
    elif state is BookState.MISSING:
        query = query.where(Book.id.not_in(owned), Book.id.not_in(wished))
    query = query.order_by(*_book_order(sort)).limit(limit).offset(offset)
    books = list(await session.scalars(query))
    book_state = await _state(session, [book.id for book in books], store.current.audiobookshelf)
    return [book_state.book(book) for book in books]


# --- calendar and wanted list (AP-087) ----------------------------------------------------


class CalendarEntry(LibraryBook):
    release_date: date
    monitored: bool
    """A monitored series or author covers the book: it is wished on its release day."""


WANTED_STATUSES = (WishStatus.PENDING, WishStatus.SEARCHING, WishStatus.NOT_FOUND)
"""Book wishes that wait for a release."""


class WantedEntry(BaseModel):
    wish_id: int
    status: WishStatus
    status_message: str | None
    book: BookSummary
    release_date: date | None
    waiting_for_release: bool
    """Announced, not out yet: the regular search waits for the release day."""
    last_searched_at: datetime | None
    next_search_at: datetime | None
    """When the regular search looks again. ``None``: soon, or on the release day."""


@router.get("/calendar")
async def calendar(
    session: SessionDep,
    store: SettingsStoreDep,
    days_back: Annotated[int, Query(ge=0, le=365)] = 30,
    days_ahead: Annotated[int, Query(ge=1, le=730)] = 365,
) -> list[CalendarEntry]:
    """Books of the catalog released lately or announced, by release date.

    The catalog holds what was wished, what is in the library with its series, and what
    monitoring found, so these are the releases that concern the library.
    """
    today = utcnow().date()
    books = list(
        await session.scalars(
            select(Book)
            .where(
                Book.release_date >= today - timedelta(days=days_back),
                Book.release_date <= today + timedelta(days=days_ahead),
            )
            .options(*book_load_options())
            .order_by(Book.release_date, Book.title, Book.id)
        )
    )
    state = await _state(session, [book.id for book in books], store.current.audiobookshelf)
    return [
        CalendarEntry(
            **state.book(book).model_dump(exclude={"release_date"}),
            release_date=book.release_date,
            monitored=is_watched(book),
        )
        for book in books
        if book.release_date is not None
    ]


@router.get("/wanted")
async def wanted(session: SessionDep, store: SettingsStoreDep) -> list[WantedEntry]:
    """Book wishes still waiting for a release: the longest unsearched first, announced books
    last."""
    today = utcnow().date()
    interval = timedelta(hours=store.current.search.interval_hours)
    wishes = list(
        await session.scalars(
            select(Wish)
            .where(Wish.book_id.is_not(None), Wish.status.in_(WANTED_STATUSES))
            .options(selectinload(Wish.book).options(*book_load_options()))
        )
    )
    entries = []
    for wish in wishes:
        book = wish.book
        if book is None:
            continue
        waiting = book.release_date is not None and book.release_date > today
        entries.append(
            WantedEntry(
                wish_id=wish.id,
                status=wish.status,
                status_message=wish.status_message,
                book=book_summary(book),
                release_date=book.release_date,
                waiting_for_release=waiting,
                last_searched_at=wish.last_searched_at,
                next_search_at=(
                    wish.last_searched_at + interval
                    if wish.last_searched_at is not None and not waiting
                    else None
                ),
            )
        )
    return sorted(
        entries,
        key=lambda entry: (
            entry.waiting_for_release,
            entry.release_date if entry.waiting_for_release else date.min,
            entry.last_searched_at is not None,
            entry.last_searched_at or datetime.min,
            entry.wish_id,
        ),
    )
