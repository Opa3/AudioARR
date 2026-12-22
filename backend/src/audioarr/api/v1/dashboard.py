"""The shared overview of AudioARR and Filmarr (``docs/gesamtuebersicht.md``). Admins only.

``/dashboard/feed`` is what this app tells the other one: what is stuck, what loads and what is
new, for admins and the API key like every route. It works whether this app shows the page or
not. ``/dashboard`` is the page: this app's feed and Filmarr's, put together.
"""

import asyncio
import logging
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Query
from pydantic import ValidationError

from audioarr.api.deps import AdaptersDep, SessionDep, SettingsStoreDep
from audioarr.core.dashboard.feed import Feed, build_feed
from audioarr.core.dashboard.merge import Dashboard, OtherApp, empty_column, merge
from audioarr.core.settings import AppSettings
from audioarr.db.base import utcnow
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationUnavailableError,
)

logger = logging.getLogger(__name__)

router = APIRouter()

type Language = Literal["de", "en"]
LanguageQuery = Annotated[
    Language, Query(alias="lang", description="Language of the sentences in ``text``.")
]
DaysQuery = Annotated[int, Query(ge=1, le=60, description="How far back ``recent`` reaches.")]

OTHER_TIMEOUT = httpx.Timeout(8.0, connect=3.0)
"""The page does not wait long for the other app: without it, it shows its own part."""
OTHER_DEADLINE = 10.0
"""Seconds for the whole answer, however slowly it trickles in (the timeouts above are per
read)."""
FEED_PATH = "/api/v1/dashboard/feed"


@router.get("/feed")
async def get_feed(
    session: SessionDep,
    store: SettingsStoreDep,
    language: LanguageQuery = "de",
    days: DaysQuery = 7,
) -> Feed:
    """What is stuck, what loads and what is new in this app."""
    return await build_feed(
        session, settings=store.current, now=utcnow(), language=language, days=days
    )


@router.get("")
async def get_dashboard(
    session: SessionDep,
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    language: LanguageQuery = "de",
) -> Dashboard:
    """The page: both apps in three columns. Empty while the page is switched off."""
    settings = store.current
    if not settings.dashboard.enabled:
        return Dashboard(
            enabled=False,
            new_days=settings.dashboard.new_days,
            stuck=empty_column(),
            loading=empty_column(),
            recent=empty_column(),
        )
    own = await build_feed(
        session,
        settings=settings,
        now=utcnow(),
        language=language,
        days=settings.dashboard.new_days,
    )
    other, state = await _other_feed(adapters, settings, language, settings.dashboard.new_days)
    try:
        stuck, loading, recent = merge(own, other, other_url=state.url)
    except Exception:  # whatever the other app sent, the page keeps its own part
        logger.warning("Filmarr's feed could not be put together with the own one", exc_info=True)
        state = OtherApp(
            app="filmarr",
            state="invalid",
            message="Filmarr: die Antwort ließ sich nicht zusammensetzen",
            url=state.url,
        )
        stuck, loading, recent = merge(own, None, other_url=None)
    return Dashboard(
        enabled=True,
        new_days=settings.dashboard.new_days,
        stuck=stuck,
        loading=loading,
        recent=recent,
        other=state,
    )


async def _other_feed(
    adapters: AdaptersDep, settings: AppSettings, language: Language, days: int
) -> tuple[Feed | None, OtherApp]:
    """Filmarr's feed, or why there is none. Never raises: the page works without it."""
    client = adapters.filmarr_or_none(settings.filmarr, timeout=OTHER_TIMEOUT)
    if client is None:
        return None, OtherApp(app="filmarr", state="not_set_up")
    url = client.link("/")
    async with client:
        try:
            async with asyncio.timeout(OTHER_DEADLINE):
                answer = await client.get_json(FEED_PATH, {"lang": language, "days": days})
            feed = Feed.model_validate(answer)
        except IntegrationAuthError as error:
            return None, OtherApp(app="filmarr", state="refused", message=str(error), url=url)
        except IntegrationUnavailableError as error:
            return None, OtherApp(app="filmarr", state="unreachable", message=str(error), url=url)
        except IntegrationError as error:
            state: Literal["outdated", "invalid"] = (
                "outdated" if error.status_code == 404 else "invalid"
            )
            return None, OtherApp(app="filmarr", state=state, message=str(error), url=url)
        except TimeoutError:
            return None, OtherApp(
                app="filmarr",
                state="unreachable",
                message="Filmarr hat nicht rechtzeitig geantwortet",
                url=url,
            )
        except ValidationError:
            return None, OtherApp(
                app="filmarr",
                state="invalid",
                message="Filmarr: die Antwort ist kein Feed",
                url=url,
            )
        except Exception:  # an answer that breaks the reading (encoding, nesting) is not a feed
            logger.warning("Filmarr's answer to the feed could not be read", exc_info=True)
            return None, OtherApp(
                app="filmarr",
                state="invalid",
                message="Filmarr: die Antwort war nicht lesbar",
                url=url,
            )
    if feed.app != "filmarr":
        return None, OtherApp(
            app="filmarr",
            state="invalid",
            message="The address leads to another app than Filmarr",
            url=url,
        )
    return feed, OtherApp(app="filmarr", state="ok", version=feed.version, url=url)
