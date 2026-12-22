"""Releases that failed and must not be downloaded again (AP-047).

A release lands here when its download ended in an error, vanished from the client before it
was complete, or turned out to be unusable on import (program, archive, no audio). The block
holds for every wish, also for a new wish of the same book after the old one was cancelled.

A wish whose releases failed ``MAX_FAILED_ATTEMPTS`` times is no longer downloaded
automatically; a person picks the next release.
"""

from collections.abc import Iterable

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.history import record
from audioarr.db.models import Download, Release, ReleaseBlock, Wish

BLOCKED_TEXT = "Gesperrt nach einem Fehlversuch"
"""Rejection shown on a blocked release."""
MAX_FAILED_ATTEMPTS = 3


def _actor(by: str | None) -> str:
    return f"user:{by}" if by else "system"


def _hash(value: object) -> str | None:
    text = str(value or "").strip().lower()
    return text or None


async def block_release(
    session: AsyncSession,
    release: Release,
    reason: str,
    *,
    download: Download | None = None,
    by: str | None = None,
) -> ReleaseBlock:
    """Block ``release``. Blocking a blocked release again keeps the first reason.

    Flushes, does not commit.
    """
    block = await session.scalar(
        select(ReleaseBlock).where(
            ReleaseBlock.indexer_id == release.indexer_id, ReleaseBlock.guid == release.guid
        )
    )
    if block is None:
        wish = await session.get(Wish, release.wish_id) if release.wish_id else None
        info_hash = _hash(download.client_id if download else None) or _hash(
            (release.attributes or {}).get("info_hash")
        )
        block = ReleaseBlock(
            indexer_id=release.indexer_id,
            indexer_name=release.indexer_name,
            guid=release.guid,
            info_hash=info_hash,
            title=release.title,
            reason=reason,
            release_id=release.id,
            wish_id=release.wish_id,
            book_id=wish.book_id if wish else release.book_id,
            download_id=download.id if download else None,
            created_by=_actor(by),
        )
        session.add(block)
        record(
            session,
            "release.blocked",
            f"Gesperrt: {release.title} ({reason})",
            actor=_actor(by),
            wish_id=release.wish_id,
            book_id=block.book_id,
            download_id=block.download_id,
            data={"release_id": release.id, "reason": reason},
        )
    mark_blocked(release)
    await session.flush()
    return block


async def block_download(session: AsyncSession, download: Download, reason: str) -> None:
    """Block the release a download came from, if it is known."""
    release = await session.get(Release, download.release_id) if download.release_id else None
    if release is not None:
        await block_release(session, release, reason, download=download)


def mark_blocked(release: Release) -> None:
    """Show the block on the stored search hit."""
    release.attributes = {**(release.attributes or {}), "blocked": True}
    if BLOCKED_TEXT not in release.rejections:
        release.rejections = [*release.rejections, BLOCKED_TEXT]


def _unmark(release: Release) -> None:
    release.attributes = {**(release.attributes or {}), "blocked": False}
    release.rejections = [text for text in release.rejections if text != BLOCKED_TEXT]


async def blocked_keys(
    session: AsyncSession, keys: Iterable[tuple[str, str]], info_hashes: Iterable[object] = ()
) -> tuple[set[tuple[str, str]], set[str]]:
    """Which of these (indexer, GUID) pairs and info hashes are blocked."""
    pairs = list(keys)
    hashes = {value for raw in info_hashes if (value := _hash(raw))}
    if not pairs and not hashes:
        return set(), set()
    guids = {guid for _, guid in pairs}
    rows = await session.execute(
        select(ReleaseBlock.indexer_id, ReleaseBlock.guid, ReleaseBlock.info_hash).where(
            or_(ReleaseBlock.guid.in_(guids), ReleaseBlock.info_hash.in_(hashes))
        )
    )
    blocked_pairs: set[tuple[str, str]] = set()
    blocked_hashes: set[str] = set()
    for indexer_id, guid, info_hash in rows:
        blocked_pairs.add((indexer_id, guid))
        if info_hash:
            blocked_hashes.add(info_hash)
    return blocked_pairs & set(pairs), blocked_hashes & hashes


def is_blocked(
    indexer_id: str,
    guid: str,
    info_hash: object,
    blocked: tuple[set[tuple[str, str]], set[str]],
) -> bool:
    pairs, hashes = blocked
    return (indexer_id, guid) in pairs or (_hash(info_hash) or "") in hashes


async def failed_attempts(session: AsyncSession, wish_id: int) -> int:
    """How many downloads of this wish failed. Releases blocked by hand do not count."""
    count = await session.scalar(
        select(func.count(ReleaseBlock.id)).where(
            ReleaseBlock.wish_id == wish_id, ReleaseBlock.download_id.is_not(None)
        )
    )
    return count or 0


async def unblock(session: AsyncSession, block: ReleaseBlock, *, by: str | None = None) -> None:
    """Allow the release again. Stored search hits of it lose their block. Flushes."""
    releases = await session.scalars(
        select(Release).where(Release.indexer_id == block.indexer_id, Release.guid == block.guid)
    )
    for release in releases:
        _unmark(release)
    record(
        session,
        "release.unblocked",
        f"Sperre aufgehoben: {block.title}",
        actor=_actor(by),
        wish_id=block.wish_id,
        book_id=block.book_id,
        data={"release_id": block.release_id, "reason": block.reason},
    )
    await session.delete(block)
    await session.flush()
