"""Search results of a wish: interactive search, stored hits, pick by hand (AP-044, AP-083)."""

from contextlib import aclosing
from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from audioarr.api.deps import (
    AdaptersDep,
    CipherDep,
    CurrentUserDep,
    MamDep,
    SearchBudgetDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.api.v1.downloads import DownloadOut, download_out
from audioarr.connections import (
    NotConfiguredError,
    download_client_for,
    search_settings,
    usenet_active,
)
from audioarr.core.downloads import GrabError, grab, release_protocol
from audioarr.core.interactive_search import search_now as search_by_hand
from audioarr.core.packs import stored_pack
from audioarr.core.search import (
    FALLBACK_KEY,
    SearchError,
    SearchLimitReachedError,
    load_wish,
    release_order,
)
from audioarr.core.types import EditionKind, Language
from audioarr.core.wishes import OPEN_STATUSES
from audioarr.db.models import (
    AudioFormat,
    Book,
    Download,
    Release,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError, IntegrationRateLimitError
from audioarr.integrations.indexers.base import DownloadProtocol

router = APIRouter()


class GrabRequest(BaseModel):
    replace: bool = False
    """The wish has a finished download that waits for a decision about its import: this
    release takes its place. The old download is blocked and, where that is safe, removed."""


class ScorePartOut(BaseModel):
    points: int
    reason: str


class ReleaseOut(BaseModel):
    """A search hit. The download link is never part of it."""

    id: int
    wish_id: int | None
    indexer_name: str
    title: str
    size_bytes: int | None
    published_at: datetime | None
    seeders: int | None
    leechers: int | None
    grabs: int | None
    freeleech: bool
    info_url: str | None
    language: Language | None
    abridged: bool | None
    kind: EditionKind | None
    audio_format: AudioFormat | None
    bitrate_kbps: int | None
    score: int | None
    confidence: float
    """0 to 1: how sure it is the wanted book. From 0.9 it may be picked without asking."""
    accepted: bool
    rejections: list[str]
    reasons: list[ScorePartOut]
    downloaded: bool
    """AudioARR started a download of this release."""
    pack: list[str] | None = None
    """A collection release (AP-049): the volume positions in it, empty when the name gives
    none. ``None`` for a single volume."""
    protocol: DownloadProtocol = DownloadProtocol.TORRENT
    """``usenet``: downloaded with SABnzbd (AP-048), no seeders."""
    fallback_language: Language | None = None
    """The hit is not for the wished book but for the same work in this language
    (``general.fallback_language``). Downloading it turns the wish into a wish for that
    edition."""


class SearchRequest(BaseModel):
    query: str | None = Field(default=None, min_length=2, max_length=200)
    """Own search terms instead of title and author."""


def release_out(release: Release, downloaded: set[int]) -> ReleaseOut:
    attributes = release.attributes or {}
    return ReleaseOut(
        id=release.id,
        wish_id=release.wish_id,
        indexer_name=release.indexer_name,
        title=release.title,
        size_bytes=release.size_bytes,
        published_at=release.published_at,
        seeders=release.seeders,
        leechers=release.leechers,
        grabs=release.grabs,
        freeleech=release.freeleech,
        info_url=release.info_url,
        language=release.language,
        abridged=release.abridged,
        kind=release.kind,
        audio_format=release.audio_format,
        bitrate_kbps=release.bitrate_kbps,
        score=release.score,
        confidence=float(attributes.get("confidence", 0.0)),
        accepted=not release.rejections,
        rejections=list(release.rejections),
        reasons=[ScorePartOut(**part) for part in attributes.get("score_parts", [])],
        downloaded=release.id in downloaded,
        pack=list(pack.positions) if (pack := stored_pack(release)) is not None else None,
        protocol=release_protocol(release),
        fallback_language=_fallback_language(attributes.get(FALLBACK_KEY)),
    )


def _fallback_language(tag: object) -> Language | None:
    value = tag.get("language") if isinstance(tag, dict) else None
    if isinstance(value, str) and value in Language._value2member_map_:
        return Language(value)
    return None


async def _downloaded(session: SessionDep, release_ids: list[int]) -> set[int]:
    if not release_ids:
        return set()
    rows = await session.scalars(
        select(Download.release_id).where(Download.release_id.in_(release_ids))
    )
    return {row for row in rows if row is not None}


@router.get("/wishes/{wish_id}/releases")
async def list_releases(wish_id: int, session: SessionDep) -> list[ReleaseOut]:
    """Hits of earlier searches, best first."""
    if await session.get(Wish, wish_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Wunsch {wish_id} gibt es nicht")
    releases = sorted(
        await session.scalars(select(Release).where(Release.wish_id == wish_id)),
        key=release_order,
    )
    downloaded = await _downloaded(session, [release.id for release in releases])
    return [release_out(release, downloaded) for release in releases]


@router.post(
    "/wishes/{wish_id}/search",
    responses={
        status.HTTP_409_CONFLICT: {"description": "wish closed or Prowlarr not configured"},
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "search limit per hour reached"},
        status.HTTP_502_BAD_GATEWAY: {"description": "Prowlarr failed"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "Prowlarr has the indexer blocked for now (Retry-After if known)"
        },
    },
)
async def search_now(
    wish_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    cipher: CipherDep,
    budget: SearchBudgetDep,
    body: SearchRequest | None = None,
) -> list[ReleaseOut]:
    """Search Prowlarr now and return all hits of the wish, best first. Picks nothing.

    Without own search terms and without a sure hit, the same work in the fallback language is
    searched as well, if the wish knows it (``fallback.state`` ``ready``). Its hits carry
    ``fallback_language``.
    """
    wish = await load_wish(session, wish_id)
    if wish is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Wunsch {wish_id} gibt es nicht")
    if wish.status not in OPEN_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, "Der Wunsch ist abgeschlossen")
    settings = store.current
    try:
        async with aclosing(adapters.indexer(search_settings(settings))) as indexer:
            releases = await search_by_hand(
                session,
                wish,
                indexer,
                settings=settings,
                cipher=cipher,
                budget=budget,
                usenet=usenet_active(settings),
                query=body.query if body else None,
            )
    except NotConfiguredError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except SearchLimitReachedError as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            str(exc),
            headers={"Retry-After": str(int(exc.retry_after_seconds) + 1)},
        ) from None
    except SearchError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except IntegrationRateLimitError as exc:
        headers = (
            {"Retry-After": str(int(exc.retry_after.total_seconds()) + 1)}
            if exc.retry_after
            else None
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, str(exc), headers=headers
        ) from None
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    await session.commit()
    downloaded = await _downloaded(session, [release.id for release in releases])
    return [release_out(release, downloaded) for release in releases]


@router.post(
    "/releases/{release_id}/grab",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {
            "description": "wish closed, a download runs already, or the download client "
            "(qBittorrent, for Usenet SABnzbd) is not configured"
        },
        status.HTTP_502_BAD_GATEWAY: {"description": "the download client failed"},
    },
)
async def grab_release(
    release_id: int,
    session: SessionDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    cipher: CipherDep,
    user: CurrentUserDep,
    mam: MamDep,
    body: GrabRequest | None = None,
) -> DownloadOut:
    """Download this release for its wish, chosen by hand. Rejected hits may be picked too.

    A finished download of the wish that waits for a decision is only replaced with
    ``replace``; one that still runs never is.

    Picks by hand do not count against the daily limit of automatic downloads, and the
    protection of the MyAnonamouse account does not refuse them; a freeleech wedge is spent by
    the same rule as for automatic downloads.
    """
    release = await session.get(Release, release_id)
    if release is None or release.wish_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Release {release_id} gibt es nicht")
    wish = await session.get(Wish, release.wish_id)
    if wish is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Wunsch {release.wish_id} gibt es nicht")
    settings = store.current
    try:
        client, client_settings = download_client_for(adapters, settings, release_protocol(release))
        async with aclosing(client):
            download = await grab(
                session,
                release,
                wish,
                client,
                cipher=cipher,
                client_settings=client_settings,
                download_settings=settings.downloads,
                automatic=False,
                by=user.name,
                mam=mam,
                library_root=settings.library.root,
                replace=body.replace if body else False,
            )
    except (GrabError, NotConfiguredError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    # Kept even if the wish was closed meanwhile: the download poll removes the download then.
    await session.commit()
    if wish.status is not WishStatus.DOWNLOADING:
        raise HTTPException(status.HTTP_409_CONFLICT, "Der Wunsch wurde inzwischen abgeschlossen")
    book = await session.get(Book, wish.book_id) if wish.book_id else None
    return download_out(download, wish, book.title if book else None)
