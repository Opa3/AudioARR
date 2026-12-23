"""Find a release for an e-book request and hand it to the download client."""

from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.blocklist import BLOCKED_TEXT, blocked_keys, is_blocked
from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import (
    CLIENT_NAMES,
    GrabError,
    GrabLimitReachedError,
    SeedProtectionRefusal,
    client_key,
    client_setup,
    folder_in_library,
    grabs_today,
    hand_to_client,
    release_protocol,
)
from audioarr.core.history import record
from audioarr.core.mam import GrabPlan, MamGuard, SeedProtectionError
from audioarr.core.releases import parse_release_name
from audioarr.core.releases.scoring import SURE_MATCH, WantedBook, score_ebook
from audioarr.core.settings import DownloadClientSettings, DownloadSettings
from audioarr.db.base import utcnow
from audioarr.db.models import Download, EbookRequest, EbookStatus, Release
from audioarr.integrations.download_clients.base import DownloadClient
from audioarr.integrations.indexers.base import Indexer, ReleaseCandidate

MEDIA_KEY = "media"
EBOOK = "ebook"
"""Attribute ``media`` of the stored hits of e-book searches."""
REQUEST_KEY = "ebook_request_id"


def wanted_book(request: EbookRequest) -> WantedBook:
    return WantedBook(
        title=request.title,
        authors=tuple(request.authors),
        language=request.language,
        series=request.series,
        position=request.series_position,
    )


def search_queries(request: EbookRequest) -> list[str]:
    """Most specific first. The next one is only used if the previous found nothing."""
    title = request.title.split(":")[0].strip()
    queries = [f"{title} {request.authors[0]}"] if request.authors else []
    return list(dict.fromkeys([*queries, title]))


async def find_releases(
    session: AsyncSession,
    request: EbookRequest,
    indexer: Indexer,
    *,
    cipher: SecretCipher,
) -> list[Release]:
    """Search, score and store the hits of ``request``, best first. Flushes.

    Earlier hits of the request that nothing was downloaded from are replaced.
    """
    candidates: list[ReleaseCandidate] = []
    for query in search_queries(request):
        candidates = await indexer.search_ebooks(query)
        if candidates:
            break
    request.searched_at = utcnow()
    await _forget(session, request)
    blocked = await blocked_keys(
        session,
        [(candidate.indexer_id, candidate.guid) for candidate in candidates],
        [candidate.attributes.get("info_hash") for candidate in candidates],
    )
    wanted = wanted_book(request)
    releases: dict[tuple[str, str], Release] = {}
    for candidate in candidates:
        key = (candidate.indexer_id, candidate.guid)
        if key in releases:
            continue
        parsed = parse_release_name(candidate.title)
        result = score_ebook(candidate, parsed, wanted)
        if is_blocked(*key, candidate.attributes.get("info_hash"), blocked):
            result.reject(BLOCKED_TEXT)
        releases[key] = Release(
            indexer_id=candidate.indexer_id,
            indexer_name=candidate.indexer_name,
            guid=candidate.guid,
            title=candidate.title,
            size_bytes=candidate.size_bytes,
            download_url_encrypted=(
                cipher.encrypt(candidate.download_url) if candidate.download_url else None
            ),
            info_url=candidate.info_url,
            published_at=candidate.published_at,
            seeders=candidate.seeders,
            leechers=candidate.leechers,
            grabs=candidate.grabs,
            freeleech=candidate.freeleech,
            language=result.language,
            score=result.score,
            rejections=list(result.rejections),
            attributes={
                **candidate.attributes,
                MEDIA_KEY: EBOOK,
                REQUEST_KEY: request.id,
                "protocol": candidate.protocol.value,
                "confidence": result.confidence,
                "ebook_format": result.ebook_format,
                "score_parts": [{"points": p.points, "reason": p.reason} for p in result.parts],
            },
        )
    session.add_all(releases.values())
    await session.flush()
    return ordered(releases.values())


def ordered(releases: Iterable[Release]) -> list[Release]:
    """Acceptable ones first, then the surest, then the best."""
    return sorted(
        releases,
        key=lambda release: (
            bool(release.rejections),
            -confidence(release),
            -(release.score or 0),
        ),
    )


def confidence(release: Release) -> float:
    return float((release.attributes or {}).get("confidence") or 0.0)


def sure_release(releases: Sequence[Release]) -> Release | None:
    """The one AudioARR may take without asking a person."""
    return next(
        (r for r in ordered(releases) if not r.rejections and confidence(r) >= SURE_MATCH), None
    )


async def stored_releases(session: AsyncSession, request: EbookRequest) -> list[Release]:
    rows = await session.scalars(
        select(Release).where(
            Release.wish_id.is_(None),
            Release.attributes[REQUEST_KEY].as_integer() == request.id,
        )
    )
    return ordered(list(rows))


async def _forget(session: AsyncSession, request: EbookRequest) -> None:
    used = select(Download.release_id).where(Download.release_id.is_not(None))
    await session.execute(
        delete(Release).where(
            Release.wish_id.is_(None),
            Release.attributes[REQUEST_KEY].as_integer() == request.id,
            Release.id.not_in(used),
        )
    )


async def grab_release(
    session: AsyncSession,
    request: EbookRequest,
    release: Release,
    client: DownloadClient,
    *,
    cipher: SecretCipher,
    client_settings: DownloadClientSettings,
    download_settings: DownloadSettings,
    library_root: str,
    mam: MamGuard | None,
    automatic: bool,
    by: str | None = None,
    now: datetime | None = None,
) -> Download:
    """Hand a stored hit of the request to the download client. Flushes, does not commit.

    The same guards as for audiobooks: the daily limit for automatic downloads, the protection
    of the MyAnonamouse account and a client folder outside the library.
    """
    now = now or utcnow()
    setup = client_setup(client_settings)
    needed = client_key(release_protocol(release))
    if needed != setup.key:
        raise GrabError(f"Das Release wird mit {CLIENT_NAMES[needed]} geladen")
    if folder_in_library(setup, library_root) is not None:
        raise GrabError(f"Der Ordner der Kategorie in {setup.name} liegt in der Bibliothek")
    if (release.attributes or {}).get(REQUEST_KEY) != request.id:
        raise GrabError("Das Release gehört zu einer anderen Anfrage")
    if request.status not in (EbookStatus.SEARCHING, EbookStatus.NOT_FOUND, EbookStatus.FAILED):
        raise GrabError("Die Anfrage lädt schon oder ist abgeschlossen")
    if automatic and await grabs_today(session, now) >= download_settings.max_grabs_per_day:
        raise GrabLimitReachedError(
            f"Tagesgrenze von {download_settings.max_grabs_per_day} automatischen Downloads "
            "erreicht"
        )
    plan = GrabPlan()
    if mam is not None:
        try:
            plan = await mam.plan(session, release, automatic=automatic, now=now)
        except SeedProtectionError as exc:
            raise SeedProtectionRefusal(str(exc)) from exc
    download, wedged, note = await hand_to_client(
        session,
        release,
        client,
        cipher=cipher,
        setup=setup,
        download_settings=download_settings,
        plan=plan,
        mam=mam,
        automatic=automatic,
        now=now,
    )
    request.release_id = release.id
    request.download_id = download.id
    request.status = EbookStatus.DOWNLOADING
    request.status_message = f"Lädt: {release.title}"
    wedge = " (mit Freeleech-Wedge)" if wedged else ""
    record(
        session,
        "ebook.grabbed",
        f"E-Book-Download gestartet{wedge}: {release.title}{note}",
        actor=f"user:{by}" if by else "system",
        download_id=download.id,
        data={"ebook_request_id": request.id, "release_id": release.id},
    )
    await session.flush()
    return download
