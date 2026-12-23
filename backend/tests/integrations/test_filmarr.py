"""The Filmarr client against a simulated Filmarr (``docs/filmarr.md``)."""

import httpx
import pytest

from audioarr.connections import NotConfiguredError, build_filmarr
from audioarr.core.settings import FilmarrSettings
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.filmarr.client import FilmarrClient
from audioarr.logging import redact

from .fake_filmarr import FILMARR_KEY, FILMARR_PUBLIC_URL, FILMARR_URL, FakeFilmarr

pytestmark = pytest.mark.integration


def _client(filmarr: FakeFilmarr, key: str = FILMARR_KEY, public_url: str = "") -> FilmarrClient:
    settings = FilmarrSettings(url=FILMARR_URL, api_key=key, public_url=public_url)
    return build_filmarr(settings, transport=filmarr.transport)


async def test_connection_test_names_the_version() -> None:
    filmarr = FakeFilmarr(version="0.2.0")

    async with _client(filmarr) as client:
        result = await client.test()

    assert result.ok
    assert result.version == "0.2.0"
    assert result.message == "Filmarr 0.2.0"
    assert filmarr.requests[0].url.path == "/api/v1/system/status"
    assert filmarr.requests[0].headers["x-api-key"] == FILMARR_KEY


async def test_wrong_key_and_stopped_filmarr() -> None:
    filmarr = FakeFilmarr()

    async with _client(filmarr, key="wrong-key-0123456789abcdef") as client:
        wrong = await client.test()
        with pytest.raises(IntegrationAuthError):
            await client.get_json("/api/v1/board/feed")
    filmarr.down = True
    async with _client(filmarr) as client:
        down = await client.test()
        with pytest.raises(IntegrationUnavailableError):
            await client.get_json("/api/v1/board/feed")

    assert not wrong.ok and wrong.refused
    assert wrong.message == "Filmarr: Zugriff verweigert (HTTP 401)"
    assert not down.ok and not down.refused
    assert down.message == "Filmarr: nicht erreichbar"


async def test_an_address_that_is_not_filmarr() -> None:
    def other_app(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok"})

    settings = FilmarrSettings(url=FILMARR_URL, api_key=FILMARR_KEY)
    async with build_filmarr(settings, transport=httpx.MockTransport(other_app)) as client:
        result = await client.test()

    assert not result.ok
    assert result.message == "Filmarr: die Adresse antwortet, aber nicht wie Filmarr"


async def test_a_redirect_is_an_error_not_followed() -> None:
    def login_page(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://sso.test/login"})

    settings = FilmarrSettings(url=FILMARR_URL, api_key=FILMARR_KEY)
    async with build_filmarr(settings, transport=httpx.MockTransport(login_page)) as client:
        with pytest.raises(IntegrationResponseError, match="leitet weiter"):
            await client.get_json("/api/v1/system/status")


async def test_get_json_and_bytes_read_filmarr_s_api_only() -> None:
    filmarr = FakeFilmarr(
        routes={
            "/api/v1/titles": {"items": []},
            "/api/v1/titles/12/poster": httpx.Response(
                200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"}
            ),
        }
    )

    async with _client(filmarr) as client:
        titles = await client.get_json("/api/v1/titles", {"q": "Dune"})
        poster = await client.get_bytes("/api/v1/titles/12/poster", {"size": "small"})
        with pytest.raises(ValueError, match="not a path"):
            await client.get_json("https://elsewhere.test/api/v1/titles")

    assert titles == {"items": []}
    assert poster == (b"\xff\xd8jpeg", "image/jpeg")
    assert filmarr.requests[0].url.params["q"] == "Dune"
    assert filmarr.requests[1].url.params["size"] == "small"


async def test_links_use_the_public_address() -> None:
    filmarr = FakeFilmarr()

    async with _client(filmarr, public_url=FILMARR_PUBLIC_URL + "/") as client:
        assert client.link("/titles/12") == f"{FILMARR_PUBLIC_URL}/titles/12"
    async with _client(filmarr) as client:
        assert client.link("titles/12") == f"{FILMARR_URL}/titles/12"


def test_not_configured_names_what_is_missing() -> None:
    with pytest.raises(NotConfiguredError) as missing:
        build_filmarr(FilmarrSettings())

    assert list(missing.value.missing) == ["url", "api_key"]
    assert not FilmarrSettings(url=FILMARR_URL).configured()


async def test_the_key_never_reaches_a_log_line() -> None:
    async with _client(FakeFilmarr()):
        pass

    assert FILMARR_KEY not in redact(f"key {FILMARR_KEY}")
