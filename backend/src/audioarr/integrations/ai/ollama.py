"""Ollama, on an own server or as Ollama Cloud (the subscription at ollama.com).

Both speak the same API (https://docs.ollama.com/api). Ollama Cloud needs an API key from
https://ollama.com/settings/keys, sent as ``Authorization: Bearer``; it is never part of a URL.

- ``GET /api/tags`` lists the models. On ollama.com these are the cloud models, named as the
  direct API expects them (``gpt-oss:120b``, without the ``-cloud`` suffix that a local
  server uses for the same model).
- ``GET /api/balance`` (ollama.com only) returns the remaining credit and checks the key
  without generating anything. Limited to 10 requests per minute.
- ``POST /api/chat`` with ``stream: false`` answers in one piece; ``format`` takes a JSON
  schema.
"""

import logging
from datetime import datetime
from types import TracebackType
from typing import Any, Self

import httpx

from audioarr.integrations.ai.base import ChatAnswer, ChatMessage
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationError,
    IntegrationResponseError,
)
from audioarr.integrations.http import build_client, request_json
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

OLLAMA_CLOUD_URL = "https://ollama.com"
CHAT_TIMEOUT = httpx.Timeout(180.0, connect=10.0)
"""Large cloud models can take a while for a long answer."""


class OllamaClient:
    """Implements ``AiClient`` for one Ollama server or for Ollama Cloud."""

    def __init__(
        self,
        base_url: str,
        *,
        model: str = "",
        api_key: str | None = None,
        cloud: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = "Ollama Cloud" if cloud else "Ollama"
        self.model = model
        self._cloud = cloud
        headers: dict[str, str] = {}
        if api_key:
            register_secret(api_key)
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = build_client(base_url, headers=headers, transport=transport)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def test(self) -> ConnectionTestResult:
        version: str | None = None
        notes: list[str] = []
        try:
            if self._cloud:
                notes.append(await self._balance_note())
            else:
                version = await self._version()
            models = await self.list_models()
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc), version=version)

        if self.model and _find(self.model, models) is None:
            return ConnectionTestResult(
                ok=False,
                message=f"{self.name}: Modell {self.model} nicht gefunden. "
                f"{_suggestion(self.model, models)}",
                version=version,
            )
        if self.model:
            notes.append(f"Modell {self.model} ist verfügbar")
        elif models:
            notes.append(f"{len(models)} Modelle verfügbar, noch keins gewählt")
        else:
            notes.append("keine Modelle verfügbar")
        return ConnectionTestResult(
            ok=True, message=f"{self.name}: {', '.join(notes)}", version=version
        )

    async def list_models(self) -> list[str]:
        payload = await request_json(self._client, "GET", "/api/tags", system=self.name)
        raw = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            raise IntegrationResponseError(f"{self.name}: unerwartete Modellliste")
        names = {
            str(item.get("name") or item.get("model"))
            for item in raw
            if isinstance(item, dict) and (item.get("name") or item.get("model"))
        }
        return sorted(names)

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatAnswer:
        if not self.model:
            raise IntegrationResponseError(f"{self.name}: kein Modell gewählt")
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [message.model_dump() for message in messages],
            "stream": False,
        }
        if schema is not None:
            body["format"] = schema
        if max_output_tokens is not None:
            body["options"] = {"num_predict": max_output_tokens}
        payload = await request_json(
            self._client, "POST", "/api/chat", system=self.name, json=body, timeout=CHAT_TIMEOUT
        )
        message = payload.get("message") if isinstance(payload, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise IntegrationResponseError(f"{self.name}: Antwort ohne Text")
        return ChatAnswer(
            content=content,
            model=str(payload.get("model") or self.model),
            input_tokens=_count(payload.get("prompt_eval_count")),
            output_tokens=_count(payload.get("eval_count")),
            finish="length" if payload.get("done_reason") == "length" else "done",
        )

    async def _version(self) -> str | None:
        payload = await request_json(self._client, "GET", "/api/version", system=self.name)
        version = payload.get("version") if isinstance(payload, dict) else None
        return str(version) if version else None

    async def _balance_note(self) -> str:
        """Checks the key. ``/api/tags`` on ollama.com answers without one, so it cannot."""
        try:
            payload = await request_json(self._client, "GET", "/api/balance", system=self.name)
        except IntegrationResponseError as exc:
            if exc.status_code != 404:
                raise
            return await self._key_note_by_chat()
        if not isinstance(payload, dict):
            raise IntegrationResponseError(f"{self.name}: unerwartete Angabe zum Guthaben")
        included = payload.get("included")
        purchased = payload.get("purchased")
        parts: list[str] = []
        if isinstance(included, dict) and _number(included.get("balance_usd")) is not None:
            text = f"{_number(included.get('balance_usd')):.2f}"
            allowance = _number(included.get("allowance_usd"))
            if allowance is not None:
                text += f" von {allowance:.2f}"
            text += " USD übrig im Abo"
            until = _date(included.get("period"))
            if until:
                text += f" bis {until}"
            parts.append(text)
        if isinstance(purchased, dict) and _number(purchased.get("balance_usd")):
            parts.append(f"{_number(purchased.get('balance_usd')):.2f} USD gekauftes Guthaben")
        return "Schlüssel angenommen" + (f" ({'; '.join(parts)})" if parts else "")

    async def _key_note_by_chat(self) -> str:
        """Without the balance endpoint only a request that needs the key can check it."""
        if not self.model:
            return "Schlüssel noch ungeprüft (Modell wählen und erneut testen)"
        await self.chat([ChatMessage(role="user", content="OK")], max_output_tokens=1)
        return "Schlüssel angenommen"


def _find(model: str, models: list[str]) -> str | None:
    """``llama3`` is ``llama3:latest`` on a local server."""
    for candidate in (model, f"{model}:latest"):
        if candidate in models:
            return candidate
    return None


def _suggestion(model: str, models: list[str]) -> str:
    base = model.removesuffix("-cloud")
    if base != model and base in models:
        return f"Bei Ollama Cloud heißt es {base}."
    return "Wähle eins aus der Liste."


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _date(period: Any) -> str | None:
    if not isinstance(period, dict) or not isinstance(period.get("until"), str):
        return None
    try:
        return datetime.fromisoformat(period["until"].replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None
