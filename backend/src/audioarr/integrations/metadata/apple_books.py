"""Upright covers of e-books from Apple Books, over the public iTunes Search API.

``GET https://itunes.apple.com/search`` needs no account. ``media=ebook`` with ``entity=ebook``
searches the book store of one country; ``term`` takes title, author or both. A hit carries
``trackName`` (title), ``artistName`` (authors in one text) and ``artworkUrl100``, a link whose
last part is the size: ``/100x100bb.jpg``. "bb" fits the picture into that box and keeps its
proportions, so a larger box gives the whole upright cover.

Apple asks for about 20 calls a minute at most and answers with 403 or 429 beyond that. The
service around this adapter (``core/ebooks/covers.py``) stays below and pauses after a refusal.
Only the words of the search are sent, nothing about the person.
"""

import re
from collections.abc import Mapping
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict

from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationResponseError
from audioarr.integrations.http import build_client, request_json

SYSTEM = "Apple Books"
BASE_URL = "https://itunes.apple.com"
STORES = {Language.DE: "DE", Language.EN: "US"}
MAX_HITS = 200
"""The most Apple returns for one search."""
COVER_BOX = "600x600bb"
_SIZE = re.compile(r"/\d+x\d+bb(\.(?:jpe?g|png|webp))$", re.IGNORECASE)
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class StoreEbook(BaseModel):
    """An e-book of the store, as far as a cover needs it."""

    model_config = ConfigDict(frozen=True)

    title: str
    authors: str
    """All authors in one text, as the store writes it."""
    cover_url: str


class EbookStore(Protocol):
    async def search(self, term: str, language: Language, *, limit: int) -> list[StoreEbook]: ...

    async def aclose(self) -> None: ...


def cover_address(url: object) -> str | None:
    """The cover at a useful size, only from Apple's picture servers."""
    if not isinstance(url, str):
        return None
    parts = urlsplit(url)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(".mzstatic.com"):
        return None
    return _SIZE.sub(rf"/{COVER_BOX}\1", url)


def parse_ebooks(payload: object) -> list[StoreEbook]:
    results = payload.get("results") if isinstance(payload, Mapping) else None
    if not isinstance(results, list):
        raise IntegrationResponseError(f"{SYSTEM}: unerwartete Antwort")
    found = []
    for hit in results:
        if not isinstance(hit, Mapping):
            continue
        title, authors = hit.get("trackName"), hit.get("artistName")
        cover = cover_address(hit.get("artworkUrl100"))
        if isinstance(title, str) and isinstance(authors, str) and cover:
            found.append(StoreEbook(title=title, authors=authors, cover_url=cover))
    return found


class AppleBooks:
    """Asks Apple. One per application, closed with ``aclose``."""

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = build_client(BASE_URL, timeout=_TIMEOUT, transport=transport)

    async def search(self, term: str, language: Language, *, limit: int) -> list[StoreEbook]:
        payload = await request_json(
            self._client,
            "GET",
            "/search",
            system=SYSTEM,
            params={
                "term": term,
                "media": "ebook",
                "entity": "ebook",
                "country": STORES[language],
                "limit": min(limit, MAX_HITS),
            },
        )
        return parse_ebooks(payload)

    async def aclose(self) -> None:
        await self._client.aclose()
