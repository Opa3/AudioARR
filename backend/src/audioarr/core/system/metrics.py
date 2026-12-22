"""Prometheus metrics in the text format (docs/betrieb.md#überwachung).

Counts come straight from the database. The check results come from the latest health report;
one older than five minutes is renewed in the background, so a scrape never waits for slow
services (only the very first one, at most five seconds).
"""

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr import __version__
from audioarr.core.system.checks import CheckStatus, HealthChecks
from audioarr.db.models import (
    Download,
    DownloadStage,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    Job,
    JobStatus,
    LibraryItem,
    NotificationDelivery,
    Wish,
    WishStatus,
)

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
REPORT_MAX_AGE = timedelta(minutes=5)
REPORT_WAIT = 5.0
"""Seconds a scrape waits for the very first report; Prometheus gives up after 10."""
_CHECK_LEVEL = {CheckStatus.OK: 0, CheckStatus.WARNING: 1, CheckStatus.ERROR: 2}

type Labels = Mapping[str, str]
type Sample = tuple[Labels, float]


@dataclass(frozen=True)
class Runtime:
    """What only the running application knows."""

    uptime_seconds: float
    live_connections: int


async def render_metrics(
    session_factory: async_sessionmaker[AsyncSession],
    health: HealthChecks,
    runtime: Runtime,
) -> str:
    out = _Exposition()
    out.add("audioarr_info", "gauge", "Version of AudioARR.", [({"version": __version__}, 1)])
    out.add(
        "audioarr_uptime_seconds",
        "gauge",
        "Seconds since AudioARR started.",
        [({}, round(runtime.uptime_seconds, 1))],
    )
    async with session_factory() as session:
        out.add(
            "audioarr_wishes",
            "gauge",
            "Wishes by status, volumes of series wishes included.",
            _by_status(await _group(session, Wish.status), WishStatus, "status"),
        )
        out.add(
            "audioarr_imports",
            "gauge",
            "Import jobs by status.",
            _by_status(await _group(session, ImportJob.status), ImportStatus, "status"),
        )
        out.add(
            "audioarr_downloads",
            "gauge",
            "Downloads by stage.",
            _by_status(await _group(session, Download.stage), DownloadStage, "stage"),
        )
        out.add(
            "audioarr_jobs",
            "gauge",
            "Background jobs by status. Finished jobs are purged after some days.",
            _by_status(await _group(session, Job.status), JobStatus, "status"),
        )
        library = await session.scalar(
            select(func.count(LibraryItem.id)).where(LibraryItem.is_missing.is_(False))
        )
        out.add(
            "audioarr_library_items",
            "gauge",
            "Audiobooks found in the library folder.",
            [({}, library or 0)],
        )
        history = await session.scalar(select(func.max(HistoryEvent.id)))
        out.add(
            "audioarr_history_events_total",
            "counter",
            "Entries written to the history.",
            [({}, history or 0)],
        )
        deliveries = (
            await session.execute(
                select(
                    NotificationDelivery.channel,
                    NotificationDelivery.status,
                    func.count(NotificationDelivery.id),
                ).group_by(NotificationDelivery.channel, NotificationDelivery.status)
            )
        ).all()
        out.add(
            "audioarr_notifications_total",
            "counter",
            "Notifications by channel and outcome (sent, failed).",
            [
                ({"channel": channel, "status": status}, count)
                for channel, status, count in deliveries
            ],
        )
    out.add(
        "audioarr_live_connections",
        "gauge",
        "Open live connections of browser tabs.",
        [({}, runtime.live_connections)],
    )

    report = await health.recent(max_age=REPORT_MAX_AGE, wait=REPORT_WAIT)
    if report is None:
        return out.text()
    out.add(
        "audioarr_check_status",
        "gauge",
        "Health check result: 0 ok, 1 warning, 2 error. Checks that are not set up are left out.",
        [
            ({"check": check.name}, _CHECK_LEVEL[check.status])
            for check in report.checks
            if check.status is not CheckStatus.SKIPPED
        ],
    )
    out.add(
        "audioarr_check_timestamp_seconds",
        "gauge",
        "When the health checks ran last.",
        [({}, report.checked_at.timestamp())],
    )
    by_name = {check.name: check for check in report.checks}
    out.add(
        "audioarr_disk_free_bytes",
        "gauge",
        "Free space of the config and library folders.",
        [
            ({"folder": name.removeprefix("disk_")}, check.value)
            for name, check in by_name.items()
            if name.startswith("disk_") and check.value is not None
        ],
    )
    backup = by_name.get("backups")
    if backup is not None and backup.value is not None:
        out.add(
            "audioarr_last_backup_timestamp_seconds",
            "gauge",
            "Time of the newest full backup.",
            [({}, backup.value)],
        )
    return out.text()


async def _group(session: AsyncSession, column: object) -> dict[str, int]:
    rows = await session.execute(
        select(column, func.count()).group_by(column)  # type: ignore[call-overload]
    )
    return {str(value): int(count) for value, count in rows.all()}


def _by_status(counts: Mapping[str, int], values: type[StrEnum], label: str) -> list[Sample]:
    """Every known value, also those with 0, so a series does not vanish."""
    return [({label: value.value}, counts.get(value.value, 0)) for value in values]


class _Exposition:
    def __init__(self) -> None:
        self._lines: list[str] = []

    def add(self, name: str, kind: str, help_text: str, samples: Iterable[Sample]) -> None:
        self._lines.append(f"# HELP {name} {help_text}")
        self._lines.append(f"# TYPE {name} {kind}")
        for labels, value in samples:
            self._lines.append(f"{name}{_labels(labels)} {_number(value)}")

    def text(self) -> str:
        return "\n".join(self._lines) + "\n"


def _labels(labels: Labels) -> str:
    if not labels:
        return ""
    inner = ",".join(f'{key}="{_escape(value)}"' for key, value in labels.items())
    return "{" + inner + "}"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _number(value: float) -> str:
    if isinstance(value, int) or (math.isfinite(value) and value == int(value)):
        return str(int(value))
    return repr(float(value))
