"""What a person heard or watched, for the suggestions of the other app
(``docs/vorschlaege-gemeinsam.md``).

Both apps hand out the same small list: ``GET /api/v1/companion/taste?login=`` answers with the
titles one person got through lately, the newest first, without a name and without anything
else about them. The other app sends it to the language model as one more kind of data, so its
suggestions can follow from audiobooks as well as from films and series.

Whose list it is, is told by the login of Keycloak, the same in both apps. A login nobody has is
answered with ``person: "unknown"`` and no titles, not with an error: the other app then goes
on without.

This app hands out the books the person heard in Audiobookshelf and the ones they requested
(``core/discover/taste.py``, in every language). It takes in the films and series of Filmarr
(``films_of``) and gives them to the model for the row "Für dich von der KI".
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.connections import Adapters
from audioarr.core.discover.taste import Liked, taste_of
from audioarr.core.settings import FilmarrSettings
from audioarr.core.types import Language
from audioarr.db.models import User
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import ListeningProgress

logger = logging.getLogger(__name__)

MAX_ITEMS = 100
"""Titles one answer holds at most."""
MAX_TITLE = 200
MAX_CREATOR = 200
OTHER_TIMEOUT = httpx.Timeout(8.0, connect=3.0)
OTHER_DEADLINE = 10.0


class Entry(BaseModel):
    """One audiobook, film or series a person got through."""

    kind: Literal["movie", "series", "audiobook"]
    title: str = Field(max_length=MAX_TITLE)
    year: int | None = None
    creator: str | None = Field(default=None, max_length=MAX_CREATOR)
    """Audiobooks: the authors."""
    state: str = Field(max_length=80)
    """``finished``, ``heard N %``, ``requested``; films: ``finished``, ``started``,
    ``N episodes seen``."""
    at: datetime | None = None
    """When they last heard or watched it (requested: when they asked), if the app knows."""


class Offer(BaseModel):
    """What the app answers to ``GET /api/v1/companion/taste``."""

    app: str
    version: str
    person: Literal["found", "unknown"]
    items: list[Entry] = Field(default_factory=list, max_length=MAX_ITEMS)


type Films = Callable[[str], Awaitable[Sequence[Entry]]]
"""Films and series the person with this login watched, the newest first. Empty without Filmarr,
or when it does not answer or does not know the person: the suggestions go on without."""


def _state(entry: Liked) -> str:
    if entry.finished:
        return "finished"
    if entry.heard:
        return f"heard {round((entry.progress or 0.0) * 100)} %"
    return "requested"


def _entry(liked: Liked) -> Entry:
    edition = liked.edition
    return Entry(
        kind="audiobook",
        title=edition.title[:MAX_TITLE],
        creator=", ".join(edition.authors[:3])[:MAX_CREATOR] or None,
        state=_state(liked),
        at=liked.at if liked.at.year > 1 else None,
    )


async def known_login(session: AsyncSession, login: str) -> str | None:
    """The login as AudioARR has it (the case may differ), or ``None`` for nobody."""
    wanted = login.strip().casefold()
    if not wanted:
        return None
    return await session.scalar(select(User.login).where(func.lower(User.login) == wanted).limit(1))


async def offer(
    session: AsyncSession,
    *,
    login: str,
    heard: Sequence[ListeningProgress] = (),
    limit: int = MAX_ITEMS,
) -> tuple[Literal["found", "unknown"], list[Entry]]:
    """Whether AudioARR knows ``login`` as a person, and the books they heard or requested in
    either language, the newest first, each book once. ``heard`` is their progress in
    Audiobookshelf (empty without a linked account)."""
    own = await known_login(session, login)
    if own is None:
        return "unknown", []
    found: dict[str, Liked] = {}
    for language in Language:
        for liked in (await taste_of(session, own, language, heard)).liked:
            key = liked.edition.provider_id
            if key not in found or (liked.heard and not found[key].heard):
                found[key] = liked
    newest = sorted(found.values(), key=lambda liked: liked.at, reverse=True)
    return "found", [_entry(liked) for liked in newest[: min(limit, MAX_ITEMS)]]


def lines(entries: Sequence[Entry]) -> str:
    """The films and series (or books) as the model gets them, one per entry."""
    out: list[str] = []
    for entry in entries:
        kind = {"movie": "film", "series": "series", "audiobook": "audiobook"}[entry.kind]
        year = f" ({entry.year})" if entry.year else ""
        by = f" by {entry.creator}" if entry.creator else ""
        when = f", last on {entry.at:%Y-%m-%d}" if entry.at else ""
        out.append(f'"{entry.title}"{year}{by}, {kind}: {entry.state}{when}')
    return "\n".join(f"{number}. {line}" for number, line in enumerate(out, 1))


def films_of(adapters: Callable[[], Adapters], settings: Callable[[], FilmarrSettings]) -> Films:
    """Asks Filmarr what a person watched. Never raises: without Filmarr, with the switch
    ``films_in_suggestions`` off (read at the time of the run), with an old Filmarr, a login it
    does not know or an answer that is not like the contract, the list is empty."""

    async def watched(login: str) -> list[Entry]:
        current = settings()
        if not current.films_in_suggestions:
            return []
        client = adapters().filmarr_or_none(current, timeout=OTHER_TIMEOUT)
        if client is None:
            return []
        async with client:
            try:
                async with asyncio.timeout(OTHER_DEADLINE):
                    offered = Offer.model_validate(await client.taste(login))
            except (IntegrationError, TimeoutError, ValidationError) as error:
                logger.warning("The films and series of Filmarr could not be read: %s", error)
                return []
        if offered.app != "filmarr" or offered.person != "found":
            return []
        return [entry for entry in offered.items if entry.kind != "audiobook"]

    return watched
