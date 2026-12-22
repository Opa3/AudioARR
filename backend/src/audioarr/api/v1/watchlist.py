"""Watchlist and followed series of the logged-in person (AP-182, ``docs/portal.md``).

Everyone sees and changes only their own list. Putting a book on it needs ``request``,
following a series ``request_series`` (admins may everything). The API key has no list.
"""

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.api.deps import CurrentUserDep, MetadataDep, SessionDep
from audioarr.api.roles import for_users
from audioarr.core.auth import AuthMethod, Principal
from audioarr.core.catalog import CatalogError, add_edition, add_series
from audioarr.core.permissions import Permission
from audioarr.core.users import find_user
from audioarr.core.watchlist import (
    State,
    WatchlistError,
    add_book,
    follow_series,
    remove_item,
    state_of,
    unfollow_series,
)
from audioarr.core.wishes import owned_item
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    BookAuthor,
    Edition,
    Series,
    SeriesBook,
    SeriesFollow,
    User,
    WatchlistItem,
)
from audioarr.integrations.base import IntegrationError

router = APIRouter()

Asin = Annotated[str, Field(min_length=10, max_length=10)]


class WatchedBook(BaseModel):
    id: int
    title: str
    authors: list[str]
    language: str
    release_date: date | None
    asin: str | None
    """An edition to link to, the one with a cover first."""
    cover_url: str | None
    series: str | None
    position: str | None


class WatchlistItemOut(BaseModel):
    id: int
    book: WatchedBook
    state: State
    """``upcoming``: comes out later (and is requested then, with ``request_on_release``);
    ``released``: out, request it yourself; ``requested``: there is an open wish; ``owned``:
    in the library."""
    request_on_release: bool
    """The release day asks for the book. ``false``: only kept in mind ("Für später
    merken")."""
    wish_id: int | None
    """The open wish for the book, if there is one."""
    from_series: str | None
    """Put there because the person follows this series."""
    added_at: datetime
    outcome: str | None
    """What happened on the release day (``requested``, ``wished``, ``owned``,
    ``not_allowed``), ``null`` before."""


class FollowOut(BaseModel):
    id: int
    series_id: int
    asin: str | None
    name: str
    language: str
    followed_at: datetime


class WatchKeys(BaseModel):
    """What the covers need to show "watched" without asking per book."""

    items: dict[str, int]
    """Edition ASIN → watchlist item, for every edition of every watched book."""
    series: dict[str, int]
    """Series ASIN → follow."""


class WatchBody(BaseModel):
    edition_asin: Asin
    request_on_release: bool = True
    """``false``: only keep it in mind, the release day asks for nothing. A book already on
    the list keeps its entry as it is."""


class FollowBody(BaseModel):
    series_asin: Asin


async def _row(session: AsyncSession, principal: Principal) -> User | None:
    if principal.method is AuthMethod.API_KEY:
        return None
    return await find_user(session, principal.name)


async def _own(session: AsyncSession, principal: Principal) -> User:
    user = await _row(session, principal)
    if user is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Die Merkliste gibt es nur für angemeldete Personen"
        )
    return user


def _book_out(book: Book) -> WatchedBook:
    editions = sorted(book.editions, key=lambda edition: (edition.cover_url is None, edition.id))
    first = editions[0] if editions else None
    primary = next((link for link in book.series_links if link.is_primary), None)
    return WatchedBook(
        id=book.id,
        title=book.title,
        authors=[author.name for author in book.authors],
        language=str(book.language),
        release_date=book.release_date,
        asin=first.asin if first else None,
        cover_url=first.cover_url if first else None,
        series=primary.series.name if primary else None,
        position=primary.position if primary else None,
    )


async def _item_out(
    session: AsyncSession, item: WatchlistItem, login: str, today: date
) -> WatchlistItemOut:
    state, wish = await state_of(session, item, login, today=today)
    from_series = None
    if item.series_id is not None:
        series = await session.get(Series, item.series_id)
        from_series = series.name if series else None
    return WatchlistItemOut(
        id=item.id,
        book=_book_out(item.book),
        state=state,
        request_on_release=item.request_on_release,
        wish_id=wish.id if wish else None,
        from_series=from_series,
        added_at=item.created_at,
        outcome=item.outcome,
    )


_ITEM_OPTIONS = (
    selectinload(WatchlistItem.book).selectinload(Book.editions),
    selectinload(WatchlistItem.book)
    .selectinload(Book.series_links)
    .selectinload(SeriesBook.series),
    selectinload(WatchlistItem.book)
    .selectinload(Book.author_links)
    .selectinload(BookAuthor.author),
)


async def _load(session: AsyncSession, item_id: int) -> WatchlistItem:
    item = await session.scalar(
        select(WatchlistItem)
        .where(WatchlistItem.id == item_id)
        .options(*_ITEM_OPTIONS)
        .execution_options(populate_existing=True)
    )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nicht auf der Merkliste")
    return item


@router.get("")
@for_users
async def list_watchlist(session: SessionDep, user: CurrentUserDep) -> list[WatchlistItemOut]:
    """The own watchlist, next release first, books that are out after them."""
    row = await _row(session, user)
    if row is None:
        return []
    today = utcnow().date()
    items = await session.scalars(
        select(WatchlistItem)
        .join(Book, Book.id == WatchlistItem.book_id)
        .where(WatchlistItem.user_id == row.id)
        .options(*_ITEM_OPTIONS)
        .order_by(Book.release_date.is_(None), Book.release_date, WatchlistItem.id)
    )
    return [await _item_out(session, item, row.login, today) for item in items]


@router.get("/keys")
@for_users
async def watch_keys(session: SessionDep, user: CurrentUserDep) -> WatchKeys:
    """Watched editions and followed series by ASIN, for the buttons on covers."""
    row = await _row(session, user)
    if row is None:
        return WatchKeys(items={}, series={})
    editions = await session.execute(
        select(Edition.asin, WatchlistItem.id)
        .join(WatchlistItem, WatchlistItem.book_id == Edition.book_id)
        .where(WatchlistItem.user_id == row.id, Edition.asin.is_not(None))
    )
    follows = await session.execute(
        select(Series.audible_id, SeriesFollow.id)
        .join(SeriesFollow, SeriesFollow.series_id == Series.id)
        .where(SeriesFollow.user_id == row.id, Series.audible_id.is_not(None))
    )
    return WatchKeys(
        items={asin: item_id for asin, item_id in editions if asin},
        series={asin: follow_id for asin, follow_id in follows if asin},
    )


@router.post("", status_code=status.HTTP_201_CREATED)
@for_users
async def watch(
    body: WatchBody, session: SessionDep, metadata: MetadataDep, user: CurrentUserDep
) -> WatchlistItemOut:
    """Put a book on the own watchlist ("Merken"). Needs ``request``. 409 if it is owned.
    With ``request_on_release: false`` it is only kept in mind ("Für später merken")."""
    if not user.can(Permission.REQUEST):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Merken darf nur, wer anfragen darf")
    row = await _own(session, user)
    try:
        found = await metadata.get_edition(body.edition_asin)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Audible kennt {body.edition_asin} nicht")
    try:
        edition = await add_edition(session, found)
        if await owned_item(session, edition.book_id) is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Das Buch ist schon in der Bibliothek")
        item = await add_book(
            session, row, edition.book, request_on_release=body.request_on_release
        )
    except (CatalogError, WatchlistError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await session.commit()
    return await _item_out(session, await _load(session, item.id), row.login, utcnow().date())


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def unwatch(item_id: int, session: SessionDep, user: CurrentUserDep) -> Response:
    """Take a book off the own watchlist."""
    row = await _own(session, user)
    if not await remove_item(session, row, item_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nicht auf der Merkliste")
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _follow_out(follow: SeriesFollow) -> FollowOut:
    return FollowOut(
        id=follow.id,
        series_id=follow.series_id,
        asin=follow.series.audible_id,
        name=follow.series.name,
        language=str(follow.series.language),
        followed_at=follow.created_at,
    )


@router.get("/series")
@for_users
async def list_follows(session: SessionDep, user: CurrentUserDep) -> list[FollowOut]:
    """The series the person follows."""
    row = await _row(session, user)
    if row is None:
        return []
    follows = await session.scalars(
        select(SeriesFollow)
        .where(SeriesFollow.user_id == row.id)
        .options(selectinload(SeriesFollow.series))
        .order_by(SeriesFollow.id)
    )
    return [_follow_out(follow) for follow in follows]


@router.post("/series", status_code=status.HTTP_201_CREATED)
@for_users
async def follow(
    body: FollowBody, session: SessionDep, metadata: MetadataDep, user: CurrentUserDep
) -> FollowOut:
    """Follow a series ("Serie folgen"): its new volumes go on the watchlist and are requested
    on their release day. Needs ``request_series``: who may ask for a whole series may also
    ask for the volumes that follow."""
    if not user.can(Permission.REQUEST_SERIES):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Serien folgen darf nur, wer ganze Serien anfragen darf"
        )
    row = await _own(session, user)
    try:
        found = await metadata.get_series(body.series_asin)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if found is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Audible kennt die Serie {body.series_asin} nicht"
        )
    try:
        series = await add_series(session, found)
        followed = await follow_series(session, row, series, today=utcnow().date())
    except (CatalogError, WatchlistError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await session.commit()
    return _follow_out(followed)


@router.delete("/series/{follow_id}", status_code=status.HTTP_204_NO_CONTENT)
@for_users
async def unfollow(follow_id: int, session: SessionDep, user: CurrentUserDep) -> Response:
    """Stop following. Volumes it put on the list that are not out yet go too."""
    row = await _own(session, user)
    if not await unfollow_series(session, row, follow_id, today=utcnow().date()):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dieser Serie folgst du nicht")
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
