"""How full the disks were over time, and when they will be full (statistics page).

A job (``jobs/stats.py``) measures the folders a few times a day and keeps the last value of
each day per file system. The growth is the slope of a straight line through the values of the
last 30 days: one big download or clean-up does not decide it alone. Only values of a disk with
the same size as today count, so a new or bigger disk starts over.
"""

import math
from collections.abc import Sequence
from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.stats.figures import DiskFigures
from audioarr.db.models import DiskDay

TREND_DAYS = 30
MIN_SPAN_DAYS = 3
"""Fewer days between the first and the last value say nothing about the growth."""
SAME_SIZE = 0.01
"""A disk whose size differs by more than this share is another disk."""


class DiskPoint(BaseModel):
    day: date
    used_bytes: int


class DiskTrend(BaseModel):
    path: str
    """As in ``DiskFigures.paths[0]``."""
    total_bytes: int
    points: list[DiskPoint]
    """One value per measured day, the oldest first, today's as measured now."""
    growth_bytes_per_week: float | None
    """``None``: not enough days yet. Negative: it gets emptier."""
    days_until_full: int | None
    """``None``: not enough days yet, or it does not get fuller."""
    forecast_from: date | None
    """The day from which there are enough values, while there are not. ``None`` once there are."""


def _measured(disk: DiskFigures) -> tuple[str, int, int, int] | None:
    if disk.total_bytes is None or disk.used_bytes is None or disk.free_bytes is None:
        return None
    return disk.paths[0], disk.total_bytes, disk.used_bytes, disk.free_bytes


async def sample_disks(session: AsyncSession, disks: Sequence[DiskFigures], today: date) -> int:
    """Keep what was measured as today's value. Returns how many file systems it was."""
    kept = 0
    for disk in disks:
        if (measured := _measured(disk)) is None:
            continue
        path, total, used, free = measured
        statement = insert(DiskDay).values(
            day=today, path=path, total_bytes=total, used_bytes=used, free_bytes=free
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=["day", "path"],
                set_={"total_bytes": total, "used_bytes": used, "free_bytes": free},
            )
        )
        kept += 1
    return kept


def slope(values: Sequence[tuple[int, int]]) -> float:
    """Bytes per day: the least-squares line through ``(day number, used bytes)``."""
    mean_day = sum(day for day, _ in values) / len(values)
    mean_used = sum(used for _, used in values) / len(values)
    spread = sum((day - mean_day) ** 2 for day, _ in values)
    return sum((day - mean_day) * (used - mean_used) for day, used in values) / spread


async def disk_trends(
    session: AsyncSession, disks: Sequence[DiskFigures], today: date
) -> list[DiskTrend]:
    """One trend per file system that can be measured now, in the order of ``disks``."""
    first = today - timedelta(days=TREND_DAYS - 1)
    trends = []
    for disk in disks:
        if (measured := _measured(disk)) is None:
            continue
        path, total, used, free = measured
        stored = await session.execute(
            select(DiskDay.day, DiskDay.used_bytes, DiskDay.total_bytes)
            .where(DiskDay.path == path, DiskDay.day >= first, DiskDay.day < today)
            .order_by(DiskDay.day)
        )
        points = [
            DiskPoint(day=day, used_bytes=value)
            for day, value, size in stored
            if abs(size - total) <= total * SAME_SIZE
        ]
        points.append(DiskPoint(day=today, used_bytes=used))
        growth: float | None = None
        until_full: int | None = None
        forecast_from: date | None = None
        if (points[-1].day - points[0].day).days >= MIN_SPAN_DAYS:
            per_day = slope([(point.day.toordinal(), point.used_bytes) for point in points])
            growth = per_day * 7
            if per_day > 0:
                until_full = math.floor(free / per_day)
        else:
            forecast_from = points[0].day + timedelta(days=MIN_SPAN_DAYS)
        trends.append(
            DiskTrend(
                path=path,
                total_bytes=total,
                points=points,
                growth_bytes_per_week=growth,
                days_until_full=until_full,
                forecast_from=forecast_from,
            )
        )
    return trends
