"""What the services report about themselves (core/system/services.py) and its API."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.crypto import SecretCipher
from audioarr.core.settings import SettingsStore
from audioarr.core.system import ServiceReader
from audioarr.integrations.base import IntegrationAuthError, ServiceMessage
from tests.fakes import FakeAdapters

type Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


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
    return settings_store


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def adapters() -> FakeAdapters:
    return FakeAdapters()


@pytest.fixture
def reader(store: SettingsStore, adapters: FakeAdapters, clock: Clock) -> ServiceReader:
    return ServiceReader(settings_store=store, adapters=adapters, clock=clock)  # type: ignore[arg-type]


async def _set_up_all(store: SettingsStore) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})
    await store.update("sabnzbd", {"url": "http://sabnzbd:8080", "api_key": "s" * 32})
    await store.update("qbittorrent", {"url": "http://qbittorrent:8080"})


async def test_only_services_that_are_set_up_are_asked(
    reader: ServiceReader, store: SettingsStore
) -> None:
    assert (await reader.round()).services == ()

    await store.update("sabnzbd", {"url": "http://sabnzbd:8080", "api_key": "s" * 32})

    found = await reader.round(force=True)

    assert [(service.kind, service.name) for service in found.services] == [("sabnzbd", "SABnzbd")]
    assert found.services[0].link == "http://sabnzbd:8080"
    assert found.services[0].messages == ()
    assert found.services[0].error is None


async def test_each_service_says_what_it_reports_worst_first_then_newest_first(
    reader: ServiceReader, store: SettingsStore, adapters: FakeAdapters
) -> None:
    await _set_up_all(store)
    adapters.fake_indexer.messages = [
        ServiceMessage(level="notice", message="Update available"),
        ServiceMessage(
            level="warning", message="Indexers unavailable", wiki_url="https://wiki.test/x"
        ),
        ServiceMessage(level="error", message="No download client"),
    ]
    adapters.fake_usenet.messages = [
        ServiceMessage(level="warning", message="older", at=NOW - timedelta(hours=3)),
        ServiceMessage(level="warning", message="newer", at=NOW - timedelta(minutes=5)),
    ]

    found = await reader.round()
    by_kind = {service.kind: service for service in found.services}

    assert [service.kind for service in found.services] == ["prowlarr", "sabnzbd", "qbittorrent"]
    assert [m.message for m in by_kind["prowlarr"].messages] == [
        "No download client",
        "Indexers unavailable",
        "Update available",
    ]
    assert by_kind["prowlarr"].messages[1].wiki_url == "https://wiki.test/x"
    assert [m.message for m in by_kind["sabnzbd"].messages] == ["newer", "older"]
    assert by_kind["qbittorrent"].messages == ()
    assert found.read_at == NOW
    assert adapters.fake_indexer.closed


async def test_a_service_that_cannot_be_asked_does_not_spoil_the_others(
    reader: ServiceReader, store: SettingsStore, adapters: FakeAdapters
) -> None:
    await _set_up_all(store)
    adapters.fake_indexer.health_error = IntegrationAuthError("Prowlarr: access denied (HTTP 401)")
    adapters.fake_usenet.messages = [ServiceMessage(level="warning", message="Disk full")]

    found = await reader.round()
    by_kind = {service.kind: service for service in found.services}

    assert by_kind["prowlarr"].error == "Prowlarr: access denied (HTTP 401)"
    assert by_kind["prowlarr"].messages == ()
    assert by_kind["sabnzbd"].error is None
    assert [m.message for m in by_kind["sabnzbd"].messages] == ["Disk full"]


async def test_an_unexpected_failure_is_reported_without_its_text(
    reader: ServiceReader, store: SettingsStore, adapters: FakeAdapters
) -> None:
    await _set_up_all(store)

    async def broken() -> list[ServiceMessage]:
        raise RuntimeError("secret path /srv/x")

    adapters.fake_client.health = broken  # type: ignore[method-assign]

    found = await reader.round()
    qbittorrent = next(service for service in found.services if service.kind == "qbittorrent")

    assert qbittorrent.error == "Abfrage fehlgeschlagen, siehe Protokoll"


async def test_a_round_is_shared_for_ten_minutes(
    reader: ServiceReader, store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _set_up_all(store)
    first = await reader.round()

    adapters.fake_indexer.messages = [ServiceMessage(level="warning", message="new")]
    clock.now += timedelta(minutes=9)
    assert await reader.round() is first

    clock.now += timedelta(minutes=2)
    later = await reader.round()
    assert later is not first
    assert later.read_at == clock.now
    assert later.services[0].messages[0].message == "new"

    adapters.fake_indexer.messages = []
    assert (await reader.round()) is later
    assert (await reader.round(force=True)).services[0].messages == ()


async def test_api_lists_the_reports_and_refresh_asks_again(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    fakes = FakeAdapters()
    app.state.service_reader.adapters = fakes
    store: SettingsStore = app.state.settings_store
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "k" * 32})
    fakes.fake_indexer.messages = [
        ServiceMessage(
            level="warning",
            message="Indexers unavailable",
            wiki_url="https://wiki.test/x",
            at=NOW,
        )
    ]

    response = await client.get("/api/v1/system/service-reports")

    assert response.status_code == 200
    body = response.json()
    assert [service["kind"] for service in body["services"]] == ["prowlarr"]
    assert body["services"][0] == {
        "kind": "prowlarr",
        "name": "Prowlarr",
        "link": "http://prowlarr:9696",
        "error": None,
        "messages": [
            {
                "level": "warning",
                "message": "Indexers unavailable",
                "wiki_url": "https://wiki.test/x",
                "at": "2026-12-14T12:00:00Z",
            }
        ],
    }

    fakes.fake_indexer.messages = []
    again = await client.get("/api/v1/system/service-reports")
    assert again.json()["read_at"] == body["read_at"]
    assert again.json()["services"][0]["messages"] != []

    fresh = await client.get("/api/v1/system/service-reports", params={"refresh": "true"})
    assert fresh.json()["services"][0]["messages"] == []
    assert fresh.json()["read_at"] != body["read_at"]
