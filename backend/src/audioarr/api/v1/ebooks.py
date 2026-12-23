"""E-book requests (``docs/ebooks.md``).

Everyone who may request audiobooks may request e-books, with the same approval rule and the
same limits. Whoever manages requests sees all of them and decides; picking a release by hand
is for admins.
"""

from collections.abc import Sequence
from contextlib import aclosing
from datetime import datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.api.deps import (
    AdaptersDep,
    CipherDep,
    CurrentUserDep,
    EbookCoversDep,
    JobsDep,
    MamDep,
    MetadataDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.api.roles import allow, for_users
from audioarr.api.v1.releases import ReleaseOut, release_out
from audioarr.connections import NotConfiguredError, download_client_for
from audioarr.core.auth import Principal
from audioarr.core.downloads import GrabError, release_protocol
from audioarr.core.ebooks.covers import cover_book
from audioarr.core.ebooks.people import followers_of, people_of
from audioarr.core.ebooks.releases import grab_release, stored_releases
from audioarr.core.ebooks.requests import (
    OPEN_STATUSES,
    WITHDRAWABLE,
    EbookError,
    EbookExistsError,
    WantedEbook,
    approve_request,
    cancel_request,
    from_edition,
    reject_request,
    request_or_join,
    retry_request,
    withdraw,
)
from audioarr.core.library.links import cover_link, item_url, web_base
from audioarr.core.permissions import Permission
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.core.types import Language
from audioarr.core.users import LimitReachedError, check_limits, find_user, limits_for
from audioarr.db.base import utcnow
from audioarr.db.models import Download, EbookFollower, EbookRequest, EbookStatus, Release
from audioarr.integrations.base import IntegrationError
from audioarr.jobs.ebooks import queue_ebook_search
from audioarr.jobs.kinds import queue_request_tags

router = APIRouter()

EbookAction = Literal["approve", "reject", "retry", "cancel"]
NOT_ALLOWED_TO_REQUEST = "Du darfst nichts anfragen"


class EbookConfig(BaseModel):
    enabled: bool
    """E-books can be requested."""
    portrait_covers: bool
    """Upright covers can be looked up (``POST /ebooks/covers``)."""


class CoverQuery(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    authors: list[Annotated[str, Field(max_length=300)]] = Field(max_length=20)
    series: str | None = Field(default=None, max_length=300)


class CoversQuery(BaseModel):
    language: Language
    query: str | None = Field(default=None, max_length=200)
    """The words that led to these books, which finds many covers with one call."""
    books: list[CoverQuery] = Field(min_length=1, max_length=100)


class CoversOut(BaseModel):
    covers: list[str | None]
    """One per book, in their order. ``null``: none known."""
    pending: bool
    """Ask again in a few seconds, more may be found."""


class EbookOut(BaseModel):
    id: int
    title: str
    authors: list[str]
    series: str | None
    series_position: str | None
    language: Language
    year: int | None
    cover_url: str | None
    """The square cover of the audiobook."""
    portrait_url: str | None
    """The upright cover of the e-book, once one is known."""
    library_url: str | None
    """The book in Audiobookshelf, to read it there. Only when it shows the book."""
    asin: str | None
    status: EbookStatus
    status_message: str | None
    """Why it waits. Without ``view_requests`` only the reason of a rejection."""
    progress: float | None
    """0 to 1 while downloading."""
    eta_seconds: int | None
    size_bytes: int | None
    """Size of the download."""
    file_format: str | None
    requested_by: str | None
    """Without ``view_requests`` only the own name."""
    followers: list[str]
    """Who asked for the same book after that. Empty without ``view_requests``."""
    created_at: datetime
    done_at: datetime | None
    ready_at: datetime | None
    """When the people who asked were told that they can read it."""
    actions: list[EbookAction]


class EbookCreate(BaseModel):
    """Either ``asin`` (a book of the catalog) or ``title``, ``author`` and ``language``."""

    asin: str | None = Field(default=None, min_length=10, max_length=10)
    title: str | None = Field(default=None, max_length=300)
    author: str | None = Field(default=None, max_length=300)
    language: Language | None = None

    @field_validator("title", "author")
    @classmethod
    def _one_line(cls, value: str | None) -> str | None:
        return " ".join((value or "").split()) or None

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        by_hand = (self.title, self.author, self.language)
        if self.asin is not None:
            if any(value is not None for value in by_hand):
                raise ValueError("asin goes without title, author and language")
        elif any(value is None for value in by_hand):
            raise ValueError("title, author and language are required without asin")
        return self


class EbookRejection(BaseModel):
    reason: str = Field(default="", max_length=500)


def _sees_all(user: Principal) -> bool:
    return user.can(Permission.VIEW_REQUESTS) or user.can(Permission.MANAGE_REQUESTS)


def _actions(request: EbookRequest, user: Principal, followers: Sequence[str]) -> list[EbookAction]:
    manages = user.can(Permission.MANAGE_REQUESTS)
    own = request.requested_by == user.name or user.name in followers
    actions: list[EbookAction] = []
    if manages and request.status is EbookStatus.AWAITING_APPROVAL:
        actions += ["approve", "reject"]
    if manages and request.status in (
        EbookStatus.NOT_FOUND,
        EbookStatus.FAILED,
        EbookStatus.CANCELLED,
    ):
        actions.append("retry")
    if (manages and request.status in OPEN_STATUSES) or (own and request.status in WITHDRAWABLE):
        actions.append("cancel")
    return actions


async def _outs(
    session: AsyncSession, rows: list[EbookRequest], user: Principal, settings: AppSettings
) -> list[EbookOut]:
    ids = [row.download_id for row in rows if row.download_id is not None]
    downloads = {
        download.id: download
        for download in await session.scalars(select(Download).where(Download.id.in_(ids)))
    }
    followers = await followers_of(session, [row.id for row in rows])
    library = web_base(settings.audiobookshelf)
    sees_all = _sees_all(user)
    outs = []
    for row in rows:
        download = downloads.get(row.download_id) if row.download_id is not None else None
        loading = download is not None and row.status is EbookStatus.DOWNLOADING
        others = followers.get(row.id, [])
        shown = row.abs_item_id if row.status is EbookStatus.DONE else None
        portrait = row.portrait_url
        if portrait is None and library and shown:
            portrait = cover_link(library, shown)  # taken from the file itself
        outs.append(
            EbookOut(
                id=row.id,
                title=row.title,
                authors=list(row.authors),
                series=row.series,
                series_position=row.series_position,
                language=row.language,
                year=row.year,
                cover_url=row.cover_url,
                portrait_url=portrait,
                library_url=item_url(library, shown) if library and shown else None,
                asin=row.asin,
                status=row.status,
                status_message=row.status_message
                if sees_all or row.status is EbookStatus.REJECTED
                else None,
                progress=download.progress if download and loading else None,
                eta_seconds=download.eta_seconds if download and loading else None,
                size_bytes=download.size_bytes if download else None,
                file_format=row.file_format,
                requested_by=row.requested_by
                if sees_all or row.requested_by == user.name
                else None,
                followers=others if sees_all else [],
                created_at=row.created_at,
                done_at=row.done_at,
                ready_at=row.ready_at,
                actions=_actions(row, user, others),
            )
        )
    return outs


async def _out(
    session: AsyncSession, row: EbookRequest, user: Principal, store: SettingsStore
) -> EbookOut:
    return (await _outs(session, [row], user, store.current))[0]


async def _load(session: AsyncSession, request_id: int, user: Principal) -> EbookRequest:
    """The request; someone who does not see all of them only finds their own."""
    row = await session.get(EbookRequest, request_id)
    if row is None or not (_sees_all(user) or user.name in await people_of(session, row)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Anfrage {request_id} gibt es nicht")
    return row


def _enabled(settings: AppSettings) -> None:
    if not settings.ebooks.enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "E-Books sind ausgeschaltet")


@router.get("/config")
@for_users
async def config(store: SettingsStoreDep) -> EbookConfig:
    ebooks = store.current.ebooks
    return EbookConfig(
        enabled=ebooks.enabled, portrait_covers=ebooks.enabled and ebooks.portrait_covers
    )


@router.post("/covers")
@for_users
async def covers(body: CoversQuery, store: SettingsStoreDep, found: EbookCoversDep) -> CoversOut:
    """Upright covers of these books, for the page that shows them as e-books. Answers within a
    few seconds, with those known by then."""
    ebooks = store.current.ebooks
    if not (ebooks.enabled and ebooks.portrait_covers):
        return CoversOut(covers=[None] * len(body.books), pending=False)
    answer = await found.find(
        [cover_book(book.title, book.authors, body.language, book.series) for book in body.books],
        query=" ".join((body.query or "").split()) or None,
    )
    return CoversOut(covers=answer.urls, pending=answer.pending)


@router.get("/mine")
@for_users
async def own_requests(
    session: SessionDep, store: SettingsStoreDep, user: CurrentUserDep
) -> list[EbookOut]:
    """The own e-book requests, newest first, with those someone else asked for before."""
    followed = select(EbookFollower.request_id).where(EbookFollower.login == user.name)
    rows = await session.scalars(
        select(EbookRequest)
        .where(or_(EbookRequest.requested_by == user.name, EbookRequest.id.in_(followed)))
        .order_by(EbookRequest.created_at.desc(), EbookRequest.id.desc())
        .limit(100)
    )
    return await _outs(session, list(rows), user, store.current)


@router.get("")
@allow(Permission.MANAGE_REQUESTS, Permission.VIEW_REQUESTS)
async def all_requests(
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    status_filter: Annotated[list[EbookStatus] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[EbookOut]:
    query = select(EbookRequest).order_by(EbookRequest.created_at.desc(), EbookRequest.id.desc())
    if status_filter:
        query = query.where(EbookRequest.status.in_(status_filter))
    rows = await session.scalars(query.limit(limit).offset(offset))
    return await _outs(session, list(rows), user, store.current)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"description": "off, asked for already, or a limit"},
        status.HTTP_502_BAD_GATEWAY: {"description": "metadata provider failed"},
    },
)
@for_users
async def create(
    body: EbookCreate,
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> EbookOut:
    """Request an e-book and search it, at once or after approval. A book someone else asked
    for, or that is there, becomes one of the own requests instead of being fetched twice; it
    does not count towards the limits."""
    settings = store.current
    _enabled(settings)
    limits = None
    if not user.is_admin:
        if not user.can(Permission.REQUEST):
            raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_ALLOWED_TO_REQUEST)
        limits = limits_for(await find_user(session, user.name), settings.portal)
    needs_approval = (
        not user.is_admin
        and settings.portal.require_approval
        and not user.can(Permission.AUTO_APPROVE)
    )
    try:
        if body.asin is not None:
            found = await metadata.get_edition(body.asin)
            if found is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Audible kennt {body.asin} nicht")
            wanted = from_edition(found)
        else:
            wanted = WantedEbook(
                title=body.title or "",
                authors=[body.author or ""],
                language=body.language or Language.DE,  # the model requires it
            )
        request, joined = await request_or_join(
            session, wanted, login=user.name, needs_approval=needs_approval
        )
        if limits is not None and not joined:
            await check_limits(session, user.name, limits, added=1, now=utcnow())
    except EbookExistsError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"message": str(exc), "request_id": exc.request_id}
        ) from None
    except LimitReachedError as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"message": str(exc), "limit_reached": True}
        ) from None
    except EbookError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    if request.status is EbookStatus.SEARCHING and request.searched_at is None:
        await queue_ebook_search(jobs, [request.id], session=session)
    if joined and request.abs_item_id is not None:
        # Theirs from now on: the account of someone who sees only their own books needs the tag.
        await queue_request_tags(jobs, session=session)
    await session.commit()
    return await _out(session, request, user, store)


@router.delete("/{request_id}")
@for_users
async def cancel(
    request_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    only_me: Annotated[bool, Query()] = False,
) -> EbookOut | None:
    """Take a request back. While others asked for the same book it is still fetched for them,
    and the answer is ``null``. Whoever manages requests ends it for everyone, unless
    ``only_me``, and may also stop one that downloads; the incomplete download is removed
    within a minute."""
    request = await _load(session, request_id, user)
    people = await people_of(session, request)
    if "cancel" not in _actions(request, user, people):
        raise HTTPException(status.HTTP_409_CONFLICT, "Das geht jetzt nicht mehr")
    try:
        if user.can(Permission.MANAGE_REQUESTS) and not (only_me and len(people) > 1):
            await cancel_request(session, request, by=user.name)
        elif user.name not in people:
            raise HTTPException(status.HTTP_409_CONFLICT, "Das ist nicht deine Anfrage")
        elif not await withdraw(session, request, user.name):
            await session.commit()
            return None
    except EbookError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    await session.commit()
    return await _out(session, request, user, store)


@router.post("/{request_id}/approve")
@allow(Permission.MANAGE_REQUESTS)
async def approve(
    request_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> EbookOut:
    request = await _load(session, request_id, user)
    try:
        await approve_request(session, request, by=user.name)
    except EbookError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    await queue_ebook_search(jobs, [request.id], session=session)
    await session.commit()
    return await _out(session, request, user, store)


@router.post("/{request_id}/reject")
@allow(Permission.MANAGE_REQUESTS)
async def reject(
    request_id: int,
    body: EbookRejection,
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> EbookOut:
    request = await _load(session, request_id, user)
    try:
        await reject_request(session, request, body.reason, by=user.name)
    except EbookError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    await session.commit()
    return await _out(session, request, user, store)


@router.post("/{request_id}/retry")
@allow(Permission.MANAGE_REQUESTS)
async def retry(
    request_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> EbookOut:
    """Search again now."""
    _enabled(store.current)
    request = await _load(session, request_id, user)
    try:
        await retry_request(session, request, by=user.name)
    except EbookError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    await queue_ebook_search(jobs, [request.id], session=session)
    await session.commit()
    return await _out(session, request, user, store)


@router.get("/{request_id}/releases")
async def releases(request_id: int, session: SessionDep, user: CurrentUserDep) -> list[ReleaseOut]:
    """The hits of the last search, the best first."""
    request = await _load(session, request_id, user)
    return [release_out(release, set()) for release in await stored_releases(session, request)]


@router.post(
    "/{request_id}/releases/{release_id}/grab",
    responses={
        status.HTTP_409_CONFLICT: {"description": "not possible now"},
        status.HTTP_502_BAD_GATEWAY: {"description": "the download client failed"},
    },
)
async def grab(
    request_id: int,
    release_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    cipher: CipherDep,
    mam: MamDep,
    user: CurrentUserDep,
) -> EbookOut:
    """Download this hit for its request, chosen by hand. Rejected hits may be picked too."""
    settings = store.current
    _enabled(settings)
    request = await _load(session, request_id, user)
    release = await session.get(Release, release_id)
    if release is None or release.wish_id is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Release {release_id} gibt es nicht")
    try:
        client, client_settings = download_client_for(adapters, settings, release_protocol(release))
        async with aclosing(client):
            await grab_release(
                session,
                request,
                release,
                client,
                cipher=cipher,
                client_settings=client_settings,
                download_settings=settings.downloads,
                library_root=settings.library.root,
                mam=mam,
                automatic=False,
                by=user.name,
            )
    except (GrabError, NotConfiguredError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    await session.commit()
    return await _out(session, request, user, store)
