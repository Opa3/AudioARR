"""MyAnonamouse protection (UP-21): account, unsatisfied torrents, endangered downloads.

``docs/mam.md`` describes what AudioARR does with it.
"""

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from audioarr.api.deps import MamDep, SessionDep, SettingsStoreDep
from audioarr.core.mam import MamGuard
from audioarr.core.seeding import at_risk, seed_deadline
from audioarr.db.base import utcnow
from audioarr.integrations.trackers.myanonamouse import BONUS_CAP

router = APIRouter()


class AccountOut(BaseModel):
    username: str
    class_name: str | None
    ratio: float | None
    ratio_infinite: bool
    """Nothing downloaded yet: the ratio is infinite."""
    uploaded_bytes: int | None
    downloaded_bytes: int | None
    bonus_points: int | None
    bonus_cap: int = BONUS_CAP
    wedges: int | None
    vip_until: str | None
    unsatisfied: int | None
    unsatisfied_limit: int | None
    hit_and_runs: int | None


class UnsatisfiedOut(BaseModel):
    count: int
    limit: int
    reserve: int
    from_account: bool
    """``False``: AudioARR's own downloads against the limit in the settings."""
    paused: bool
    """Automatic downloads of MyAnonamouse wait."""


class RiskOut(BaseModel):
    download_id: int
    wish_id: int | None
    name: str
    warning: str
    since: datetime | None
    seeding_seconds: int | None
    min_seed_seconds: int | None
    deadline: datetime | None


class MamStatusOut(BaseModel):
    configured: bool
    """A session of AudioARR's own is set."""
    checked_at: datetime | None
    error: str | None
    account: AccountOut | None
    unsatisfied: UnsatisfiedOut
    min_ratio: float | None
    ratio_low: bool
    """Below the minimum ratio: AudioARR downloads on its own only freeleech or with a wedge."""
    at_risk: list[RiskOut]


def _guard(mam: MamGuard | None) -> MamGuard:
    if mam is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Not available in this app")
    return mam


async def _status(session: SessionDep, store: SettingsStoreDep, guard: MamGuard) -> MamStatusOut:
    settings = store.current.myanonamouse
    now = utcnow()
    state = guard.state
    account = state.account if guard.configured else None
    unsatisfied = await guard.unsatisfied(session, now)
    risks = await at_risk(session)
    return MamStatusOut(
        configured=guard.configured,
        checked_at=state.checked_at if guard.configured else None,
        error=state.error if guard.configured else None,
        account=AccountOut(
            username=account.username,
            class_name=account.class_name,
            ratio=account.ratio,
            ratio_infinite=account.ratio_infinite,
            uploaded_bytes=account.uploaded_bytes,
            downloaded_bytes=account.downloaded_bytes,
            bonus_points=account.bonus_points,
            wedges=account.wedges,
            vip_until=account.vip_until,
            unsatisfied=account.unsatisfied,
            unsatisfied_limit=account.unsatisfied_limit,
            hit_and_runs=account.hit_and_runs,
        )
        if account is not None
        else None,
        unsatisfied=UnsatisfiedOut(
            count=unsatisfied.count,
            limit=unsatisfied.limit,
            reserve=settings.unsatisfied_reserve,
            from_account=unsatisfied.from_account,
            paused=unsatisfied.count >= unsatisfied.limit - settings.unsatisfied_reserve,
        ),
        min_ratio=settings.min_ratio,
        ratio_low=guard.ratio_low(now),
        at_risk=[
            RiskOut(
                download_id=download.id,
                wish_id=download.wish_id,
                name=download.name,
                warning=download.seed_warning or "",
                since=download.seed_warned_at,
                seeding_seconds=download.seeding_seconds,
                min_seed_seconds=download.min_seed_seconds,
                deadline=seed_deadline(download, settings),
            )
            for download in risks
        ],
    )


@router.get("")
async def mam_status(session: SessionDep, store: SettingsStoreDep, mam: MamDep) -> MamStatusOut:
    """Account (as last read, every 30 minutes), unsatisfied torrents and endangered downloads."""
    return await _status(session, store, _guard(mam))


@router.post("/refresh")
async def refresh_account(
    session: SessionDep, store: SettingsStoreDep, mam: MamDep
) -> MamStatusOut:
    """Read the account now, for example right after the session was saved."""
    guard = _guard(mam)
    await guard.refresh()
    return await _status(session, store, guard)
