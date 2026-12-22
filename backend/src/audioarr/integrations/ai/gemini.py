"""The Gemini API of Google AI Studio (https://ai.google.dev/gemini-api/docs).

A key from https://aistudio.google.com/apikey is enough, also without billing (free tier). It
goes in the header ``x-goog-api-key``, never in a URL.

- ``GET /v1beta/models`` lists the models, ``GET /v1beta/models/{model}`` checks key and model.
  Both generate nothing and cost nothing. They also list models a key may not use: Google
  gives the 2.5 models only to projects that used them before, a new key gets HTTP 404 from
  ``generateContent`` for a model that ``/models`` lists. So the list leaves out models older
  than Gemini 3, and the connection test sends one tiny request (one from the daily quota).
- ``POST /v1beta/models/{model}:generateContent`` answers in one piece. With a schema the answer
  is JSON in that shape (``responseMimeType`` plus ``responseJsonSchema``, a subset of JSON
  Schema; ``_gemini_schema`` keeps only what the API knows).
- Rate limits count per Google project and model, in requests per minute and per day and in
  input tokens per minute. The free tier allows only a few requests per minute. An HTTP 429
  names the limit (``QuotaFailure``) and how long to wait (``RetryInfo``): a limit per minute
  is waited out here (a few times at most), a daily one is reported at once, because it only
  resets at midnight Pacific time. HTTP 402 means the prepaid credit is used up.
- Messages are German, they go straight into the web UI.
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from types import TracebackType
from typing import Any, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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

SYSTEM = "Google AI Studio"
GEMINI_URL = "https://generativelanguage.googleapis.com"
API = "/v1beta"
DEFAULT_MODEL = "gemini-flash-latest"
"""Google's alias for the newest Flash model; it moves on with every release."""
CHAT_TIMEOUT = httpx.Timeout(180.0, connect=10.0)
MAX_RATE_LIMIT_WAITS = 3
"""How often a limit per minute is waited out before the call gives up."""
LONGEST_WAIT = timedelta(seconds=90)
"""A longer ``retryDelay`` is not a limit per minute: report it instead of waiting."""
DEFAULT_WAIT = timedelta(seconds=30)
SERVER_RETRIES = (timedelta(seconds=2), timedelta(seconds=8))
"""Waits before repeating an overloaded answer (HTTP 500/503), which Flash gives at peaks."""
PROBE: dict[str, Any] = {
    "contents": [{"role": "user", "parts": [{"text": "OK"}]}],
    "generationConfig": {"maxOutputTokens": 16},
}
"""The tiny request of the connection test: may this key use the model at all?"""

# Gemini 1 and 2: retired, or (2.5) only for projects that used them before. A new key gets
# HTTP 404 from generateContent although /models lists them, so they are not offered.
_OLD_GENERATION = re.compile(r"^gemini-[12][.-]")
# Models that generateContent lists but that answer with audio, images or embeddings.
_NOT_FOR_TEXT = re.compile(
    r"embedding|tts|image|audio|live|robotics|computer-use|imagen|veo|lyria|transcri|translate|"
    r"deep-research|antigravity|aqa",
    re.IGNORECASE,
)
_SCHEMA_KEYS = frozenset(
    {
        "$id",
        "$defs",
        "$ref",
        "$anchor",
        "type",
        "format",
        "title",
        "description",
        "enum",
        "items",
        "prefixItems",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "anyOf",
        "oneOf",
        "properties",
        "additionalProperties",
        "required",
    }
)
"""What ``responseJsonSchema`` supports (structured output docs). The rest is dropped."""
_REFUSED = frozenset(
    {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY"}
)

type Sleep = Callable[[float], Awaitable[None]]


class GeminiClient:
    """Implements ``AiClient`` for the Gemini API of Google AI Studio."""

    name = SYSTEM

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        register_secret(api_key)
        self.model = _bare(model) or DEFAULT_MODEL
        self._sleep = sleep
        self._clock = clock
        self._client = build_client(
            GEMINI_URL, headers={"x-goog-api-key": api_key}, transport=transport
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
        await self._client.aclose()

    async def test(self) -> ConnectionTestResult:
        """Key and model via ``/models/{model}``, then one tiny request.

        Only the request shows whether the key may use the model: ``/models`` also answers
        for models Google keeps for older projects (HTTP 404 on ``generateContent``).
        """
        try:
            info = await self._json("GET", f"{API}/models/{self.model}")
        except IntegrationError as exc:
            if exc.status_code != 404:
                return ConnectionTestResult(ok=False, message=str(exc))
            try:
                models = await self.list_models()
            except IntegrationError as inner:
                return ConnectionTestResult(ok=False, message=str(inner))
            return ConnectionTestResult(
                ok=False,
                message=f"{SYSTEM}: API-Key angenommen, aber das Modell {self.model} gibt es "
                f"nicht ({len(models)} Modelle verfügbar). Wähle eins aus der Liste.",
            )
        name = info.get("displayName") if isinstance(info, dict) else None
        label = f"{self.model} ({name})" if name else self.model
        try:
            await self._json("POST", self._generate_url, json=PROBE, timeout=CHAT_TIMEOUT)
        except IntegrationRateLimitError as exc:
            reason = str(exc).removeprefix(f"{SYSTEM}: ")
            return ConnectionTestResult(
                ok=True,
                message=f"{SYSTEM}: API-Key angenommen, Modell {label} ist verfügbar. "
                f"Die Probeanfrage stieß an ein Limit: {reason}",
            )
        except IntegrationError as exc:
            if exc.status_code == 404:
                return ConnectionTestResult(ok=False, message=str(self._not_for_this_key()))
            return ConnectionTestResult(ok=False, message=str(exc))
        return ConnectionTestResult(
            ok=True,
            message=f"{SYSTEM}: API-Key angenommen, Modell {label} antwortet",
        )

    async def list_models(self) -> list[str]:
        names: set[str] = set()
        token: str | None = None
        for _ in range(10):
            params: dict[str, Any] = {"pageSize": 1000}
            if token:
                params["pageToken"] = token
            payload = await self._json("GET", f"{API}/models", params=params)
            raw = payload.get("models") if isinstance(payload, dict) else None
            if not isinstance(raw, list):
                raise IntegrationResponseError(f"{SYSTEM}: unerwartete Modellliste")
            for item in raw:
                if not isinstance(item, dict):
                    continue
                name = _bare(str(item.get("name") or ""))
                methods = item.get("supportedGenerationMethods") or []
                if (
                    name.startswith("gemini")
                    and "generateContent" in methods
                    and not _NOT_FOR_TEXT.search(name)
                    and not _OLD_GENERATION.match(name)
                ):
                    names.add(name)
            token = payload.get("nextPageToken") or None
            if not token:
                break
        return sorted(names)

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatAnswer:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
            if m.role != "system"
        ]
        if not contents:
            raise IntegrationResponseError(f"{SYSTEM}: nichts zu beantworten")
        config: dict[str, Any] = {}
        if schema is not None:
            config["responseMimeType"] = "application/json"
            config["responseJsonSchema"] = _gemini_schema(schema)
        if max_output_tokens is not None:
            config["maxOutputTokens"] = max_output_tokens
        body: dict[str, Any] = {"contents": contents}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if config:
            body["generationConfig"] = config

        payload = await self._generate(body)
        return _answer(payload, self.model)

    @property
    def _generate_url(self) -> str:
        return f"{API}/models/{self.model}:generateContent"

    async def _generate(self, body: dict[str, Any]) -> Any:
        """``generateContent``, waiting out limits per minute and short overloads."""
        waits = 0
        server_retries = iter(SERVER_RETRIES)
        while True:
            try:
                return await self._json("POST", self._generate_url, json=body, timeout=CHAT_TIMEOUT)
            except _MinuteLimit as exc:
                waits += 1
                if waits > MAX_RATE_LIMIT_WAITS:
                    raise IntegrationRateLimitError(
                        f"{SYSTEM}: Ratenlimit pro Minute erreicht (HTTP 429), auch nach "
                        f"{MAX_RATE_LIMIT_WAITS}-mal Warten. In der kostenlosen Stufe sind nur "
                        "wenige Anfragen pro Minute erlaubt; versuch es in einer Minute wieder.",
                        status_code=429,
                        retry_after=exc.wait,
                    ) from None
                logger.info(
                    "%s: limit per minute reached, waiting %ss (%s of %s)",
                    SYSTEM,
                    int(exc.wait.total_seconds()),
                    waits,
                    MAX_RATE_LIMIT_WAITS,
                )
                await self._sleep(exc.wait.total_seconds())
            except IntegrationUnavailableError as exc:
                wait = next(server_retries, None)
                if exc.status_code not in (500, 503) or wait is None:
                    raise
                logger.info("%s: HTTP %s, trying again in %ss", SYSTEM, exc.status_code, wait)
                await self._sleep(wait.total_seconds())
            except IntegrationResponseError as exc:
                if exc.status_code != 404:
                    raise
                raise await self._not_found() from None

    async def _not_found(self) -> IntegrationError:
        """``generateContent`` said 404: is the model unknown, or listed but closed to this key?"""
        try:
            await self._json("GET", f"{API}/models/{self.model}")
        except IntegrationError as exc:
            if exc.status_code != 404:
                return exc
            return IntegrationResponseError(
                f"{SYSTEM}: Das Modell {self.model} gibt es nicht (HTTP 404). Modell-Feld leer "
                f"lassen (dann {DEFAULT_MODEL}) oder eins aus der Liste wählen.",
                status_code=404,
            )
        return self._not_for_this_key()

    def _not_for_this_key(self) -> IntegrationResponseError:
        return IntegrationResponseError(
            f"{SYSTEM}: Das Modell {self.model} ist für diesen API-Key nicht freigeschaltet "
            "(HTTP 404). Google gibt ältere Modelle wie Gemini 2.5 nur noch Projekten frei, die "
            "sie früher schon genutzt haben, auch wenn sie in der Modellliste stehen. "
            f"Modell-Feld leer lassen (dann {DEFAULT_MODEL}) oder ein Gemini-3-Modell wählen.",
            status_code=404,
        )

    async def _json(self, method: str, url: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            raise IntegrationUnavailableError(
                f"{SYSTEM}: keine Antwort (Zeitüberschreitung)"
            ) from exc
        except httpx.TransportError as exc:
            raise IntegrationUnavailableError(f"{SYSTEM}: nicht erreichbar") from exc
        if response.status_code >= 400:
            raise self._error(response)
        try:
            return response.json()
        except ValueError as exc:
            raise IntegrationResponseError(f"{SYSTEM}: Antwort ist kein gültiges JSON") from exc

    def _error(self, response: httpx.Response) -> IntegrationError:
        """The answer as one of our errors. Names the status and Google's reason, never the key."""
        status = response.status_code
        error = _error_body(response)
        reason = _reason(error)
        detail = _short(str(error.get("message") or ""))
        if status == 429:
            return self._rate_limit(response, error)
        if status == 402:
            return IntegrationResponseError(
                f"{SYSTEM}: Guthaben aufgebraucht (HTTP 402). Das Prepaid-Guthaben des "
                "Abrechnungskontos ist leer; in AI Studio aufladen oder automatisch aufladen "
                "lassen.",
                status_code=status,
            )
        if reason == "API_KEY_INVALID" or (status == 400 and "API key not valid" in detail):
            return IntegrationAuthError(
                f"{SYSTEM}: API-Key ungültig (HTTP {status}). Neuen Key unter "
                "aistudio.google.com/apikey anlegen.",
                status_code=status,
            )
        if status in (401, 403):
            return IntegrationAuthError(
                f"{SYSTEM}: Zugriff verweigert (HTTP {status})" + (f": {detail}" if detail else ""),
                status_code=status,
            )
        if status == 404:
            return IntegrationResponseError(
                f"{SYSTEM}: Modell {self.model} nicht gefunden (HTTP 404)"
                + (f": {detail}" if detail else ""),
                status_code=status,
            )
        if error.get("status") == "FAILED_PRECONDITION":
            return IntegrationResponseError(
                f"{SYSTEM}: Die kostenlose Stufe ist hier nicht verfügbar, in AI Studio muss die "
                f"Abrechnung eingerichtet werden (HTTP {status})",
                status_code=status,
            )
        if status >= 500:
            what = "überlastet" if status == 503 else "Serverfehler"
            return IntegrationUnavailableError(
                f"{SYSTEM}: {what} (HTTP {status})", status_code=status
            )
        return IntegrationResponseError(
            f"{SYSTEM}: Anfrage abgelehnt (HTTP {status})" + (f": {detail}" if detail else ""),
            status_code=status,
        )

    def _rate_limit(self, response: httpx.Response, error: dict[str, Any]) -> IntegrationError:
        violations = _violations(error)
        quota_ids = " ".join(str(v.get("quotaId") or "") for v in violations)
        message = str(error.get("message") or "")
        model = self.model
        if any(str(v.get("quotaValue")) == "0" for v in violations) or re.search(
            r"limit:\s*0\b", message
        ):
            return IntegrationRateLimitError(
                f"{SYSTEM}: Das Modell {model} ist in der kostenlosen Stufe nicht enthalten "
                "(Kontingent 0). Wähle ein Flash-Modell oder richte in AI Studio die Abrechnung "
                "ein.",
                status_code=429,
            )
        if "PerDay" in quota_ids:
            reset = _pacific_midnight(self._clock())
            return IntegrationRateLimitError(
                f"{SYSTEM}: Tageskontingent für {model} aufgebraucht (HTTP 429). Es gilt wieder "
                "ab Mitternacht pazifischer Zeit (in Deutschland meist 9 Uhr). Bis dahin hilft "
                "ein anderes Modell, etwa ein Flash-Lite-Modell, das ein eigenes Kontingent hat.",
                status_code=429,
                retry_after=reset - self._clock(),
            )
        wait = _retry_delay(error) or retry_after_header(response.headers.get("retry-after"))
        if wait is not None and wait > LONGEST_WAIT:
            return IntegrationRateLimitError(
                f"{SYSTEM}: Ratenlimit erreicht (HTTP 429), wieder möglich in etwa "
                f"{_minutes(wait)} Minuten.",
                status_code=429,
                retry_after=wait,
            )
        return _MinuteLimit(wait or DEFAULT_WAIT)


class _MinuteLimit(IntegrationRateLimitError):
    """A limit per minute (or one without a name): worth waiting for inside ``_generate``."""

    def __init__(self, wait: timedelta) -> None:
        super().__init__(
            f"{SYSTEM}: Ratenlimit pro Minute erreicht (HTTP 429), wieder möglich in "
            f"{int(wait.total_seconds())} Sekunden.",
            status_code=429,
            retry_after=wait,
        )
        self.wait = wait + timedelta(seconds=1)


def _answer(payload: Any, model: str) -> ChatAnswer:
    if not isinstance(payload, dict):
        raise IntegrationResponseError(f"{SYSTEM}: unerwartete Antwort")
    usage = _dict(payload.get("usageMetadata"))
    input_tokens = _count(usage.get("promptTokenCount"))
    output = [_count(usage.get("candidatesTokenCount")), _count(usage.get("thoughtsTokenCount"))]
    output_tokens = (
        sum(n for n in output if n is not None) if any(n is not None for n in output) else None
    )
    used = str(payload.get("modelVersion") or model)

    feedback = payload.get("promptFeedback")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            return ChatAnswer(
                content="",
                model=used,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                finish="refused",
            )
        raise IntegrationResponseError(f"{SYSTEM}: Antwort ohne Text")
    candidate = _dict(candidates[0])
    parts = _dict(candidate.get("content")).get("parts")
    if not isinstance(parts, list):
        parts = []
    text = "".join(
        str(part["text"])
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str) and not part.get("thought")
    )
    reason = str(candidate.get("finishReason") or "STOP")
    finish = "done"
    if reason == "MAX_TOKENS":
        finish = "length"
    elif reason in _REFUSED:
        finish = "refused"
    elif not text:
        raise IntegrationResponseError(f"{SYSTEM}: Antwort ohne Text ({reason})")
    return ChatAnswer(
        content=text,
        model=used,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        finish=finish,
    )


def _gemini_schema(node: Any) -> Any:
    """The JSON schema of a Pydantic model in the subset ``responseJsonSchema`` accepts.

    Unknown keywords (``default`` and the like) are dropped, ``const`` becomes a one-value
    ``enum``. Names under ``properties`` and ``$defs`` are kept as they are.
    """
    if isinstance(node, list):
        return [_gemini_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    result: dict[str, Any] = {}
    for key, value in node.items():
        if key in ("properties", "$defs") and isinstance(value, dict):
            result[key] = {name: _gemini_schema(sub) for name, sub in value.items()}
        elif key == "const":
            result.setdefault("enum", [value])
        elif key in _SCHEMA_KEYS:
            result[key] = _gemini_schema(value)
    return result


def _error_body(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    if isinstance(payload, list) and payload:
        payload = payload[0]
    error = payload.get("error") if isinstance(payload, dict) else None
    return error if isinstance(error, dict) else {}


def _details(error: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    details = error.get("details")
    if not isinstance(details, list):
        return []
    return [
        item
        for item in details
        if isinstance(item, dict) and str(item.get("@type", "")).endswith(f"google.rpc.{kind}")
    ]


def _reason(error: dict[str, Any]) -> str:
    for item in _details(error, "ErrorInfo"):
        if item.get("reason"):
            return str(item["reason"])
    return ""


def _violations(error: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for item in _details(error, "QuotaFailure"):
        violations = item.get("violations")
        if isinstance(violations, list):
            found.extend(v for v in violations if isinstance(v, dict))
    return found


def _retry_delay(error: dict[str, Any]) -> timedelta | None:
    """``RetryInfo.retryDelay`` (``"43s"`` or ``"43.5s"``)."""
    for item in _details(error, "RetryInfo"):
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)s\s*", str(item.get("retryDelay") or ""))
        if match:
            return timedelta(seconds=float(match.group(1)))
    return None


def _pacific_midnight(now: datetime) -> datetime:
    """When daily quotas reset: the next midnight in Pacific time."""
    try:
        zone: tzinfo = ZoneInfo("America/Los_Angeles")
    except ZoneInfoNotFoundError:
        zone = timezone(timedelta(hours=-8))
    local = now.astimezone(zone)
    midnight = datetime(local.year, local.month, local.day, tzinfo=zone) + timedelta(days=1)
    return midnight.astimezone(UTC)


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _bare(model: str) -> str:
    """``models/gemini-x`` and ``gemini-x`` are the same model."""
    return model.strip().removeprefix("models/")


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _minutes(delay: timedelta) -> int:
    return max(1, -(-int(delay.total_seconds()) // 60))


def _short(text: str, limit: int = 200) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
