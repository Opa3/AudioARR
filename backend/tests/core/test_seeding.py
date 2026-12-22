"""Seed protection (UP-21, AP-210, AP-211): minimum seed time, resume, hit-and-run warnings."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import PollResult, poll_downloads
from audioarr.core.seeding import (
    MAX_RESUMES,
    at_risk,
    seed_risk,
    unsatisfied_count,
)
from audioarr.core.settings import DownloadSettings, MamSettings
from audioarr.db.base import utcnow
from audioarr.db.models import Download, DownloadStage, HistoryEvent
from audioarr.integrations.download_clients.base import DownloadState

from ..fakes import FakeDownloadClient
from .test_downloads import QBT, _grab, _searched

HOUR = 3600


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


def _stage(download: Download) -> DownloadStage:
    """The stage as it is now (keeps mypy from narrowing it across polls)."""
    return download.stage


async def _events(session: AsyncSession, event_type: str) -> list[str]:
    rows = await session.scalars(
        select(HistoryEvent.message)
        .where(HistoryEvent.event_type == event_type)
        .order_by(HistoryEvent.id)
    )
    return [message or "" for message in rows]


async def _seeding(
    session: AsyncSession, cipher: SecretCipher, **settings: object
) -> tuple[Download, FakeDownloadClient, DownloadSettings]:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download_settings = DownloadSettings.model_validate(settings)
    download = await _grab(session, cipher, client, wish, releases[0], settings=download_settings)
    assert download.client_id is not None
    client.update(download.client_id, state=DownloadState.SEEDING, progress=1.0)
    return download, client, download_settings


async def _poll(
    session: AsyncSession,
    client: FakeDownloadClient,
    settings: DownloadSettings,
    mam: MamSettings | None = None,
    now: datetime | None = None,
) -> PollResult:
    result = await poll_downloads(
        session, client, client_settings=QBT, settings=settings, mam=mam, now=now
    )
    await session.commit()
    return result


async def test_a_ratio_limit_never_ends_seeding_before_the_minimum(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    download, client, settings = await _seeding(session, cipher, seed_ratio_limit=1.0)
    client_id = download.client_id
    assert client_id is not None
    assert client.added[0].seed_ratio_limit is None

    # A limit set by an older AudioARR or by hand is taken away until the 72 hours are reached.
    client.update(client_id, ratio_limit=1.0, seeding_seconds=10 * HOUR, ratio=0.4)
    await _poll(session, client, settings)
    assert client.share_limits == [(client_id, None, None)]

    client.update(client_id, seeding_seconds=72 * HOUR, ratio=1.2)
    await _poll(session, client, settings)
    assert client.share_limits[-1] == (client_id, 1.0, None)
    assert download.seed_satisfied_at is not None
    assert await _events(session, "download.seed_satisfied") == [
        f"Mindest-Seedzeit erreicht (72 Stunden): {download.name}"
    ]

    # Reached once is enough: nothing happens on the next poll.
    await _poll(session, client, settings)
    assert len(client.share_limits) == 2


async def test_a_download_stopped_too_early_is_started_again(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    download, client, settings = await _seeding(session, cipher)
    client_id = download.client_id
    assert client_id is not None

    client.update(client_id, state=DownloadState.COMPLETED, seeding_seconds=20 * HOUR)
    await _poll(session, client, settings)

    assert client.resumed == [client_id]
    assert download.stage is DownloadStage.SEEDING
    assert download.seed_warning is None
    assert await _events(session, "download.resumed") == [
        f"Wieder gestartet, die Mindest-Seedzeit fehlt noch (20 von 72 Stunden): {download.name}"
    ]


async def test_something_that_stops_it_again_and_again_is_left_to_a_person(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    download, client, settings = await _seeding(session, cipher)
    client_id = download.client_id
    assert client_id is not None

    for _ in range(MAX_RESUMES + 1):
        client.update(client_id, state=DownloadState.COMPLETED, seeding_seconds=20 * HOUR)
        await _poll(session, client, settings)

    assert len(client.resumed) == MAX_RESUMES
    assert download.stage is DownloadStage.COMPLETED
    assert download.seed_warning is not None
    assert "In qBittorrent angehalten, 20 von 72 Stunden geseedet" in download.seed_warning


async def test_without_keep_seeding_a_stop_is_a_warning_once_and_ends_with_seeding(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    download, client, settings = await _seeding(session, cipher)
    client_id = download.client_id
    assert client_id is not None
    mam = MamSettings(keep_seeding=False)

    client.update(client_id, state=DownloadState.COMPLETED, seeding_seconds=5 * HOUR)
    await _poll(session, client, settings, mam)
    await _poll(session, client, settings, mam)

    assert client.resumed == []
    risks = await _events(session, "download.seed_risk")
    assert len(risks) == 1
    assert risks[0].startswith(f"Hit & Run droht: {download.name}. In qBittorrent angehalten")
    assert [item.id for item in await at_risk(session)] == [download.id]

    client.update(client_id, state=DownloadState.SEEDING)
    await _poll(session, client, settings, mam)
    assert download.seed_warning is None
    assert await _events(session, "download.seed_safe") == [
        f"Kein Hit & Run mehr in Sicht (seedet wieder): {download.name}"
    ]


async def test_a_download_gone_before_its_time_is_in_danger(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    download, client, settings = await _seeding(session, cipher)
    client_id = download.client_id
    assert client_id is not None
    client.update(client_id, seeding_seconds=30 * HOUR)
    await _poll(session, client, settings)
    assert _stage(download) is DownloadStage.SEEDING

    client.downloads.pop(client_id)
    later = utcnow() + timedelta(minutes=20)
    await _poll(session, client, settings, now=utcnow())
    await _poll(session, client, settings, now=later)

    assert download.stage is DownloadStage.MISSING
    assert download.seed_warning is not None
    assert download.seed_warning.startswith("Aus qBittorrent verschwunden, 30 von 72 Stunden")


async def test_a_deadline_that_cannot_be_kept_any_more_is_a_danger(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    download, _client, _settings = await _seeding(session, cipher)
    download.stage = DownloadStage.SEEDING
    download.seeding_seconds = 10 * HOUR
    mam = MamSettings()

    assert seed_risk(download, mam, download.created_at + timedelta(days=20)) is None
    risk = seed_risk(download, mam, download.created_at + timedelta(days=28, hours=12))
    assert risk is not None
    assert risk.startswith("Die Frist reicht nicht mehr: 10 von 72 Stunden geseedet, noch 62")

    download.seeding_seconds = 72 * HOUR
    assert seed_risk(download, mam, download.created_at + timedelta(days=29)) is None


async def test_unsatisfied_counts_own_mam_downloads_of_the_window(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    download, client, settings = await _seeding(session, cipher)
    mam = MamSettings()
    now = utcnow()
    assert await unsatisfied_count(session, mam, now) == 1

    assert download.client_id is not None
    client.update(download.client_id, seeding_seconds=73 * HOUR)
    await _poll(session, client, settings)
    assert await unsatisfied_count(session, mam, now) == 0

    download.seed_satisfied_at = None
    download.seeding_seconds = 1
    await session.commit()
    assert await unsatisfied_count(session, mam, now + timedelta(days=31)) == 0
