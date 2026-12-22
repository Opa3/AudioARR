"""Ollama adapter (own server and Ollama Cloud) against simulated answers.

Shapes follow https://docs.ollama.com/api (``/api/tags``, ``/api/chat``, ``/api/balance``).
"""

import json
from collections.abc import Callable

import httpx
import pytest

from audioarr.connections import NotConfiguredError, build_ai_client
from audioarr.core.settings import AiSettings
from audioarr.integrations.ai.base import AiClient, ChatMessage
from audioarr.integrations.ai.ollama import OLLAMA_CLOUD_URL, OllamaClient
from audioarr.integrations.base import IntegrationAuthError
from audioarr.logging import redact

pytestmark = pytest.mark.integration

KEY = "ollama-cloud-key-0123456789abcdef"
TAGS = {
    "models": [
        {"name": "gpt-oss:120b", "model": "gpt-oss:120b", "size": 65000000000},
        {"name": "deepseek-v3.1:671b", "model": "deepseek-v3.1:671b"},
    ]
}
BALANCE = {
    "included": {
        "balance_usd": 72.5,
        "allowance_usd": 100,
        "period": {"from": "2026-11-01T00:00:00Z", "until": "2026-12-01T00:00:00Z"},
    },
    "purchased": {"balance_usd": 0},
}

Handler = Callable[[httpx.Request], httpx.Response]


def server(routes: dict[tuple[str, str], httpx.Response], seen: list[httpx.Request]) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return routes.get((request.method, request.url.path), httpx.Response(404))

    return handle


def cloud(
    routes: dict[tuple[str, str], httpx.Response], seen: list[httpx.Request], model: str = ""
) -> OllamaClient:
    return OllamaClient(
        OLLAMA_CLOUD_URL,
        model=model,
        api_key=KEY,
        cloud=True,
        transport=httpx.MockTransport(server(routes, seen)),
    )


def cloud_routes() -> dict[tuple[str, str], httpx.Response]:
    return {
        ("GET", "/api/tags"): httpx.Response(200, json=TAGS),
        ("GET", "/api/balance"): httpx.Response(200, json=BALANCE),
    }


async def test_cloud_test_checks_the_key_and_names_the_credit() -> None:
    seen: list[httpx.Request] = []
    async with cloud(cloud_routes(), seen, model="gpt-oss:120b") as client:
        assert isinstance(client, AiClient)
        result = await client.test()

    assert result.ok, result
    assert "72.50 von 100.00 USD" in result.message
    assert "2026-12-01" in result.message
    assert "gpt-oss:120b ist verfügbar" in result.message
    assert [request.url.path for request in seen] == ["/api/balance", "/api/tags"]
    assert all(request.headers["Authorization"] == f"Bearer {KEY}" for request in seen)
    assert all(request.url.host == "ollama.com" for request in seen)
    assert KEY not in str(seen[0].url)


async def test_cloud_with_a_wrong_key_fails_without_showing_it() -> None:
    routes = cloud_routes()
    routes[("GET", "/api/balance")] = httpx.Response(401, json={"error": "unauthorized"})
    async with cloud(routes, []) as client:
        result = await client.test()

    assert not result.ok
    assert "401" in result.message
    assert KEY not in result.message


async def test_a_local_model_name_gets_a_hint() -> None:
    async with cloud(cloud_routes(), [], model="gpt-oss:120b-cloud") as client:
        result = await client.test()

    assert not result.ok
    assert "Bei Ollama Cloud heißt es gpt-oss:120b" in result.message


async def test_cloud_without_balance_endpoint_checks_the_key_by_a_tiny_chat() -> None:
    seen: list[httpx.Request] = []
    routes = cloud_routes()
    del routes[("GET", "/api/balance")]
    routes[("POST", "/api/chat")] = httpx.Response(
        200, json={"model": "gpt-oss:120b", "message": {"role": "assistant", "content": "O"}}
    )
    async with cloud(routes, seen, model="gpt-oss:120b") as client:
        result = await client.test()

    assert result.ok, result
    assert "Schlüssel angenommen" in result.message
    chat = next(request for request in seen if request.url.path == "/api/chat")
    assert json.loads(chat.content)["options"] == {"num_predict": 1}


async def test_local_server_with_version_and_latest_tag() -> None:
    seen: list[httpx.Request] = []
    routes = {
        ("GET", "/api/version"): httpx.Response(200, json={"version": "0.13.0"}),
        ("GET", "/api/tags"): httpx.Response(200, json={"models": [{"name": "qwen3:latest"}]}),
    }
    client = OllamaClient(
        "http://ollama:11434", model="qwen3", transport=httpx.MockTransport(server(routes, seen))
    )
    async with client:
        result = await client.test()

    assert result.ok, result
    assert result.version == "0.13.0"
    assert "Authorization" not in seen[0].headers


async def test_models_are_sorted_names() -> None:
    async with cloud(cloud_routes(), []) as client:
        assert await client.list_models() == ["deepseek-v3.1:671b", "gpt-oss:120b"]


async def test_chat_asks_for_json_in_the_given_shape() -> None:
    seen: list[httpx.Request] = []
    routes = {
        ("POST", "/api/chat"): httpx.Response(
            200,
            json={
                "model": "gpt-oss:120b",
                "message": {"role": "assistant", "content": '{"position": "3"}'},
                "done": True,
                "prompt_eval_count": 42,
                "eval_count": 7,
            },
        )
    }
    schema = {"type": "object", "properties": {"position": {"type": "string"}}}
    async with cloud(routes, seen, model="gpt-oss:120b") as client:
        answer = await client.chat(
            [ChatMessage(role="user", content="Welcher Band?")], schema=schema
        )

    assert json.loads(answer.content) == {"position": "3"}
    assert (answer.input_tokens, answer.output_tokens) == (42, 7)
    body = json.loads(seen[0].content)
    assert body["stream"] is False
    assert body["format"] == schema
    assert body["messages"] == [{"role": "user", "content": "Welcher Band?"}]


async def test_a_rejected_chat_raises_an_auth_error() -> None:
    routes = {("POST", "/api/chat"): httpx.Response(403)}
    async with cloud(routes, [], model="gpt-oss:120b") as client:
        with pytest.raises(IntegrationAuthError):
            await client.chat([ChatMessage(role="user", content="Hallo")])


def test_the_key_is_redacted_in_logs() -> None:
    OllamaClient(OLLAMA_CLOUD_URL, api_key=KEY, cloud=True)
    assert KEY not in redact(f"Authorization: Bearer {KEY}")


def test_the_factory_follows_the_provider() -> None:
    with pytest.raises(NotConfiguredError) as missing:
        build_ai_client(AiSettings(provider="ollama_cloud"))
    assert missing.value.missing == ("ollama_cloud_api_key",)

    with pytest.raises(NotConfiguredError) as none:
        build_ai_client(AiSettings())
    assert none.value.missing == ("provider",)

    client = build_ai_client(
        AiSettings(provider="ollama_cloud", ollama_cloud_api_key=KEY, ollama_cloud_model="m")
    )
    assert client.name == "Ollama Cloud"
    assert client.model == "m"
