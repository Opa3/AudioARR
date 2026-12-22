"""The gaps in the series of the library, ready to show (``docs/bibliothek.md``).

``inventory.series_gaps`` says per series which volumes are owned, wished or missing. A page
that shows them needs a little more, and it is decided here once for the request app and the
admin area:

- A volume inside an owned omnibus ("1-3") is there. Audible lists the box and its single
  volumes side by side; nobody who has the box misses volume 2.
- A volume numbered below the highest owned one is a *hole*, what comes after it is the series
  going on. Both are missing, but only the hole is what people call a gap.
- A volume that is not out yet is *announced*: it can be asked for and waits for its day.
- The edition of every volume that is not there (ASIN, cover, authors), for covers and links.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import position_sort
from audioarr.core.discover.rows import book_options, edition_metadata
from audioarr.core.library.inventory import SeriesGaps, Volume, series_gaps
from audioarr.core.types import Language
from audioarr.core.wishes import OPEN_STATUSES
from audioarr.db.models import Book, Wish, WishStatus
from audioarr.integrations.metadata.base import EditionMetadata

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_DASH = ("-", "\N{EN DASH}")

type Covers = Callable[[float | None], bool]


class VolumeState(StrEnum):
    OWNED = "owned"
    WISHED = "wished"
    MISSING = "missing"


class OwnedAs(StrEnum):
    """How a volume is in the library when no folder is linked to the volume itself."""

    OTHER_EDITION = "other_edition"
    """As another release of the same work that Audible lists apart."""
    OMNIBUS = "omnibus"
    """Inside an owned omnibus such as "1-3"."""


@dataclass(frozen=True)
class GapVolume:
    book_id: int
    position: str | None
    title: str
    state: VolumeState
    wish_id: int | None
    omnibus: bool
    """The volume itself is an omnibus. Never asked for by a series wish."""
    owned_as: OwnedAs | None
    hole: bool
    """Not owned and numbered below the highest owned volume."""
    announced: bool
    """Not released yet."""
    requestable: bool
    """What asking for the missing volumes of the series asks for: missing, numbered, no
    omnibus."""
    release_date: date | None
    edition: EditionMetadata | None
    """The best edition with an ASIN, for volumes no folder is linked to."""


@dataclass(frozen=True)
class SeriesWish:
    id: int
    status: WishStatus
    requested_by: str | None = None


@dataclass
class GapSeries:
    series_id: int
    name: str
    language: Language
    author: str
    audible_id: str | None
    volumes_checked_at: datetime | None
    wish: SeriesWish | None
    """An open wish for the whole series. While it is open the series cannot be wished again;
    single volumes still can."""
    volumes: list[GapVolume] = field(default_factory=list)
    """In reading order, omnibus editions included."""
    unknown_positions: list[str] = field(default_factory=list)
    """Whole numbers below the highest known volume that no known volume has."""

    @property
    def counted(self) -> list[GapVolume]:
        """The volumes "5 of 8" counts: every single volume, and an owned omnibus that stands
        alone because none of its volumes is listed on its own."""
        return [volume for volume in self.volumes if not volume.omnibus or self._alone(volume)]

    def _alone(self, omnibus: GapVolume) -> bool:
        if omnibus.state is not VolumeState.OWNED:
            return False
        covers = _coverage(omnibus.position)
        return not any(
            covers(position_sort(volume.position))
            for volume in self.volumes
            if not volume.omnibus and volume.position
        )

    @property
    def total(self) -> int:
        return len(self.counted)

    @property
    def owned(self) -> int:
        return sum(volume.state is VolumeState.OWNED for volume in self.counted)

    @property
    def wished(self) -> int:
        return sum(volume.state is VolumeState.WISHED for volume in self.counted)

    @property
    def missing(self) -> int:
        return sum(volume.requestable for volume in self.volumes)

    @property
    def holes(self) -> int:
        return sum(volume.requestable and volume.hole for volume in self.volumes)

    @property
    def skip_asins(self) -> list[str]:
        """Volumes a series wish would ask for although they are there inside an omnibus: the
        wish does not know about boxes, so whoever wishes the series leaves these out."""
        return [
            volume.edition.provider_id
            for volume in self.volumes
            if volume.owned_as is OwnedAs.OMNIBUS and volume.edition is not None
        ]


@dataclass
class LibraryGaps:
    series: list[GapSeries]
    """Series with an owned volume and at least one volume that is missing or on its way,
    sorted by author and name."""
    unchecked: int
    """Series with an owned volume whose volumes were never fetched from the provider: what
    they miss is not known yet (the library sync fetches a few per run)."""


def _numbers(position: str | None) -> list[float]:
    return [float(found.replace(",", ".")) for found in _NUMBER.findall(position or "")]


def _coverage(position: str | None) -> Covers:
    """Which positions an omnibus position stands for: "1-3" covers 1 to 3, "1 & 2" both."""
    numbers = _numbers(position)
    if len(numbers) < 2:
        return lambda _sort: False
    if len(numbers) == 2 and any(dash in (position or "") for dash in _DASH):
        low, high = sorted(numbers)
        return lambda sort: sort is not None and low <= sort <= high
    listed = set(numbers)
    return lambda sort: sort in listed


def _top(position: str | None) -> float | None:
    """The highest volume number a position stands for."""
    return max(_numbers(position), default=None)


def _volumes(gaps: SeriesGaps, books: dict[int, Book], today: date) -> list[GapVolume]:
    owned_boxes = [_coverage(v.position) for v in gaps.volumes if v.omnibus and v.owned]

    def in_a_box(volume: Volume) -> bool:
        if volume.omnibus or not volume.position:
            return False
        sort = position_sort(volume.position)
        return any(covers(sort) for covers in owned_boxes)

    boxed = {volume.book_id for volume in gaps.volumes if not volume.owned and in_a_box(volume)}
    tops = [
        top
        for volume in gaps.volumes
        if (volume.owned or volume.book_id in boxed) and (top := _top(volume.position)) is not None
    ]
    highest_owned = max(tops, default=None)

    result = []
    for volume in gaps.volumes:
        owned = volume.owned or volume.book_id in boxed
        if owned:
            state = VolumeState.OWNED
        elif volume.wish_id is not None:
            state = VolumeState.WISHED
        else:
            state = VolumeState.MISSING
        owned_as = None
        if volume.other_edition:
            owned_as = OwnedAs.OTHER_EDITION
        elif volume.book_id in boxed:
            owned_as = OwnedAs.OMNIBUS
        book = books.get(volume.book_id)
        edition = edition_metadata(book) if book is not None else None
        release_date = None
        if book is not None:
            release_date = (edition.release_date if edition else None) or book.release_date
        sort = position_sort(volume.position)
        result.append(
            GapVolume(
                book_id=volume.book_id,
                position=volume.position,
                title=volume.title,
                state=state,
                wish_id=volume.wish_id if not owned else None,
                omnibus=volume.omnibus,
                owned_as=owned_as,
                hole=(
                    not owned
                    and not volume.omnibus
                    and sort is not None
                    and highest_owned is not None
                    and sort < highest_owned
                ),
                announced=not owned and release_date is not None and release_date > today,
                requestable=(
                    state is VolumeState.MISSING
                    and not volume.omnibus
                    and volume.position is not None
                ),
                release_date=release_date,
                edition=edition,
            )
        )
    return result


async def library_gaps(
    session: AsyncSession, *, today: date, language: Language | None = None
) -> LibraryGaps:
    """The series of the library that are not complete, with every volume and its state."""
    all_series = await series_gaps(session)
    unchecked = sum(
        entry.volumes_checked_at is None and entry.audible_id is not None for entry in all_series
    )
    if language is not None:
        all_series = [entry for entry in all_series if entry.language == language.value]
    # Only the books that are not there need their editions; most volumes are owned.
    wanted = {
        volume.book_id for entry in all_series for volume in entry.volumes if not volume.owned
    }
    books: dict[int, Book] = {}
    if wanted:
        rows = await session.scalars(
            select(Book).where(Book.id.in_(wanted)).options(*book_options())
        )
        books = {book.id: book for book in rows}
    series_ids = [entry.series_id for entry in all_series]
    wishes: dict[int, SeriesWish] = {}
    if series_ids:
        for wish in await session.scalars(
            select(Wish)
            .where(Wish.series_id.in_(series_ids), Wish.status.in_(OPEN_STATUSES))
            .order_by(Wish.id)
        ):
            if wish.series_id is not None:
                wishes.setdefault(
                    wish.series_id,
                    SeriesWish(id=wish.id, status=wish.status, requested_by=wish.requested_by),
                )

    result = []
    for entry in all_series:
        series = GapSeries(
            series_id=entry.series_id,
            name=entry.name,
            language=Language(entry.language),
            author=entry.author,
            audible_id=entry.audible_id,
            volumes_checked_at=entry.volumes_checked_at,
            wish=wishes.get(entry.series_id),
            volumes=_volumes(entry, books, today),
            unknown_positions=entry.unknown_positions,
        )
        if series.missing or series.wished:
            result.append(series)
    return LibraryGaps(series=result, unchecked=unchecked)


__all__ = [
    "GapSeries",
    "GapVolume",
    "LibraryGaps",
    "OwnedAs",
    "SeriesWish",
    "VolumeState",
    "library_gaps",
]
