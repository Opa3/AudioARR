import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from audioarr.connections import (
    NotConfiguredError,
    build_download_client,
    build_indexer,
    build_library_target,
    build_metadata_provider,
)
from audioarr.core.settings.schema import (
    AudiobookshelfSettings,
    ProwlarrSettings,
    QbittorrentSettings,
)
from audioarr.integrations.metadata.audnexus import AudnexusProvider
from audioarr.integrations.metadata.fallback import WithLibraryFallback


def _recording_transport(seen: list[httpx.Request], body: object = ()) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=list(body) if isinstance(body, tuple) else body)

    return httpx.MockTransport(handler)


@pytest.mark.parametrize(
    ("settings", "missing"),
    [
        (ProwlarrSettings(), ("url", "api_key")),
        (ProwlarrSettings(url="http://prowlarr:9696"), ("api_key",)),
        (ProwlarrSettings(api_key=SecretStr("key-1234")), ("url",)),
    ],
)
def test_indexer_needs_url_and_key(settings: ProwlarrSettings, missing: tuple[str, ...]) -> None:
    with pytest.raises(NotConfiguredError) as error:
        build_indexer(settings)

    assert error.value.service == "Prowlarr"
    assert error.value.missing == missing
    assert "key-1234" not in str(error.value)


async def test_indexer_sends_the_stored_key() -> None:
    seen: list[httpx.Request] = []
    settings = ProwlarrSettings(url="http://prowlarr:9696", api_key=SecretStr("key-1234"))

    async with build_indexer(settings, transport=_recording_transport(seen)) as indexer:
        await indexer.list_indexers()

    assert seen[0].headers["X-Api-Key"] == "key-1234"
    assert str(seen[0].url).startswith("http://prowlarr:9696/")


async def test_download_client_prefers_the_api_key() -> None:
    seen: list[httpx.Request] = []
    settings = QbittorrentSettings(
        url="http://qbittorrent:8081",
        api_key=SecretStr("qbt_" + "a" * 28),
        username="admin",
        password=SecretStr("secret-password"),
    )

    async with build_download_client(settings, transport=_recording_transport(seen)) as client:
        await client.list(category="audioarr")

    assert seen[0].headers["Authorization"] == "Bearer qbt_" + "a" * 28
    assert all("auth/login" not in request.url.path for request in seen)


def test_download_client_needs_a_password_with_a_username() -> None:
    settings = QbittorrentSettings(url="http://qbittorrent:8081", username="admin")

    with pytest.raises(NotConfiguredError) as error:
        build_download_client(settings)

    assert error.value.missing == ("password",)


def test_download_client_needs_url_and_category() -> None:
    with pytest.raises(NotConfiguredError) as error:
        build_download_client(QbittorrentSettings())
    assert error.value.missing == ("url",)

    with pytest.raises(NotConfiguredError) as error:
        build_download_client(QbittorrentSettings(url="http://qbittorrent:8081", category=""))
    assert error.value.missing == ("category",)


async def test_download_client_without_credentials_sends_no_login() -> None:
    seen: list[httpx.Request] = []
    settings = QbittorrentSettings(url="http://qbittorrent:8081")

    async with build_download_client(settings, transport=_recording_transport(seen)) as client:
        await client.list(category="audioarr")

    assert "Authorization" not in seen[0].headers
    assert all("auth/login" not in request.url.path for request in seen)


def test_library_target_needs_url_and_token() -> None:
    with pytest.raises(NotConfiguredError) as error:
        build_library_target(AudiobookshelfSettings(url="http://abs:13378"))

    assert error.value.service == "Audiobookshelf"
    assert error.value.missing == ("token",)


async def test_library_target_sends_the_token() -> None:
    seen: list[httpx.Request] = []
    settings = AudiobookshelfSettings(url="http://abs:13378", token=SecretStr("abs-token"))

    transport = _recording_transport(seen, {"libraries": []})
    async with build_library_target(settings, transport=transport) as target:
        await target.list_libraries()

    assert seen[0].headers["Authorization"] == "Bearer abs-token"


async def test_metadata_provider_needs_no_settings() -> None:
    async with build_metadata_provider() as provider:
        assert provider.name == "audible"


async def test_application_keeps_one_metadata_provider(app: FastAPI) -> None:
    # Audible, with the search of Audiobookshelf standing in when it fails (AP-033).
    assert isinstance(app.state.metadata, WithLibraryFallback)
    assert isinstance(app.state.metadata.primary, AudnexusProvider)
