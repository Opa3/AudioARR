"""Traffic and disk use over time on the statistics page."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.stats import DiskFigures, disk_trends, sample_disks, transfer_figures
from audioarr.db.models import DiskDay, TransferDay

GB = 1024**3
TODAY = date(2026, 12, 31)
"""A Thursday: its week began on the 28th."""


def _moved(day: date, down: int, up: int, **values: str) -> TransferDay:
    return TransferDay(
        day=day,
        client=values.get("client", "qbittorrent"),
        category=values.get("category", "audioarr"),
        indexer=values.get("indexer", "MyAnonamouse"),
        downloaded_bytes=down,
        uploaded_bytes=up,
    )


async def test_nothing_counted_yet(session: AsyncSession) -> None:
    figures = await transfer_figures(session, TODAY)

    assert figures.since is None
    assert [len(span.points) for span in (figures.days, figures.weeks, figures.months)] == [
        30,
        12,
        12,
    ]
    assert figures.months.downloaded_bytes == 0
    assert figures.months.categories == []


async def test_traffic_by_day_week_and_month(session: AsyncSession) -> None:
    session.add_all(
        [
            _moved(TODAY, 100, 10),
            # Monday of the same week, another client and no release.
            _moved(date(2026, 12, 28), 50, 0, client="sabnzbd", indexer=""),
            _moved(date(2026, 12, 1), 7, 700),
            _moved(date(2026, 1, 2), 1, 1),
            # Older than the twelve months.
            _moved(date(2025, 12, 31), 9_999, 9_999),
        ]
    )
    await session.commit()

    figures = await transfer_figures(session, TODAY)

    assert figures.since == date(2025, 12, 31)
    assert (figures.days.downloaded_bytes, figures.days.uploaded_bytes) == (150, 10)
    assert figures.days.points[0].start == date(2026, 12, 2)
    assert figures.days.points[-1].start == TODAY
    assert figures.weeks.points[-1].start == date(2026, 12, 28)
    assert figures.weeks.points[-1].downloaded_bytes == 150
    assert (figures.weeks.downloaded_bytes, figures.weeks.uploaded_bytes) == (157, 710)
    assert figures.months.points[0].start == date(2026, 1, 1)
    assert figures.months.points[-1].start == date(2026, 12, 1)
    assert (figures.months.downloaded_bytes, figures.months.uploaded_bytes) == (158, 711)
    assert [
        (entry.client, entry.category, entry.downloaded_bytes, entry.uploaded_bytes)
        for entry in figures.months.categories
    ] == [("qbittorrent", "audioarr", 108, 711), ("sabnzbd", "audioarr", 50, 0)]
    assert [(entry.name, entry.uploaded_bytes) for entry in figures.months.indexers] == [
        ("MyAnonamouse", 711),
        (None, 0),
    ]


def _disk(used: int, *, total: int = 1_000 * GB, path: str = "/books") -> DiskFigures:
    return DiskFigures(
        uses=["library"],
        paths=[path],
        total_bytes=total,
        used_bytes=used,
        free_bytes=total - used,
    )


async def _measured(session: AsyncSession, *used_by_days_ago: tuple[int, int]) -> None:
    for days_ago, used in used_by_days_ago:
        await sample_disks(session, [_disk(used)], TODAY - timedelta(days=days_ago))
    await session.commit()


async def test_the_last_measurement_of_a_day_is_kept(session: AsyncSession) -> None:
    await _measured(session, (0, 100 * GB), (0, 120 * GB))
    # A folder that could not be measured is left out.
    await sample_disks(
        session, [DiskFigures(uses=["downloads"], paths=["/gone"], error="fehlt")], TODAY
    )

    rows = (await session.scalars(select(DiskDay))).all()
    assert [(row.path, row.used_bytes, row.free_bytes) for row in rows] == [
        ("/books", 120 * GB, 880 * GB)
    ]


async def test_growth_and_the_day_it_is_full(session: AsyncSession) -> None:
    # 10 GB more each day.
    await _measured(session, *((days_ago, 900 * GB - days_ago * 10 * GB) for days_ago in (3, 2, 1)))

    (trend,) = await disk_trends(session, [_disk(900 * GB)], TODAY)

    assert trend.growth_bytes_per_week == pytest.approx(70 * GB)
    assert trend.days_until_full == 10
    assert trend.forecast_from is None
    assert [point.used_bytes // GB for point in trend.points] == [870, 880, 890, 900]


async def test_a_disk_that_gets_emptier_never_fills_up(session: AsyncSession) -> None:
    await _measured(session, (7, 500 * GB))

    (trend,) = await disk_trends(session, [_disk(430 * GB)], TODAY)

    assert trend.growth_bytes_per_week == pytest.approx(-70 * GB)
    assert trend.days_until_full is None


async def test_too_few_days_give_no_forecast(session: AsyncSession) -> None:
    await _measured(session, (2, 500 * GB))

    (trend,) = await disk_trends(session, [_disk(510 * GB)], TODAY)

    assert (trend.growth_bytes_per_week, trend.days_until_full) == (None, None)
    assert trend.forecast_from == TODAY + timedelta(days=1)


async def test_another_disk_at_the_folder_starts_over(session: AsyncSession) -> None:
    await _measured(session, (10, 500 * GB), (40, 100 * GB))

    # The folder is on a disk twice the size now; the old values say nothing about it.
    (trend,) = await disk_trends(session, [_disk(520 * GB, total=2_000 * GB)], TODAY)

    assert [point.day for point in trend.points] == [TODAY]
    assert trend.growth_bytes_per_week is None


async def test_values_older_than_a_month_do_not_count(session: AsyncSession) -> None:
    await _measured(session, (45, 100 * GB), (20, 500 * GB))

    (trend,) = await disk_trends(session, [_disk(520 * GB)], TODAY)

    assert [point.used_bytes // GB for point in trend.points] == [500, 520]
