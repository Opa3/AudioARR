"""Settings that are entered once for both apps (``docs/einstellungen-teilen.md``). Admins only.

Two directions of the same thing:

- ``GET /companion/settings/{group}`` is what this app hands out to Filmarr: its access data for
  the language model, the notification channels or the download services, in plain text. Only
  for the API key (a browser never gets them) and only while the switch ``share_settings`` of the
  section ``filmarr`` is on.
- ``GET`` and ``POST /companion/transfer/{group}`` are what the page does: ask Filmarr for them,
  show how they compare with this app's, and take over what the person chose.

And one more thing for the suggestions of the other app (``docs/vorschlaege-gemeinsam.md``):

- ``GET /companion/taste`` is what this app hands out to Filmarr: the books one person heard or
  requested, by their login. Only for the API key, too. What Filmarr does with it is the switch
  of Filmarr.
"""

import asyncio
import logging
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Body, HTTPException, Query, status
from pydantic import BaseModel, ValidationError

from audioarr import __version__
from audioarr.api.deps import (
    AdaptersDep,
    CurrentUserDep,
    ListeningDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.core.abs_accounts import abs_user_id_for
from audioarr.core.auth import AuthMethod
from audioarr.core.companion import (
    Group,
    Offer,
    Row,
    Shared,
    TransferResult,
    apply,
    compare,
    offer,
    offer_taste,
)
from audioarr.core.companion.taste import MAX_ITEMS, known_login
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationUnavailableError,
)
from audioarr.integrations.library.base import ListeningProgress

logger = logging.getLogger(__name__)

router = APIRouter()

OTHER_TIMEOUT = httpx.Timeout(8.0, connect=3.0)
OTHER_DEADLINE = 10.0


@router.get("/settings/{group}")
async def shared_settings(group: Group, user: CurrentUserDep, store: SettingsStoreDep) -> Shared:
    """What this app hands out to Filmarr for ``group``, secrets in plain text."""
    if user.method is not AuthMethod.API_KEY:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only Filmarr's request with the API key may read this"
        )
    settings = store.current
    if not settings.filmarr.share_settings:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Sharing settings is switched off in this app"
        )
    logger.info("Settings handed out to the sister app: %s", group)
    return Shared(app="audioarr", version=__version__, group=group, sections=offer(settings, group))


@router.get("/taste")
async def taste(
    user: CurrentUserDep,
    session: SessionDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    listening: ListeningDep,
    login: Annotated[str, Query(min_length=1, max_length=255)],
    limit: Annotated[int, Query(ge=1, le=MAX_ITEMS)] = 40,
) -> Offer:
    """The books the person with this ``login`` heard or requested, the latest first. A login
    nobody has gives ``person: "unknown"`` and no titles."""
    if user.method is not AuthMethod.API_KEY:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only Filmarr's request with the API key may read this"
        )
    heard: list[ListeningProgress] = []
    own = await known_login(session, login)
    abs_user_id = await abs_user_id_for(session, own) if own is not None else None
    if abs_user_id is not None:
        heard = await listening.of(
            abs_user_id, lambda: adapters.library_accounts(store.current.audiobookshelf)
        )
    person, items = await offer_taste(session, login=login, heard=heard, limit=limit)
    return Offer(app="audioarr", version=__version__, person=person, items=items)


class Preview(BaseModel):
    state: Literal["ok", "off", "not_set_up", "unreachable", "refused", "outdated", "invalid"]
    """``off``: Filmarr's switch for sharing is off. ``refused``: its key is wrong.
    ``outdated``: its version does not know this yet."""
    message: str | None = None
    """What went wrong, in English, from the connection."""
    version: str | None = None
    rows: list[Row] = []


class TransferChoice(BaseModel):
    overwrite: bool = False
    """Also replace values that are different here. Off: only fields that are empty here."""


class Transferred(BaseModel):
    result: TransferResult
    preview: Preview


@router.get("/transfer/{group}")
async def preview_transfer(group: Group, adapters: AdaptersDep, store: SettingsStoreDep) -> Preview:
    """How Filmarr's values for ``group`` compare with this app's. Never raises: the page
    shows why there is nothing."""
    preview, _ = await _fetch(group, adapters, store)
    return preview


@router.post("/transfer/{group}")
async def transfer(
    group: Group,
    adapters: AdaptersDep,
    store: SettingsStoreDep,
    choice: Annotated[TransferChoice | None, Body()] = None,
) -> Transferred:
    """Take over Filmarr's values for ``group``: the fields that are empty here, and with
    ``overwrite`` the different ones too."""
    preview, offered = await _fetch(group, adapters, store)
    if preview.state != "ok" or offered is None:
        raise HTTPException(status.HTTP_409_CONFLICT, preview.message or preview.state)
    result = await apply(store, group, offered, overwrite=choice.overwrite if choice else False)
    after, _ = await _fetch(group, adapters, store)
    return Transferred(result=result, preview=after)


async def _fetch(
    group: Group, adapters: AdaptersDep, store: SettingsStoreDep
) -> tuple[Preview, dict[str, dict[str, object]] | None]:
    settings = store.current
    client = adapters.filmarr_or_none(settings.filmarr, timeout=OTHER_TIMEOUT)
    if client is None:
        return Preview(state="not_set_up"), None
    async with client:
        try:
            async with asyncio.timeout(OTHER_DEADLINE):
                answer = await client.shared_settings(group)
            shared = Shared.model_validate(answer)
        except IntegrationAuthError as error:
            return Preview(state="refused", message=str(error)), None
        except IntegrationUnavailableError as error:
            return Preview(state="unreachable", message=str(error)), None
        except IntegrationError as error:
            if error.status_code == status.HTTP_409_CONFLICT:
                return Preview(state="off", message=str(error)), None
            kind: Literal["outdated", "invalid"] = (
                "outdated" if error.status_code == status.HTTP_404_NOT_FOUND else "invalid"
            )
            return Preview(state=kind, message=str(error)), None
        except TimeoutError:
            return Preview(
                state="unreachable", message="Filmarr hat nicht rechtzeitig geantwortet"
            ), None
        except ValidationError:
            return Preview(state="invalid", message="Filmarr: unerwartete Antwort"), None
        except Exception:  # an answer that breaks the reading is not what Filmarr sends
            logger.warning("Filmarr's answer for the settings could not be read", exc_info=True)
            return Preview(state="invalid", message="Filmarr: die Antwort war nicht lesbar"), None
    if shared.app != "filmarr" or shared.group != group:
        return Preview(
            state="invalid", message="The address leads to another app than Filmarr"
        ), None
    rows = compare(settings, group, shared.sections)
    return Preview(state="ok", version=shared.version, rows=rows), shared.sections
