"""The MyAnonamouse account and what it allows (UP-21, AP-212 to AP-214).

``MamGuard`` (``app.state.mam``) keeps the latest account state in memory, refreshes it with
the job ``mam.refresh`` and decides before every download of a MyAnonamouse release:

* **Unsatisfied torrents** (AP-213): automatic downloads stop ``unsatisfied_reserve`` below the
  limit. With the account, its count and the limit of its class (plus what AudioARR started
  since the last look); without, AudioARR's own downloads against ``unsatisfied_limit``.
* **Ratio** (AP-213): below ``min_ratio`` AudioARR downloads on its own only freeleech, or with a
  wedge if ``wedge_when_ratio_low``. Needs the account.
* **Wedges** (AP-214): from ``wedge_min_size_mb`` on (and at low ratio, see above) a release that
  is not freeleech is downloaded straight from MyAnonamouse with a freeleech wedge, as long as
  more than ``wedge_reserve`` wedges are left. Never for VIP torrents.

A pick by hand is never refused; only the wedge rule applies to it.

Warnings go into the history (and so become notifications), at most once a day each:
``mam.unsatisfied_limit``, ``mam.ratio_low``, ``mam.bonus_cap``, ``mam.hit_and_run`` and
``mam.session_invalid``.
"""

import logging
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.history import record
from audioarr.core.seeding import is_mam, mam_grabs_since, unsatisfied_count
from audioarr.core.settings import MamSettings
from audioarr.db.base import utcnow
from audioarr.db.models import HistoryEvent, Release
from audioarr.integrations.base import IntegrationAuthError, IntegrationError
from audioarr.integrations.trackers.myanonamouse import BONUS_CAP, MamAccount

logger = logging.getLogger(__name__)

REFRESH_EVERY = timedelta(minutes=30)
FRESH_FOR = timedelta(hours=2)
"""An older account state is not used for decisions."""
WARN_EVERY = timedelta(days=1)
BONUS_WARNING = 95_000
"""Warn from here on: above ``BONUS_CAP`` points are lost."""
MIB = 1024 * 1024


class SeedProtectionError(Exception):
    """An automatic download would harm the account. The message is shown to the user."""


class MamClient(Protocol):
    """What the guard needs of ``MyAnonamouseClient`` (tests hand in a fake)."""

    @property
    def session_id(self) -> str: ...

    async def account(self) -> MamAccount: ...

    async def download_torrent(self, torrent_id: str, *, wedge: bool) -> bytes: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True)
class AccountState:
    """The last look at the account. Kept in memory only."""

    account: MamAccount | None = None
    checked_at: datetime | None = None
    error: str | None = None


@dataclass(frozen=True)
class GrabPlan:
    use_wedge: bool = False
    wedge_required: bool = False
    """Without the wedge the download is not allowed (ratio below the minimum)."""
    reason: str | None = None
    """Why a wedge is used, for the history."""


@dataclass(frozen=True)
class Unsatisfied:
    count: int
    limit: int
    from_account: bool


class MamGuard:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Callable[[], MamSettings],
        client: Callable[[MamSettings], MamClient],
        save_session: Callable[[str], Awaitable[Any]],
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        """``client`` builds the adapter (raises ``NotConfiguredError`` without a session);
        ``save_session`` stores a new ``mam_id`` that MyAnonamouse sent."""
        self._sessions = session_factory
        self._settings = settings
        self._client = client
        self._save_session = save_session
        self._clock = clock
        self.state = AccountState()

    @property
    def configured(self) -> bool:
        return self._settings().session_id is not None

    def settings(self) -> MamSettings:
        return self._settings()

    def account(self, now: datetime | None = None) -> MamAccount | None:
        """The account, if the last look is recent enough to decide by it."""
        state = self.state
        now = now or self._clock()
        if state.account is None or state.checked_at is None or not self.configured:
            return None
        return state.account if now - state.checked_at <= FRESH_FOR else None

    # --- account ---------------------------------------------------------------------------

    async def refresh(self, _context: object = None) -> dict[str, Any]:
        """Job ``mam.refresh``: read the account and warn about what needs a person."""
        settings = self._settings()
        if settings.session_id is None:
            self.state = AccountState()
            return {"skipped": "not configured"}
        now = self._clock()
        before = self.state
        try:
            client = self._client(settings)
        except Exception as exc:  # NotConfiguredError: the session id is malformed
            self.state = AccountState(checked_at=now, error=str(exc))
            return {"error": str(exc)}
        try:
            async with aclosing(client):
                account = await client.account()
                await self._keep_session(settings, client)
        except IntegrationError as exc:
            self.state = replace(before, checked_at=now, error=str(exc))
            if isinstance(exc, IntegrationAuthError):
                await self._warn("mam.session_invalid", str(exc), now)
            logger.warning("MyAnonamouse account not readable: %s", exc)
            return {"error": str(exc)}
        self.state = AccountState(account=account, checked_at=now)
        await self._warnings(account, before.account, settings, now)
        return {
            "class": account.class_name,
            "ratio": account.ratio,
            "unsatisfied": account.unsatisfied,
            "wedges": account.wedges,
        }

    async def _keep_session(self, settings: MamSettings, client: MamClient) -> None:
        current = settings.session_id.get_secret_value() if settings.session_id else None
        if client.session_id and client.session_id != current:
            await self._save_session(client.session_id)
            logger.info("Stored the new MyAnonamouse session id")

    async def _warnings(
        self,
        account: MamAccount,
        before: MamAccount | None,
        settings: MamSettings,
        now: datetime,
    ) -> None:
        if account.unsatisfied is not None and account.unsatisfied_limit:
            stop_at = account.unsatisfied_limit - settings.unsatisfied_reserve
            if account.unsatisfied >= stop_at:
                await self._warn(
                    "mam.unsatisfied_limit",
                    f"MyAnonamouse: {account.unsatisfied} von {account.unsatisfied_limit} "
                    "unbefriedigten Torrents. Automatische Downloads warten, bis Downloads ihre "
                    "72 Stunden geseedet haben.",
                    now,
                )
        if (
            settings.min_ratio is not None
            and account.ratio is not None
            and account.ratio < settings.min_ratio
        ):
            await self._warn(
                "mam.ratio_low",
                f"MyAnonamouse: Ratio {_ratio(account.ratio)} unter {_ratio(settings.min_ratio)}. "
                "AudioARR lädt von selbst nur noch Freeleech"
                + (" oder mit Wedge." if settings.wedge_when_ratio_low else "."),
                now,
            )
        if account.bonus_points is not None and account.bonus_points >= BONUS_WARNING:
            await self._warn(
                "mam.bonus_cap",
                f"MyAnonamouse: {_number(account.bonus_points)} Bonuspunkte, bei "
                f"{_number(BONUS_CAP)} ist Schluss und weitere verfallen. Im Bonus-Shop "
                "Wedges, Upload oder VIP kaufen; AudioARR gibt keine Punkte aus.",
                now,
            )
        hit_and_runs = account.hit_and_runs or 0
        if hit_and_runs > ((before.hit_and_runs or 0) if before else 0):
            await self._warn(
                "mam.hit_and_run",
                f"MyAnonamouse zählt {hit_and_runs} Hit & Run"
                + ("s" if hit_and_runs != 1 else "")
                + ". Unter „Unsatisfied“ auf MyAnonamouse steht, welche Torrents es sind.",
                now,
                again=before is not None,
            )

    async def _warn(
        self, event_type: str, message: str, now: datetime, *, again: bool = False
    ) -> None:
        """Record a warning, unless the same kind was recorded within ``WARN_EVERY``."""
        async with self._sessions() as session:
            if not again:
                last = await session.scalar(
                    select(HistoryEvent.id)
                    .where(
                        HistoryEvent.event_type == event_type,
                        HistoryEvent.occurred_at >= now - WARN_EVERY,
                    )
                    .limit(1)
                )
                if last is not None:
                    return
            record(session, event_type, message)
            await session.commit()

    # --- decisions -------------------------------------------------------------------------

    async def unsatisfied(self, session: AsyncSession, now: datetime) -> Unsatisfied:
        settings = self._settings()
        account = self.account(now)
        checked_at = self.state.checked_at
        if (
            account is not None
            and checked_at is not None
            and account.unsatisfied is not None
            and account.unsatisfied_limit
        ):
            started = await mam_grabs_since(session, checked_at)
            return Unsatisfied(account.unsatisfied + started, account.unsatisfied_limit, True)
        own = await unsatisfied_count(session, settings, now)
        return Unsatisfied(own, settings.unsatisfied_limit, False)

    def ratio_low(self, now: datetime | None = None) -> bool:
        settings = self._settings()
        account = self.account(now)
        return (
            account is not None
            and settings.min_ratio is not None
            and account.ratio is not None
            and account.ratio < settings.min_ratio
        )

    async def plan(
        self, session: AsyncSession, release: Release, *, automatic: bool, now: datetime
    ) -> GrabPlan:
        """Whether and how ``release`` may be downloaded. Raises ``SeedProtectionError``."""
        if not is_mam(release):
            return GrabPlan()
        settings = self._settings()
        if automatic:
            unsatisfied = await self.unsatisfied(session, now)
            stop_at = unsatisfied.limit - settings.unsatisfied_reserve
            if unsatisfied.count >= stop_at:
                raise SeedProtectionError(
                    f"{unsatisfied.count} von {unsatisfied.limit} unbefriedigten Torrents bei "
                    f"MyAnonamouse (Reserve {settings.unsatisfied_reserve}). Automatische "
                    "Downloads warten, bis Downloads ihre 72 Stunden geseedet haben."
                )

        account = self.account(now)
        attributes = release.attributes or {}
        can_wedge = (
            account is not None
            and not release.freeleech
            and attributes.get("vip") is not True
            and bool(attributes.get("torrent_id"))
            and (account.wedges or 0) > settings.wedge_reserve
        )
        size = release.size_bytes or 0
        if (
            can_wedge
            and settings.wedge_min_size_mb is not None
            and size >= settings.wedge_min_size_mb * MIB
        ):
            return GrabPlan(use_wedge=True, reason=f"ab {settings.wedge_min_size_mb} MB mit Wedge")
        if (
            not release.freeleech
            and self.ratio_low(now)
            and account is not None
            and account.ratio is not None
        ):
            ratio = f"Ratio {_ratio(account.ratio)} unter {_ratio(settings.min_ratio or 0)}"
            if can_wedge and settings.wedge_when_ratio_low:
                return GrabPlan(use_wedge=True, wedge_required=automatic, reason=ratio)
            if automatic:
                left = "" if can_wedge or not settings.wedge_when_ratio_low else ", kein Wedge"
                raise SeedProtectionError(
                    f"{ratio}: AudioARR lädt von selbst nur Freeleech{left}. Von Hand "
                    "auswählen geht weiter."
                )
        return GrabPlan()

    async def download_with_wedge(self, release: Release) -> bytes:
        """The torrent file straight from MyAnonamouse, with a freeleech wedge spent on it."""
        settings = self._settings()
        torrent_id = str((release.attributes or {}).get("torrent_id") or "")
        client = self._client(settings)
        async with aclosing(client):
            torrent = await client.download_torrent(torrent_id, wedge=True)
            await self._keep_session(settings, client)
        account = self.state.account
        if account is not None and account.wedges:
            # Until the next look at the account: one wedge less.
            self.state = replace(
                self.state, account=account.model_copy(update={"wedges": account.wedges - 1})
            )
        return torrent


def _ratio(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _number(value: int) -> str:
    return f"{value:,}".replace(",", ".")
