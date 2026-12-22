"""Catalog: search Audible, show books and series with what is owned and wished."""

import asyncio
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from audioarr.api.deps import CurrentUserDep, MetadataDep, SessionDep, SettingsStoreDep
from audioarr.api.roles import for_users
from audioarr.api.v1.monitoring import MonitoringOut, series_monitoring
from audioarr.api.v1.schemas import BookSummary, EditionOut, SeriesRefOut, WishRef
from audioarr.api.v1.views import book_load_options, book_summary
from audioarr.core.catalog import is_omnibus_position, known_books
from audioarr.core.library.links import book_links, series_link
from audioarr.core.library.unlocks import locked_books
from audioarr.core.questions import asking_wishes
from audioarr.core.settings import AppSettings
from audioarr.core.suggestions import suggest
from audioarr.core.types import EditionKind, Language
from audioarr.core.upgrades import upgradable_books
from audioarr.core.users import can_request
from audioarr.core.wishes import OPEN_STATUSES
from audioarr.db.base import utcnow
from audioarr.db.models import Book, LibraryItem, Series, SeriesBook, Wish
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

router = APIRouter()


class ProviderSeriesRef(BaseModel):
    name: str
    position: str | None
    asin: str | None


class CatalogHit(BaseModel):
    """One edition as the metadata provider knows it, with what AudioARR knows about it."""

    asin: str
    title: str
    subtitle: str | None
    authors: list[str]
    narrators: list[str]
    series: list[ProviderSeriesRef]
    language: Language | None
    abridged: bool | None
    kind: EditionKind | None
    runtime_minutes: int | None
    release_date: date | None
    cover_url: str | None
    book_id: int | None
    """The book in the catalog, if this edition is known."""
    wish: WishRef | None
    """An open wish for the book."""
    owned: bool
    """The book is in the library."""
    locked: bool = False
    """In the library, but the viewer's account in Audiobookshelf does not show it: AudioARR
    limits the account to the viewer's own books (``audiobookshelf.only_own_books``) and this
    one is not theirs yet. ``POST /unlocks`` changes that."""
    library_url: str | None = None
    """The book in Audiobookshelf, if it is there (AP-191); ``None`` while ``locked``, the
    viewer's account could not open it."""
    source: str = "audible"
    """``audiobookshelf`` if Audible did not answer and the search of Audiobookshelf did."""


class SeriesHit(BaseModel):
    """A series found through the books of a search."""

    asin: str
    name: str
    language: Language | None
    authors: list[str]
    cover_url: str | None
    """Cover of the lowest volume among the hits."""
    matches: int
    """Books of this series among the hits."""
    volumes: int | None
    """Volumes Audible lists for the series, if it could be asked."""
    series_id: int | None
    """The series in the catalog, if known."""
    wish: WishRef | None
    """An open wish for the whole series."""


class SeriesPreview(BaseModel):
    asin: str
    name: str
    language: Language | None
    series_id: int | None
    """The series in the catalog, if known."""
    wish: WishRef | None
    volumes: list[CatalogHit]
    """In reading order."""
    missing: int
    """Volumes that a series wish would ask for (not owned, not wished, no omnibus)."""


class LibraryItemRef(BaseModel):
    id: int
    path: str
    managed: bool
    abs_item_id: str | None


class BookDetail(BookSummary):
    description: str | None
    release_date: date | None
    editions: list[EditionOut]
    wishes: list[WishRef]
    library_items: list[LibraryItemRef]
    library_url: str | None = None
    """The book in Audiobookshelf (AP-191)."""


class SeriesVolume(BaseModel):
    position: str | None
    position_locked: bool = False
    """Set by hand: fetching the series from Audible keeps it."""
    book: BookSummary
    owned: bool
    wish: WishRef | None
    upgradable: bool = False
    """Owned, without an open wish, and below its quality profile."""
    library_url: str | None = None
    """The book in Audiobookshelf (AP-191)."""


class SeriesDetail(SeriesRefOut):
    author_id: int
    audible_id: str | None
    original_series_id: int | None
    monitored: bool
    monitoring: MonitoringOut
    """Whether new volumes are wished on their own, since when and with which profile."""
    wish: WishRef | None
    volumes: list[SeriesVolume]
    library_url: str | None = None
    """The series in Audiobookshelf, once a scan saw it there (AP-191)."""


# --- lookups shared by the endpoints ------------------------------------------------------


def wish_ref(wish: Wish, viewer: str | None, *, root_requester: str | None = None) -> WishRef:
    """``mine``: ``viewer`` asked for the wish or for its series (``root_requester``).
    ``asks_you`` comes from ``mark_asking``."""
    mine = viewer is not None and viewer in (wish.requested_by, root_requester)
    return WishRef(id=wish.id, status=wish.status, mine=mine)


async def mark_asking(session: AsyncSession, refs: Iterable[WishRef | None]) -> None:
    """Set ``asks_you`` on the refs that are ``mine`` and have a question waiting."""
    own = [ref for ref in refs if ref is not None and ref.mine]
    if not own:
        return
    asking = await asking_wishes(session, [ref.id for ref in own], today=utcnow().date())
    for ref in own:
        ref.asks_you = ref.id in asking


async def _state_by_book(
    session: AsyncSession, book_ids: Iterable[int], *, viewer: str | None = None
) -> tuple[dict[int, WishRef], set[int]]:
    """Open wishes and library state per book. ``viewer``: the login whose wishes are
    ``mine``."""
    ids = list(set(book_ids))
    if not ids:
        return {}, set()
    root = aliased(Wish)
    rows = await session.execute(
        select(Wish, root.requested_by)
        .outerjoin(root, root.id == Wish.parent_id)
        .where(Wish.book_id.in_(ids), Wish.status.in_(OPEN_STATUSES))
        .order_by(Wish.id)
    )
    open_wishes: dict[int, WishRef] = {}
    for wish, root_requester in rows:
        if wish.book_id is not None:
            open_wishes.setdefault(
                wish.book_id, wish_ref(wish, viewer, root_requester=root_requester)
            )
    await mark_asking(session, open_wishes.values())
    owned = set(
        await session.scalars(
            select(LibraryItem.book_id).where(
                LibraryItem.book_id.in_(ids), LibraryItem.is_missing.is_(False)
            )
        )
    )
    return open_wishes, {book_id for book_id in owned if book_id is not None}


async def _hits(
    session: AsyncSession,
    editions: list[EditionMetadata],
    settings: AppSettings,
    *,
    viewer: str | None,
) -> list[CatalogHit]:
    """``viewer``: the login whose wishes are ``mine``, and whose account in Audiobookshelf
    decides ``locked``."""
    asins = [edition.asin or edition.provider_id for edition in editions]
    # Also productions AudioARR has not seen yet of a book it knows: asking for one of those
    # would be refused as owned or wished, so the hit says so up front.
    known = await known_books(session, editions)
    open_wishes, owned = await _state_by_book(session, known.values(), viewer=viewer)
    links = await book_links(session, settings.audiobookshelf, owned)
    locked = await locked_books(session, viewer, owned, lock=can_request(settings))
    hits = []
    for edition, asin in zip(editions, asins, strict=True):
        book_id = known.get(asin)
        hits.append(
            CatalogHit(
                asin=asin,
                title=edition.title,
                subtitle=edition.subtitle,
                authors=edition.authors,
                narrators=edition.narrators,
                series=[
                    ProviderSeriesRef(name=ref.name, position=ref.position, asin=ref.provider_id)
                    for ref in edition.series
                ],
                language=edition.language,
                abridged=edition.abridged,
                kind=edition.kind,
                runtime_minutes=edition.runtime_minutes,
                release_date=edition.release_date,
                cover_url=edition.cover_url,
                book_id=book_id,
                wish=open_wishes.get(book_id) if book_id is not None else None,
                owned=book_id in owned,
                locked=book_id in locked,
                library_url=(
                    links.get(book_id) if book_id is not None and book_id not in locked else None
                ),
                source=edition.provider,
            )
        )
    return hits


async def _open_series_wish(
    session: AsyncSession, series_id: int, *, viewer: str | None = None
) -> WishRef | None:
    wish = await session.scalar(
        select(Wish).where(Wish.series_id == series_id, Wish.status.in_(OPEN_STATUSES))
    )
    if wish is None:
        return None
    ref = wish_ref(wish, viewer)
    await mark_asking(session, [ref])
    return ref


@dataclass
class _SeriesGroup:
    asin: str
    name: str
    first_seen: int
    editions: list[tuple[float, EditionMetadata]] = field(default_factory=list)

    def language(self) -> Language | None:
        counts = Counter(edition.language for _, edition in self.editions if edition.language)
        return counts.most_common(1)[0][0] if counts else None

    def authors(self) -> list[str]:
        counts = Counter(author for _, edition in self.editions for author in edition.authors)
        return [author for author, _ in counts.most_common(3)]

    def cover_url(self) -> str | None:
        for _, edition in sorted(self.editions, key=lambda item: item[0]):
            if edition.cover_url:
                return edition.cover_url
        return None


def _position_key(position: str | None) -> float:
    """``"2"`` and ``"2.5"`` sort as numbers, ``"1-3"`` by its first number, others last."""
    if not position:
        return float("inf")
    head = position.replace(",", ".").split("-")[0].strip()
    try:
        return float(head)
    except ValueError:
        return float("inf")


def _group_by_series(editions: list[EditionMetadata]) -> list[_SeriesGroup]:
    groups: dict[str, _SeriesGroup] = {}
    for index, edition in enumerate(editions):
        for ref in edition.series:
            if not ref.provider_id:
                continue
            group = groups.setdefault(
                ref.provider_id, _SeriesGroup(asin=ref.provider_id, name=ref.name, first_seen=index)
            )
            group.editions.append((_position_key(ref.position), edition))
    return list(groups.values())


def _rank(groups: list[_SeriesGroup], query: str) -> list[_SeriesGroup]:
    """Series whose name holds the words of the query first, then by hits, then by order."""
    words = query.casefold().split()

    def named(group: _SeriesGroup) -> int:
        name = group.name.casefold()
        return sum(word in name for word in words)

    return sorted(groups, key=lambda g: (-named(g), -len(g.editions), g.first_seen))


async def _volume_count(
    metadata: MetadataProvider, asin: str, language: Language | None
) -> int | None:
    try:
        found = await metadata.get_series(asin, language=language)
    except IntegrationError:
        return None
    if found is None:
        return None
    return sum(
        1
        for edition in found.editions
        if found.language is None or edition.language is found.language
    )


# --- endpoints ----------------------------------------------------------------------------


@router.get("/catalog/search")
@for_users
async def search(
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    language: Language | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[CatalogHit]:
    """Search Audible. Unabridged editions come first."""
    try:
        editions = await metadata.search(q, language=language, limit=limit)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    return await _hits(session, editions, store.current, viewer=user.name)


class SearchSuggestion(BaseModel):
    suggestion: str | None
    """A known title, author or series close to the query; ``None``: nothing to suggest."""


@router.get("/catalog/suggest")
@for_users
async def suggest_spelling(
    session: SessionDep, q: Annotated[str, Query(min_length=1, max_length=200)]
) -> SearchSuggestion:
    """“Meintest du …?” for a search without hits, from the names in the catalog."""
    return SearchSuggestion(suggestion=await suggest(session, q))


@router.get("/catalog/series-search")
@for_users
async def search_series(
    session: SessionDep,
    metadata: MetadataDep,
    user: CurrentUserDep,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    language: Language | None = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> list[SeriesHit]:
    """Search series. Audible has no series search, so the series come from the books found
    for ``q``: every series of a hit counts, those with the words in their name come first."""
    try:
        editions = await metadata.search(q, language=language, limit=50)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    groups = _rank(_group_by_series(editions), q)[:limit]
    languages = [group.language() for group in groups]
    volumes = await asyncio.gather(
        *(
            _volume_count(metadata, group.asin, lang)
            for group, lang in zip(groups, languages, strict=True)
        )
    )
    known: dict[tuple[str, Language], Series] = {}
    asins = [group.asin for group in groups]
    if asins:
        for row in await session.scalars(select(Series).where(Series.audible_id.in_(asins))):
            if row.audible_id is not None:
                known[(row.audible_id, row.language)] = row
    hits = []
    for group, lang, count in zip(groups, languages, volumes, strict=True):
        series = known.get((group.asin, lang)) if lang is not None else None
        hits.append(
            SeriesHit(
                asin=group.asin,
                name=group.name,
                language=lang,
                authors=group.authors(),
                cover_url=group.cover_url(),
                matches=len(group.editions),
                volumes=count,
                series_id=series.id if series else None,
                wish=(
                    await _open_series_wish(session, series.id, viewer=user.name)
                    if series
                    else None
                ),
            )
        )
    return hits


@router.get("/catalog/series/{asin}")
@for_users
async def series_preview(
    asin: str,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    language: Language | None = None,
) -> SeriesPreview:
    """All volumes of a series at Audible, before wishing it. Saves nothing."""
    try:
        found = await metadata.get_series(asin, language=language)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Audible kennt die Serie {asin} nicht")
    series_language = found.language
    volumes = [
        edition
        for edition in found.editions
        if series_language is None or edition.language is series_language
    ]
    hits = await _hits(session, volumes, store.current, viewer=user.name)
    series = None
    if series_language is not None:
        series = await session.scalar(
            select(Series).where(Series.audible_id == asin, Series.language == series_language)
        )
    missing = sum(
        1
        for hit in hits
        if not hit.owned
        and hit.wish is None
        and hit.series
        and hit.series[0].position
        and not is_omnibus_position(hit.series[0].position)
    )
    return SeriesPreview(
        asin=asin,
        name=found.name,
        language=series_language,
        series_id=series.id if series else None,
        wish=await _open_series_wish(session, series.id, viewer=user.name) if series else None,
        volumes=hits,
        missing=missing,
    )


@router.get("/books/{book_id}")
async def get_book(book_id: int, session: SessionDep, store: SettingsStoreDep) -> BookDetail:
    book = await session.scalar(
        select(Book).where(Book.id == book_id).options(*book_load_options())
    )
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {book_id} gibt es nicht")
    wishes = await session.scalars(
        select(Wish).where(Wish.book_id == book_id).order_by(Wish.created_at.desc())
    )
    items = await session.scalars(
        select(LibraryItem).where(LibraryItem.book_id == book_id).order_by(LibraryItem.id)
    )
    summary = book_summary(book)
    links = await book_links(session, store.current.audiobookshelf, [book_id])
    return BookDetail(
        **summary.model_dump(),
        description=book.description,
        release_date=book.release_date,
        editions=[EditionOut.model_validate(edition) for edition in book.editions],
        wishes=[WishRef(id=wish.id, status=wish.status) for wish in wishes],
        library_items=[
            LibraryItemRef(
                id=item.id, path=item.path, managed=item.managed, abs_item_id=item.abs_item_id
            )
            for item in items
        ],
        library_url=links.get(book_id),
    )


@router.get("/series/{series_id}")
async def get_series(series_id: int, session: SessionDep, store: SettingsStoreDep) -> SeriesDetail:
    series = await session.scalar(
        select(Series)
        .where(Series.id == series_id)
        .options(
            selectinload(Series.book_links)
            .selectinload(SeriesBook.book)
            .options(*book_load_options())
        )
    )
    if series is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Serie {series_id} gibt es nicht")
    links = sorted(
        series.book_links,
        key=lambda link: (link.position_sort is None, link.position_sort or 0.0, link.book_id),
    )
    open_wishes, owned = await _state_by_book(session, (link.book_id for link in links))
    upgradable = await upgradable_books(session, owned)
    abs_settings = store.current.audiobookshelf
    links_by_book = await book_links(session, abs_settings, owned)
    return SeriesDetail(
        id=series.id,
        name=series.name,
        language=series.language,
        author_id=series.author_id,
        audible_id=series.audible_id,
        original_series_id=series.original_series_id,
        monitored=series.monitored,
        monitoring=series_monitoring(series),
        wish=await _open_series_wish(session, series.id),
        volumes=[
            SeriesVolume(
                position=link.position,
                position_locked=link.position_locked,
                book=book_summary(link.book),
                owned=link.book_id in owned,
                wish=open_wishes.get(link.book_id),
                upgradable=link.book_id in upgradable and link.book_id not in open_wishes,
                library_url=links_by_book.get(link.book_id),
            )
            for link in links
        ],
        library_url=await series_link(session, abs_settings, series) if owned else None,
    )
