"""The cover for an import (AP-036): a large image from a few sources, best first.

The import itself never goes online; ``jobs/importing.py`` asks here before it plans.

1. **Audible in full resolution.** Audible's image links carry a size ("..._SL1024_.jpg").
   Without it, Amazon returns the original, usually 2400 pixels square or more.
2. **Audible at the catalog's size** (1024 pixels), if the original cannot be fetched.
3. **iTunes through Audiobookshelf** (its search with the provider ``itunes``), only if
   Audible gave no good cover: the first hit whose title and author fit the book. Apple's links
   carry a size as well ("600x600bb"); asked for at 3000 pixels, else as given.

An image with at least ``GOOD_COVER_PIXELS`` on its short side ends the search. Otherwise the
largest image found is taken. The download's own cover is weighed later, in the import plan
(``core/importer/planner.py``).
"""

import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from audioarr.core.importer.files import image_type
from audioarr.core.importer.images import image_size
from audioarr.core.releases.scoring import name_fits_book
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import LibrarySearchHit

logger = logging.getLogger(__name__)

GOOD_COVER_PIXELS = 1000
"""Large enough for every screen Audiobookshelf shows a cover on: no further source is asked."""

ITUNES = "itunes"
"""Audiobookshelf's name of the iTunes provider."""

_AMAZON_HOSTS = frozenset(
    {"m.media-amazon.com", "images-na.ssl-images-amazon.com", "images-eu.ssl-images-amazon.com"}
)
_AMAZON_SIZE = re.compile(r"\._[^./]+_(\.(?:jpe?g|png))$", re.IGNORECASE)
_APPLE_SIZE = re.compile(r"/\d+x\d+bb(\.(?:jpe?g|png|webp))$", re.IGNORECASE)

type CoverFetcher = Callable[[str], Awaitable[bytes | None]]
type BookSearch = Callable[[str, str | None], Awaitable[list[LibrarySearchHit]]]
"""``(title, author)`` to hits of Audiobookshelf's iTunes search."""


@dataclass(frozen=True)
class FoundCover:
    data: bytes
    source: str
    """Where it comes from, for the import's step log: "Audible", "iTunes"."""
    width: int | None = None
    height: int | None = None

    @property
    def pixels(self) -> int | None:
        """The short side, ``None`` if the image does not say."""
        if self.width is None or self.height is None:
            return None
        return min(self.width, self.height)

    @property
    def good(self) -> bool:
        # An image that does not say its size is taken as it is rather than asking further.
        return self.pixels is None or self.pixels >= GOOD_COVER_PIXELS


def audible_urls(url: str) -> list[str]:
    """The original image first, then the link as the catalog has it."""
    parts = urlsplit(url)
    if parts.hostname not in _AMAZON_HOSTS:
        return [url]
    original = _AMAZON_SIZE.sub(r"\1", url)
    return [original, url] if original != url else [url]


def apple_urls(url: str) -> list[str]:
    """Apple's image at 3000 pixels first, then as given."""
    larger = _APPLE_SIZE.sub(r"/3000x3000bb\1", url)
    return [larger, url] if larger != url else [url]


async def find_cover(
    *,
    title: str,
    authors: Sequence[str],
    cover_url: str | None,
    fetch: CoverFetcher,
    search: BookSearch | None = None,
) -> FoundCover | None:
    """The best cover from the sources in the module description, or ``None``.

    ``search`` is left out without Audiobookshelf. Every failure only means one source less.
    """
    best: FoundCover | None = None

    async def attempt(urls: list[str], source: str) -> FoundCover | None:
        nonlocal best
        for url in urls:
            data = await fetch(url)
            if not data or image_type(data[:16]) is None:
                continue
            size = image_size(data)
            found = FoundCover(data, source, *(size or (None, None)))
            if best is None or (found.pixels or 0) > (best.pixels or 0):
                best = found
            return found
        return None

    if cover_url:
        found = await attempt(audible_urls(cover_url), "Audible")
        if found is not None and found.good:
            return found
    if search is not None and title:
        hit = await _itunes_hit(search, title, authors)
        if hit is not None and hit.cover:
            await attempt(apple_urls(hit.cover), "iTunes")
    return best


async def _itunes_hit(
    search: BookSearch, title: str, authors: Sequence[str]
) -> LibrarySearchHit | None:
    try:
        hits = await search(title, authors[0] if authors else None)
    except IntegrationError as exc:
        logger.info("No cover search at iTunes for %r: %s", title, exc)
        return None
    for hit in hits:
        if hit.cover and name_fits_book(f"{hit.title} {hit.author or ''}", title, authors):
            return hit
    return None
