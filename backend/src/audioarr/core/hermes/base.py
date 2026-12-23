"""What every tool of the chat agent shares: how it is described, how it fails, how answers
look."""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict


class ToolError(Exception):
    """A tool cannot do what was asked. The message is for the agent to pass on."""


class Args(BaseModel):
    """Arguments of a tool: unknown ones are refused, so a typo does not go unnoticed."""

    model_config = ConfigDict(extra="forbid")


class NoArgs(Args):
    pass


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    title: str
    description: str
    arguments: type[BaseModel]
    read_only: bool
    admin: bool = False
    """Only while decisions through the agent are switched on (``hermes.admin_tools``):
    then the agent does what an admin does in AudioARR (``decisions.py``)."""

    @property
    def input_schema(self) -> dict[str, Any]:
        return self.arguments.model_json_schema()


def iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def compact(data: dict[str, Any]) -> dict[str, Any]:
    """Without the empty fields: an agent reads every token."""
    return {key: value for key, value in data.items() if value is not None and value != []}
