"""The Claude API of Anthropic (https://platform.claude.com/docs).

Uses the official SDK (``anthropic``), not ``integrations/http.py``: the SDK knows the API
version, retries overloaded answers and turns a JSON schema into the shape the API accepts.
Its errors are translated into the ``IntegrationError`` classes here, so callers see the same
errors as from every other adapter. The SDK speaks HTTP through ``httpx2`` (a maintained fork
of ``httpx``); tests hand in an ``httpx2.MockTransport``.

- ``GET /v1/models`` and ``GET /v1/models/{id}`` check key and model without generating
  anything, so the connection test costs nothing.
- ``POST /v1/messages`` answers in one piece. With a schema the answer is JSON in that shape
  (``output_config.format``). Current models think before they answer; that counts as output.
- A model may decline a request for policy reasons (``stop_reason: refusal``). The request asks
  for the server-side fallback (beta ``server-side-fallback-2026-07-01``), which repeats it on
  another model. Declined is reported as ``finish="refused"``.
"""

import logging
from types import TracebackType
from typing import Any, Self

import anthropic
import httpx2

from audioarr.integrations.ai.base import ChatAnswer, ChatMessage
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.http import USER_AGENT, retry_after_header
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

SYSTEM = "Claude API"
DEFAULT_MODEL = "claude-opus-5-5"
"""Used when no model is chosen. ``claude-sonnet-5-5`` costs half."""
DEFAULT_MAX_TOKENS = 16_000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
TIMEOUT = anthropic.Timeout(300.0, connect=10.0)
"""A long answer with thinking can take minutes."""


class ClaudeClient:
    """Implements ``AiClient`` for the Claude API."""

    name = SYSTEM

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "",
        transport: httpx2.AsyncBaseTransport | None = None,
        max_retries: int = 2,
    ) -> None:
        register_secret(api_key)
        self.model = model or DEFAULT_MODEL
        http_client = (
            httpx2.AsyncClient(transport=transport, timeout=TIMEOUT)
            if transport is not None
            else anthropic.DefaultAsyncHttpxClient(timeout=TIMEOUT)
        )
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key,
            max_retries=max_retries,
            timeout=TIMEOUT,
            http_client=http_client,
            default_headers={"User-Agent": USER_AGENT},
        )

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
        await self._client.close()

    async def test(self) -> ConnectionTestResult:
        try:
            info = await self._client.models.retrieve(self.model)
        except anthropic.NotFoundError:
            try:
                models = await self.list_models()
            except IntegrationError as exc:
                return ConnectionTestResult(ok=False, message=str(exc))
            return ConnectionTestResult(
                ok=False,
                message=f"{SYSTEM}: Schlüssel angenommen, Modell {self.model} nicht gefunden "
                f"({len(models)} Modelle verfügbar). Wähle eins aus der Liste.",
            )
        except anthropic.AnthropicError as exc:
            return ConnectionTestResult(ok=False, message=str(_translate(exc)))
        name = getattr(info, "display_name", None) or info.id
        return ConnectionTestResult(
            ok=True,
            message=f"{SYSTEM}: Schlüssel angenommen, Modell {info.id} ({name}) ist verfügbar",
        )

    async def list_models(self) -> list[str]:
        names: set[str] = set()
        try:
            async for model in self._client.models.list(limit=100):
                names.add(model.id)
        except anthropic.AnthropicError as exc:
            raise _translate(exc) from exc
        return sorted(names)

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatAnswer:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        turns: list[Any] = [
            {"role": m.role, "content": m.content} for m in messages if m.role != "system"
        ]
        if not turns:
            raise IntegrationResponseError(f"{SYSTEM}: nichts zu beantworten")
        extra: dict[str, Any] = {}
        if system:
            extra["system"] = system
        if schema is not None:
            extra["output_config"] = {
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)}
            }
        try:
            response = await self._client.beta.messages.create(
                model=self.model,
                max_tokens=max_output_tokens or DEFAULT_MAX_TOKENS,
                messages=turns,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                **extra,
            )
        except anthropic.AnthropicError as exc:
            raise _translate(exc) from exc

        text = "".join(block.text for block in response.content if block.type == "text")
        usage = response.usage
        input_tokens = (
            usage.input_tokens
            + (usage.cache_creation_input_tokens or 0)
            + (usage.cache_read_input_tokens or 0)
        )
        finish = "done"
        if response.stop_reason == "refusal":
            finish = "refused"
        elif response.stop_reason == "max_tokens":
            finish = "length"
        return ChatAnswer(
            content=text,
            model=response.model or self.model,
            input_tokens=input_tokens,
            output_tokens=usage.output_tokens,
            finish=finish,
        )


def _translate(exc: anthropic.AnthropicError) -> IntegrationError:
    """An SDK error as one of ours. The message names the status, never the key or a URL."""
    if isinstance(exc, anthropic.APITimeoutError):
        return IntegrationUnavailableError(f"{SYSTEM}: keine Antwort (Zeitüberschreitung)")
    if isinstance(exc, anthropic.APIConnectionError):
        return IntegrationUnavailableError(f"{SYSTEM}: nicht erreichbar")
    if not isinstance(exc, anthropic.APIStatusError):
        return IntegrationResponseError(f"{SYSTEM}: {type(exc).__name__}")
    status = exc.status_code
    if status in (401, 403):
        return IntegrationAuthError(
            f"{SYSTEM}: Zugriff verweigert (HTTP {status})", status_code=status
        )
    if status == 429:
        retry_after = retry_after_header(exc.response.headers.get("retry-after"))
        return IntegrationRateLimitError(
            f"{SYSTEM}: Ratenlimit erreicht (HTTP 429)", status_code=status, retry_after=retry_after
        )
    if status == 529 or status >= 500:
        what = "überlastet" if status == 529 else "Serverfehler"
        return IntegrationUnavailableError(f"{SYSTEM}: {what} (HTTP {status})", status_code=status)
    if status == 402:
        return IntegrationResponseError(
            f"{SYSTEM}: Guthaben oder Ausgabenlimit aufgebraucht (HTTP 402)", status_code=status
        )
    detail = _short(_error_message(exc))
    return IntegrationResponseError(
        f"{SYSTEM}: Anfrage abgelehnt (HTTP {status}){': ' + detail if detail else ''}",
        status_code=status,
    )


def _error_message(exc: anthropic.APIStatusError) -> str:
    """The API's own explanation (``{"error": {"message": ...}}``), without the raw body."""
    body = exc.body
    if isinstance(body, dict):
        inner = body.get("error")
        if isinstance(inner, dict) and isinstance(inner.get("message"), str):
            return str(inner["message"])
    return ""


def _short(text: str, limit: int = 200) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
