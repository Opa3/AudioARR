"""Health checks of the system page (core/system/checks.py)."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.config import Settings
from audioarr.core.crypto import SecretCipher
from audioarr.core.mam import MamGuard
from audioarr.core.settings import SettingsStore
from audioarr.core.system import CheckStatus, HealthChecks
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
    IntegrationUnavailableError,
)
from audioarr.integrations.trackers.myanonamouse import MamAccount
from tests.fakes import FakeAdapters
from tests.integrations.fake_filmarr import FILMARR_KEY, FILMARR_URL

type Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    library = tmp_path / "books"
    library.mkdir()
    await settings_store.update("library", {"root": str(library)})
    return settings_store


@pytest.fixture
def app_settings(tmp_path: Path) -> Settings:
    settings = Settings(config_dir=tmp_path / "config", static_dir=tmp_path / "static")
    settings.config_dir.mkdir()
    return settings


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def adapters() -> FakeAdapters:
    return FakeAdapters()


@pytest.fixture
def health(
    app_settings: Settings,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    clock: Clock,
) -> HealthChecks:
    return HealthChecks(
        settings=app_settings,
        session_factory=session_factory,
        settings_store=store,
        adapters=adapters,  # type: ignore[arg-type]
        db_revision="0011",
        clock=clock,
        which=lambda tool: f"/usr/bin/{tool}",
    )


def _by_name(report: object) -> dict[str, tuple[CheckStatus, str]]:
    return {check.name: (check.status, check.message) for check in report.checks}  # type: ignore[attr-defined]


async def test_fresh_installation(health: HealthChecks) -> None:
    report = await health.report()
    checks = _by_name(report)

    assert list(checks) == [
        "database",
        "tools",
        "disk_config",
        "disk_library",
        "prowlarr",
        "qbittorrent",
        "sabnzbd",
        "audiobookshelf",
        "searxng",
        "filmarr",
        "jobs",
        "imports",
        "downloads",
        "myanonamouse",
        "notifications",
        "backups",
    ]
    assert checks["database"][0] is CheckStatus.OK
    assert checks["database"][1].startswith("Stand 0011")
    assert checks["prowlarr"] == (CheckStatus.SKIPPED, "Nicht eingerichtet")
    assert checks["searxng"] == (CheckStatus.SKIPPED, "Websuche ausgeschaltet")
    assert checks["filmarr"] == (CheckStatus.SKIPPED, "Nicht eingerichtet")
    assert checks["myanonamouse"] == (CheckStatus.SKIPPED, "Nicht eingerichtet")
    assert checks["notifications"] == (CheckStatus.SKIPPED, "Kein Kanal eingeschaltet")
    assert checks["backups"] == (CheckStatus.WARNING, "Noch keine vollständige Sicherung")
    assert report.status is CheckStatus.WARNING


async def test_missing_tools_and_library(
    health: HealthChecks, store: SettingsStore, tmp_path: Path
) -> None:
    health.which = lambda tool: None if tool == "ffprobe" else "/usr/bin/ffmpeg"
    await store.update("library", {"root": str(tmp_path / "gone")})

    checks = _by_name(await health.report())

    assert checks["tools"][0] is CheckStatus.ERROR
    assert checks["disk_library"] == (CheckStatus.ERROR, f"Ordner {tmp_path / 'gone'} fehlt")


async def test_connections(
    health: HealthChecks, store: SettingsStore, adapters: FakeAdapters
) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})
    await store.update("qbittorrent", {"url": "http://qbittorrent:8080"})

    async def unreachable() -> ConnectionTestResult:
        raise IntegrationUnavailableError("qBittorrent: not reachable")

    adapters.fake_client.test = unreachable  # type: ignore[method-assign]

    checks = _by_name(await health.report())

    assert checks["prowlarr"] == (CheckStatus.OK, "Erreichbar")
    assert checks["qbittorrent"] == (CheckStatus.ERROR, "qBittorrent: not reachable")
    assert adapters.fake_client.closed


async def test_a_connection_check_says_the_version_and_when_it_asked(
    health: HealthChecks, store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})
    await store.update("filmarr", {"url": FILMARR_URL, "api_key": FILMARR_KEY})
    adapters.fake_indexer.version = "3.0.2.5780"

    report = await health.report()
    by_name = {check.name: check for check in report.checks}

    assert by_name["prowlarr"].version == "3.0.2.5780"
    assert by_name["prowlarr"].checked_at == clock.now
    assert by_name["filmarr"].version == "0.2.0"
    assert by_name["filmarr"].checked_at == clock.now
    # What is not set up was not asked; what is no service has no version.
    assert by_name["qbittorrent"].version is None
    assert by_name["qbittorrent"].checked_at is None
    assert by_name["database"].version is None
    assert by_name["database"].checked_at is None

    adapters.fake_indexer.version = None
    clock.now += timedelta(minutes=3)
    later = {check.name: check for check in (await health.report()).checks}

    assert later["prowlarr"].version is None
    assert later["prowlarr"].checked_at == clock.now
    assert later["prowlarr"].message == "Erreichbar"


async def test_web_search_is_pinged_never_searched_and_only_warns(
    health: HealthChecks, store: SettingsStore, adapters: FakeAdapters
) -> None:
    search = adapters.fake_web_search
    await store.update("searxng", {"enabled": True})  # the default address is enough

    checks = _by_name(await health.report(force=True))

    assert checks["searxng"] == (CheckStatus.OK, "Erreichbar, JSON an")
    assert search.pings == 1
    assert search.queries == []
    assert search.closed == 1

    search.error = IntegrationAuthError("SearXNG: access denied (HTTP 403): JSON ...")
    report = await health.report(force=True)

    assert _by_name(report)["searxng"] == (
        CheckStatus.WARNING,
        "SearXNG: access denied (HTTP 403): JSON ...",
    )
    assert report.status is CheckStatus.WARNING  # backups warn too, nothing is an error

    await store.update("searxng", {"url": ""})
    checks = _by_name(await health.report(force=True))

    assert checks["searxng"] == (CheckStatus.WARNING, "Websuche an, aber keine Adresse")


async def test_filmarr_is_optional_so_a_problem_only_warns(
    health: HealthChecks, store: SettingsStore, adapters: FakeAdapters
) -> None:
    await store.update("filmarr", {"url": FILMARR_URL, "api_key": FILMARR_KEY})

    checks = _by_name(await health.report(force=True))

    assert checks["filmarr"] == (CheckStatus.OK, "Version 0.2.0")

    adapters.fake_filmarr.down = True
    report = await health.report(force=True)

    assert _by_name(report)["filmarr"] == (CheckStatus.WARNING, "Filmarr: nicht erreichbar")
    assert report.status is CheckStatus.WARNING  # backups warn too, nothing is an error

    adapters.fake_filmarr.down = False
    await store.update("filmarr", {"api_key": "wrong-key-0123456789abcdef"})
    checks = _by_name(await health.report(force=True))

    assert checks["filmarr"] == (CheckStatus.WARNING, "Filmarr: Zugriff verweigert (HTTP 401)")


async def test_slow_connection_times_out(
    health: HealthChecks, store: SettingsStore, adapters: FakeAdapters
) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})
    health.connection_timeout = 0.01

    async def hangs() -> ConnectionTestResult:
        await asyncio.sleep(5)
        return ConnectionTestResult(ok=True)

    adapters.fake_indexer.test = hangs  # type: ignore[method-assign]

    checks = _by_name(await health.report())

    assert checks["prowlarr"] == (CheckStatus.ERROR, "Keine Antwort in 15 Sekunden")


async def test_problems_in_the_database(
    health: HealthChecks, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("ntfy", {"enabled": True, "topic": "audioarr"})
    async with session_factory() as session:
        session.add(
            Job(
                kind="search.wish",
                status=JobStatus.FAILED,
                finished_at=NOW - timedelta(hours=2),
                run_at=NOW - timedelta(hours=3),
            )
        )
        session.add(ImportJob(source_path="/downloads/x", status=ImportStatus.NEEDS_ATTENTION))
        session.add(
            NotificationDelivery(
                history_id=1,
                event_type="import.failed",
                channel="ntfy",
                recipient="admins",
                title="x",
                status="failed",
                updated_at=NOW - timedelta(hours=1),
            )
        )
        await session.commit()

    checks = _by_name(await health.report())

    assert checks["jobs"] == (
        CheckStatus.WARNING,
        "1 Aufgabe ist in den letzten 24 Stunden fehlgeschlagen",
    )
    assert checks["imports"] == (CheckStatus.WARNING, "1 Import braucht eine Entscheidung")
    assert checks["notifications"][0] is CheckStatus.WARNING


async def test_stuck_queue(health: HealthChecks, session_factory: Sessions) -> None:
    async with session_factory() as session:
        session.add(Job(kind="search.wish", run_at=NOW - timedelta(minutes=20)))
        await session.commit()

    checks = _by_name(await health.report())

    assert checks["jobs"][0] is CheckStatus.WARNING
    assert checks["jobs"][1] == "1 Aufgabe wartet seit über 15 Minuten auf den Start"


async def test_report_is_shared_for_a_while(health: HealthChecks, clock: Clock) -> None:
    first = await health.report()
    clock.now = NOW + timedelta(seconds=10)
    assert await health.report() is first

    assert await health.report(force=True) is not first
    clock.now = NOW + timedelta(minutes=2)
    assert (await health.report()).checked_at == clock.now


async def test_recent_never_waits_for_a_stale_report(
    health: HealthChecks, store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    first = await health.recent(max_age=timedelta(minutes=5), wait=5)
    assert first is not None

    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})
    release = asyncio.Event()

    async def slow() -> ConnectionTestResult:
        await release.wait()
        return ConnectionTestResult(ok=True)

    adapters.fake_indexer.test = slow  # type: ignore[method-assign]
    clock.now = NOW + timedelta(minutes=10)

    # Stale: returned at once, a new report runs in the background.
    assert await health.recent(max_age=timedelta(minutes=5), wait=5) is first
    release.set()
    for _ in range(100):
        if health.latest is not first:
            break
        await asyncio.sleep(0.01)
    assert health.latest is not first
    assert _by_name(health.latest)["prowlarr"][0] is CheckStatus.OK
    await health.aclose()


async def test_recent_waits_only_briefly_for_the_first_report(
    health: HealthChecks, store: SettingsStore, adapters: FakeAdapters
) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})

    async def hangs() -> ConnectionTestResult:
        await asyncio.sleep(5)
        return ConnectionTestResult(ok=True)

    adapters.fake_indexer.test = hangs  # type: ignore[method-assign]

    assert await health.recent(max_age=timedelta(minutes=5), wait=0.05) is None
    await health.aclose()


async def test_myanonamouse_account_and_hit_and_run_danger(
    health: HealthChecks,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    clock: Clock,
) -> None:
    async def save(value: str) -> None:
        await store.update("myanonamouse", {"session_id": value})

    guard = MamGuard(
        session_factory=session_factory,
        settings=lambda: store.current.myanonamouse,
        client=adapters.mam,
        save_session=save,
        clock=clock,
    )
    health.mam = guard

    assert _by_name(await health.report())["myanonamouse"] == (
        CheckStatus.SKIPPED,
        "Ohne eigene Sitzung, eigene Downloads: 0 von 50 unbefriedigt",
    )

    await store.update("myanonamouse", {"session_id": "mam-session-0001"})
    adapters.fake_mam.fake_account = MamAccount(
        username="lesemaus",
        ratio=2.5,
        wedges=3,
        bonus_points=12_345,
        unsatisfied=20,
        unsatisfied_limit=100,
    )
    await guard.refresh()

    assert _by_name(await health.report(force=True))["myanonamouse"] == (
        CheckStatus.OK,
        "Ratio 2,50, 20 von 100 unbefriedigt, 3 Wedges, 12.345 Bonuspunkte",
    )

    async with session_factory() as session:
        session.add(
            Download(
                client="qbittorrent",
                name="Die Jagd beginnt",
                stage=DownloadStage.COMPLETED,
                seed_warning="In qBittorrent angehalten",
            )
        )
        await session.commit()

    assert _by_name(await health.report(force=True))["myanonamouse"] == (
        CheckStatus.WARNING,
        "1 Download droht ein Hit & Run",
    )
