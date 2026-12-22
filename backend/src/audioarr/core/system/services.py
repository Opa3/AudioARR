"""What the services report about themselves (docs/betrieb.md#meldungen-der-dienste).

Prowlarr has a health check, SABnzbd shows warnings and news server errors, qBittorrent has the
state of its network connection. The system page shows these lines as the services word them,
under "Meldungen der Dienste". Audiobookshelf, SearXNG, Filmarr and MyAnonamouse have nothing
of the kind, so they only show up in the list of services (``HealthChecks``).

The services are asked when the page is opened and nobody asked within ten minutes; "Jetzt
prüfen" asks at once. The answer is kept in memory and shared by everyone who asks, so opening
the page twice does not ask a service twice. A service that cannot be asked is reported as such,
the others are still read.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.integrations.base import IntegrationError, ServiceMessage

logger = logging.getLogger(__name__)

type ServiceKind = Literal["prowlarr", "sabnzbd", "qbittorrent"]

CACHE_FOR = timedelta(minutes=10)
TIMEOUT = 15.0

_SEVERITY = {"error": 0, "warning": 1, "notice": 2}
_OLDEST = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True)
class ServiceReport:
    """What one service said, or why it could not be asked."""

    kind: ServiceKind
    name: str
    link: str | None
    """The service's own page, from the address in the settings."""
    error: str | None = None
    """Why the service could not be asked. Then ``messages`` is empty."""
    messages: tuple[ServiceMessage, ...] = ()
    """Worst first, then newest first."""


@dataclass(frozen=True)
class ServiceRound:
    """One round of asking. Only services that are set up are in it."""

    read_at: datetime
    services: tuple[ServiceReport, ...]


class _Reporting(Protocol):
    async def health(self) -> list[ServiceMessage]: ...

    async def aclose(self) -> None: ...


@dataclass
class ServiceReader:
    """Asks the services and keeps the last round. One round at a time."""

    settings_store: SettingsStore
    adapters: Adapters
    clock: Callable[[], datetime] = utcnow
    cache_for: timedelta = CACHE_FOR
    timeout: float = TIMEOUT
    _latest: ServiceRound | None = field(default=None, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    @property
    def latest(self) -> ServiceRound | None:
        return self._latest

    async def round(self, *, force: bool = False) -> ServiceRound:
        """The last round if it is younger than ``cache_for``, else a new one. ``force``: ask
        now."""
        async with self._lock:
            latest = self._latest
            if not force and latest is not None and self.clock() - latest.read_at <= self.cache_for:
                return latest
            self._latest = await self._read()
            return self._latest

    async def _read(self) -> ServiceRound:
        app_settings = self.settings_store.current
        asked = await asyncio.gather(
            self._ask(
                "prowlarr",
                "Prowlarr",
                app_settings.prowlarr.url,
                lambda: self.adapters.indexer(app_settings.prowlarr),
            ),
            self._ask(
                "sabnzbd",
                "SABnzbd",
                app_settings.sabnzbd.url,
                lambda: self.adapters.usenet_client(app_settings.sabnzbd),
            ),
            self._ask(
                "qbittorrent",
                "qBittorrent",
                app_settings.qbittorrent.url,
                lambda: self.adapters.download_client(app_settings.qbittorrent),
            ),
        )
        return ServiceRound(
            read_at=self.clock(), services=tuple(report for report in asked if report is not None)
        )

    async def _ask(
        self, kind: ServiceKind, name: str, url: str, build: Callable[[], _Reporting]
    ) -> ServiceReport | None:
        link = url or None
        try:
            adapter = build()
        except NotConfiguredError:
            return None
        try:
            messages = await asyncio.wait_for(adapter.health(), timeout=self.timeout)
        except TimeoutError:
            return ServiceReport(kind, name, link, error="Keine Antwort in 15 Sekunden")
        except IntegrationError as exc:
            return ServiceReport(kind, name, link, error=str(exc))
        except Exception:
            logger.exception("Reading what %s reports failed", name)
            return ServiceReport(kind, name, link, error="Abfrage fehlgeschlagen, siehe Protokoll")
        finally:
            await _close(adapter.aclose)
        ordered = sorted(
            messages,
            key=lambda message: (
                _SEVERITY[message.level],
                -(message.at or _OLDEST).timestamp(),
            ),
        )
        return ServiceReport(kind, name, link, messages=tuple(ordered))


async def _close(aclose: Callable[[], Awaitable[None]]) -> None:
    with contextlib.suppress(Exception):
        await aclose()
