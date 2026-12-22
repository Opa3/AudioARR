"""Compare a series with Hardcover (AP-032). Admins only.

What the comparison does is in ``core/hardcover.py``.
"""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from audioarr.api.deps import AdaptersDep, SessionDep, SettingsStoreDep
from audioarr.connections import NotConfiguredError
from audioarr.core.hardcover import check_series
from audioarr.db.models import Series
from audioarr.integrations.base import IntegrationError

router = APIRouter()


class FilledOut(BaseModel):
    book_id: int
    title: str
    position: str


class DifferentOut(BaseModel):
    book_id: int
    title: str
    ours: str
    theirs: str


class MissingOut(BaseModel):
    title: str
    position: str
    release_year: int | None


class SeriesCheckOut(BaseModel):
    hardcover_id: int | None
    """``None``: Hardcover knows no series of this name with one of the volumes in it."""
    hardcover_name: str | None
    filled: list[FilledOut]
    """Volumes that had no position and now have Hardcover's."""
    different: list[DifferentOut]
    """Volumes whose position differs at Hardcover. Not changed."""
    missing: list[MissingOut]
    """Books of the series at Hardcover without a volume in the catalog."""


@router.post("/series/{series_id}/hardcover")
async def compare_series(
    series_id: int, session: SessionDep, store: SettingsStoreDep, adapters: AdaptersDep
) -> SeriesCheckOut:
    """Fill in missing volume numbers from Hardcover and list what Hardcover knows more."""
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Serie {series_id} gibt es nicht")
    settings = store.current.hardcover
    if not settings.enabled:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Hardcover ist in den Einstellungen ausgeschaltet"
        )
    try:
        client = adapters.hardcover(settings)
    except NotConfiguredError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Für Hardcover fehlt das Token in den Einstellungen"
        ) from None
    try:
        async with client:
            result = await check_series(session, series_id, client)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    await session.commit()
    return SeriesCheckOut(
        hardcover_id=result.hardcover_id,
        hardcover_name=result.hardcover_name,
        filled=[FilledOut(**vars(item)) for item in result.filled],
        different=[DifferentOut(**vars(item)) for item in result.different],
        missing=[MissingOut(**vars(item)) for item in result.missing],
    )
