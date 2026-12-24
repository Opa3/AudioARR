"""The connection to a chat agent (Hermes Agent), as the settings page needs it.

The switches themselves are the settings section ``hermes`` (``api/v1/settings.py``). Here is
what does not fit there: the token the agent shows at ``/mcp``, which is created here and
shown once, and the list of tools the agent gets.
"""

from fastapi import APIRouter, status
from pydantic import BaseModel

from audioarr.api.deps import SettingsStoreDep
from audioarr.api.mcp import PATH
from audioarr.core.hermes import TOOLS, login_of
from audioarr.core.hermes.access import create_token, delete_token, token_set
from audioarr.core.hermes.base import Switch

router = APIRouter()


class ToolView(BaseModel):
    name: str
    title: str
    description: str
    read_only: bool
    destructive: bool
    """Takes something away that was there."""
    switch: Switch | None
    """What has to be on for it: ``decisions`` (``hermes.admin_tools``), ``deletions``
    (``hermes.deletions``) or ``ebooks`` (``ebooks.enabled``). ``null``: always there."""


class HermesStatus(BaseModel):
    mcp_path: str
    """Where the agent connects, below the address of AudioARR."""
    token_set: bool
    login: str
    """The login requests of the agent count for, while it does not tell people apart."""
    tools: list[ToolView]


class TokenCreated(BaseModel):
    token: str
    """Shown only in this answer. AudioARR keeps a hash only."""


@router.get("")
async def hermes_status(store: SettingsStoreDep) -> HermesStatus:
    return HermesStatus(
        mcp_path=PATH,
        token_set=token_set(store),
        login=login_of(store.current.hermes),
        tools=[
            ToolView(
                name=spec.name,
                title=spec.title,
                description=spec.description,
                read_only=spec.read_only,
                destructive=spec.destructive,
                switch=spec.switch,
            )
            for spec in TOOLS
        ],
    )


@router.post("/token", status_code=status.HTTP_201_CREATED)
async def create_hermes_token(store: SettingsStoreDep) -> TokenCreated:
    """Create a new token for the agent. The old one stops working at once."""
    return TokenCreated(token=await create_token(store))


@router.delete("/token", status_code=status.HTTP_204_NO_CONTENT)
async def delete_hermes_token(store: SettingsStoreDep) -> None:
    await delete_token(store)
