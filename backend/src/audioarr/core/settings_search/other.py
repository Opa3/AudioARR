"""The settings of Filmarr, for the search of this app's settings.

Only read while the person switched it on (Einstellungen → Verbindungen) and the connection to
Filmarr is set up. Never raises: the search works without the other app, and says why it has
nothing from there.
"""

import asyncio
import logging
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError

from audioarr.core.settings import AppSettings
from audioarr.core.settings_search.index import Language, SearchEntry, SettingsIndex
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationUnavailableError,
)
from audioarr.integrations.filmarr.client import FilmarrClient

logger = logging.getLogger(__name__)

INDEX_PATH = "/api/v1/settings-search/index"
TIMEOUT = httpx.Timeout(8.0, connect=3.0)
"""The search does not wait long for the other app: without it, it shows its own part."""
DEADLINE = 10.0
"""Seconds for the whole answer, however slowly it trickles in (the timeouts above are per
read)."""

type State = Literal["off", "ok", "not_set_up", "unreachable", "refused", "outdated", "invalid"]


class OtherEntry(SearchEntry):
    href: str
    """Where a click leads: the full address in the other app."""


class OtherSettings(BaseModel):
    """What the page of the settings gets about the other app."""

    enabled: bool
    """Whether the person switched the search in the other app on."""
    app: Literal["filmarr"] = "filmarr"
    name: str = "Filmarr"
    state: State
    """``off``: not switched on, the other app was not asked. ``refused``: the key is wrong.
    ``outdated``: it answers, but its version does not know this search yet. ``invalid``: it
    answers with something that is no index."""
    message: str | None = None
    """What went wrong, in English, from the connection."""
    version: str | None = None
    url: str | None = None
    """Its start page, for a link."""
    entries: list[OtherEntry] = []


def _without_entries(
    state: State, *, message: str | None = None, url: str | None = None
) -> OtherSettings:
    return OtherSettings(enabled=True, state=state, message=message, url=url, entries=[])


async def read_other(
    client: FilmarrClient | None, settings: AppSettings, language: Language
) -> OtherSettings:
    """The index of Filmarr's settings, or why there is none."""
    if not settings.settings_search.other_app:
        return OtherSettings(enabled=False, state="off")
    if client is None:
        return _without_entries("not_set_up")
    url = client.link("/")
    async with client:
        try:
            async with asyncio.timeout(DEADLINE):
                answer = await client.get_json(INDEX_PATH, {"lang": language})
            index = SettingsIndex.model_validate(answer)
        except IntegrationAuthError as error:
            return _without_entries("refused", message=str(error), url=url)
        except IntegrationUnavailableError as error:
            return _without_entries("unreachable", message=str(error), url=url)
        except IntegrationError as error:
            state: State = "outdated" if error.status_code == 404 else "invalid"
            return _without_entries(state, message=str(error), url=url)
        except TimeoutError:
            return _without_entries(
                "unreachable", message="Filmarr hat nicht rechtzeitig geantwortet", url=url
            )
        except ValidationError:
            return _without_entries(
                "invalid", message="Filmarr: die Antwort ist kein Index", url=url
            )
        except Exception:  # an answer that breaks the reading (encoding, nesting) is no index
            logger.warning(
                "Filmarr's answer to the settings index could not be read", exc_info=True
            )
            return _without_entries(
                "invalid", message="Filmarr: die Antwort war nicht lesbar", url=url
            )
    if index.app != "filmarr":
        return _without_entries(
            "invalid", message="The address leads to another app than Filmarr", url=url
        )
    base = url.rstrip("/")
    return OtherSettings(
        enabled=True,
        state="ok",
        version=index.version,
        url=url,
        entries=[
            OtherEntry(**entry.model_dump(), href=f"{base}{entry.path}") for entry in index.entries
        ],
    )
