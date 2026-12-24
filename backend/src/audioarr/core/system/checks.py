"""Health checks for the system page and the metrics (docs/betrieb.md#zustandspruefungen).

Each check looks at one part (database, tools, disk space, connections, web search, queue,
imports, downloads, notifications, backups) and says ok, warning or error with a German
sentence. The connection checks ask the services, so a report is kept for a short while and
shared by everyone who asks in that time.
"""

import asyncio
import contextlib
import logging
import shutil
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.backup import list_backups, pending_restore
from audioarr.config import Settings
from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.mam import MamGuard
from audioarr.core.notifications import channel_settings
from audioarr.core.service_names import settings_page
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Download,
    DownloadStage,
    ImportJob,
    ImportStatus,
    Job,
    JobStatus,
    NotificationDelivery,
)
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
)

logger = logging.getLogger(__name__)

GiB = 1024**3
MiB = 1024**2
CONNECTION_TIMEOUT = 15.0
CACHE_FOR = timedelta(seconds=30)
RECENT = timedelta(hours=24)
QUEUE_STUCK_AFTER = timedelta(minutes=15)
BACKUP_TOO_OLD = timedelta(days=2)
DISK_LIMITS = {
    # name: (warning below, error below)
    "disk_config": (2 * GiB, 256 * MiB),
    "disk_library": (10 * GiB, 1 * GiB),
}
_PROBLEM_DOWNLOAD_STAGES = (DownloadStage.ERROR, DownloadStage.MISSING, DownloadStage.STALLED)


class CheckStatus(StrEnum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"
    SKIPPED = "skipped"
    """Not set up, nothing to check."""


class Reach(StrEnum):
    """Whether a service answers, for the watch over outages (``outages.py``)."""

    UP = "up"
    """It answers. It may still have something to complain about, such as an indexer that
    Prowlarr has switched off for a while: that is no outage."""
    DOWN = "down"
    REFUSED = "refused"
    """It answers but turns AudioARR away (wrong password or API key)."""
    UNSET = "unset"
    """Not set up, so there is nothing to watch."""


_SEVERITY = {
    CheckStatus.SKIPPED: 0,
    CheckStatus.OK: 0,
    CheckStatus.WARNING: 1,
    CheckStatus.ERROR: 2,
}


@dataclass(frozen=True)
class Check:
    name: str
    """Stable ID such as ``database`` or ``prowlarr``; the UI translates it."""
    status: CheckStatus
    message: str
    """German sentence, shown as it is."""
    link: str | None = None
    """Page in the UI where the cause can be fixed."""
    value: float | None = None
    """Number behind the check (free bytes, count, timestamp) for the metrics."""
    version: str | None = None
    """What a service says it is (``3.0.2.5780``), for the list of services."""
    checked_at: datetime | None = None
    """When a check last asked its service; ``None`` for what is not a service or was not
    asked (not set up)."""
    reach: Reach | None = None
    """Only for services. ``None`` as well when the check itself broke: nobody knows."""


@dataclass(frozen=True)
class HealthReport:
    checked_at: datetime
    checks: tuple[Check, ...]

    @property
    def status(self) -> CheckStatus:
        worst = max((_SEVERITY[check.status] for check in self.checks), default=0)
        return {0: CheckStatus.OK, 1: CheckStatus.WARNING, 2: CheckStatus.ERROR}[worst]


class _Testable(Protocol):
    async def test(self) -> ConnectionTestResult: ...

    async def aclose(self) -> None: ...


@dataclass
class HealthChecks:
    """Runs the checks. One report at a time; callers within ``cache_for`` share it."""

    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    settings_store: SettingsStore
    adapters: Adapters
    db_revision: str = ""
    clock: Callable[[], datetime] = utcnow
    cache_for: timedelta = CACHE_FOR
    connection_timeout: float = CONNECTION_TIMEOUT
    which: Callable[[str], str | None] = shutil.which
    mam: MamGuard | None = None
    """Account and seed protection at MyAnonamouse (UP-21)."""
    _latest: HealthReport | None = field(default=None, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
    _background: asyncio.Task[None] | None = field(default=None, init=False)

    @property
    def latest(self) -> HealthReport | None:
        return self._latest

    async def recent(self, *, max_age: timedelta, wait: float) -> HealthReport | None:
        """The latest report without waiting for slow services, for the metrics.

        A report older than ``max_age`` is returned as it is while a new one runs in the
        background. Only when there is none yet, this waits up to ``wait`` seconds for it.
        """
        latest = self._latest
        if latest is not None and self.clock() - latest.checked_at <= max_age:
            return latest
        if self._background is None or self._background.done():
            self._background = asyncio.create_task(self._refresh(), name="audioarr-health")
        if latest is None:
            await asyncio.wait({self._background}, timeout=wait)
        return self._latest

    async def _refresh(self) -> None:
        try:
            await self.report(force=True)
        except Exception:
            logger.exception("Health checks failed")

    async def aclose(self) -> None:
        """Stop a check that runs in the background (at shutdown)."""
        if self._background is not None and not self._background.done():
            self._background.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._background

    async def report(
        self, *, max_age: timedelta | None = None, force: bool = False
    ) -> HealthReport:
        """A report no older than ``max_age`` (default ``cache_for``); ``force`` checks now."""
        age_limit = self.cache_for if max_age is None else max_age
        async with self._lock:
            latest = self._latest
            if not force and latest is not None and self.clock() - latest.checked_at <= age_limit:
                return latest
            report = await self._run()
            self._latest = report
            return report

    async def _run(self) -> HealthReport:
        app_settings = self.settings_store.current
        now = self.clock()
        connections = await self.connections()
        async with self.session_factory() as session:
            database = await self._database(session)
            stored = [
                await _jobs(session, now),
                await _imports(session),
                await _downloads(session),
                await _mam(session, self.mam, now),
                await _notifications(session, app_settings, now),
            ]
        disks = await asyncio.to_thread(self._disks, app_settings)
        backups = await asyncio.to_thread(self._backups, now)
        checks = (database, self._tools(), *disks, *connections, *stored, backups)
        return HealthReport(checked_at=now, checks=checks)

    async def connections(self, *, skip: Collection[str] = ()) -> list[Check]:
        """Ask every service that is set up, except those in ``skip``."""
        app_settings = self.settings_store.current
        services: dict[str, Callable[[], Awaitable[Check]]] = {
            "prowlarr": lambda: self._connection(
                "prowlarr", lambda: self.adapters.indexer(app_settings.prowlarr)
            ),
            "qbittorrent": lambda: self._connection(
                "qbittorrent", lambda: self.adapters.download_client(app_settings.qbittorrent)
            ),
            "sabnzbd": lambda: self._connection(
                "sabnzbd", lambda: self.adapters.usenet_client(app_settings.sabnzbd)
            ),
            "audiobookshelf": lambda: self._connection(
                "audiobookshelf", lambda: self.adapters.library_target(app_settings.audiobookshelf)
            ),
            "searxng": lambda: self._searxng(app_settings),
            "filmarr": lambda: self._filmarr(app_settings),
        }
        asked = await asyncio.gather(*(ask() for name, ask in services.items() if name not in skip))
        return [self._stamped(check) for check in asked]

    # ------------------------------------------------------------------------------ parts

    def _stamped(self, check: Check) -> Check:
        """A connection check that asked its service says when."""
        if check.status is CheckStatus.SKIPPED:
            return check
        return replace(check, checked_at=self.clock())

    async def _database(self, session: AsyncSession) -> Check:
        try:
            await session.execute(text("SELECT 1"))
        except Exception as exc:
            return Check("database", CheckStatus.ERROR, f"Datenbank nicht lesbar: {exc}")
        size = _file_size(self.settings.database_path)
        return Check(
            "database",
            CheckStatus.OK,
            f"Stand {self.db_revision or 'unbekannt'}, {_bytes(size)}",
            value=size,
        )

    def _tools(self) -> Check:
        missing = [tool for tool in ("ffprobe", "ffmpeg") if self.which(tool) is None]
        if "ffprobe" in missing:
            return Check(
                "tools",
                CheckStatus.ERROR,
                "ffprobe fehlt, Importe können keine Dateien prüfen",
            )
        if missing:
            return Check("tools", CheckStatus.WARNING, "ffmpeg fehlt")
        return Check("tools", CheckStatus.OK, "ffmpeg und ffprobe vorhanden")

    def _disks(self, app_settings: AppSettings) -> list[Check]:
        return [
            _disk("disk_config", self.settings.config_dir, "Konfiguration"),
            _disk(
                "disk_library",
                Path(app_settings.library.root),
                "Bibliothek",
                link="/settings/library",
            ),
        ]

    async def _connection(self, name: str, build: Callable[[], _Testable]) -> Check:
        """A service AudioARR needs: a problem is an error."""
        try:
            adapter = build()
        except NotConfiguredError:
            return _unset(name, "Nicht eingerichtet")
        result, failed = await self._ask(name, adapter.test, adapter.aclose, CheckStatus.ERROR)
        if failed is not None:
            return failed
        version = f"Version {result.version}" if result.version else "Erreichbar"
        return _answered(name, version, version=result.version)

    async def _searxng(self, app_settings: AppSettings) -> Check:
        """Web search is optional, so a problem is only a warning. Never sends a search."""
        name = "searxng"
        settings = app_settings.searxng
        if not settings.enabled:
            return _unset(name, "Websuche ausgeschaltet")
        try:
            search = self.adapters.web_search(settings)
        except NotConfiguredError:
            return replace(
                _unset(name, "Websuche an, aber keine Adresse"), status=CheckStatus.WARNING
            )
        _, failed = await self._ask(name, search.ping, search.aclose, CheckStatus.WARNING)
        return failed or _answered(name, "Erreichbar, JSON an")

    async def _filmarr(self, app_settings: AppSettings) -> Check:
        """The sister app is optional: AudioARR works without it, so a problem only warns."""
        name = "filmarr"
        settings = app_settings.filmarr
        if not settings.configured():
            return _unset(name, "Nicht eingerichtet")
        client = self.adapters.filmarr(settings)
        result, failed = await self._ask(name, client.test, client.aclose, CheckStatus.WARNING)
        if failed is not None:
            return failed
        return _answered(name, f"Version {result.version}", version=result.version)

    async def _ask(
        self,
        name: str,
        test: Callable[[], Awaitable[ConnectionTestResult]],
        aclose: Callable[[], Awaitable[None]],
        problem: CheckStatus,
    ) -> tuple[ConnectionTestResult, Check | None]:
        """What the service answered, and the check for it if something is wrong."""
        failed = ConnectionTestResult(ok=False)
        link = settings_page(name)
        try:
            result = await asyncio.wait_for(test(), timeout=self.connection_timeout)
        except TimeoutError:
            message = "Keine Antwort in 15 Sekunden"
            return failed, Check(name, problem, message, link=link, reach=Reach.DOWN)
        except IntegrationError as exc:
            reach = Reach.REFUSED if isinstance(exc, IntegrationAuthError) else Reach.DOWN
            return failed, Check(name, problem, str(exc), link=link, reach=reach)
        except Exception:
            logger.exception("Health check %s failed", name)
            return failed, Check(name, problem, "Prüfung fehlgeschlagen, siehe Protokoll")
        finally:
            await _close(aclose)
        if result.ok:
            return result, None
        message = result.message or "Nicht erreichbar"
        return result, Check(name, problem, message, link=link, reach=_reach(result))

    def _backups(self, now: datetime) -> Check:
        planned = pending_restore(self.settings)
        if planned:
            return Check(
                "backups",
                CheckStatus.WARNING,
                f"Beim nächsten Start wird {planned} eingespielt",
                link="/system#backups",
            )
        full = [backup for backup in list_backups(self.settings) if backup.kind == "full"]
        if not full:
            return Check(
                "backups",
                CheckStatus.WARNING,
                "Noch keine vollständige Sicherung",
                link="/system#backups",
            )
        newest = full[0]
        timestamp = newest.created_at.timestamp()
        if now - newest.created_at > BACKUP_TOO_OLD:
            return Check(
                "backups",
                CheckStatus.WARNING,
                f"Letzte vollständige Sicherung ist älter als 2 Tage: {newest.name}",
                link="/system#backups",
                value=timestamp,
            )
        return Check(
            "backups",
            CheckStatus.OK,
            f"Letzte vollständige Sicherung: {newest.name}",
            value=timestamp,
        )


# ------------------------------------------------------------------------- stored state


async def _jobs(session: AsyncSession, now: datetime) -> Check:
    failed = await _count(
        session,
        select(func.count(Job.id)).where(
            Job.status == JobStatus.FAILED, Job.finished_at >= now - RECENT
        ),
    )
    stuck = await _count(
        session,
        select(func.count(Job.id)).where(
            Job.status == JobStatus.QUEUED, Job.run_at < now - QUEUE_STUCK_AFTER
        ),
    )
    if stuck:
        return Check(
            "jobs",
            CheckStatus.WARNING,
            _n(stuck, "Aufgabe wartet", "Aufgaben warten") + " seit über 15 Minuten auf den Start",
            link="/system#jobs",
            value=stuck,
        )
    if failed:
        return Check(
            "jobs",
            CheckStatus.WARNING,
            _n(failed, "Aufgabe ist", "Aufgaben sind")
            + " in den letzten 24 Stunden fehlgeschlagen",
            link="/system#jobs",
            value=failed,
        )
    return Check("jobs", CheckStatus.OK, "Keine fehlgeschlagenen Aufgaben in 24 Stunden", value=0)


async def _imports(session: AsyncSession) -> Check:
    waiting = await _count(
        session,
        select(func.count(ImportJob.id)).where(ImportJob.status == ImportStatus.NEEDS_ATTENTION),
    )
    if waiting:
        return Check(
            "imports",
            CheckStatus.WARNING,
            _n(waiting, "Import braucht", "Importe brauchen") + " eine Entscheidung",
            link="/activity",
            value=waiting,
        )
    return Check("imports", CheckStatus.OK, "Kein Import wartet auf eine Entscheidung", value=0)


async def _downloads(session: AsyncSession) -> Check:
    problems = await _count(
        session,
        select(func.count(Download.id)).where(Download.stage.in_(_PROBLEM_DOWNLOAD_STAGES)),
    )
    if problems:
        return Check(
            "downloads",
            CheckStatus.WARNING,
            _n(
                problems,
                "Download hängt, fehlt oder meldet",
                "Downloads hängen, fehlen oder melden",
            )
            + " einen Fehler",
            link="/activity",
            value=problems,
        )
    return Check("downloads", CheckStatus.OK, "Keine Downloads mit Problemen", value=0)


async def _mam(session: AsyncSession, guard: MamGuard | None, now: datetime) -> Check:
    """Hit-and-run danger first, then what the account says (docs/mam.md)."""
    link = "/settings/myanonamouse"
    risks = await _count(
        session, select(func.count(Download.id)).where(Download.seed_warning.is_not(None))
    )
    if risks:
        return Check(
            "myanonamouse",
            CheckStatus.WARNING,
            _n(risks, "Download droht", "Downloads droht") + " ein Hit & Run",
            link="/activity",
            value=risks,
        )
    if guard is None:
        return Check("myanonamouse", CheckStatus.SKIPPED, "Nicht eingerichtet", link=link)
    unsatisfied = await guard.unsatisfied(session, now)
    counted = f"{unsatisfied.count} von {unsatisfied.limit} unbefriedigt"
    if not guard.configured:
        return Check(
            "myanonamouse",
            CheckStatus.SKIPPED,
            f"Ohne eigene Sitzung, eigene Downloads: {counted}",
            link=link,
            value=unsatisfied.count,
        )
    state = guard.state
    if state.error and guard.account(now) is None:
        return Check("myanonamouse", CheckStatus.WARNING, state.error, link=link)
    account = guard.account(now)
    if account is None:
        return Check("myanonamouse", CheckStatus.OK, "Konto noch nicht gelesen", link=link)
    parts = [counted]
    if account.ratio is not None:
        parts.insert(0, f"Ratio {account.ratio:.2f}".replace(".", ","))
    if account.wedges is not None:
        parts.append(f"{account.wedges} Wedges")
    if account.bonus_points is not None:
        parts.append(f"{account.bonus_points:,} Bonuspunkte".replace(",", "."))
    paused = unsatisfied.count >= unsatisfied.limit - guard.settings().unsatisfied_reserve
    if paused or guard.ratio_low(now) or account.hit_and_runs:
        why = []
        if account.hit_and_runs:
            why.append(f"{account.hit_and_runs} Hit & Run")
        if paused:
            why.append("automatische Downloads warten")
        elif guard.ratio_low(now):
            why.append("nur Freeleech")
        return Check(
            "myanonamouse",
            CheckStatus.WARNING,
            _first_upper(", ".join(why)) + ": " + ", ".join(parts),
            link=link,
            value=unsatisfied.count,
        )
    return Check(
        "myanonamouse", CheckStatus.OK, ", ".join(parts), link=link, value=unsatisfied.count
    )


async def _notifications(session: AsyncSession, settings: AppSettings, now: datetime) -> Check:
    link = "/settings/notifications"
    if not any(channel.enabled for channel in channel_settings(settings).values()):
        return Check("notifications", CheckStatus.SKIPPED, "Kein Kanal eingeschaltet", link=link)
    since = now - RECENT
    failed = await _count(
        session,
        select(func.count(NotificationDelivery.id)).where(
            NotificationDelivery.status == "failed", NotificationDelivery.updated_at >= since
        ),
    )
    if failed:
        return Check(
            "notifications",
            CheckStatus.WARNING,
            _n(failed, "Nachricht", "Nachrichten") + " in 24 Stunden nicht zugestellt",
            link=link,
            value=failed,
        )
    return Check(
        "notifications", CheckStatus.OK, "Alle Nachrichten der letzten 24 Stunden zugestellt"
    )


# ---------------------------------------------------------------------------- helpers


def _unset(name: str, message: str) -> Check:
    return Check(name, CheckStatus.SKIPPED, message, link=settings_page(name), reach=Reach.UNSET)


def _answered(name: str, message: str, *, version: str | None = None) -> Check:
    return Check(
        name,
        CheckStatus.OK,
        message,
        link=settings_page(name),
        version=version or None,
        reach=Reach.UP,
    )


def _reach(result: ConnectionTestResult) -> Reach:
    if result.refused:
        return Reach.REFUSED
    # Who says its version is there, whatever else is wrong.
    return Reach.UP if result.ok or result.version else Reach.DOWN


def _disk(name: str, path: Path, label: str, *, link: str | None = None) -> Check:
    if not path.is_dir():
        return Check(name, CheckStatus.ERROR, f"Ordner {path} fehlt", link=link)
    try:
        free = shutil.disk_usage(path).free
    except OSError as exc:
        return Check(name, CheckStatus.ERROR, f"{label}: {exc.strerror or exc}", link=link)
    warning, error = DISK_LIMITS[name]
    message = f"{_bytes(free)} frei in {path}"
    if free < error:
        return Check(name, CheckStatus.ERROR, message, link=link, value=free)
    if free < warning:
        return Check(name, CheckStatus.WARNING, message, link=link, value=free)
    return Check(name, CheckStatus.OK, message, value=free)


async def _count(session: AsyncSession, statement: object) -> int:
    return int((await session.execute(statement)).scalar_one())  # type: ignore[call-overload]


async def _close(aclose: Callable[[], Awaitable[None]]) -> None:
    try:
        await aclose()
    except Exception:
        logger.debug("Closing an adapter after the health check failed", exc_info=True)


def _first_upper(text: str) -> str:
    return text[:1].upper() + text[1:]


def _n(count: int, one: str, many: str) -> str:
    """``1 Import braucht`` / ``3 Importe brauchen``."""
    return f"{count} {one if count == 1 else many}"


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _bytes(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024
    return f"{size:.1f} TB".replace(".", ",")
