"""OpenAI-compatible providers (DeepSeek, Kimi, OpenRouter, ...) against simulated answers.

Shapes follow the OpenAI chat completions API (``/chat/completions``, ``/models``) and the
providers' own credit endpoints (DeepSeek ``/user/balance``, Kimi ``/users/me/balance``,
OpenRouter ``/key``).
"""

import json
from typing import Any

import httpx
import pytest

from audioarr.connections import NotConfiguredError, build_ai_client
from audioarr.core.ai.service import configured_model
from audioarr.core.settings import AiProvider, AiSettings
from audioarr.integrations.ai.base import AiClient, ChatMessage
from audioarr.integrations.ai.openai_compat import PRESETS, OpenAiCompatibleClient
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationRateLimitError,
    IntegrationResponseError,
)
from audioarr.logging import redact

pytestmark = pytest.mark.integration

KEY = "sk-compat-test-key-0123456789abcdef"
SCHEMA = {"type": "object", "properties": {"position": {"type": "string"}}}


def completion(content: str, *, finish: str = "stop", **usage: object) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "model": "deepseek-chat",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": finish,
                }
            ],
            "usage": {"prompt_tokens": 90, "completion_tokens": 12, **usage},
        },
    )


def error(status: int, message: str = "", code: str = "", **headers: str) -> httpx.Response:
    return httpx.Response(
        status, json={"error": {"message": message, "code": code}}, headers=headers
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
            return error(404, "not found")
        return answers.pop(0) if len(answers) > 1 else answers[0]

    def bodies(self, path: str) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.seen if r.url.path == path]


class Sleeper:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


def client(
    provider: str, server: Server, *, model: str = "", url: str = "", sleep: Sleeper | None = None
) -> OpenAiCompatibleClient:
    return OpenAiCompatibleClient(
        PRESETS[provider],
        api_key=KEY,
        model=model,
        url=url,
        transport=httpx.MockTransport(server),
        sleep=sleep or Sleeper(),
    )


async def test_deepseek_test_shows_the_credit_and_the_model() -> None:
    server = Server(
        {
            ("GET", "/user/balance"): [
                httpx.Response(
                    200,
                    json={
                        "is_available": True,
                        "balance_infos": [{"currency": "USD", "total_balance": "4.20"}],
                    },
                )
            ],
            ("GET", "/models"): [
                httpx.Response(200, json={"data": [{"id": "deepseek-chat"}, {"id": "x"}]})
            ],
        }
    )
    async with client("deepseek", server) as deepseek:
        assert isinstance(deepseek, AiClient)
        result = await deepseek.test()

    assert result.ok, result
    assert result.message == "DeepSeek: Guthaben 4.20 USD, Modell deepseek-chat ist verfügbar"
    assert all(r.url.host == "api.deepseek.com" for r in server.seen)
    assert all(r.headers["Authorization"] == f"Bearer {KEY}" for r in server.seen)


async def test_kimi_and_openrouter_credit() -> None:
    kimi = Server(
        {
            ("GET", "/v1/users/me/balance"): [
                httpx.Response(200, json={"data": {"available_balance": 12.5}})
            ],
            ("GET", "/v1/models"): [httpx.Response(200, json={"data": [{"id": "kimi-k2"}]})],
        }
    )
    router = Server(
        {
            ("GET", "/api/v1/key"): [
                httpx.Response(200, json={"data": {"usage": 1.5, "limit_remaining": 8.5}})
            ],
            ("GET", "/api/v1/models"): [httpx.Response(200, json={"data": [{"id": "a/b"}]})],
        }
    )
    async with client("moonshot", kimi, model="kimi-k2") as moonshot:
        kimi_result = await moonshot.test()
    async with client("openrouter", router) as openrouter:
        router_result = await openrouter.test()

    assert kimi_result.message == "Kimi (Moonshot AI): Guthaben 12.50, Modell kimi-k2 ist verfügbar"
    assert router_result.ok
    assert "noch 8.50 USD Limit" in router_result.message
    assert "1 Modelle verfügbar, noch keins gewählt" in router_result.message
    assert router.seen[0].headers["X-Title"] == "AudioARR"


async def test_an_unknown_model_and_a_wrong_key_fail_the_test() -> None:
    server = Server({("GET", "/openai/v1/models"): [httpx.Response(200, json={"data": []})]})
    server.routes[("GET", "/openai/v1/models")] = [
        httpx.Response(200, json={"data": [{"id": "llama-4"}]})
    ]
    async with client("groq", server, model="gpt-9") as groq:
        unknown = await groq.test()
    denied = Server({("GET", "/v1/models"): [error(401, "Incorrect API key")]})
    async with client("mistral", denied, model="m") as mistral:
        wrong = await mistral.test()

    assert not unknown.ok
    assert "Modell gpt-9 nicht gefunden (1 Modelle verfügbar)" in unknown.message
    assert not wrong.ok
    assert "API-Key ungültig" in wrong.message
    assert KEY not in wrong.message


async def test_an_address_without_model_list_is_checked_by_a_tiny_chat() -> None:
    server = Server({("POST", "/v1/chat/completions"): [completion("O")]})
    async with client(
        "openai_compatible", server, model="local", url="http://litellm:4000/v1"
    ) as custom:
        result = await custom.test()

    assert result.ok, result
    body = server.bodies("/v1/chat/completions")[0]
    assert body["max_tokens"] == 1
    assert server.seen[0].url.host == "litellm"


async def test_json_schema_where_supported() -> None:
    server = Server({("POST", "/v1/chat/completions"): [completion('{"position": "3"}')]})
    async with client("openai", server, model="gpt-x") as openai:
        answer = await openai.chat(
            [ChatMessage(role="system", content="Regeln"), ChatMessage(role="user", content="?")],
            schema=SCHEMA,
            max_output_tokens=2000,
        )

    assert json.loads(answer.content) == {"position": "3"}
    assert (answer.input_tokens, answer.output_tokens) == (90, 12)
    body = server.bodies("/v1/chat/completions")[0]
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "answer", "schema": SCHEMA, "strict": False},
    }
    assert body["max_completion_tokens"] == 2000
    assert "max_tokens" not in body
    assert body["messages"][0] == {"role": "system", "content": "Regeln"}


async def test_json_object_with_the_schema_in_the_instructions() -> None:
    server = Server({("POST", "/chat/completions"): [completion('{"position": "3"}')]})
    async with client("deepseek", server) as deepseek:
        await deepseek.chat(
            [ChatMessage(role="system", content="Regeln"), ChatMessage(role="user", content="?")],
            schema=SCHEMA,
            max_output_tokens=2000,
        )

    body = server.bodies("/chat/completions")[0]
    assert body["model"] == "deepseek-chat"
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == 2000
    system = body["messages"][0]["content"]
    assert system.startswith("Regeln\n\nAnswer with exactly one JSON object")
    assert json.dumps(SCHEMA) in system


async def test_a_refused_format_is_asked_in_a_simpler_way() -> None:
    server = Server(
        {
            ("POST", "/v1/chat/completions"): [
                error(400, "response_format json_schema is not supported"),
                error(400, "response_format is not supported"),
                completion('{"position": "3"}'),
            ]
        }
    )
    async with client("xai", server, model="grok") as xai:
        answer = await xai.chat([ChatMessage(role="user", content="?")], schema=SCHEMA)

    assert answer.content == '{"position": "3"}'
    formats = [b.get("response_format") for b in server.bodies("/v1/chat/completions")]
    assert formats == [
        {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": SCHEMA, "strict": False},
        },
        {"type": "json_object"},
        None,
    ]


async def test_no_credit_is_reported_as_such() -> None:
    deepseek = Server({("POST", "/chat/completions"): [error(402, "Insufficient Balance")]})
    openai = Server(
        {
            ("POST", "/v1/chat/completions"): [
                error(429, "You exceeded your current quota", code="insufficient_quota")
            ]
        }
    )
    async with client("deepseek", deepseek) as first:
        with pytest.raises(IntegrationResponseError) as no_balance:
            await first.chat([ChatMessage(role="user", content="?")])
    async with client("openai", openai, model="gpt-x") as second:
        with pytest.raises(IntegrationResponseError) as no_quota:
            await second.chat([ChatMessage(role="user", content="?")])

    assert "DeepSeek: kein Guthaben (HTTP 402)" in str(no_balance.value)
    assert "platform.deepseek.com" in str(no_balance.value)
    assert "OpenAI: kein Guthaben" in str(no_quota.value)
    assert no_quota.value.status_code == 402


async def test_short_rate_limits_are_waited_out_long_ones_not() -> None:
    sleep = Sleeper()
    server = Server(
        {
            ("POST", "/openai/v1/chat/completions"): [
                error(429, "rate limit", **{"retry-after": "7"}),
                completion("{}"),
            ]
        }
    )
    async with client("groq", server, model="llama", sleep=sleep) as groq:
        answer = await groq.chat([ChatMessage(role="user", content="?")])
    assert answer.content == "{}"
    assert sleep.waits == [8.0]

    long_wait = Server(
        {("POST", "/openai/v1/chat/completions"): [error(429, "", **{"retry-after": "3600"})]}
    )
    async with client("groq", long_wait, model="llama", sleep=sleep) as groq:
        with pytest.raises(IntegrationRateLimitError) as raised:
            await groq.chat([ChatMessage(role="user", content="?")])
    assert "wieder möglich in etwa 60 Minuten" in str(raised.value)
    assert sleep.waits == [8.0]


async def test_openrouter_cost_and_finish_reasons() -> None:
    server = Server(
        {
            ("POST", "/api/v1/chat/completions"): [
                completion('{"a": 1}', cost=0.00042),
                completion('{"a":', finish="length"),
                completion("", finish="content_filter"),
            ]
        }
    )
    async with client("openrouter", server, model="deepseek/deepseek-chat") as router:
        paid = await router.chat([ChatMessage(role="user", content="?")])
        cut = await router.chat([ChatMessage(role="user", content="?")])
        refused = await router.chat([ChatMessage(role="user", content="?")])

    assert paid.cost_usd == pytest.approx(0.00042)
    assert cut.finish == "length"
    assert refused.finish == "refused"


async def test_a_rejected_key_in_chat_is_an_auth_error() -> None:
    server = Server({("POST", "/v1/chat/completions"): [error(403, "forbidden")]})
    async with client("mistral", server, model="m") as mistral:
        with pytest.raises(IntegrationAuthError):
            await mistral.chat([ChatMessage(role="user", content="?")])


async def test_chat_without_a_model_says_so() -> None:
    async with client("groq", Server({})) as groq:
        with pytest.raises(IntegrationResponseError, match="kein Modell gewählt"):
            await groq.chat([ChatMessage(role="user", content="?")])


def test_the_key_is_redacted_in_logs() -> None:
    OpenAiCompatibleClient(PRESETS["deepseek"], api_key=KEY)
    assert KEY not in redact(f"Authorization: Bearer {KEY}")


def test_the_factory_builds_every_preset() -> None:
    for provider in (
        AiProvider.DEEPSEEK,
        AiProvider.MOONSHOT,
        AiProvider.QWEN,
        AiProvider.ZAI,
        AiProvider.OPENROUTER,
        AiProvider.GROQ,
        AiProvider.MISTRAL,
        AiProvider.XAI,
        AiProvider.OPENAI,
    ):
        name = provider.value
        with pytest.raises(NotConfiguredError) as missing:
            build_ai_client(AiSettings(provider=provider))
        assert missing.value.missing == (f"{name}_api_key",)

        built = build_ai_client(
            AiSettings.model_validate(
                {"provider": name, f"{name}_api_key": KEY, f"{name}_model": "m"}
            )
        )
        assert built.name == PRESETS[name].name
        assert built.model == "m"

    with pytest.raises(NotConfiguredError) as no_url:
        build_ai_client(AiSettings(provider=AiProvider.OPENAI_COMPATIBLE))
    assert no_url.value.missing == ("openai_compatible_url",)
    keyless = build_ai_client(
        AiSettings(provider="openai_compatible", openai_compatible_url="http://lmstudio:1234/v1")
    )
    assert keyless.name == "OpenAI-kompatibel"

    assert configured_model(AiSettings(provider=AiProvider.DEEPSEEK)) == "deepseek-chat"
    assert configured_model(AiSettings(provider="groq", groq_model="llama")) == "llama"


def test_fallbacks_are_unique_and_limited() -> None:
    settings = AiSettings(fallback_providers=("deepseek", "none", "deepseek", "groq"))
    assert settings.fallback_providers == (AiProvider.DEEPSEEK, AiProvider.GROQ)

    with pytest.raises(ValueError, match="at most 3"):
        AiSettings(fallback_providers=("deepseek", "groq", "mistral", "openai"))
