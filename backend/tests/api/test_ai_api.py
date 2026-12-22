"""AI usage and the log of calls (``/api/v1/ai``)."""

import httpx
from fastapi import FastAPI

from audioarr.core.ai import AiRequest, AiService, Data
from audioarr.core.settings import AiSettings
from audioarr.integrations.ai.base import AiClient

from ..core.test_ai_service import Verdict
from ..fakes import FakeAiClient


async def test_usage_without_a_provider(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/ai/usage")

    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    assert body["provider"] == "none"
    assert body["tokens_24h"] == 0
    assert body["max_tokens_per_day"] == 500_000
    assert body["max_cost_per_month_usd"] == 10.0


async def test_calls_are_listed_with_their_prompt(client: httpx.AsyncClient, app: FastAPI) -> None:
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    ai: AiService = app.state.ai
    fake = FakeAiClient.json({"title": "A", "sure": True})

    def build(_settings: AiSettings) -> AiClient:
        return fake

    ai.client_factory = build
    result = await ai.ask(
        AiRequest(feature="test", task="Check.", data=[Data("book", "Dune")], output=Verdict)
    )

    usage = (await client.get("/api/v1/ai/usage")).json()
    listed = (await client.get("/api/v1/ai/calls")).json()
    detail = (await client.get(f"/api/v1/ai/calls/{result.call_id}")).json()

    assert usage["configured"] is True
    assert usage["model"] == "claude-opus-5-5"
    assert usage["tokens_24h"] == 1200
    assert usage["cost_month_usd"] > 0
    assert [call["id"] for call in listed] == [result.call_id]
    assert "prompt" not in listed[0]
    assert listed[0]["status"] == "ok"
    assert "Dune" in detail["prompt"]
    assert (await client.get("/api/v1/ai/calls?feature=other")).json() == []
    assert (await client.get("/api/v1/ai/calls/999")).status_code == 404
