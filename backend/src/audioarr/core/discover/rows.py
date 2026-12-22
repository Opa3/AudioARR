"""The rows of covers on the discover page (AP-170, ``docs/entdecken.md``).

Each row is a list of editions, so the API can mark every one the same way (in the library,
wished, missing). Two kinds of sources:

- The catalog of the metadata provider, through ``CatalogBrowser``: best sellers, and from
  them the new and the announced ones, and the new books of favourite narrators. Without a
  provider that can browse, these rows stay empty.
- AudioARR's own database: new volumes of series in the library, books added to the library
  last, the newest wishes. They show the edition AudioARR knows, so a book without an ASIN
  (found through Audiobookshelf only) is left out: the detail pages need one.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import Exists, exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, selectinload
from sqlalchemy.orm.strategy_options import _AbstractLoad

from audioarr.core.catalog import is_omnibus_position, rank_editions
from audioarr.core.settings import DiscoverRow
from audioarr.core.types import UNKNOWN_DAY_FROM, Language, known_day
from audioarr.db.models import (
    Book,
    BookAuthor,
    Edition,
    FavoriteNarrator,
    LibraryItem,
    SeriesBook,
    User,
    Wish,
    WishStatus,
)
from audioarr.integrations.metadata.base import (
    BrowseOrder,
    CatalogBrowser,
    EditionMetadata,
    SeriesRef,
)

BEST_SELLER_PAGES = 4
"""Pages of 50 best sellers the rows "new", "popular" and "upcoming" are taken from."""
NEW_RELEASE_DAYS = 90
SERIES_NEWS_DAYS = 365
"""How far back a volume of a series in the library still counts as new."""
NARRATOR_NEWS_DAYS = 365
MAX_FAVORITE_NARRATORS = 10
"""Narrators asked for the row of favourites, the ones followed last first."""
_PAGE_SIZE = 50


@dataclass(frozen=True)
class Viewer:
    """Who looks at the page."""

    login: str
    is_admin: bool
    user_id: int | None
    """Row in ``users``; ``None`` for the API key, which never logs in."""


@dataclass(frozen=True)
class RowRequest:
    row: DiscoverRow
    language: Language
    viewer: Viewer
    today: date
    limit: int = 20


async def load_row(
    session: AsyncSession, browser: CatalogBrowser | None, request: RowRequest
) -> list[EditionMetadata]:
    """The editions of one row, at most ``request.limit``, all in ``request.language``.

    Raises ``IntegrationError`` when the provider fails for a row that needs it.
    """
    row = request.row
    if row in _CATALOG_ROWS:
        if browser is None:
            return []
        best = await best_sellers(browser, request.language)
        editions = _pick_best_sellers(row, best, request.today)
    elif row is DiscoverRow.FAVORITE_NARRATORS:
        if browser is None or request.viewer.user_id is None:
            return []
        names = await favorite_narrators(session, request.viewer.user_id)
        editions = await narrator_news(
            browser, names[:MAX_FAVORITE_NARRATORS], request.language, request.today
        )
    elif row is DiscoverRow.NEW_IN_SERIES:
        editions = await _new_in_series(session, request)
    elif row is DiscoverRow.RECENTLY_ADDED:
        editions = await _recently_added(session, request)
    else:
        editions = await _recent_requests(session, request)
    return editions[: request.limit]


# --- from the provider's catalog ----------------------------------------------------------

_CATALOG_ROWS = frozenset({DiscoverRow.NEW_RELEASES, DiscoverRow.POPULAR, DiscoverRow.UPCOMING})


async def best_sellers(browser: CatalogBrowser, language: Language) -> list[EditionMetadata]:
    """The first pages of best sellers in ``language``, each edition once.

    One after the other: the provider limits its requests anyway and keeps the pages for hours.
    """
    seen: dict[str, EditionMetadata] = {}
    for page in range(BEST_SELLER_PAGES):
        found = await browser.browse(
            language=language, order=BrowseOrder.POPULAR, page=page, limit=_PAGE_SIZE
        )
        for edition in found:
            seen.setdefault(edition.provider_id, edition)
        if len(found) < _PAGE_SIZE // 2:
            # The marketplace sells few books in this language; later pages add little.
            break
    return list(seen.values())


def _pick_best_sellers(
    row: DiscoverRow, editions: Sequence[EditionMetadata], today: date
) -> list[EditionMetadata]:
    if row is DiscoverRow.UPCOMING:
        announced = [
            e for e in editions if (day := known_day(e.release_date)) is not None and day > today
        ]
        return sorted(announced, key=lambda e: e.release_date or today)
    released = [e for e in editions if e.release_date is None or e.release_date <= today]
    if row is DiscoverRow.POPULAR:
        return released
    since = today - timedelta(days=NEW_RELEASE_DAYS)
    new = [e for e in released if e.release_date is not None and e.release_date >= since]
    # Stable: among books of the same day the better selling one stays in front.
    return sorted(new, key=lambda e: e.release_date or since, reverse=True)


async def favorite_narrators(session: AsyncSession, user_id: int) -> list[str]:
    """Names in the order they were followed, the newest first."""
    rows = await session.scalars(
        select(FavoriteNarrator.name)
        .where(FavoriteNarrator.user_id == user_id)
        .order_by(FavoriteNarrator.created_at.desc(), FavoriteNarrator.id.desc())
    )
    return list(rows)


def reads(edition: EditionMetadata, narrator: str) -> bool:
    """``narrator`` is among the narrators of the edition (the provider's match is looser)."""
    wanted = " ".join(narrator.split()).casefold()
    return any(" ".join(name.split()).casefold() == wanted for name in edition.narrators)


async def narrator_books(
    browser: CatalogBrowser, narrator: str, language: Language, *, limit: int = 50
) -> list[EditionMetadata]:
    """What ``narrator`` reads in ``language``, newest release first."""
    found = await browser.narrator_works(narrator, language=language, limit=limit)
    return [edition for edition in found if reads(edition, narrator)]


async def narrator_news(
    browser: CatalogBrowser, narrators: Iterable[str], language: Language, today: date
) -> list[EditionMetadata]:
    """New and announced books of the narrators, newest release first."""
    since = today - timedelta(days=NARRATOR_NEWS_DAYS)
    seen: dict[str, EditionMetadata] = {}
    for name in narrators:
        for edition in await narrator_books(browser, name, language, limit=20):
            if edition.release_date is not None and edition.release_date >= since:
                seen.setdefault(edition.provider_id, edition)
    return sorted(seen.values(), key=lambda e: e.release_date or since, reverse=True)


# --- from the database --------------------------------------------------------------------


def book_options() -> list[_AbstractLoad]:
    return [
        selectinload(Book.author_links).selectinload(BookAuthor.author),
        selectinload(Book.series_links).selectinload(SeriesBook.series),
        selectinload(Book.editions),
    ]


def edition_metadata(book: Book, edition: Edition | None = None) -> EditionMetadata | None:
    """The book as the provider would describe it, with ``edition`` or the best one.

    ``None`` if that edition has no ASIN. ``book`` needs the relationships of
    ``book_options``.
    """
    if edition is None or edition.asin is None:
        edition = next((e for e in rank_editions(book.editions) if e.asin), None)
    if edition is None or edition.asin is None:
        return None
    links = sorted(book.series_links, key=lambda link: not link.is_primary)
    return EditionMetadata(
        provider=edition.metadata_source or "audible",
        provider_id=edition.asin,
        asin=edition.asin,
        title=edition.title,
        subtitle=edition.subtitle,
        authors=[link.author.name for link in book.author_links],
        narrators=list(edition.narrators),
        series=[
            SeriesRef(
                name=link.series.name, position=link.position, provider_id=link.series.audible_id
            )
            for link in links
        ],
        language=edition.language,
        abridged=edition.abridged,
        kind=edition.kind,
        runtime_minutes=edition.runtime_minutes,
        release_date=edition.release_date or book.release_date,
        publisher=edition.publisher,
        description=edition.description or book.description,
        cover_url=edition.cover_url,
        isbn=edition.isbn,
    )


def _editions_of(pairs: Iterable[tuple[Book, Edition | None]]) -> list[EditionMetadata]:
    found: dict[str, EditionMetadata] = {}
    for book, edition in pairs:
        metadata = edition_metadata(book, edition)
        if metadata is not None:
            found.setdefault(metadata.provider_id, metadata)
    return list(found.values())


def _owned(book_id: InstrumentedAttribute[int]) -> Exists:
    return exists().where(LibraryItem.book_id == book_id, LibraryItem.is_missing.is_(False))


async def _new_in_series(session: AsyncSession, request: RowRequest) -> list[EditionMetadata]:
    """Volumes of series with something in the library: not owned, released lately or soon.

    Placeholders without a release day (``types.is_undated``) are no news: there is no cover
    and no date yet. Sorted by day they would also stand before everything that is out.
    """
    in_library = (
        select(SeriesBook.series_id)
        .join(LibraryItem, LibraryItem.book_id == SeriesBook.book_id)
        .where(LibraryItem.is_missing.is_(False))
    )
    since = request.today - timedelta(days=SERIES_NEWS_DAYS)
    links = await session.scalars(
        select(SeriesBook)
        .join(Book, Book.id == SeriesBook.book_id)
        .where(
            SeriesBook.series_id.in_(in_library),
            Book.language == request.language,
            Book.release_date >= since,
            Book.release_date < UNKNOWN_DAY_FROM,
            ~_owned(Book.id),
        )
        .options(selectinload(SeriesBook.book).options(*book_options()))
        .order_by(Book.release_date.desc(), Book.id)
        .limit(request.limit * 3)
    )
    pairs = [(link.book, None) for link in links if not is_omnibus_position(link.position)]
    return _editions_of(pairs)


async def _recently_added(session: AsyncSession, request: RowRequest) -> list[EditionMetadata]:
    items = await session.scalars(
        select(LibraryItem)
        .join(Book, Book.id == LibraryItem.book_id)
        .where(LibraryItem.is_missing.is_(False), Book.language == request.language)
        .options(
            selectinload(LibraryItem.book).options(*book_options()),
            selectinload(LibraryItem.edition),
        )
        .order_by(LibraryItem.created_at.desc(), LibraryItem.id.desc())
        .limit(request.limit * 2)
    )
    return _editions_of((item.book, item.edition) for item in items if item.book is not None)


async def _recent_requests(session: AsyncSession, request: RowRequest) -> list[EditionMetadata]:
    """Book wishes, the newest first. Users only see their own (``docs/portal.md``)."""
    query = (
        select(Wish)
        .join(Book, Book.id == Wish.book_id)
        .where(
            Book.language == request.language,
            Wish.status.not_in((WishStatus.CANCELLED, WishStatus.REJECTED)),
        )
        .options(selectinload(Wish.book).options(*book_options()), selectinload(Wish.edition))
        .order_by(Wish.created_at.desc(), Wish.id.desc())
        .limit(request.limit * 2)
    )
    if not request.viewer.is_admin:
        query = query.where(Wish.requested_by == request.viewer.login)
    wishes = await session.scalars(query)
    return _editions_of((wish.book, wish.edition) for wish in wishes if wish.book is not None)


async def viewer_of(session: AsyncSession, login: str, *, is_admin: bool) -> Viewer:
    user_id = await session.scalar(select(User.id).where(User.login == login))
    return Viewer(login=login, is_admin=is_admin, user_id=user_id)
