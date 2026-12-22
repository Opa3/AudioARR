"""Gaps in the series of the library: which volumes are missing (``docs/bibliothek.md``).

Open to everyone logged in, like the discover page: it shows the catalog and what the library
holds, nothing personal. Asking for the missing volumes is ``POST /api/v1/wishes`` with
``series_id`` (and ``skip_asins``), so permissions, approval and limits apply as for every
wish. ``GET /api/v1/inventory/gaps`` is the older, plainer list for admins.
"""

from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel

from audioarr.api.deps import CurrentUserDep, SessionDep, SettingsStoreDep
from audioarr.api.roles import for_users
from audioarr.api.v1.catalog import mark_asking
from audioarr.api.v1.discover import DiscoverHit, _marked
from audioarr.api.v1.schemas import WishRef
from audioarr.core.library.gaps import GapSeries, OwnedAs, VolumeState, library_gaps
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import EditionMetadata

router = APIRouter()


class GapVolumeOut(BaseModel):
    book_id: int
    asin: str | None
    """The edition the pages of the request app show; ``None`` for volumes in the library and
    for the rare book without an ASIN."""
    position: str | None
    title: str
    state: VolumeState
    owned_as: OwnedAs | None
    """In the library without a folder of its own: as another release, or inside an omnibus."""
    omnibus: bool
    counted: bool
    """Counts in ``total`` ("5 of 8"): every single volume, and an owned omnibus none of whose
    volumes is listed on its own."""
    hole: bool
    """Not in the library and numbered below the highest volume that is: a gap in the narrow
    sense. What comes after the highest owned volume is the series going on."""
    announced: bool
    """Not released yet. A request waits for the release day."""
    requestable: bool
    """Part of what wishing the series asks for: missing, numbered, no omnibus."""
    release_date: date | None
    hit: DiscoverHit | None
    """The volume as on the discover page (cover, authors, where a request stands), for
    volumes that are not in the library and have an ASIN."""


class GapSeriesOut(BaseModel):
    series_id: int
    asin: str | None
    """The series at Audible, for its page in the request app."""
    name: str
    language: Language
    author: str
    wish: WishRef | None
    """An open wish for the whole series. Until it is done the series cannot be wished again
    (409); single volumes can."""
    total: int
    """Single volumes of the series; an omnibus only if it is owned and stands alone."""
    owned: int
    wished: int
    missing: int
    """Volumes ``POST /api/v1/wishes`` with ``series_id`` and ``skip_asins`` asks for."""
    holes: int
    """Of ``missing``, those numbered below the highest owned volume."""
    volumes_checked_at: datetime | None
    """When all volumes were last fetched from Audible. ``None``: only volumes the catalog
    happened to know, more may be missing."""
    unknown_positions: list[str]
    """Volume numbers no known volume has, for example because Audible does not sell them."""
    skip_asins: list[str]
    """To pass along when wishing the series: volumes that are there inside an owned omnibus,
    which a series wish would ask for otherwise."""
    volumes: list[GapVolumeOut]
    """In reading order."""


class LibraryGapsOut(BaseModel):
    series: list[GapSeriesOut]
    """Series with a volume in the library and at least one that is missing or requested,
    by author and name."""
    missing: int
    holes: int
    unchecked: int
    """Series in the library whose volumes were not fetched from Audible yet. Their gaps show
    up after one of the next library syncs."""


def _series_out(
    series: GapSeries, hits: dict[str, DiscoverHit], viewer: str | None
) -> GapSeriesOut:
    volumes = []
    counted = {volume.book_id for volume in series.counted}
    for volume in series.volumes:
        asin = volume.edition.provider_id if volume.edition is not None else None
        shown = volume.state is not VolumeState.OWNED
        volumes.append(
            GapVolumeOut(
                book_id=volume.book_id,
                asin=asin if shown else None,
                position=volume.position,
                title=volume.title,
                state=volume.state,
                owned_as=volume.owned_as,
                omnibus=volume.omnibus,
                counted=volume.book_id in counted,
                hole=volume.hole,
                announced=volume.announced,
                requestable=volume.requestable,
                release_date=volume.release_date if shown else None,
                hit=hits.get(asin) if shown and asin is not None else None,
            )
        )
    return GapSeriesOut(
        series_id=series.series_id,
        asin=series.audible_id,
        name=series.name,
        language=series.language,
        author=series.author,
        wish=(
            WishRef(
                id=series.wish.id,
                status=series.wish.status,
                mine=viewer is not None and series.wish.requested_by == viewer,
            )
            if series.wish
            else None
        ),
        total=series.total,
        owned=series.owned,
        wished=series.wished,
        missing=series.missing,
        holes=series.holes,
        volumes_checked_at=series.volumes_checked_at,
        unknown_positions=series.unknown_positions,
        skip_asins=series.skip_asins,
        volumes=volumes,
    )


@router.get("")
@for_users
async def gaps(
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
    language: Language | None = None,
) -> LibraryGapsOut:
    """The series of the library that are not complete, each with all its volumes.

    A series counts once a folder of the library is linked to one of its volumes. Its volumes
    come from Audible; the library sync fetches them for a few series per run and again after
    a week.
    """
    found = await library_gaps(session, today=date.today(), language=language)
    editions: dict[str, EditionMetadata] = {}
    for series in found.series:
        for volume in series.volumes:
            if volume.edition is not None and volume.state is not VolumeState.OWNED:
                editions.setdefault(volume.edition.provider_id, volume.edition)
    marked = await _marked(session, store, list(editions.values()), viewer=user.name)
    hits = {hit.asin: hit for hit in marked}
    shown = [_series_out(series, hits, user.name) for series in found.series]
    await mark_asking(session, (series.wish for series in shown))
    return LibraryGapsOut(
        series=shown,
        missing=sum(series.missing for series in found.series),
        holes=sum(series.holes for series in found.series),
        unchecked=found.unchecked,
    )
