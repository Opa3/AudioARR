"""Providers with an OpenAI-compatible API: DeepSeek, Kimi, Qwen, GLM, OpenRouter, Groq, ...

They all speak ``POST {base}/chat/completions`` and ``GET {base}/models`` with the key as
``Authorization: Bearer``; the presets below only differ in address, how they take a fixed
answer format and where a key comes from. ``openai_compatible`` is the same with an own
address (LiteLLM, vLLM, LM Studio, Together, Fireworks, ...).

- Answer format: ``response_format`` with ``json_schema`` where the provider supports it,
  otherwise ``json_object`` with the schema in the instructions. A provider that refuses the
  format (HTTP 400) is asked once more in the next simpler way, ending with the schema in the
  instructions only. ``core/ai/service.py`` checks the answer against the schema either way.
- Rate limits (HTTP 429) with a short ``Retry-After`` are waited out twice at most. OpenAI's
  ``insufficient_quota`` is a 429 too, but means no credit, like HTTP 402 elsewhere.
- The connection test generates nothing where it can: it lists the models (and shows the
  credit for DeepSeek, Kimi and OpenRouter). Only an address without a model list is checked
  with a request of one output token.
- OpenRouter reports the cost of each answer (``usage.cost``, in USD); it goes into the log
  and the monthly cost limit. The others have no price here.
- Messages are German, they go straight into the web UI.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from types import TracebackType
from typing import Any, Literal, Self

import httpx

from audioarr.integrations.ai.base import ChatAnswer, ChatMessage
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.http import build_client, retry_after_header
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

CHAT_TIMEOUT = httpx.Timeout(180.0, connect=10.0)
"""Thinking models (DeepSeek Reasoner, Kimi Thinking) can take minutes for a long answer."""
MAX_RATE_LIMIT_WAITS = 2
LONGEST_WAIT = timedelta(seconds=60)
DEFAULT_WAIT = timedelta(seconds=20)
SERVER_RETRIES = (timedelta(seconds=2), timedelta(seconds=8))

type Format = Literal["json_schema", "json_object", "prompt"]
type Sleep = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class Preset:
    name: str
    url: str
    """Base address, ``/chat/completions`` and ``/models`` follow it."""
    key_page: str
    """Where to get a key, for the help text and messages."""
    json_schema: bool = False
    """Takes ``response_format: json_schema``. Otherwise ``json_object`` is asked for."""
    max_tokens_field: str = "max_tokens"
    default_model: str = ""
    balance: Literal["", "deepseek", "moonshot", "openrouter"] = ""
    headers: tuple[tuple[str, str], ...] = ()


PRESETS: dict[str, Preset] = {
    "deepseek": Preset(
        "DeepSeek",
        "https://api.deepseek.com",
        "platform.deepseek.com/api_keys",
        default_model="deepseek-chat",
        balance="deepseek",
    ),
    "moonshot": Preset(
        "Kimi (Moonshot AI)",
        "https://api.moonshot.ai/v1",
        "platform.moonshot.ai/console/api-keys",
        balance="moonshot",
    ),
    "qwen": Preset(
        "Qwen (Alibaba Cloud)",
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "modelstudio.console.alibabacloud.com (API Key)",
    ),
    "zai": Preset("GLM (Z.ai)", "https://api.z.ai/api/paas/v4", "z.ai/manage-apikey/apikey-list"),
    "openrouter": Preset(
        "OpenRouter",
        "https://openrouter.ai/api/v1",
        "openrouter.ai/settings/keys",
        json_schema=True,
        balance="openrouter",
        headers=(("X-Title", "AudioARR"),),
    ),
    "groq": Preset("Groq", "https://api.groq.com/openai/v1", "console.groq.com/keys"),
    "mistral": Preset(
        "Mistral AI", "https://api.mistral.ai/v1", "console.mistral.ai/api-keys", json_schema=True
    ),
    "xai": Preset("xAI (Grok)", "https://api.x.ai/v1", "console.x.ai", json_schema=True),
    "openai": Preset(
        "OpenAI",
        "https://api.openai.com/v1",
        "platform.openai.com/api-keys",
        json_schema=True,
        max_tokens_field="max_completion_tokens",
    ),
    "openai_compatible": Preset("OpenAI-kompatibel", "", "der Dienst selbst", json_schema=True),
}


class OpenAiCompatibleClient:
    """Implements ``AiClient`` for one OpenAI-compatible provider."""

    def __init__(
        self,
        preset: Preset,
        *,
        api_key: str | None,
        model: str = "",
        url: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.preset = preset
        self.name = preset.name
        self.model = model.strip() or preset.default_model
        self._sleep = sleep
        headers = dict(preset.headers)
        if api_key:
            register_secret(api_key)
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = build_client(url or preset.url, headers=headers, transport=transport)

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
        notes: list[str] = []
        try:
            credit = await self._credit()
            if credit:
                notes.append(credit)
            try:
                models = await self.list_models()
            except IntegrationResponseError as exc:
                if exc.status_code != 404:
                    raise
                models = []
            if self.model and models and self.model not in models:
                return ConnectionTestResult(
                    ok=False,
                    message=f"{self.name}: Modell {self.model} nicht gefunden "
                    f"({len(models)} Modelle verfügbar). Wähle eins aus der Liste.",
                )
            if self.model and not models:
                await self.chat([ChatMessage(role="user", content="OK")], max_output_tokens=1)
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        if self.model:
            notes.append(f"Modell {self.model} ist verfügbar")
        elif models:
            notes.append(f"{len(models)} Modelle verfügbar, noch keins gewählt")
        else:
            notes.append("erreichbar, aber noch kein Modell gewählt")
        return ConnectionTestResult(ok=True, message=f"{self.name}: {', '.join(notes)}")

    async def list_models(self) -> list[str]:
        payload = await self._json("GET", "/models")
        raw = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            raise IntegrationResponseError(f"{self.name}: unerwartete Modellliste")
        return sorted(
            {str(item["id"]) for item in raw if isinstance(item, dict) and item.get("id")}
        )

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatAnswer:
        if not self.model:
            raise IntegrationResponseError(f"{self.name}: kein Modell gewählt")
        formats: list[Format | None] = [None]
        if schema is not None:
            formats = ["json_schema", "json_object", "prompt"]
            if not self.preset.json_schema:
                formats.remove("json_schema")
        for index, answer_format in enumerate(formats):
            body = self._body(messages, schema, answer_format, max_output_tokens)
            try:
                payload = await self._post_chat(body)
            except IntegrationResponseError as exc:
                if exc.status_code != 400 or index == len(formats) - 1:
                    raise
                logger.info(
                    "%s refused response_format %s (%s), trying a simpler one",
                    self.name,
                    answer_format,
                    exc,
                )
                continue
            return self._answer(payload)
        raise AssertionError("unreachable")  # pragma: no cover

    def _body(
        self,
        messages: list[ChatMessage],
        schema: dict[str, Any] | None,
        answer_format: Format | None,
        max_output_tokens: int | None,
    ) -> dict[str, Any]:
        turns = [message.model_dump() for message in messages]
        if schema is not None and answer_format in ("json_object", "prompt"):
            # json_object needs the word JSON in the prompt (OpenAI, DeepSeek); the schema
            # tells the model the shape it would otherwise not know.
            instruction = (
                "Answer with exactly one JSON object and nothing else. It must follow this "
                f"JSON schema:\n{json.dumps(schema, ensure_ascii=False)}"
            )
            if turns and turns[0]["role"] == "system":
                turns[0] = {**turns[0], "content": f"{turns[0]['content']}\n\n{instruction}"}
            else:
                turns.insert(0, {"role": "system", "content": instruction})
        body: dict[str, Any] = {"model": self.model, "messages": turns, "stream": False}
        if answer_format == "json_schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": schema, "strict": False},
            }
        elif answer_format == "json_object":
            body["response_format"] = {"type": "json_object"}
        if max_output_tokens is not None:
            body[self.preset.max_tokens_field] = max_output_tokens
        return body

    async def _post_chat(self, body: dict[str, Any]) -> Any:
        waits = 0
        server_retries = iter(SERVER_RETRIES)
        while True:
            try:
                return await self._json(
                    "POST", "/chat/completions", json=body, timeout=CHAT_TIMEOUT
                )
            except _ShortLimit as exc:
                waits += 1
                if waits > MAX_RATE_LIMIT_WAITS:
                    raise IntegrationRateLimitError(
                        f"{self.name}: Ratenlimit erreicht (HTTP 429), auch nach "
                        f"{MAX_RATE_LIMIT_WAITS}-mal Warten",
                        status_code=429,
                        retry_after=exc.wait,
                    ) from None
                logger.info("%s: rate limit, waiting %ss", self.name, exc.wait.total_seconds())
                await self._sleep(exc.wait.total_seconds())
            except IntegrationUnavailableError as exc:
                wait = next(server_retries, None)
                if exc.status_code not in (500, 502, 503) or wait is None:
                    raise
                await self._sleep(wait.total_seconds())

    def _answer(self, payload: Any) -> ChatAnswer:
        if not isinstance(payload, dict):
            raise IntegrationResponseError(f"{self.name}: unerwartete Antwort")
        choices = payload.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, dict):
            raise IntegrationResponseError(f"{self.name}: Antwort ohne Text")
        message = _dict(choice.get("message"))
        content = _text(message.get("content"))
        usage = _dict(payload.get("usage"))
        reason = str(choice.get("finish_reason") or "stop")
        finish: Literal["done", "length", "refused"] = "done"
        if reason == "length":
            finish = "length"
        elif reason == "content_filter" or message.get("refusal"):
            finish = "refused"
        elif not content:
            raise IntegrationResponseError(f"{self.name}: Antwort ohne Text ({reason})")
        return ChatAnswer(
            content=content,
            model=str(payload.get("model") or self.model),
            input_tokens=_count(usage.get("prompt_tokens")),
            output_tokens=_count(usage.get("completion_tokens")),
            finish=finish,
            cost_usd=_number(usage.get("cost")),
        )

    async def _credit(self) -> str:
        """The credit left, where the provider tells it. Also checks the key."""
        kind = self.preset.balance
        try:
            if kind == "deepseek":
                payload = await self._json("GET", "/user/balance")
                infos = payload.get("balance_infos") if isinstance(payload, dict) else None
                parts = [
                    f"{info.get('total_balance')} {info.get('currency')}"
                    for info in infos or []
                    if isinstance(info, dict) and info.get("total_balance") is not None
                ]
                return f"Guthaben {', '.join(parts)}" if parts else ""
            if kind == "moonshot":
                payload = await self._json("GET", "/users/me/balance")
                data = payload.get("data") if isinstance(payload, dict) else None
                left = _number(data.get("available_balance")) if isinstance(data, dict) else None
                return f"Guthaben {left:.2f}" if left is not None else ""
            if kind == "openrouter":
                payload = await self._json("GET", "/key")
                data = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(data, dict):
                    return ""
                left = _number(data.get("limit_remaining"))
                used = _number(data.get("usage"))
                if left is not None:
                    return f"noch {left:.2f} USD Limit auf dem Key"
                return f"{used:.2f} USD verbraucht" if used is not None else ""
        except IntegrationAuthError:
            raise
        except IntegrationError as exc:
            logger.info("%s: credit not readable: %s", self.name, exc)
        return ""

    async def _json(self, method: str, url: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            raise IntegrationUnavailableError(
                f"{self.name}: keine Antwort (Zeitüberschreitung)"
            ) from exc
        except httpx.TransportError as exc:
            raise IntegrationUnavailableError(f"{self.name}: nicht erreichbar") from exc
        if response.status_code >= 400:
            raise self._error(response)
        try:
            return response.json()
        except ValueError as exc:
            raise IntegrationResponseError(f"{self.name}: Antwort ist kein gültiges JSON") from exc

    def _error(self, response: httpx.Response) -> IntegrationError:
        status = response.status_code
        error = _error_body(response)
        detail = _short(str(error.get("message") or ""))
        code = str(error.get("code") or error.get("type") or "")
        if status == 402 or code == "insufficient_quota":
            return IntegrationResponseError(
                f"{self.name}: kein Guthaben (HTTP {status}). Konto beim Anbieter aufladen "
                f"({self.preset.key_page.split('/')[0]}).",
                status_code=402,
            )
        if status in (401, 403):
            return IntegrationAuthError(
                f"{self.name}: API-Key ungültig oder ohne Zugriff (HTTP {status})",
                status_code=status,
            )
        if status == 429:
            wait = retry_after_header(response.headers.get("retry-after"))
            if wait is not None and wait > LONGEST_WAIT:
                return IntegrationRateLimitError(
                    f"{self.name}: Ratenlimit erreicht (HTTP 429), wieder möglich in etwa "
                    f"{max(1, round(wait.total_seconds() / 60))} Minuten",
                    status_code=429,
                    retry_after=wait,
                )
            return _ShortLimit(self.name, wait or DEFAULT_WAIT)
        if status == 404:
            return IntegrationResponseError(
                f"{self.name}: nicht gefunden (HTTP 404), Adresse oder Modell prüfen",
                status_code=status,
            )
        if status >= 500:
            return IntegrationUnavailableError(
                f"{self.name}: Serverfehler (HTTP {status})", status_code=status
            )
        return IntegrationResponseError(
            f"{self.name}: Anfrage abgelehnt (HTTP {status})" + (f": {detail}" if detail else ""),
            status_code=status,
        )


class _ShortLimit(IntegrationRateLimitError):
    def __init__(self, name: str, wait: timedelta) -> None:
        super().__init__(
            f"{name}: Ratenlimit erreicht (HTTP 429), wieder möglich in "
            f"{int(wait.total_seconds())} Sekunden",
            status_code=429,
            retry_after=wait,
        )
        self.wait = wait + timedelta(seconds=1)


def _error_body(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    error = payload.get("error")
    if isinstance(error, dict):
        return error
    if isinstance(error, str):
        return {"message": error}
    return {"message": payload.get("message") or payload.get("detail") or ""}


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(content: Any) -> str:
    """``content`` is a string, or a list of parts at some providers."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(part.get("text"))
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    return ""


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _short(text: str, limit: int = 200) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
