"""What every tool of the chat agent shares: how it is described, how it fails, how answers
look."""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class ToolError(Exception):
    """A tool cannot do what was asked. The message is for the agent to pass on."""


class Args(BaseModel):
    """Arguments of a tool: unknown ones are refused, so a typo does not go unnoticed."""

    model_config = ConfigDict(extra="forbid")


class NoArgs(Args):
    pass


type Switch = Literal["decisions", "deletions", "ebooks"]
"""What a tool may stand behind (``HermesTools.available``): ``decisions`` is
``hermes.admin_tools``, ``deletions`` is ``hermes.deletions``, ``ebooks`` is ``ebooks.enabled``."""

ADMIN_SWITCHES: frozenset[Switch] = frozenset({"decisions", "deletions"})
"""With these the agent does what an admin does in AudioARR: only for its admins."""


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    title: str
    description: str
    arguments: type[BaseModel]
    read_only: bool
    destructive: bool = False
    """Takes something away that was there: the client of the agent may ask before each call."""
    switch: Switch | None = None
    """Only served while this is switched on; ``None``: always."""

    @property
    def admin(self) -> bool:
        """Only for the operator and for people who are admins for the agent (``caller.py``)."""
        return self.switch in ADMIN_SWITCHES

    @property
    def input_schema(self) -> dict[str, Any]:
        return self.arguments.model_json_schema()


def iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def compact(data: dict[str, Any]) -> dict[str, Any]:
    """Without the empty fields: an agent reads every token."""
    return {key: value for key, value in data.items() if value is not None and value != []}
