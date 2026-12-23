from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.blocklist import failed_attempts
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import (
    ACTIVE_STAGES,
    MISSING_GRACE,
    UNOBSERVED,
    GrabError,
    GrabLimitReachedError,
    PollResult,
    grab,
    poll_downloads,
)
from audioarr.core.search import SearchBudget, load_wish, search_wish
from audioarr.core.settings import (
    DownloadSettings,
    PathMapping,
    QbittorrentSettings,
    SearchSettings,
)
from audioarr.core.wishes import cancel_wish, wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Download,
    DownloadStage,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    Release,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.download_clients.base import (
    AddDownload,
    ConnectionStatus,
    DownloadState,
)
from audioarr.integrations.indexers.base import ReleaseCandidate

from ..fakes import RAD_2, FakeDownloadClient, FakeIndexer, mam_hit

QBT = QbittorrentSettings(
    url="http://qbittorrent.test:8080",
    category="audioarr",
    path_mappings=(PathMapping(remote="/downloads", local="/srv/media/downloads/torrents"),),
)
GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)
OTHER_GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B] v2", freeleech=True)


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


async def _searched(
    session: AsyncSession, cipher: SecretCipher, *hits: ReleaseCandidate
) -> tuple[Wish, list[Release]]:
    edition = await add_edition(session, RAD_2)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    created = await wish_book(session, book)
    await session.commit()
    wish = await load_wish(session, created.id)
    assert wish is not None
    releases = await search_wish(
        session,
        wish,
        FakeIndexer({"Die Jagd beginnt Robert Jordan": list(hits or (GOOD,))}),
        cipher=cipher,
        settings=SearchSettings(),
        budget=SearchBudget(),
    )
    await session.commit()
    return wish, releases


async def _grab(
    session: AsyncSession,
    cipher: SecretCipher,
    client: FakeDownloadClient,
    wish: Wish,
    release: Release,
    *,
    settings: DownloadSettings | None = None,
    automatic: bool = True,
    replace: bool = False,
) -> Download:
    download = await grab(
        session,
        release,
        wish,
        client,
        cipher=cipher,
        client_settings=QBT,
        download_settings=settings or DownloadSettings(),
        automatic=automatic,
        replace=replace,
    )
    await session.commit()
    return download


async def _poll(
    session: AsyncSession,
    client: FakeDownloadClient,
    settings: DownloadSettings | None = None,
    *,
    connection: ConnectionStatus = ConnectionStatus.CONNECTED,
    now: datetime | None = None,
) -> PollResult:
    result = await poll_downloads(
        session,
        client,
        client_settings=QBT,
        settings=settings or DownloadSettings(),
        connection=connection,
        now=now,
    )
    await session.commit()
    return result


async def test_grab_hands_the_release_to_the_client(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()

    download = await _grab(session, cipher, client, wish, releases[0])

    added = client.added[0]
    assert added.source == GOOD.download_url
    assert (added.category, added.tags) == ("audioarr", ["audioarr"])
    assert client.categories == {"audioarr": None}
    assert download.stage is DownloadStage.QUEUED
    assert download.client_id in client.downloads
    assert download.min_seed_seconds == 72 * 3600
    assert wish.status is WishStatus.DOWNLOADING
    events = (await session.scalars(select(HistoryEvent.event_type))).all()
    assert "release.grabbed" in events


async def test_tracker_seed_rules_are_never_undercut(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    release = releases[0]
    release.attributes = {
        **release.attributes,
        "minimum_seed_time_seconds": 100 * 3600,
        "minimum_ratio": 1.5,
    }
    client = FakeDownloadClient()
    settings = DownloadSettings(seed_time_limit_hours=80, seed_ratio_limit=1.0)

    download = await _grab(session, cipher, client, wish, release, settings=settings)

    assert download.min_seed_seconds == 100 * 3600
    assert client.added[0].seed_time_limit_minutes == 100 * 60
    # qBittorrent stops at the first limit: the ratio follows the minimum seed time (UP-21).
    assert client.added[0].seed_ratio_limit is None

    client_id = download.client_id
    assert client_id is not None
    client.update(client_id, state=DownloadState.SEEDING, progress=1.0, ratio=2.0)
    client.update(client_id, seeding_seconds=100 * 3600)
    await _poll(session, client, settings)

    assert client.share_limits == [(client_id, 1.5, 100 * 60)]
    assert download.seed_satisfied_at is not None


async def test_one_download_per_wish(session: AsyncSession, cipher: SecretCipher) -> None:
    wish, releases = await _searched(session, cipher, GOOD, OTHER_GOOD)
    client = FakeDownloadClient()
    await _grab(session, cipher, client, wish, releases[0])

    with pytest.raises(GrabError, match="läuft schon"):
        await _grab(session, cipher, client, wish, releases[1])


async def test_daily_limit_applies_to_automatic_downloads_only(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher, GOOD, OTHER_GOOD)
    client = FakeDownloadClient()
    settings = DownloadSettings(max_grabs_per_day=1)
    first = await _grab(session, cipher, client, wish, releases[0], settings=settings)
    first.stage, first.removed_at = DownloadStage.REMOVED, utcnow()
    await session.commit()

    with pytest.raises(GrabLimitReachedError):
        await _grab(session, cipher, client, wish, releases[1], settings=settings)
    by_hand = await _grab(
        session, cipher, client, wish, releases[1], settings=settings, automatic=False
    )

    assert (first.automatic, by_hand.automatic) == (True, False)


async def test_closed_wishes_are_not_downloaded(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    await cancel_wish(session, wish)
    await session.commit()

    with pytest.raises(GrabError, match="abgeschlossen"):
        await _grab(session, cipher, FakeDownloadClient(), wish, releases[0])


async def test_a_wish_withdrawn_while_the_client_takes_the_release_stays_withdrawn(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
) -> None:
    """The status is set only if the wish is still open (compare and set): a withdrawal
    committed while qBittorrent takes the release is not overwritten."""
    wish, releases = await _searched(session, cipher)

    class WithdrawnWhileAdding(FakeDownloadClient):
        async def add(self, download: AddDownload) -> str:
            async with session_factory() as other:
                same = await other.get(Wish, wish.id)
                assert same is not None
                await cancel_wish(other, same, by="anna")
                await other.commit()
            return await super().add(download)

    client = WithdrawnWhileAdding()
    download = await _grab(session, cipher, client, wish, releases[0])

    assert (wish.status, wish.status_message) == (WishStatus.CANCELLED, "Abgebrochen")
    assert (download.wish_id, download.stage) == (wish.id, DownloadStage.QUEUED)
    events = (await session.scalars(select(HistoryEvent.event_type))).all()
    assert "release.grabbed" not in events

    await _poll(session, client)

    assert download.stage is DownloadStage.REMOVED
    assert client.removed == [(download.client_id, True)]


async def test_poll_follows_progress_and_flags_stuck_downloads(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    assert download.client_id is not None

    client.update(
        download.client_id, state=DownloadState.DOWNLOADING, progress=0.4, eta_seconds=300
    )
    await _poll(session, client)
    assert (download.stage, download.progress) == (DownloadStage.DOWNLOADING, 0.4)
    # The remaining time is kept for the status of the request (AP-190).
    assert download.eta_seconds == 300
    assert wish.status_message is not None and "40 %" in wish.status_message

    download.progress_changed_at = utcnow() - timedelta(hours=25)
    await session.commit()
    await _poll(session, client)
    assert wish.status_message.startswith("Hängt bei 40 %")
    assert wish.status is WishStatus.DOWNLOADING


async def test_a_finished_download_queues_the_import(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    assert download.client_id is not None

    client.update(
        download.client_id,
        state=DownloadState.SEEDING,
        progress=1.0,
        content_path="/downloads/audioarr/Die Jagd beginnt",
    )
    await _poll(session, client)
    await _poll(session, client)

    jobs = (await session.scalars(select(ImportJob))).all()
    assert len(jobs) == 1
    assert jobs[0].status is ImportStatus.PENDING
    assert jobs[0].source_path == "/srv/media/downloads/torrents/audioarr/Die Jagd beginnt"
    assert jobs[0].book_id == wish.book_id
    assert download.completed_at is not None
    assert wish.status is WishStatus.IMPORTING
    assert client.removed == []


async def test_a_vanished_download_blocks_the_release(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])

    client.downloads.clear()
    first = await _poll(session, client)
    # A moment without the download (qBittorrent starting) changes nothing yet.
    assert first.unseen == [download.id] and first.failed == []
    assert download.missing_since is not None and download.stage in ACTIVE_STAGES
    assert wish.status_message == f"Lädt: {releases[0].title}"

    later = await _poll(session, client, now=utcnow() + MISSING_GRACE)

    assert later.failed == [download.id]
    assert download.stage is DownloadStage.MISSING
    assert wish.status is WishStatus.NOT_FOUND
    assert releases[0].attributes["blocked"] is True
    assert "Gesperrt nach einem Fehlversuch" in releases[0].rejections


async def test_a_download_back_within_the_grace_period_is_kept(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    kept = dict(client.downloads)
    client.downloads.clear()
    await _poll(session, client)
    assert download.missing_since is not None

    client.downloads.update(kept)
    await _poll(session, client, now=utcnow() + MISSING_GRACE)

    assert download.missing_since is None
    assert download.stage is DownloadStage.QUEUED
    assert wish.status is WishStatus.DOWNLOADING
    assert releases[0].rejections == []


async def test_without_network_a_download_is_not_stalled(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    assert download.client_id is not None
    client.update(download.client_id, state=DownloadState.STALLED, progress=0.4)
    settings = DownloadSettings(stalled_hours=1)
    later = utcnow() + timedelta(hours=2)

    await _poll(session, client, settings, connection=ConnectionStatus.DISCONNECTED, now=later)

    assert wish.status is WishStatus.DOWNLOADING
    assert wish.status_message is not None
    assert wish.status_message.startswith("Wartet: qBittorrent hat keine Verbindung")
    assert "40 %" in wish.status_message
    # Back online, the stall clock starts again from the time the network returned (polled as
    # often as the job does: a longer gap would restart the clock as well, ``UNOBSERVED``).
    for minutes in (10, 20, 30):
        await _poll(session, client, settings, now=later + timedelta(minutes=minutes))
    assert wish.status_message.startswith("Lädt (40 %)")
    for minutes in (40, 50, 61):
        await _poll(session, client, settings, now=later + timedelta(minutes=minutes))
    assert wish.status_message.startswith("Hängt bei 40 %")


async def test_an_error_needs_attention_and_a_new_pick_cleans_it_up(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher, GOOD, OTHER_GOOD)
    client = FakeDownloadClient()
    broken = await _grab(session, cipher, client, wish, releases[0])
    assert broken.client_id is not None

    client.update(broken.client_id, state=DownloadState.ERROR, error="Dateien fehlen")
    await _poll(session, client)
    assert wish.status is WishStatus.NEEDS_ATTENTION
    assert wish.status_message == "qBittorrent meldet einen Fehler: Dateien fehlen"
    await _poll(session, client)  # said once, however often it is seen
    events = await session.scalars(
        select(HistoryEvent).where(HistoryEvent.event_type == "wish.needs_attention")
    )
    assert [(event.wish_id, event.message) for event in events] == [
        (wish.id, "qBittorrent meldet einen Fehler: Dateien fehlen")
    ]

    await _grab(session, cipher, client, wish, releases[1], automatic=False)
    await _poll(session, client)

    assert broken.stage is DownloadStage.REMOVED
    assert (broken.client_id, True) in client.removed
    assert releases[0].attributes["blocked"] is True
    assert WishStatus(wish.status) is WishStatus.DOWNLOADING  # mypy keeps the old narrowing


async def test_a_cancelled_wish_removes_its_unfinished_download(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])

    await cancel_wish(session, wish)
    await session.commit()
    await _poll(session, client)

    assert download.stage is DownloadStage.REMOVED
    assert client.removed == [(download.client_id, True)]


async def test_seeding_ends_only_after_import_and_seed_rules(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    settings = DownloadSettings(remove_when_done=True, seed_ratio_limit=1.0)
    download = await _grab(session, cipher, client, wish, releases[0], settings=settings)
    client_id = download.client_id
    assert client_id is not None

    # Ratio reached, but not seeded for 72 hours yet.
    client.update(client_id, state=DownloadState.SEEDING, progress=1.0, ratio=2.0)
    client.update(client_id, seeding_seconds=3600)
    await _poll(session, client, settings)
    assert client.removed == []

    # Seeded long enough, but the book is not imported yet.
    client.update(client_id, seeding_seconds=73 * 3600)
    await _poll(session, client, settings)
    assert client.removed == []

    job = await session.scalar(select(ImportJob))
    assert job is not None
    job.status = ImportStatus.COMPLETED
    await session.commit()
    await _poll(session, client, settings)

    assert client.removed == [(client_id, True)]
    assert download.stage is DownloadStage.REMOVED


def _stage(download: Download) -> DownloadStage:
    """The stage as the poll left it (a call keeps mypy from holding on to an earlier assert)."""
    return download.stage


async def _waiting_for_a_decision(
    session: AsyncSession,
    client: FakeDownloadClient,
    wish: Wish,
    download: Download,
    *,
    seeded_hours: int,
) -> ImportJob:
    """The download is complete and its import waits for a person."""
    assert download.client_id is not None
    client.update(
        download.client_id,
        state=DownloadState.SEEDING,
        progress=1.0,
        content_path="/downloads/audioarr/Die Jagd beginnt",
        seeding_seconds=seeded_hours * 3600,
        ratio=0.5,
    )
    await _poll(session, client)
    job = await session.scalar(select(ImportJob).where(ImportJob.download_id == download.id))
    assert job is not None
    job.status = ImportStatus.NEEDS_ATTENTION
    wish.status = WishStatus.NEEDS_ATTENTION
    await session.commit()
    return job


async def test_a_finished_download_is_replaced_only_when_asked(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher, GOOD, OTHER_GOOD)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0], automatic=False)
    await _waiting_for_a_decision(session, client, wish, download, seeded_hours=1)

    with pytest.raises(GrabError, match="schon geladen"):
        await _grab(session, cipher, client, wish, releases[0], automatic=False, replace=True)
    with pytest.raises(GrabError, match="fertiger Download bereit"):
        await _grab(session, cipher, client, wish, releases[1], automatic=False)
    with pytest.raises(GrabError, match="fertiger Download bereit"):
        await _grab(session, cipher, client, wish, releases[1], automatic=True, replace=True)

    assert download.stage is DownloadStage.SEEDING
    assert client.removed == []


async def test_replacing_a_finished_download_removes_and_blocks_it(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher, GOOD, OTHER_GOOD)
    client = FakeDownloadClient()
    old = await _grab(session, cipher, client, wish, releases[0], automatic=False)
    job = await _waiting_for_a_decision(session, client, wish, old, seeded_hours=80)
    old_client_id = old.client_id

    new = await _grab(session, cipher, client, wish, releases[1], automatic=False, replace=True)

    assert new.stage is DownloadStage.QUEUED
    assert wish.status is WishStatus.DOWNLOADING
    assert old.stage is DownloadStage.REMOVED
    assert old.removed_at is not None
    assert client.removed == [(old_client_id, True)]
    assert releases[0].attributes["blocked"] is True
    assert job.status is ImportStatus.CANCELLED
    events = (
        await session.scalars(select(HistoryEvent).where(HistoryEvent.download_id == old.id))
    ).all()
    assert "download.replaced" in {event.event_type for event in events}


async def test_replacing_keeps_a_torrent_that_is_not_seeded_long_enough(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher, GOOD, OTHER_GOOD)
    client = FakeDownloadClient()
    settings = DownloadSettings(remove_when_done=True, seed_ratio_limit=1.0)
    old = await _grab(session, cipher, client, wish, releases[0], settings=settings)
    await _waiting_for_a_decision(session, client, wish, old, seeded_hours=2)
    old_client_id = old.client_id
    assert old_client_id is not None

    await _grab(
        session, cipher, client, wish, releases[1], settings=settings, automatic=False, replace=True
    )

    # Taking it away now would be a hit and run: it stays and keeps seeding, without the wish.
    assert client.removed == []
    assert old.wish_id is None
    assert old.stage is DownloadStage.SEEDING
    assert releases[0].attributes["blocked"] is True

    # Once seeded long enough and the ratio is reached, the poll removes it like any other.
    client.update(old_client_id, seeding_seconds=73 * 3600, ratio=2.0)
    await _poll(session, client, settings)

    assert (old_client_id, True) in client.removed
    assert _stage(old) is DownloadStage.REMOVED


async def test_a_download_an_import_is_working_on_is_not_replaced(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher, GOOD, OTHER_GOOD)
    client = FakeDownloadClient()
    old = await _grab(session, cipher, client, wish, releases[0], automatic=False)
    job = await _waiting_for_a_decision(session, client, wish, old, seeded_hours=80)
    job.status = ImportStatus.IMPORTING
    await session.commit()

    with pytest.raises(GrabError, match="gerade importiert"):
        await _grab(session, cipher, client, wish, releases[1], automatic=False, replace=True)

    assert client.removed == []
    assert old.stage is DownloadStage.SEEDING


# --- a stuck download is let go of by itself (downloads.heal_stalled) ---------------------


HEAL = DownloadSettings(heal_stalled=True, heal_after_hours=48, min_seed_hours=0)


async def _stuck(
    session: AsyncSession,
    cipher: SecretCipher,
    client: FakeDownloadClient,
    settings: DownloadSettings,
    *,
    progress: float,
    hours: float,
) -> tuple[Wish, Release, Download]:
    """A running download that made no progress for ``hours``."""
    wish, releases = await _searched(session, cipher)
    download = await _grab(session, cipher, client, wish, releases[0], settings=settings)
    assert download.client_id is not None
    client.update(download.client_id, state=DownloadState.DOWNLOADING, progress=progress)
    await _poll(session, client, settings)
    download.progress_changed_at = utcnow() - timedelta(hours=hours)
    await session.commit()
    return wish, releases[0], download


async def test_a_stuck_download_stays_as_it_is_while_healing_is_off(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    off = DownloadSettings(min_seed_hours=0)
    assert off.heal_stalled is False
    wish, release, download = await _stuck(session, cipher, client, off, progress=0.4, hours=500)

    result = await _poll(session, client, off)

    assert result.healed == []
    assert wish.status is WishStatus.DOWNLOADING
    assert wish.status_message is not None and wish.status_message.startswith("Hängt bei 40 %")
    assert download.stage is DownloadStage.DOWNLOADING
    assert client.removed == []
    assert release.attributes.get("blocked") is not True


async def test_a_download_stuck_for_long_is_removed_blocked_and_searched_again(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    wish, release, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=49)
    client_id = download.client_id
    assert client_id is not None

    result = await _poll(session, client, HEAL)

    assert result.healed == [wish.id]
    assert client.removed == [(client_id, True)]
    assert (download.stage, download.wish_id) == (DownloadStage.REMOVED, wish.id)
    assert download.removed_at is not None
    assert wish.status is WishStatus.NOT_FOUND
    assert wish.status_message is not None
    assert "über 48 Stunden bei 40 %" in wish.status_message
    assert release.attributes["blocked"] is True
    event = await session.scalar(
        select(HistoryEvent).where(HistoryEvent.event_type == "download.healed")
    )
    assert event is not None and event.wish_id == wish.id
    assert event.data == {
        "client": "qbittorrent",
        "progress": 40,
        "hours": 48,
        "kept": False,
    }


async def test_a_download_just_below_the_limit_is_left_alone(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    wish, _, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=47)

    result = await _poll(session, client, HEAL)

    assert result.healed == []
    assert wish.status is WishStatus.DOWNLOADING
    assert download.stage is DownloadStage.DOWNLOADING
    assert client.removed == []


async def test_progress_restarts_the_clock(session: AsyncSession, cipher: SecretCipher) -> None:
    client = FakeDownloadClient()
    wish, _, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=47)
    assert download.client_id is not None
    client.update(download.client_id, progress=0.41)

    await _poll(session, client, HEAL)
    assert download.progress_changed_at is not None
    assert utcnow() - download.progress_changed_at < timedelta(minutes=5)

    # Two hours later it would be 49 hours since the first standstill, but the clock restarted.
    download.progress_changed_at -= timedelta(hours=2)
    await session.commit()
    result = await _poll(session, client, HEAL)

    assert result.healed == []
    assert wish.status is WishStatus.DOWNLOADING


async def test_time_nobody_looked_is_no_standstill(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    """The client (or AudioARR) was down for days: nobody saw whether it made progress."""
    client = FakeDownloadClient()
    wish, _, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=49)
    download.last_checked_at = utcnow() - timedelta(days=3)
    await session.commit()

    result = await _poll(session, client, HEAL)

    assert result.healed == []
    assert wish.status is WishStatus.DOWNLOADING
    assert client.removed == []
    assert download.progress_changed_at is not None
    assert utcnow() - download.progress_changed_at < timedelta(minutes=5)


async def test_a_short_gap_between_two_polls_does_not_restart_the_clock(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    wish, _, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=49)
    download.last_checked_at = utcnow() - UNOBSERVED + timedelta(minutes=1)
    await session.commit()

    result = await _poll(session, client, HEAL)

    assert result.healed == [wish.id]


async def test_a_paused_or_queued_download_is_never_let_go_of(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    wish, _, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=500)
    assert download.client_id is not None

    for state in (DownloadState.PAUSED, DownloadState.QUEUED, DownloadState.CHECKING):
        client.update(download.client_id, state=state)
        result = await _poll(session, client, HEAL)
        assert result.healed == []

    # Started again, it gets the full time before it counts as stuck.
    client.update(download.client_id, state=DownloadState.DOWNLOADING)
    result = await _poll(session, client, HEAL)
    assert result.healed == []
    assert wish.status is WishStatus.DOWNLOADING
    assert client.removed == []


async def test_without_network_a_download_is_not_let_go_of(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    wish, _, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=500)

    result = await _poll(session, client, HEAL, connection=ConnectionStatus.DISCONNECTED)

    assert result.healed == []
    assert wish.status is WishStatus.DOWNLOADING
    assert download.stage is DownloadStage.DOWNLOADING


async def test_a_torrent_with_seed_duty_that_has_data_stays_in_the_client(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    """Removing it would count as a hit and run at MyAnonamouse."""
    client = FakeDownloadClient()
    seeding = DownloadSettings(heal_stalled=True, heal_after_hours=48, min_seed_hours=72)
    wish, release, download = await _stuck(session, cipher, client, seeding, progress=0.4, hours=60)
    client_id = download.client_id
    assert client_id is not None

    result = await _poll(session, client, seeding)

    assert result.healed == [wish.id]
    assert client.removed == []
    assert (download.stage, download.wish_id) == (DownloadStage.DOWNLOADING, None)
    assert wish.status is WishStatus.NOT_FOUND
    assert release.attributes["blocked"] is True
    event = await session.scalar(
        select(HistoryEvent).where(HistoryEvent.event_type == "download.healed")
    )
    assert event is not None and event.data["kept"] is True
    assert "behält ihn wegen der Seed-Pflicht" in (event.message or "")

    # It is not let go of twice, and it never brings an import if it finishes after all.
    again = await _poll(session, client, seeding, now=utcnow() + timedelta(hours=100))
    assert again.healed == []
    client.update(client_id, state=DownloadState.SEEDING, progress=1.0, content_path="/x")
    await _poll(session, client, seeding)
    assert (await session.scalars(select(ImportJob))).all() == []


async def test_a_torrent_without_data_is_removed_even_with_seed_duty(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    seeding = DownloadSettings(heal_stalled=True, heal_after_hours=48, min_seed_hours=72)
    wish, _, download = await _stuck(session, cipher, client, seeding, progress=0.0, hours=60)

    result = await _poll(session, client, seeding)

    assert result.healed == [wish.id]
    assert download.stage is DownloadStage.REMOVED
    assert len(client.removed) == 1


async def test_a_healed_download_counts_as_a_failed_attempt(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    """After ``MAX_FAILED_ATTEMPTS`` of them the search leaves the pick to a person."""
    client = FakeDownloadClient()
    wish, _, _ = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=60)
    assert await failed_attempts(session, wish.id) == 0

    await _poll(session, client, HEAL)

    assert await failed_attempts(session, wish.id) == 1


class _RefusesToRemove(FakeDownloadClient):
    async def remove(self, client_id: str, *, category: str, delete_files: bool) -> None:
        raise IntegrationError("qBittorrent: HTTP 500")


async def test_a_client_that_refuses_the_removal_leaves_everything_as_it_was(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = _RefusesToRemove()
    wish, release, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=49)

    result = await _poll(session, client, HEAL)

    assert result.healed == []
    assert wish.status is WishStatus.DOWNLOADING
    assert (download.stage, download.removed_at) == (DownloadStage.DOWNLOADING, None)
    assert release.attributes.get("blocked") is not True
    assert await failed_attempts(session, wish.id) == 0
    events = await session.scalars(
        select(HistoryEvent).where(HistoryEvent.event_type == "download.healed")
    )
    assert events.all() == []


async def test_a_wish_cancelled_while_the_client_is_asked_stays_cancelled(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    class CancelsMeanwhile(FakeDownloadClient):
        async def remove(self, client_id: str, *, category: str, delete_files: bool) -> None:
            await super().remove(client_id, category=category, delete_files=delete_files)
            await session.execute(
                update(Wish)
                .values(status=WishStatus.CANCELLED)
                .execution_options(synchronize_session=False)
            )

    client = CancelsMeanwhile()
    wish, release, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=49)
    client_id = download.client_id
    assert client_id is not None

    result = await _poll(session, client, HEAL)
    await session.refresh(wish)

    assert result.healed == []
    assert result.removed == [download.id]
    assert wish.status is WishStatus.CANCELLED
    assert client.removed == [(client_id, True)]
    assert download.stage is DownloadStage.REMOVED
    assert release.attributes.get("blocked") is not True


async def test_a_wish_that_waits_for_a_person_is_not_healed(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    wish, _, download = await _stuck(session, cipher, client, HEAL, progress=0.4, hours=500)
    wish.status = WishStatus.NEEDS_ATTENTION
    await session.commit()

    result = await _poll(session, client, HEAL)

    assert result.healed == []
    assert client.removed == []
    assert download.stage is DownloadStage.DOWNLOADING


async def test_a_kept_torrent_that_finishes_is_removed_after_seeding_without_an_import(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    settings = DownloadSettings(
        heal_stalled=True,
        heal_after_hours=48,
        min_seed_hours=72,
        remove_when_done=True,
        seed_ratio_limit=1.0,
    )
    wish, _, download = await _stuck(session, cipher, client, settings, progress=0.4, hours=60)
    client_id = download.client_id
    assert client_id is not None
    await _poll(session, client, settings)
    assert download.wish_id is None

    client.update(
        client_id,
        state=DownloadState.SEEDING,
        progress=1.0,
        ratio=2.0,
        seeding_seconds=73 * 3600,
        content_path="/x",
    )
    await _poll(session, client, settings)

    assert (await session.scalars(select(ImportJob))).all() == []
    assert client.removed == [(client_id, True)]
    assert download.stage is DownloadStage.REMOVED
    assert wish.status is WishStatus.NOT_FOUND


async def test_a_kept_torrent_that_vanishes_is_not_reported_as_lost(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    client = FakeDownloadClient()
    seeding = DownloadSettings(heal_stalled=True, heal_after_hours=48, min_seed_hours=72)
    wish, _, download = await _stuck(session, cipher, client, seeding, progress=0.4, hours=60)
    client_id = download.client_id
    assert client_id is not None
    await _poll(session, client, seeding)
    wish.status = WishStatus.SEARCHING
    await session.commit()
    del client.downloads[client_id]

    await _poll(session, client, seeding, now=utcnow() + timedelta(minutes=1))
    result = await _poll(
        session, client, seeding, now=utcnow() + MISSING_GRACE + timedelta(minutes=5)
    )

    assert result.healed == []
    assert download.stage is DownloadStage.MISSING
    assert wish.status is WishStatus.SEARCHING
    assert await failed_attempts(session, wish.id) == 1
    kinds = {event.event_type for event in await session.scalars(select(HistoryEvent))}
    assert "download.missing" not in kinds


async def test_a_download_that_changed_its_category_is_followed(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    assert download.client_id is not None

    client.update(download.client_id, category="elsewhere", state=DownloadState.DOWNLOADING)
    client.update(download.client_id, progress=0.6)
    result = await _poll(session, client, now=utcnow() + MISSING_GRACE * 2)

    assert result.failed == [] and result.unseen == []
    assert download.progress == 0.6
    assert wish.status is WishStatus.DOWNLOADING
    assert not releases[0].attributes.get("blocked")


async def test_a_moved_download_is_never_removed_from_where_it_is(
    session: AsyncSession, cipher: SecretCipher
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    settings = DownloadSettings(remove_when_done=True, seed_ratio_limit=1.0)
    download = await _grab(session, cipher, client, wish, releases[0], settings=settings)
    client_id = download.client_id
    assert client_id is not None
    client.update(client_id, category="keep", state=DownloadState.SEEDING, progress=1.0)
    client.update(client_id, ratio=2.0, seeding_seconds=73 * 3600)
    await _poll(session, client, settings)
    job = await session.scalar(select(ImportJob))
    assert job is not None
    job.status = ImportStatus.COMPLETED
    await session.commit()

    await _poll(session, client, settings)

    assert client.removed == []


@pytest.mark.parametrize("category", ["elsewhere", "*"])
async def test_cancelling_leaves_a_moved_download_where_it_is(
    session: AsyncSession, cipher: SecretCipher, category: str
) -> None:
    wish, releases = await _searched(session, cipher)
    client = FakeDownloadClient()
    download = await _grab(session, cipher, client, wish, releases[0])
    assert download.client_id is not None
    client.update(download.client_id, category=category, state=DownloadState.DOWNLOADING)
    wish.status = WishStatus.CANCELLED

    result = await _poll(session, client)

    assert client.removed == []
    assert result.removed == [download.id]
    assert download.stage is DownloadStage.REMOVED
