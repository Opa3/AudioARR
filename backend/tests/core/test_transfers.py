"""What AudioARR's downloads move is counted per day (statistics page)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.crypto import SecretCipher
from audioarr.core.transfers import advance
from audioarr.db.models import Download, TransferDay
from audioarr.integrations.download_clients.base import DownloadState

from ..fakes import FakeDownloadClient
from .test_downloads import _grab, _poll, _searched

MONDAY = datetime(2026, 12, 7, 12, tzinfo=UTC)


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


@pytest.mark.parametrize(
    ("counted", "reading", "expected"),
    [
        (0, 500, (500, 500)),
        (500, 800, (300, 800)),
        # A client that reports less for a moment is not counted twice later.
        (800, 700, (0, 800)),
        (800, None, (0, 800)),
        # From before the counting: the first reading is only the starting point.
        (None, 900, (0, 900)),
        (None, None, (0, None)),
    ],
)
def test_only_what_is_new_counts(
    counted: int | None, reading: int | None, expected: tuple[int, int | None]
) -> None:
    assert advance(counted, reading) == expected


async def _days(session: AsyncSession) -> list[tuple[str, str, str, str, int, int]]:
    rows = await session.scalars(select(TransferDay).order_by(TransferDay.day))
    return [
        (
            row.day.isoformat(),
            row.client,
            row.category,
            row.indexer,
            row.downloaded_bytes,
            row.uploaded_bytes,
        )
        for row in rows
    ]


async def test_each_poll_adds_what_is_new_to_its_day(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    assert download.client_id is not None
    indexer = releases[0].indexer_name

    client.update(
        download.client_id,
        state=DownloadState.DOWNLOADING,
        progress=0.5,
        downloaded_bytes=500,
        uploaded_bytes=40,
    )
    await _poll(session, client, now=MONDAY)
    client.update(download.client_id, downloaded_bytes=900, uploaded_bytes=100)
    await _poll(session, client, now=MONDAY + timedelta(hours=1))
    client.update(download.client_id, downloaded_bytes=1_000, uploaded_bytes=300)
    await _poll(session, client, now=MONDAY + timedelta(days=1))
    # Nothing new: no row for that day.
    await _poll(session, client, now=MONDAY + timedelta(days=2))

    assert await _days(session) == [
        ("2026-12-07", "qbittorrent", "audioarr", indexer, 900, 100),
        ("2026-12-08", "qbittorrent", "audioarr", indexer, 100, 200),
    ]


async def test_a_download_from_before_the_counting_starts_from_what_it_has(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    assert download.client_id is not None
    # As the migration leaves the rows that exist already.
    download.counted_downloaded_bytes = None
    download.counted_uploaded_bytes = None
    await session.commit()

    client.update(
        download.client_id,
        state=DownloadState.SEEDING,
        progress=1.0,
        downloaded_bytes=5_000,
        uploaded_bytes=7_000,
    )
    await _poll(session, client, now=MONDAY)
    assert await _days(session) == []
    client.update(download.client_id, uploaded_bytes=7_250)
    await _poll(session, client, now=MONDAY)

    assert [row[4:] for row in await _days(session)] == [(0, 250)]


async def test_the_numbers_stay_when_the_download_is_deleted(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    assert download.client_id is not None
    client.update(download.client_id, state=DownloadState.DOWNLOADING, downloaded_bytes=10)
    await _poll(session, client, now=MONDAY)

    for row in await session.scalars(select(Download)):
        await session.delete(row)
    await session.commit()

    assert [row[4:] for row in await _days(session)] == [(10, 0)]
