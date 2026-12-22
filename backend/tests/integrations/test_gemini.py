"""Gemini adapter (Google AI Studio) against simulated answers.

Shapes follow https://ai.google.dev/api (``models.list``, ``models.get``,
``models.generateContent``) and the error format of Google APIs (``google.rpc`` details).
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from audioarr.connections import NotConfiguredError, build_ai_client
from audioarr.core.ai.service import configured_model
from audioarr.core.settings import AiProvider, AiSettings
from audioarr.integrations.ai.base import AiClient, ChatMessage
from audioarr.integrations.ai.gemini import DEFAULT_MODEL, GeminiClient, _gemini_schema
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.logging import redact

pytestmark = pytest.mark.integration

KEY = "AIzaSyD-gemini-test-key-0123456789abcd"
MODEL = "gemini-3.6-flash"
GENERATE = f"/v1beta/models/{MODEL}:generateContent"

MODELS = {
    "models": [
        {
            "name": "models/gemini-3.6-flash",
            "displayName": "Gemini 3.6 Flash",
            "supportedGenerationMethods": ["generateContent", "countTokens"],
        },
        {
            "name": "models/gemini-3.5-flash-lite",
            "supportedGenerationMethods": ["generateContent"],
        },
        {
            "name": "models/gemini-3.8-flash-tts",
            "supportedGenerationMethods": ["generateContent"],
        },
        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-2.0-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-embedding-2", "supportedGenerationMethods": ["embedContent"]},
        {"name": "models/imagen-4", "supportedGenerationMethods": ["predict"]},
    ],
    "nextPageToken": "page-2",
}
MODELS_PAGE_2 = {
    "models": [
        {"name": "models/gemini-flash-latest", "supportedGenerationMethods": ["generateContent"]}
    ]
}

NOT_FOUND = httpx.Response(
    404,
    json={
        "error": {
            "code": 404,
            "message": f"models/{MODEL} is not found for API version v1beta, or is not "
            "supported for generateContent.",
            "status": "NOT_FOUND",
        }
    },
)
"""What ``generateContent`` answers for a model ``/models`` lists but the key may not use."""

Handler = Callable[[httpx.Request], httpx.Response]


def answer(text: str, *, finish: str = "STOP", **usage: int) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [{"text": "thinking…", "thought": True}, {"text": text}],
                    },
                    "finishReason": finish,
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 120,
                "candidatesTokenCount": 30,
                "thoughtsTokenCount": 50,
                **usage,
            },
            "modelVersion": MODEL,
        },
    )


def quota_error(quota_id: str, *, delay: str | None = "12s", value: str = "10") -> httpx.Response:
    details: list[dict[str, object]] = [
        {
            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
            "violations": [
                {
                    "quotaMetric": "generativelanguage.googleapis.com/"
                    "generate_content_free_tier_requests",
                    "quotaId": quota_id,
                    "quotaDimensions": {"location": "global", "model": MODEL},
                    "quotaValue": value,
                }
            ],
        }
    ]
    if delay:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay})
    return httpx.Response(
        429,
        json={
            "error": {
                "code": 429,
                "message": "You exceeded your current quota, please check your plan and billing "
                "details.",
                "status": "RESOURCE_EXHAUSTED",
                "details": details,
            }
        },
    )


class Server:
    """Answers in order per path; the last answer repeats."""

    def __init__(self, routes: dict[tuple[str, str], list[httpx.Response]]) -> None:
        self.routes = routes
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        answers = self.routes.get((request.method, request.url.path))
        if not answers:
            return httpx.Response(404, json={"error": {"code": 404, "status": "NOT_FOUND"}})
        return answers.pop(0) if len(answers) > 1 else answers[0]


class Sleeper:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


def gemini(server: Server, *, model: str = MODEL, sleep: Sleeper | None = None) -> GeminiClient:
    return GeminiClient(
        KEY,
        model=model,
        transport=httpx.MockTransport(server),
        sleep=sleep or Sleeper(),
        clock=lambda: datetime(2026, 11, 19, 22, 0, tzinfo=UTC),
    )


MODEL_INFO = httpx.Response(200, json={"name": f"models/{MODEL}", "displayName": "Gemini 3.6"})


async def test_the_test_checks_key_and_model_with_one_tiny_request() -> None:
    server = Server(
        {("GET", f"/v1beta/models/{MODEL}"): [MODEL_INFO], ("POST", GENERATE): [answer("OK")]}
    )
    async with gemini(server) as client:
        assert isinstance(client, AiClient)
        result = await client.test()

    assert result.ok, result
    assert "API-Key angenommen" in result.message
    assert "gemini-3.6-flash (Gemini 3.6) antwortet" in result.message
    for request in server.seen:
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.headers["x-goog-api-key"] == KEY
        assert KEY not in str(request.url)
    probe = json.loads(server.seen[1].content)
    assert probe["generationConfig"] == {"maxOutputTokens": 16}


async def test_a_listed_model_the_key_may_not_use_is_named_as_such() -> None:
    """Google lists the 2.5 models, but gives them only to projects that used them before."""
    server = Server(
        {("GET", f"/v1beta/models/{MODEL}"): [MODEL_INFO], ("POST", GENERATE): [NOT_FOUND]}
    )
    async with gemini(server) as client:
        result = await client.test()
        with pytest.raises(IntegrationResponseError) as caught:
            await client.chat([ChatMessage(role="user", content="Hallo")])

    assert not result.ok
    for message in (result.message, str(caught.value)):
        assert f"Modell {MODEL} ist für diesen API-Key nicht freigeschaltet (HTTP 404)" in message
        assert "Modell-Feld leer lassen (dann gemini-flash-latest)" in message
    assert caught.value.status_code == 404


async def test_a_chat_with_an_unknown_model_says_it_does_not_exist() -> None:
    server = Server({("POST", "/v1beta/models/gemini-9-flash:generateContent"): [NOT_FOUND]})
    async with gemini(server, model="gemini-9-flash") as client:
        with pytest.raises(IntegrationResponseError) as caught:
            await client.chat([ChatMessage(role="user", content="Hallo")])

    assert "Das Modell gemini-9-flash gibt es nicht (HTTP 404)" in str(caught.value)


async def test_a_limit_on_the_tiny_request_still_passes_the_test() -> None:
    server = Server(
        {
            ("GET", f"/v1beta/models/{MODEL}"): [MODEL_INFO],
            ("POST", GENERATE): [quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")],
        }
    )
    async with gemini(server) as client:
        result = await client.test()

    assert result.ok
    assert "ist verfügbar. Die Probeanfrage stieß an ein Limit: Tageskontingent" in result.message


async def test_an_unknown_model_names_the_list() -> None:
    server = Server(
        {("GET", "/v1beta/models"): [httpx.Response(200, json=MODELS_PAGE_2)]},
    )
    async with gemini(server, model="gemini-9-flash") as client:
        result = await client.test()

    assert not result.ok
    assert "Modell gemini-9-flash gibt es nicht (1 Modelle verfügbar)" in result.message


async def test_an_invalid_key_is_an_auth_error_without_the_key() -> None:
    invalid = httpx.Response(
        400,
        json={
            "error": {
                "code": 400,
                "message": "API key not valid. Please pass a valid API key.",
                "status": "INVALID_ARGUMENT",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                        "reason": "API_KEY_INVALID",
                    }
                ],
            }
        },
    )
    server = Server({("GET", f"/v1beta/models/{MODEL}"): [invalid], ("POST", GENERATE): [invalid]})
    async with gemini(server) as client:
        result = await client.test()
        with pytest.raises(IntegrationAuthError):
            await client.chat([ChatMessage(role="user", content="Hallo")])

    assert not result.ok
    assert "API-Key ungültig" in result.message
    assert KEY not in result.message


async def test_models_are_text_models_from_all_pages() -> None:
    server = Server(
        {
            ("GET", "/v1beta/models"): [
                httpx.Response(200, json=MODELS),
                httpx.Response(200, json=MODELS_PAGE_2),
            ]
        }
    )
    async with gemini(server) as client:
        models = await client.list_models()

    assert models == ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-flash-latest"]
    assert server.seen[1].url.params["pageToken"] == "page-2"


async def test_chat_asks_for_json_in_the_given_shape() -> None:
    server = Server({("POST", GENERATE): [answer('{"position": "3"}')]})
    schema = {
        "type": "object",
        "title": "Answer",
        "properties": {
            "position": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None},
            "kind": {"const": "book", "type": "string"},
        },
        "required": ["kind"],
    }
    async with gemini(server) as client:
        result = await client.chat(
            [
                ChatMessage(role="system", content="Regeln"),
                ChatMessage(role="user", content="Welcher Band?"),
            ],
            schema=schema,
            max_output_tokens=4000,
        )

    assert json.loads(result.content) == {"position": "3"}
    assert result.model == MODEL
    assert (result.input_tokens, result.output_tokens) == (120, 80)
    assert result.finish == "done"
    body = json.loads(server.seen[0].content)
    assert body["systemInstruction"] == {"parts": [{"text": "Regeln"}]}
    assert body["contents"] == [{"role": "user", "parts": [{"text": "Welcher Band?"}]}]
    config = body["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["maxOutputTokens"] == 4000
    assert config["responseJsonSchema"] == {
        "type": "object",
        "title": "Answer",
        "properties": {
            "position": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "kind": {"enum": ["book"], "type": "string"},
        },
        "required": ["kind"],
    }


def test_the_schema_keeps_property_names_that_look_like_keywords() -> None:
    schema = {
        "$defs": {"Item": {"properties": {"default": {"type": "string", "pattern": "x"}}}},
        "properties": {"items": {"$ref": "#/$defs/Item", "examples": ["a"]}},
    }

    assert _gemini_schema(schema) == {
        "$defs": {"Item": {"properties": {"default": {"type": "string"}}}},
        "properties": {"items": {"$ref": "#/$defs/Item"}},
    }


async def test_cut_off_and_blocked_answers_are_reported() -> None:
    blocked = httpx.Response(
        200,
        json={"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}, "usageMetadata": {}},
    )
    server = Server({("POST", GENERATE): [answer('{"a":', finish="MAX_TOKENS"), blocked]})
    async with gemini(server) as client:
        cut = await client.chat([ChatMessage(role="user", content="a")])
        refused = await client.chat([ChatMessage(role="user", content="b")])

    assert cut.finish == "length"
    assert refused.finish == "refused"


async def test_a_limit_per_minute_is_waited_out() -> None:
    sleep = Sleeper()
    server = Server(
        {
            ("POST", GENERATE): [
                quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", delay="12.5s"),
                quota_error("GenerateContentInputTokensPerModelPerMinute-FreeTier", delay=None),
                answer('{"ok": true}'),
            ]
        }
    )
    async with gemini(server, sleep=sleep) as client:
        result = await client.chat([ChatMessage(role="user", content="a")])

    assert result.content == '{"ok": true}'
    assert sleep.waits == [13.5, 31.0]
    assert len(server.seen) == 3


async def test_a_limit_per_minute_gives_up_after_a_few_waits() -> None:
    sleep = Sleeper()
    server = Server(
        {("POST", GENERATE): [quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")]}
    )
    async with gemini(server, sleep=sleep) as client:
        with pytest.raises(IntegrationRateLimitError) as raised:
            await client.chat([ChatMessage(role="user", content="a")])

    assert len(sleep.waits) == 3
    assert len(server.seen) == 4
    assert "Ratenlimit pro Minute" in str(raised.value)
    assert "kostenlosen Stufe" in str(raised.value)


async def test_a_daily_limit_is_reported_at_once_with_the_reset() -> None:
    sleep = Sleeper()
    server = Server(
        {("POST", GENERATE): [quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")]}
    )
    async with gemini(server, sleep=sleep) as client:
        with pytest.raises(IntegrationRateLimitError) as raised:
            await client.chat([ChatMessage(role="user", content="a")])

    assert sleep.waits == []
    assert "Tageskontingent für gemini-3.6-flash aufgebraucht" in str(raised.value)
    assert "Mitternacht pazifischer Zeit" in str(raised.value)
    # 22:00 UTC on 2026-11-19 is 14:00 in Los Angeles: ten hours to midnight (08:00 UTC).
    assert raised.value.retry_after == timedelta(hours=10)


async def test_a_model_without_free_quota_says_so() -> None:
    server = Server(
        {
            ("POST", GENERATE): [
                quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", value="0")
            ]
        }
    )
    async with gemini(server) as client:
        with pytest.raises(IntegrationRateLimitError) as raised:
            await client.chat([ChatMessage(role="user", content="a")])

    assert "nicht enthalten (Kontingent 0)" in str(raised.value)


async def test_no_credit_and_overload() -> None:
    no_credit = httpx.Response(
        402, json={"error": {"code": 402, "status": "RESOURCE_EXHAUSTED", "message": "Prepay"}}
    )
    overloaded = httpx.Response(503, json={"error": {"code": 503, "status": "UNAVAILABLE"}})
    sleep = Sleeper()
    server = Server({("POST", GENERATE): [no_credit, overloaded]})
    async with gemini(server, sleep=sleep) as client:
        with pytest.raises(IntegrationResponseError) as credit:
            await client.chat([ChatMessage(role="user", content="a")])
        with pytest.raises(IntegrationUnavailableError) as busy:
            await client.chat([ChatMessage(role="user", content="a")])

    assert "Guthaben aufgebraucht (HTTP 402)" in str(credit.value)
    assert "überlastet (HTTP 503)" in str(busy.value)
    assert sleep.waits == [2.0, 8.0]


def test_the_key_is_redacted_in_logs() -> None:
    GeminiClient(KEY)
    assert KEY not in redact(f"x-goog-api-key: {KEY}")


def test_the_factory_follows_the_provider() -> None:
    with pytest.raises(NotConfiguredError) as missing:
        build_ai_client(AiSettings(provider=AiProvider.GEMINI))
    assert missing.value.missing == ("gemini_api_key",)

    client = build_ai_client(AiSettings(provider=AiProvider.GEMINI, gemini_api_key=KEY))
    assert client.name == "Google AI Studio"
    assert client.model == DEFAULT_MODEL
    assert configured_model(AiSettings(provider=AiProvider.GEMINI)) == DEFAULT_MODEL

    named = build_ai_client(
        AiSettings(provider="gemini", gemini_api_key=KEY, gemini_model="models/gemini-3.6-flash")
    )
    assert named.model == "gemini-3.6-flash"
