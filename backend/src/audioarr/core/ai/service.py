"""Ask the language model, within limits, and log every call (AP-100, AP-105).

Every feature goes through ``AiService.ask``. It

- builds the client for the provider chosen in the settings (through ``client_factory``, which
  ``jobs/ai.py`` makes from ``connections.py``),
- refuses the call when a limit is reached (tokens in 24 hours, estimated cost this month),
- sends the feature's task with the guard rails of ``core/ai/guard.py``,
- asks for JSON in the shape of a Pydantic model and checks the answer against it,
- writes one row to ``ai_calls`` for every call, also failed ones.

Without a configured provider nothing is sent (``AiNotConfiguredError``), and every feature
stays as it is without AI.
"""

import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.ai.guard import BASE_RULES, Data, render
from audioarr.core.ai.pricing import estimate_cost
from audioarr.core.settings import AiProvider, AiSettings, SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import AiCall
from audioarr.integrations.ai.base import AiClient, ChatAnswer, ChatMessage
from audioarr.integrations.ai.claude import DEFAULT_MODEL as CLAUDE_DEFAULT_MODEL
from audioarr.integrations.ai.gemini import DEFAULT_MODEL as GEMINI_DEFAULT_MODEL
from audioarr.integrations.ai.openai_compat import PRESETS
from audioarr.integrations.base import IntegrationError
from audioarr.logging import redact

logger = logging.getLogger(__name__)

STORED_TEXT = 100_000
"""Characters of prompt and answer kept in the log."""
KEEP_CALLS = timedelta(days=90)


class AiError(Exception):
    """The model could not give a usable suggestion. The message is shown in the UI."""


class AiNotConfiguredError(AiError):
    """No provider chosen, or its settings are incomplete (``missing`` names the fields)."""

    def __init__(self, missing: Sequence[str] = ()) -> None:
        self.missing = tuple(missing)
        super().__init__("Es ist kein KI-Anbieter eingerichtet (Einstellungen, KI und Websuche)")


class AiLimitReachedError(AiError):
    """A limit from the settings is reached. Nothing was sent."""


class AiCallError(AiError):
    """The provider failed (not reachable, key rejected, ...)."""


class AiAnswerError(AiError):
    """The model answered, but not usably (wrong shape, cut off, declined)."""


class AiAnswer(BaseModel):
    """Base of what a model is asked to answer.

    Many providers do not hold the model to the schema. What it means is clear when it sends a
    number for a text ("position": 4), null for an empty list or one name instead of a list, so
    such an answer is taken instead of refused.
    """

    model_config = ConfigDict(coerce_numbers_to_str=True)

    @model_validator(mode="before")
    @classmethod
    def _lists(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        answer = dict(data)
        for name, info in cls.model_fields.items():
            if info.default_factory is not list or name not in answer:
                continue
            if answer[name] is None or answer[name] == "":
                answer[name] = []
            elif isinstance(answer[name], str):
                answer[name] = [answer[name]]
        return answer


type ClientFactory = Callable[[AiSettings], AiClient]
"""Builds the client for the chosen provider. Raises ``AiNotConfiguredError`` when the
settings are incomplete."""


@dataclass(frozen=True)
class AiRequest[T: BaseModel]:
    feature: str
    """Short name for the log, e.g. ``release_match``."""
    task: str
    """What the model should do, in English. Goes after the general rules."""
    data: Sequence[Data]
    output: type[T]
    question: str = "Answer the task for the material above."
    actor: str = "system"
    wish_id: int | None = None
    book_id: int | None = None
    series_id: int | None = None


@dataclass(frozen=True)
class AiResult[T: BaseModel]:
    value: T
    call_id: int
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


@dataclass(frozen=True)
class AiUsage:
    provider: AiProvider
    model: str
    tokens_24h: int
    calls_24h: int
    cost_month_usd: float
    max_tokens_per_day: int | None
    max_cost_per_month_usd: float | None
    month_started: datetime


@dataclass
class _Outcome:
    status: str
    model: str
    answer: ChatAnswer | None = None
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def configured_model(settings: AiSettings) -> str:
    match settings.provider:
        case AiProvider.OLLAMA:
            return settings.ollama_model
        case AiProvider.OLLAMA_CLOUD:
            return settings.ollama_cloud_model
        case AiProvider.ANTHROPIC:
            return settings.anthropic_model or CLAUDE_DEFAULT_MODEL
        case AiProvider.GEMINI:
            return settings.gemini_model or GEMINI_DEFAULT_MODEL
        case AiProvider.NONE:
            return ""
        case provider:
            model = str(getattr(settings, f"{provider.value}_model", ""))
            return model or PRESETS[provider.value].default_model


def provider_chain(settings: AiSettings) -> list[AiProvider]:
    """``provider`` first, then the fallbacks, each once."""
    chain = [settings.provider]
    for provider in settings.fallback_providers:
        if provider is not AiProvider.NONE and provider not in chain:
            chain.append(provider)
    return chain


PROVIDER_LABELS: dict[AiProvider, str] = {
    AiProvider.OLLAMA: "Ollama",
    AiProvider.OLLAMA_CLOUD: "Ollama Cloud",
    AiProvider.ANTHROPIC: "Claude API",
    AiProvider.GEMINI: "Google AI Studio",
    AiProvider.DEEPSEEK: "DeepSeek",
    AiProvider.MOONSHOT: "Kimi (Moonshot AI)",
    AiProvider.QWEN: "Qwen (Alibaba Cloud)",
    AiProvider.ZAI: "GLM (Z.ai)",
    AiProvider.OPENROUTER: "OpenRouter",
    AiProvider.GROQ: "Groq",
    AiProvider.MISTRAL: "Mistral AI",
    AiProvider.XAI: "xAI (Grok)",
    AiProvider.OPENAI: "OpenAI",
    AiProvider.OPENAI_COMPATIBLE: "OpenAI-kompatibel",
}


def provider_label(provider: AiProvider) -> str:
    return PROVIDER_LABELS.get(provider, provider.value)


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class AiService:
    """One per application (``app.state.ai``)."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        client_factory: ClientFactory,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._session_factory = session_factory
        self._settings_store = settings_store
        self.client_factory = client_factory
        """Replaceable in tests."""
        self._clock = clock

    @property
    def configured(self) -> bool:
        return self._settings_store.current.ai.provider is not AiProvider.NONE

    async def usage(self) -> AiUsage:
        settings = self._settings_store.current.ai
        now = self._clock()
        async with self._session_factory() as session:
            tokens, calls = await _tokens_since(session, now - timedelta(hours=24))
            cost = await _cost_since(session, month_start(now))
        return AiUsage(
            provider=settings.provider,
            model=configured_model(settings),
            tokens_24h=tokens,
            calls_24h=calls,
            cost_month_usd=cost,
            max_tokens_per_day=settings.max_tokens_per_day,
            max_cost_per_month_usd=settings.max_cost_per_month_usd,
            month_started=month_start(now),
        )

    async def limit_reason(self) -> str | None:
        """Why a call would be refused now (a limit of the settings), ``None`` if it would not."""
        return await self._limit_reason(self._settings_store.current.ai)

    async def ask[T: BaseModel](self, request: AiRequest[T]) -> AiResult[T]:
        settings = self._settings_store.current.ai
        if settings.provider is AiProvider.NONE:
            raise AiNotConfiguredError()

        messages = [
            ChatMessage(role="system", content=f"{BASE_RULES}\n\nTask:\n{request.task}"),
            ChatMessage(
                role="user",
                content=f"{render(request.data)}\n\n{request.question}",
            ),
        ]
        prompt = "\n\n".join(f"[{m.role}]\n{m.content}" for m in messages)

        reason = await self._limit_reason(settings)
        if reason is not None:
            await self._log(
                request,
                settings,
                prompt,
                _Outcome("limit", configured_model(settings), error=reason),
            )
            raise AiLimitReachedError(reason)

        chain = provider_chain(settings)
        failures: list[str] = []
        not_configured: AiNotConfiguredError | None = None
        answer: ChatAnswer | None = None
        for provider in chain:
            single = settings.model_copy(update={"provider": provider, "fallback_providers": ()})
            try:
                client = self.client_factory(single)
            except AiNotConfiguredError as exc:
                not_configured = not_configured or exc
                failures.append(f"{provider_label(provider)}: nicht eingerichtet")
                continue
            model = configured_model(single)
            started = time.monotonic()
            try:
                answer = await client.chat(
                    messages,
                    schema=request.output.model_json_schema(),
                    max_output_tokens=settings.max_output_tokens,
                )
            except IntegrationError as exc:
                outcome = _Outcome("error", model, error=str(exc))
                outcome.extra["duration_ms"] = _elapsed(started)
                await self._log(request, single, prompt, outcome)
                failures.append(str(exc))
                if provider is not chain[-1]:
                    logger.info("AI provider %s failed, trying the next one", provider.value)
                continue
            finally:
                await client.aclose()
            settings = single
            break
        if answer is None:
            if not_configured is not None and all(
                failure.endswith(": nicht eingerichtet") for failure in failures
            ):
                raise not_configured
            if len(failures) == 1:
                raise AiCallError(failures[0])
            raise AiCallError("Kein KI-Anbieter konnte antworten: " + "; ".join(failures))

        duration = _elapsed(started)
        if answer.finish == "refused":
            message = "Das Modell hat die Anfrage abgelehnt"
            await self._log(
                request,
                settings,
                prompt,
                _Outcome("refused", answer.model, answer, message),
                duration_ms=duration,
            )
            raise AiAnswerError(message)
        if answer.finish == "length":
            message = (
                "Die Antwort wurde an der Grenze für Ausgabe-Tokens abgeschnitten "
                "(Einstellungen, KI: Ausgabe-Tokens pro Antwort)"
            )
            await self._log(
                request,
                settings,
                prompt,
                _Outcome("truncated", answer.model, answer, message),
                duration_ms=duration,
            )
            raise AiAnswerError(message)
        try:
            value = request.output.model_validate_json(_json_part(answer.content))
        except ValidationError as exc:
            message = "Die Antwort hatte nicht das verlangte Format"
            detail = f"{message}: {_validation_summary(exc)}"
            await self._log(
                request,
                settings,
                prompt,
                _Outcome("invalid", answer.model, answer, detail),
                duration_ms=duration,
            )
            raise AiAnswerError(message) from exc

        call = await self._log(
            request, settings, prompt, _Outcome("ok", answer.model, answer), duration_ms=duration
        )
        return AiResult(
            value=value,
            call_id=call.id,
            model=answer.model,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cost_usd=call.cost_usd,
        )

    async def purge(self, older_than: timedelta = KEEP_CALLS) -> int:
        async with self._session_factory() as session:
            result = await session.execute(
                delete(AiCall).where(AiCall.created_at < self._clock() - older_than)
            )
            await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    async def _limit_reason(self, settings: AiSettings) -> str | None:
        if settings.max_tokens_per_day is None and settings.max_cost_per_month_usd is None:
            return None
        usage = await self.usage()
        if usage.max_tokens_per_day is not None and usage.tokens_24h >= usage.max_tokens_per_day:
            return (
                f"Grenze erreicht: {usage.tokens_24h:,} von {usage.max_tokens_per_day:,} Tokens "
                "in 24 Stunden verbraucht".replace(",", ".")
            )
        if (
            usage.max_cost_per_month_usd is not None
            and usage.cost_month_usd >= usage.max_cost_per_month_usd
        ):
            return (
                f"Grenze erreicht: geschätzt {usage.cost_month_usd:.2f} von "
                f"{usage.max_cost_per_month_usd:.2f} USD in diesem Monat verbraucht"
            )
        return None

    async def _log(
        self,
        request: AiRequest[Any],
        settings: AiSettings,
        prompt: str,
        outcome: _Outcome,
        *,
        duration_ms: int | None = None,
    ) -> AiCall:
        answer = outcome.answer
        input_tokens = (answer.input_tokens or 0) if answer else 0
        output_tokens = (answer.output_tokens or 0) if answer else 0
        cost = None
        if answer is not None:
            cost = (
                answer.cost_usd
                if answer.cost_usd is not None
                else estimate_cost(settings.provider, outcome.model, input_tokens, output_tokens)
            )
        call = AiCall(
            created_at=self._clock(),
            feature=request.feature,
            actor=request.actor,
            provider=settings.provider.value,
            model=outcome.model[:128],
            status=outcome.status,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
            duration_ms=duration_ms or int(outcome.extra.get("duration_ms", 0)),
            prompt=_stored(prompt),
            response=_stored(answer.content) if answer else "",
            error=_stored(outcome.error) if outcome.error else None,
            wish_id=request.wish_id,
            book_id=request.book_id,
            series_id=request.series_id,
        )
        async with self._session_factory() as session:
            session.add(call)
            await session.commit()
            await session.refresh(call)
        if outcome.status != "ok":
            logger.info(
                "AI call %s (%s) ended with %s: %s",
                call.id,
                request.feature,
                outcome.status,
                outcome.error,
            )
        return call


async def _tokens_since(session: AsyncSession, since: datetime) -> tuple[int, int]:
    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(AiCall.input_tokens + AiCall.output_tokens), 0),
                func.count(AiCall.id),
            ).where(AiCall.created_at >= since, AiCall.status != "limit")
        )
    ).one()
    return int(row[0]), int(row[1])


async def _cost_since(session: AsyncSession, since: datetime) -> float:
    total = await session.scalar(
        select(func.coalesce(func.sum(AiCall.cost_usd), 0.0)).where(AiCall.created_at >= since)
    )
    return round(float(total or 0.0), 6)


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def _json_part(content: str) -> str:
    """The JSON of an answer. Some local models wrap it in a code block or add a sentence."""
    text = content.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    if text.startswith(("{", "[")):
        return text
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text


def _validation_summary(exc: ValidationError) -> str:
    parts = [
        f"{'.'.join(str(p) for p in error['loc']) or '(root)'}: {error['msg']}"
        for error in exc.errors()[:5]
    ]
    return json.dumps(parts, ensure_ascii=False)


def _stored(text: str) -> str:
    text = redact(text)
    return text if len(text) <= STORED_TEXT else text[: STORED_TEXT - 1] + "…"


def _elapsed(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
