"""Where to watch or ask for the films behind a book: Filmarr knows (``docs/verfilmungen.md``).

AudioARR knows the films and series of a book from Wikidata, by their TMDB numbers. Filmarr
(when it is set up, ``docs/filmarr.md``) says per number whether it has the title, whether it
can be watched in Jellyfin and where to ask for it in Seerr: ``GET /api/v1/links/titles``.
This only adds links. Without Filmarr, with a Filmarr that does not know the route or does not
answer, the films come without links and nothing breaks.
"""

import logging
from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from audioarr.integrations.base import IntegrationError
from audioarr.integrations.knowledge.base import Adaptation

logger = logging.getLogger(__name__)

TITLES_PATH = "/api/v1/links/titles"
MAX_TITLES = 20
"""Filmarr answers at most this many numbers at once; a book has at most 12 films."""


class FilmarrLike(Protocol):
    """What this needs of the client of Filmarr (``integrations/filmarr/client.py``)."""

    async def get_json(self, path: str, params: dict[str, list[str]] | None = None) -> object: ...

    def link(self, path: str) -> str: ...


def tmdb_key(item: Adaptation) -> str:
    """How Filmarr is asked for a title: ``movie:438631``, ``tv:1399``."""
    return f"{'movie' if item.kind == 'movie' else 'tv'}:{item.tmdb_id}"


class _Title(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str
    known: bool
    available: bool
    path: str | None = None
    watch_url: str | None = None
    request_url: str | None = None


class _Titles(BaseModel):
    model_config = ConfigDict(extra="ignore")

    titles: list[_Title]


class AdaptationLinks(BaseModel):
    """What Filmarr said about one film or series."""

    known: bool
    """Filmarr has the title (requested, or in Radarr, Sonarr or Jellyfin)."""
    available: bool
    """There is something to watch."""
    watch_url: str | None
    """The title in Jellyfin."""
    request_url: str | None
    """Its page in Seerr, where a person asks for it."""
    filmarr_url: str | None
    """Its page in Filmarr. Only given when the caller may open Filmarr (admins)."""


def _web_address(value: str | None) -> str | None:
    """Only an address a browser opens as a page: it ends up in a link."""
    return value if value and value.startswith(("http://", "https://")) else None


async def filmarr_links(
    client: FilmarrLike, items: Sequence[Adaptation], *, admin: bool
) -> dict[str, AdaptationLinks]:
    """The links of the films, by ``tmdb_key``. Empty if Filmarr cannot say."""
    keys = list(dict.fromkeys(tmdb_key(item) for item in items))[:MAX_TITLES]
    if not keys:
        return {}
    try:
        answer = _Titles.model_validate(await client.get_json(TITLES_PATH, {"tmdb": keys}))
    except (IntegrationError, ValidationError) as error:
        logger.info("No links from Filmarr: %s", error)
        return {}
    found = {}
    for title in answer.titles:
        if title.key not in keys:
            continue
        path = title.path if title.path and title.path.startswith("/") else None
        found[title.key] = AdaptationLinks(
            known=title.known,
            available=title.available,
            watch_url=_web_address(title.watch_url),
            request_url=_web_address(title.request_url),
            filmarr_url=client.link(path) if admin and path else None,
        )
    return found
