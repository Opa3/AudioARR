"""Upload and download over time (statistics page), from ``transfer_days``.

The clients' counters are read by the download poll (``core/transfers.py``), so there are numbers
from the day the counting started. Three spans: the last 30 days by day, the last 12 weeks by
week (Monday first) and the last 12 months by month, all in UTC and with the running one.
"""

from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.db.models import TransferDay

DAYS = 30
WEEKS = 12
MONTHS = 12


class Moved(BaseModel):
    downloaded_bytes: int = 0
    uploaded_bytes: int = 0

    def add(self, row: TransferDay) -> None:
        self.downloaded_bytes += row.downloaded_bytes
        self.uploaded_bytes += row.uploaded_bytes


class TransferPoint(Moved):
    start: date
    """The day, the Monday of the week or the first of the month."""


class TransferCategory(Moved):
    client: str
    category: str


class TransferIndexer(Moved):
    name: str | None
    """``None``: the release is not known."""


class TransferSpan(Moved):
    """One span with its total and its parts, the busiest part first."""

    points: list[TransferPoint]
    categories: list[TransferCategory]
    indexers: list[TransferIndexer]


class TransferFigures(BaseModel):
    since: date | None
    """The first day anything was counted. ``None``: nothing yet."""
    days: TransferSpan
    weeks: TransferSpan
    months: TransferSpan


def _week(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _month(day: date) -> date:
    return day.replace(day=1)


def day_starts(today: date) -> list[date]:
    return [today - timedelta(days=back) for back in range(DAYS - 1, -1, -1)]


def week_starts(today: date) -> list[date]:
    return [_week(today) - timedelta(weeks=back) for back in range(WEEKS - 1, -1, -1)]


def month_starts(today: date) -> list[date]:
    found = [_month(today)]
    while len(found) < MONTHS:
        found.append(_month(found[-1] - timedelta(days=1)))
    return found[::-1]


def _busiest(share: Moved) -> int:
    return -(share.downloaded_bytes + share.uploaded_bytes)


def _span(
    rows: Sequence[TransferDay], starts: list[date], bucket: Callable[[date], date]
) -> TransferSpan:
    points = {start: TransferPoint(start=start) for start in starts}
    categories: dict[tuple[str, str], TransferCategory] = {}
    indexers: defaultdict[str, Moved] = defaultdict(Moved)
    total = Moved()
    for row in rows:
        if (point := points.get(bucket(row.day))) is None:
            continue
        point.add(row)
        total.add(row)
        indexers[row.indexer].add(row)
        categories.setdefault(
            (row.client, row.category), TransferCategory(client=row.client, category=row.category)
        ).add(row)
    return TransferSpan(
        downloaded_bytes=total.downloaded_bytes,
        uploaded_bytes=total.uploaded_bytes,
        points=list(points.values()),
        categories=sorted(categories.values(), key=_busiest),
        indexers=sorted(
            (
                TransferIndexer(
                    name=name or None,
                    downloaded_bytes=moved.downloaded_bytes,
                    uploaded_bytes=moved.uploaded_bytes,
                )
                for name, moved in indexers.items()
            ),
            key=_busiest,
        ),
    )


async def transfer_figures(session: AsyncSession, today: date) -> TransferFigures:
    days, weeks, months = day_starts(today), week_starts(today), month_starts(today)
    since = await session.scalar(select(func.min(TransferDay.day)))
    # The month span reaches furthest back.
    rows = (await session.scalars(select(TransferDay).where(TransferDay.day >= months[0]))).all()
    return TransferFigures(
        since=since,
        days=_span(rows, days, lambda day: day),
        weeks=_span(rows, weeks, _week),
        months=_span(rows, months, _month),
    )
