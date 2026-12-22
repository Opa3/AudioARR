"""Claude adapter against simulated answers of the Claude API.

Shapes follow https://platform.claude.com/docs/en/api (``/v1/models``, ``/v1/messages``). The
SDK speaks through ``httpx2``, so the simulation is an ``httpx2.MockTransport``.
"""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from audioarr.connections import NotConfiguredError, build_ai_client
from audioarr.core.settings import AiSettings
from audioarr.integrations.ai.base import AiClient, ChatMessage
from audioarr.integrations.ai.claude import DEFAULT_MODEL, FALLBACK_BETA, ClaudeClient
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.logging import redact

pytestmark = pytest.mark.integration

KEY = "sk-ant-api03-test-key-0123456789abcdef"
OPUS = {
    "type": "model",
    "id": "claude-opus-5-5",
    "display_name": "Claude Opus 5.5",
    "created_at": "2026-10-01T00:00:00Z",
}
MODELS = {
    "data": [
        OPUS,
        {
            "type": "model",
            "id": "claude-sonnet-5-5",
            "display_name": "Claude Sonnet 5.5",
            "created_at": "2026-10-01T00:00:00Z",
        },
    ],
    "has_more": False,
    "first_id": "claude-opus-5-5",
    "last_id": "claude-sonnet-5-5",
}

type Handler = Callable[[httpx2.Request], httpx2.Response]


def message(
    text: str = '{"ok": true}', *, stop_reason: str = "end_turn", model: str = DEFAULT_MODEL
) -> dict[str, Any]:
    return {
        "id": "msg_01",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "text", "text": text},
        ],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 1200,
            "output_tokens": 300,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 100,
        },
    }


def api(routes: dict[tuple[str, str], httpx2.Response], seen: list[httpx2.Request]) -> Handler:
    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return routes.get(
            (request.method, request.url.path),
            httpx2.Response(
                404, json={"type": "error", "error": {"type": "not_found_error", "message": "x"}}
            ),
        )

    return handle


def claude(
    routes: dict[tuple[str, str], httpx2.Response],
    seen: list[httpx2.Request] | None = None,
    *,
    model: str = "",
) -> ClaudeClient:
    return ClaudeClient(
        KEY,
        model=model,
        transport=httpx2.MockTransport(api(routes, seen if seen is not None else [])),
        max_retries=0,
    )


def error(status: int, kind: str, text: str = "nope", **headers: str) -> httpx2.Response:
    return httpx2.Response(
        status, json={"type": "error", "error": {"type": kind, "message": text}}, headers=headers
    )


def test_claude_client_implements_the_interface() -> None:
    assert isinstance(claude({}), AiClient)


async def test_test_checks_key_and_model_without_generating() -> None:
    seen: list[httpx2.Request] = []
    routes = {("GET", "/v1/models/claude-opus-5-5"): httpx2.Response(200, json=OPUS)}

    async with claude(routes, seen) as client:
        result = await client.test()

    assert result.ok
    assert "claude-opus-5-5" in result.message
    assert [request.url.path for request in seen] == ["/v1/models/claude-opus-5-5"]
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"
    assert seen[0].headers["anthropic-version"]


async def test_an_unknown_model_is_named_in_the_test() -> None:
    routes = {("GET", "/v1/models"): httpx2.Response(200, json=MODELS)}

    async with claude(routes, model="claude-opus-9") as client:
        result = await client.test()

    assert not result.ok
    assert "claude-opus-9 nicht gefunden" in result.message
    assert "2 Modelle" in result.message


async def test_a_rejected_key_fails_the_test_without_showing_it() -> None:
    routes = {("GET", "/v1/models/claude-opus-5-5"): error(401, "authentication_error")}

    async with claude(routes) as client:
        result = await client.test()

    assert not result.ok
    assert result.message == "Claude API: Zugriff verweigert (HTTP 401)"
    assert KEY not in result.message
    assert KEY not in redact(f"key {KEY}")


async def test_models_are_listed() -> None:
    routes = {("GET", "/v1/models"): httpx2.Response(200, json=MODELS)}

    async with claude(routes) as client:
        assert await client.list_models() == ["claude-opus-5-5", "claude-sonnet-5-5"]


async def test_chat_asks_for_json_in_the_schema_and_counts_tokens() -> None:
    seen: list[httpx2.Request] = []
    routes = {("POST", "/v1/messages"): httpx2.Response(200, json=message('{"ok": true}'))}
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
    }

    async with claude(routes, seen) as client:
        answer = await client.chat(
            [
                ChatMessage(role="system", content="Rules"),
                ChatMessage(role="user", content="Question"),
            ],
            schema=schema,
            max_output_tokens=4000,
        )

    assert json.loads(answer.content) == {"ok": True}
    assert answer.model == DEFAULT_MODEL
    assert answer.input_tokens == 1300
    assert answer.output_tokens == 300
    assert answer.finish == "done"
    body = json.loads(seen[0].content)
    assert body["model"] == DEFAULT_MODEL
    assert body["max_tokens"] == 4000
    assert body["system"] == "Rules"
    assert body["messages"] == [{"role": "user", "content": "Question"}]
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert body["fallbacks"] == "default"
    assert "temperature" not in body
    assert FALLBACK_BETA in seen[0].headers["anthropic-beta"]


@pytest.mark.parametrize(
    ("stop_reason", "finish"), [("refusal", "refused"), ("max_tokens", "length")]
)
async def test_a_declined_or_cut_off_answer_says_so(stop_reason: str, finish: str) -> None:
    routes = {
        ("POST", "/v1/messages"): httpx2.Response(
            200, json=message('{"ok": tr', stop_reason=stop_reason)
        )
    }

    async with claude(routes) as client:
        answer = await client.chat([ChatMessage(role="user", content="Question")])

    assert answer.finish == finish
    assert answer.output_tokens == 300


@pytest.mark.parametrize(
    ("response", "kind", "text"),
    [
        (error(401, "authentication_error"), IntegrationAuthError, "Zugriff verweigert (HTTP 401)"),
        (
            error(429, "rate_limit_error", **{"retry-after": "30"}),
            IntegrationRateLimitError,
            "Ratenlimit erreicht (HTTP 429)",
        ),
        (error(529, "overloaded_error"), IntegrationUnavailableError, "überlastet (HTTP 529)"),
        (error(500, "api_error"), IntegrationUnavailableError, "Serverfehler (HTTP 500)"),
        (
            error(400, "invalid_request_error", "max_tokens: too large"),
            IntegrationResponseError,
            "Anfrage abgelehnt (HTTP 400): max_tokens: too large",
        ),
    ],
)
async def test_errors_are_translated(
    response: httpx2.Response, kind: type[Exception], text: str
) -> None:
    routes = {("POST", "/v1/messages"): response}

    async with claude(routes) as client:
        with pytest.raises(kind) as raised:
            await client.chat([ChatMessage(role="user", content="Question")])

    assert str(raised.value) == f"Claude API: {text}"
    assert KEY not in str(raised.value)
    if isinstance(raised.value, IntegrationRateLimitError):
        assert raised.value.retry_after is not None
        assert raised.value.retry_after.total_seconds() == 30


async def test_an_unreachable_api_is_unavailable() -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route", request=request)

    client = ClaudeClient(KEY, transport=httpx2.MockTransport(fail), max_retries=0)
    async with client:
        with pytest.raises(IntegrationUnavailableError, match="nicht erreichbar"):
            await client.chat([ChatMessage(role="user", content="Question")])


def test_settings_build_the_claude_client_with_the_default_model() -> None:
    settings = AiSettings.model_validate({"provider": "anthropic", "anthropic_api_key": KEY})

    client = build_ai_client(settings, claude_transport=httpx2.MockTransport(api({}, [])))

    assert isinstance(client, ClaudeClient)
    assert client.model == "claude-opus-5-5"


def test_the_claude_client_needs_a_key() -> None:
    with pytest.raises(NotConfiguredError) as raised:
        build_ai_client(AiSettings.model_validate({"provider": "anthropic"}))

    assert raised.value.missing == ("anthropic_api_key",)
