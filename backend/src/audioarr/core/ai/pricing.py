"""Estimated cost of a call, for the monthly cost limit and the log.

Prices in US dollars per million tokens (input, output), as published for the Claude API on
2026-11-03. They change rarely; an unknown Claude model is counted at the highest price listed,
so the limit errs on the safe side. Ollama on an own server costs nothing per call, Ollama Cloud
is a subscription without a price per token (``None``). Google AI Studio is free or paid per
token depending on the project's billing, which the API does not tell (``None``).
"""

from audioarr.core.settings.schema import AiProvider

PRICES_PER_MILLION: dict[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-fable-5-1": (10.0, 50.0),
    "claude-fable-5": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-4-7": (5.0, 25.0),
    "claude-opus-4-6": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.0, 5.0),
}
UNKNOWN_CLAUDE_PRICE = max(PRICES_PER_MILLION.values())


def claude_price(model: str) -> tuple[float, float]:
    """The price of a model id, also of a dated snapshot (``claude-opus-5-5-20261101``)."""
    best: str | None = None
    for name in PRICES_PER_MILLION:
        if (model == name or model.startswith(f"{name}-")) and (
            best is None or len(name) > len(best)
        ):
            best = name
    return PRICES_PER_MILLION[best] if best else UNKNOWN_CLAUDE_PRICE


def estimate_cost(
    provider: AiProvider, model: str, input_tokens: int, output_tokens: int
) -> float | None:
    if provider is AiProvider.OLLAMA:
        return 0.0
    if provider is AiProvider.ANTHROPIC:
        price_in, price_out = claude_price(model)
        return round((input_tokens * price_in + output_tokens * price_out) / 1_000_000, 6)
    return None
