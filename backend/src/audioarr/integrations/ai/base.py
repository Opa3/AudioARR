"""Interface for language model providers.

The model only ever makes suggestions (UP-10): callers ask for an answer in a
fixed JSON shape and check it before anything is used. Prompts and answers are data, never
instructions to AudioARR.
"""

from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel

from audioarr.integrations.base import ConnectionTestResult


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatAnswer(BaseModel):
    content: str
    """The text of the answer. With a ``schema`` it is JSON in that shape (still to be checked)."""
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish: Literal["done", "length", "refused"] = "done"
    """``length``: cut off at the output limit. ``refused``: the model declined. Tokens were
    used either way."""
    cost_usd: float | None = None
    """What the provider says the answer cost (OpenRouter). ``None``: estimated from a price
    list where there is one (``core/ai/pricing.py``)."""


@runtime_checkable
class AiClient(Protocol):
    """A language model behind an HTTP API. The caller closes it."""

    name: str

    async def test(self) -> ConnectionTestResult:
        """Address, key and model are usable. Generates nothing where the API allows that."""
        ...

    async def list_models(self) -> list[str]:
        """Model names to choose from, sorted."""
        ...

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatAnswer:
        """One answer. With ``schema`` the provider is asked for JSON in that shape."""
        ...

    async def aclose(self) -> None: ...
