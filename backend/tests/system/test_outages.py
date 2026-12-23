"""Outages of the services: the watch (jobs/services.py) and what it records
(core/system/outages.py)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.config import Settings
from audioarr.core.crypto import SecretCipher
from audioarr.core.settings import SettingsStore
from audioarr.core.system import HealthChecks
from audioarr.core.system.outages import duration_words, open_outages, service_states
from audioarr.db.models import HistoryEvent, ServiceState
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationUnavailableError,
)
from audioarr.jobs.pipeline import ClientHealth
from audioarr.jobs.registry import JobContext, JobResult
from audioarr.jobs.services import CHECK_EVERY, PAUSE_AFTER_REFUSAL, SERVICES_CHECK, ServiceWatch
from tests.fakes import FakeAdapters

type Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class Service:
    """The answer of Prowlarr's connection test."""

    def __init__(self) -> None:
        self.answer: ConnectionTestResult | Exception = ConnectionTestResult(
            ok=True, version="2.0.0"
        )
        self.asked = 0

    async def test(self) -> ConnectionTestResult:
        self.asked += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def down(self) -> None:
        self.answer = ConnectionTestResult.failed(
            IntegrationUnavailableError("Prowlarr: nicht erreichbar")
        )

    def refuses(self) -> None:
        self.answer = ConnectionTestResult.failed(
            IntegrationAuthError("Prowlarr: Zugriff verweigert (HTTP 401)")
        )

    def fine(self) -> None:
        self.answer = ConnectionTestResult(ok=True, version="2.0.0")


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    await settings_store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})
    return settings_store


@pytest.fixture
def prowlarr() -> Service:
    return Service()


@pytest.fixture
def adapters(prowlarr: Service) -> FakeAdapters:
    fakes = FakeAdapters()
    fakes.fake_indexer.test = prowlarr.test  # type: ignore[method-assign]
    return fakes


@pytest.fixture
def health(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAdapters,
    clock: Clock,
    tmp_path: Path,
) -> HealthChecks:
    return HealthChecks(
        settings=Settings(config_dir=tmp_path / "config", static_dir=tmp_path / "static"),
        session_factory=session_factory,
        settings_store=store,
        adapters=adapters,  # type: ignore[arg-type]
        clock=clock,
    )


@pytest.fixture
def clients() -> dict[str, ClientHealth]:
    return {}


@pytest.fixture
def watch(
    session_factory: Sessions,
    store: SettingsStore,
    health: HealthChecks,
    clients: dict[str, ClientHealth],
    clock: Clock,
) -> ServiceWatch:
    return ServiceWatch(
        session_factory=session_factory,
        settings_store=store,
        health=lambda: health,
        clients=lambda: clients,
        clock=clock,
    )


async def _check(watch: ServiceWatch, clock: Clock, *, after: timedelta = CHECK_EVERY) -> JobResult:
    clock.now += after
    return await watch.check(
        JobContext(job_id=1, kind=SERVICES_CHECK, payload={}, attempt=1, max_attempts=1)
    )


async def _events(session_factory: Sessions) -> list[HistoryEvent]:
    async with session_factory() as session:
        return list(await session.scalars(select(HistoryEvent).order_by(HistoryEvent.id)))


async def _state(session_factory: Sessions) -> ServiceState | None:
    async with session_factory() as session:
        return await session.get(ServiceState, "prowlarr")


async def test_an_outage_is_reported_once_and_so_is_the_return(
    watch: ServiceWatch, session_factory: Sessions, prowlarr: Service, clock: Clock
) -> None:
    await _check(watch, clock)
    prowlarr.down()
    first = await _check(watch, clock)
    began = clock.now

    assert first == {"failing": ["prowlarr"], "paused": [], "reported": []}
    assert await _events(session_factory) == []  # one failed check is no outage yet

    for _ in range(5):
        await _check(watch, clock)

    [down] = await _events(session_factory)
    assert down.event_type == "service.down"
    assert down.message == "Prowlarr ist nicht erreichbar"
    assert down.data == {
        "service": "prowlarr",
        "name": "Prowlarr",
        "state": "down",
        "error": "nicht erreichbar",
        "since": began.isoformat(),
    }
    async with session_factory() as session:
        [outage] = await open_outages(session)
    assert outage.failing_since == began

    prowlarr.fine()
    await _check(watch, clock)
    await _check(watch, clock)

    [_, up] = await _events(session_factory)
    assert up.event_type == "service.up"
    assert up.message == "Prowlarr ist wieder erreichbar (war 12 Minuten weg)"
    assert up.data == {"service": "prowlarr", "name": "Prowlarr", "since": began.isoformat()}
    async with session_factory() as session:
        assert await open_outages(session) == []
        [state] = await service_states(session)
    assert (state.failing_since, state.reported_at, state.error) == (None, None, None)
    assert state.last_ok_at == clock.now


async def test_a_short_restart_is_no_news(
    watch: ServiceWatch, session_factory: Sessions, prowlarr: Service, clock: Clock
) -> None:
    prowlarr.down()
    await _check(watch, clock)
    prowlarr.fine()
    await _check(watch, clock)
    prowlarr.down()
    await _check(watch, clock)

    assert await _events(session_factory) == []


async def test_a_failure_from_before_a_restart_needs_a_new_second_check(
    watch: ServiceWatch, session_factory: Sessions, prowlarr: Service, clock: Clock
) -> None:
    """AudioARR stood still for a night: its services may just be starting with it."""
    prowlarr.down()
    await _check(watch, clock)
    await _check(watch, clock, after=timedelta(hours=8))
    assert await _events(session_factory) == []

    await _check(watch, clock)
    [down] = await _events(session_factory)
    assert down.event_type == "service.down"


async def test_a_wrong_key_is_named_and_not_tried_over_and_over(
    watch: ServiceWatch,
    session_factory: Sessions,
    store: SettingsStore,
    prowlarr: Service,
    clock: Clock,
) -> None:
    prowlarr.refuses()
    await _check(watch, clock)
    await _check(watch, clock)

    [event] = await _events(session_factory)
    assert event.message == ("Prowlarr lässt AudioARR nicht herein: Zugriff verweigert (HTTP 401)")
    assert event.data["state"] == "refused"
    state = await _state(session_factory)
    assert state is not None and state.refused

    assert await _check(watch, clock) == {"failing": [], "paused": ["prowlarr"], "reported": []}
    assert prowlarr.asked == 2
    await _check(watch, clock, after=PAUSE_AFTER_REFUSAL)
    assert prowlarr.asked == 3

    # A new key is tried right away.
    await _check(watch, clock)
    assert prowlarr.asked == 3
    await store.update("prowlarr", {"api_key": "n" * 32})
    prowlarr.fine()
    await _check(watch, clock)
    assert prowlarr.asked == 4
    assert [event.event_type for event in await _events(session_factory)] == [
        "service.down",
        "service.up",
    ]


async def test_the_system_page_ends_the_pause_when_it_reaches_the_service(
    watch: ServiceWatch,
    session_factory: Sessions,
    health: HealthChecks,
    prowlarr: Service,
    clock: Clock,
) -> None:
    prowlarr.refuses()
    await _check(watch, clock)
    await _check(watch, clock)
    prowlarr.fine()  # put right in Prowlarr, the settings here stay the same
    clock.now += timedelta(seconds=30)
    await health.report(force=True)

    await _check(watch, clock)

    assert [event.event_type for event in await _events(session_factory)] == [
        "service.down",
        "service.up",
    ]


async def test_a_service_that_only_complains_is_no_outage(
    watch: ServiceWatch, session_factory: Sessions, prowlarr: Service, clock: Clock
) -> None:
    """Prowlarr answers, but has switched its indexer off for a while."""
    prowlarr.answer = ConnectionTestResult(ok=False, message="gesperrt", version="2.0.0")
    for _ in range(3):
        await _check(watch, clock)

    assert await _events(session_factory) == []
    state = await _state(session_factory)
    assert state is not None and state.failing_since is None


async def test_a_check_that_breaks_changes_nothing(
    watch: ServiceWatch, session_factory: Sessions, prowlarr: Service, clock: Clock
) -> None:
    prowlarr.answer = RuntimeError("a bug")
    for _ in range(3):
        await _check(watch, clock)

    assert await _events(session_factory) == []
    assert await _state(session_factory) is None


async def test_a_service_that_is_no_longer_set_up_is_forgotten(
    watch: ServiceWatch,
    session_factory: Sessions,
    store: SettingsStore,
    prowlarr: Service,
    clock: Clock,
) -> None:
    prowlarr.down()
    await _check(watch, clock)
    await _check(watch, clock)
    await store.update("prowlarr", {"url": ""})

    await _check(watch, clock)

    assert await _state(session_factory) is None
    assert [event.event_type for event in await _events(session_factory)] == ["service.down"]


async def test_a_client_that_fails_at_its_downloads_counts_as_down(
    watch: ServiceWatch,
    session_factory: Sessions,
    store: SettingsStore,
    clients: dict[str, ClientHealth],
    clock: Clock,
) -> None:
    """The connection test is fine, but the look at the downloads fails."""
    await store.update("qbittorrent", {"url": "http://qbit:8080", "username": "a", "password": "b"})
    for _ in range(2):
        clients["qbittorrent"] = ClientHealth(
            reachable=False,
            error="qBittorrent: Serverfehler (HTTP 500)",
            checked_at=clock.now + timedelta(minutes=1),
        )
        await _check(watch, clock)

    [event] = await _events(session_factory)
    assert event.message == "qBittorrent ist nicht erreichbar: Serverfehler (HTTP 500)"

    # Nothing runs any more, so nobody looks at the downloads: the check alone decides.
    await _check(watch, clock, after=timedelta(minutes=6))
    assert [event.event_type for event in await _events(session_factory)] == [
        "service.down",
        "service.up",
    ]


@pytest.mark.parametrize(
    ("span", "words"),
    [
        (timedelta(seconds=20), "1 Minute"),
        (timedelta(minutes=119), "119 Minuten"),
        (timedelta(hours=5, minutes=40), "5 Stunden"),
        (timedelta(days=3), "3 Tage"),
    ],
)
def test_how_long_it_was_away(span: timedelta, words: str) -> None:
    assert duration_words(span) == words
