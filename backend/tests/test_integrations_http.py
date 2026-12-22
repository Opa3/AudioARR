from datetime import UTC, datetime, timedelta

import httpx
import pytest

from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.http import build_client, request_json, retry_after_header


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return build_client("http://prowlarr:9696/", transport=handler)


async def test_request_json_returns_parsed_body() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"version": "1.2"}))

    async with _client(transport) as client:
        assert await request_json(client, "GET", "/api/v1/system/status", system="Prowlarr") == {
            "version": "1.2"
        }


async def test_user_agent_identifies_audioarr() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, json={})

    async with _client(httpx.MockTransport(handler)) as client:
        await request_json(client, "GET", "/", system="Prowlarr")

    assert seen[0].startswith("AudioARR/")


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, IntegrationAuthError),
        (403, IntegrationAuthError),
        (404, IntegrationResponseError),
        (429, IntegrationRateLimitError),
        (502, IntegrationUnavailableError),
    ],
)
async def test_http_errors_are_translated(status: int, expected: type[IntegrationError]) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status))

    async with _client(transport) as client:
        with pytest.raises(expected) as error:
            await request_json(client, "GET", "/x", system="Prowlarr")

    assert error.value.status_code == status


async def test_payment_required_says_that_credit_is_missing() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(402, json={"error": "x"}))

    async with _client(transport) as client:
        with pytest.raises(IntegrationResponseError) as caught:
            await request_json(client, "POST", "/api/chat", system="Ollama Cloud")

    assert caught.value.status_code == 402
    assert str(caught.value).startswith("Ollama Cloud: kein Guthaben (HTTP 402")


async def test_network_error_is_unavailable_and_hides_the_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with _client(httpx.MockTransport(handler)) as client:
        with pytest.raises(IntegrationUnavailableError) as error:
            await request_json(client, "GET", "/search?apikey=topsecret", system="Prowlarr")

    assert "topsecret" not in str(error.value)
    assert error.value.status_code is None


async def test_invalid_json_is_a_response_error() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="<html>"))

    async with _client(transport) as client:
        with pytest.raises(IntegrationResponseError):
            await request_json(client, "GET", "/x", system="Prowlarr")


async def test_too_many_requests_is_worth_retrying_and_says_when() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(429, headers={"Retry-After": "90"})
    )

    async with _client(transport) as client:
        with pytest.raises(IntegrationUnavailableError) as error:
            await request_json(client, "GET", "/x", system="Prowlarr")

    assert isinstance(error.value, IntegrationRateLimitError)
    assert error.value.retry_after == timedelta(seconds=90)
    assert str(error.value) == (
        "Prowlarr: zu viele Anfragen oder vorübergehend gesperrt (HTTP 429, neuer Versuch in 2 min)"
    )


async def test_an_adapter_can_word_the_refusal_itself() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(429, text="busy", headers={"Retry-After": "90"})
    )
    seen: list[tuple[str, timedelta | None]] = []

    def word(response: httpx.Response, retry_after: timedelta | None) -> str:
        seen.append((response.text, retry_after))
        return "Gerade gesperrt"

    async with _client(transport) as client:
        with pytest.raises(IntegrationRateLimitError) as error:
            await request_json(client, "GET", "/x", system="Prowlarr", rate_limit_message=word)

    assert str(error.value) == "Gerade gesperrt"
    assert error.value.retry_after == timedelta(seconds=90)
    assert seen == [("busy", timedelta(seconds=90))]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        ("120", timedelta(minutes=2)),
        ("Wed, 18 Nov 2026 14:15:00 GMT", timedelta(minutes=15)),
        ("Wed, 18 Nov 2026 13:00:00 GMT", timedelta(0)),
        ("soon", None),
    ],
)
def test_retry_after_header(value: str | None, expected: timedelta | None) -> None:
    now = datetime(2026, 11, 18, 14, 0, tzinfo=UTC)
    assert retry_after_header(value, now=now) == expected
