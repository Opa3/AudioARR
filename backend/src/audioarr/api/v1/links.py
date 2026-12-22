"""What Filmarr asks of AudioARR to link to it (``docs/verfilmungen.md``).

Filmarr knows from Wikidata which book a film is based on and asks here which audiobook that
is, to show a link to it. It reads with AudioARR's API key like every other client, so the
route is admin only (no ``@for_users``).
"""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from audioarr.api.deps import MetadataDep, SessionDep, SettingsStoreDep
from audioarr.api.v1.catalog import _hits
from audioarr.core.audiobook_links import find_audiobook
from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationError

router = APIRouter()


class LinkedAudiobook(BaseModel):
    asin: str
    title: str
    authors: list[str]
    narrators: list[str]
    language: Language | None
    path: str
    """Where the book is in the request app, ``/app/books/B0...``. The caller puts the address
    of AudioARR in front."""
    owned: bool
    """The book is in the library."""
    requested: bool
    """There is an open wish for the book."""


class AudiobookLookup(BaseModel):
    state: Literal["found", "none"]
    audiobook: LinkedAudiobook | None


@router.get("/audiobook", responses={status.HTTP_502_BAD_GATEWAY: {"description": "provider"}})
async def audiobook_of_a_book(
    session: SessionDep,
    metadata: MetadataDep,
    store: SettingsStoreDep,
    title: Annotated[list[str], Query(min_length=1, max_length=4)],
    author: Annotated[list[str], Query(min_length=1, max_length=6)],
) -> AudiobookLookup:
    """The audiobook of the book called ``title`` (more than once: its titles in several
    languages) by ``author`` (more than once: all its authors), in the catalogue of Audible.
    The language set as preferred decides between productions in several languages. ``none``
    if there is no production whose title and author both fit."""
    try:
        edition = await find_audiobook(
            metadata, title, author, preferred=store.current.general.default_language
        )
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    if edition is None:
        return AudiobookLookup(state="none", audiobook=None)
    (hit,) = await _hits(session, [edition], store.current, viewer=None)
    return AudiobookLookup(
        state="found",
        audiobook=LinkedAudiobook(
            asin=hit.asin,
            title=hit.title,
            authors=hit.authors,
            narrators=hit.narrators,
            language=hit.language,
            path=f"/app/books/{hit.asin}",
            owned=hit.owned,
            requested=hit.wish is not None,
        ),
    )
