"""Watching the services (``core/system/outages.py``): the job ``services.check``.

Every two minutes it asks each service that is set up. A service that turns AudioARR away is
left alone for half an hour once that is reported, unless its settings change: asking again
with the same wrong password only gets AudioARR locked out (qBittorrent bans the address).
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.settings import SettingsStore
from audioarr.core.settings.schema import SettingsSection
from audioarr.core.system.checks import Check, HealthChecks, Reach
from audioarr.core.system.outages import apply_checks, service_states
from audioarr.db.base import utcnow
from audioarr.db.models import ServiceState
from audioarr.jobs.pipeline import ClientHealth
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

SERVICES_CHECK = "services.check"
CHECK_EVERY = timedelta(minutes=2)
PAUSE_AFTER_REFUSAL = timedelta(minutes=30)
POLL_COUNTS_FOR = timedelta(minutes=5)
"""How long a failed look at the downloads counts. They are only looked at while some run."""


class ServiceWatch:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        health: Callable[[], HealthChecks],
        clients: Callable[[], Mapping[str, ClientHealth]],
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        """``clients``: what the last look at the downloads found per download client. Both
        are asked at every run, so tests can swap them."""
        self._sessions = session_factory
        self._store = settings_store
        self._health = health
        self._clients = clients
        self._clock = clock
        self._refused: dict[str, tuple[SettingsSection, datetime]] = {}
        """Per service that turned AudioARR away: with which settings, and when."""

    def register(self, registry: JobRegistry) -> None:
        registry.register(SERVICES_CHECK, self.check, max_attempts=1, concurrency=1)
        registry.add_recurring(SERVICES_CHECK, SERVICES_CHECK, every=CHECK_EVERY, run_at_start=True)

    async def check(self, _context: JobContext) -> JobResult:
        now = self._clock()
        async with self._sessions() as session:
            before = {state.name: state for state in await service_states(session)}
        paused = {name for name, state in before.items() if self._paused(state, now)}
        checks = [
            self._with_downloads(check, now)
            for check in await self._health().connections(skip=paused)
        ]
        checks += self._seen_elsewhere(paused)
        async with self._sessions() as session:
            events = await apply_checks(session, checks, now)
            await session.commit()
        for check in checks:
            if check.reach is Reach.REFUSED:
                self._refused[check.name] = (self._section(check.name), now)
            else:
                self._refused.pop(check.name, None)
        return {
            "failing": sorted(
                check.name for check in checks if check.reach in (Reach.DOWN, Reach.REFUSED)
            ),
            "paused": sorted(paused),
            "reported": [event.event_type for event in events],
        }

    def _section(self, name: str) -> SettingsSection:
        section: SettingsSection = getattr(self._store.current, name)
        return section

    def _paused(self, state: ServiceState, now: datetime) -> bool:
        """Whether the service is left alone in this round."""
        if state.reported_at is None or state.name not in self._refused:
            return False
        section, asked_at = self._refused[state.name]
        return section == self._section(state.name) and now - asked_at < PAUSE_AFTER_REFUSAL

    def _seen_elsewhere(self, paused: set[str]) -> list[Check]:
        """A service that is left alone, but that the system page has reached meanwhile."""
        report = self._health().latest
        if report is None:
            return []
        return [
            check
            for check in report.checks
            if check.name in paused
            and check.reach is Reach.UP
            and report.checked_at > self._refused[check.name][1]
        ]

    def _with_downloads(self, check: Check, now: datetime) -> Check:
        """A download client that answers the check, but not the look at its downloads, does
        not work for AudioARR either."""
        client = self._clients().get(check.name)
        if (
            check.reach is not Reach.UP
            or client is None
            or client.reachable
            or client.checked_at is None
            or now - client.checked_at > POLL_COUNTS_FOR
        ):
            return check
        return replace(check, reach=Reach.DOWN, message=client.error or check.message)
