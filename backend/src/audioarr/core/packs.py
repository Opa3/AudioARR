"""Collection releases (AP-049) in the database.

A pack is found by the search of one volume wish (``core/search.py``) and downloaded for it.
It is stored in ``releases.attributes["pack"]`` as ``{"series_id": ..., "positions": [...]}``.
While it downloads, the wishes for the other volumes in it are not searched
(``covering_download``). When it is complete, ``core/downloads.py`` splits it into one import
per wished volume (``volume_wishes``, ``releases.packs.assign_parts``).
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import is_omnibus_position, position_sort
from audioarr.core.releases.packs import Volume
from audioarr.db.models import Book, Download, DownloadStage, Release, SeriesBook, Wish, WishStatus

PACK_KEY = "pack"

WAITING = frozenset({WishStatus.PENDING, WishStatus.SEARCHING, WishStatus.NOT_FOUND})
"""Volume wishes a pack takes along: nothing else works on them right now."""


@dataclass(frozen=True)
class StoredPack:
    series_id: int
    positions: tuple[str, ...]

    def holds(self, position: str | None) -> bool:
        wanted = position_sort(position)
        return wanted is not None and any(position_sort(p) == wanted for p in self.positions)


def pack_attribute(series_id: int, positions: Sequence[str]) -> dict[str, Any]:
    return {"series_id": series_id, "positions": list(positions)}


def stored_pack(release: Release | None) -> StoredPack | None:
    """The pack a release is, if the search scored it as one."""
    raw = (release.attributes or {}).get(PACK_KEY) if release is not None else None
    if not isinstance(raw, dict) or not isinstance(raw.get("series_id"), int):
        return None
    positions = raw.get("positions")
    if not isinstance(positions, list):
        return None
    return StoredPack(raw["series_id"], tuple(str(position) for position in positions))


async def primary_series(session: AsyncSession, book_id: int) -> SeriesBook | None:
    return await session.scalar(
        select(SeriesBook).where(SeriesBook.book_id == book_id, SeriesBook.is_primary.is_(True))
    )


async def covering_download(
    session: AsyncSession, wish: Wish, stages: Collection[DownloadStage]
) -> Download | None:
    """A pack download of another wish, in one of ``stages``, that holds this wish's volume."""
    if wish.book_id is None:
        return None
    link = await primary_series(session, wish.book_id)
    if link is None or link.position is None:
        return None
    rows = await session.execute(
        select(Download, Release)
        .join(Release, Release.id == Download.release_id)
        .where(
            Download.removed_at.is_(None),
            Download.stage.in_(stages),
            Download.wish_id != wish.id,
        )
    )
    for download, release in rows:
        pack = stored_pack(release)
        if pack is not None and pack.series_id == link.series_id and pack.holds(link.position):
            return download
    return None


async def series_volumes(session: AsyncSession, series_id: int) -> list[Volume]:
    """Single volumes of a series (omnibus editions left out), keyed by book id."""
    rows = await session.execute(
        select(SeriesBook.book_id, SeriesBook.position, Book.title)
        .join(Book, Book.id == SeriesBook.book_id)
        .where(SeriesBook.series_id == series_id, SeriesBook.position.is_not(None))
    )
    return [
        Volume(key=book_id, position=position, title=title)
        for book_id, position, title in rows
        if position and not is_omnibus_position(position)
    ]


async def volume_wishes(
    session: AsyncSession, pack: StoredPack, volumes: Sequence[Volume], own: Wish
) -> dict[int, Wish]:
    """Wishes the pack is imported for, by book id: ``own`` (the wish that downloaded it) and
    the waiting wishes for the other volumes in it. Upgrade wishes are left out."""
    in_pack = {volume.key for volume in volumes if pack.holds(volume.position)}
    found: dict[int, Wish] = {}
    if own.book_id is not None:
        found[own.book_id] = own
    if not in_pack:
        return found
    wishes = await session.scalars(
        select(Wish)
        .where(
            Wish.book_id.in_(in_pack),
            Wish.status.in_(WAITING),
            Wish.replaces_item_id.is_(None),
            Wish.id != own.id,
        )
        .order_by(Wish.id)
    )
    for wish in wishes:
        if wish.book_id is not None:
            found.setdefault(wish.book_id, wish)
    return found
