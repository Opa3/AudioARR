"""Links into the web interface of Audiobookshelf (AP-191).

Users open Audiobookshelf under another address than AudioARR connects to (the connection
address is often an internal one), so the links use ``audiobookshelf.public_url`` and fall back
to the connection address.

Audiobookshelf serves its web interface under ``/audiobookshelf`` (``ROUTER_BASE_PATH``, the
only supported subfolder). An address without a path gets it appended; an address with a path
is taken as it is. Pages: ``/item/<id>`` (book), ``/library/<library>/series/<id>`` (series),
``/author/<id>`` (author).
"""

from collections.abc import Iterable
from typing import Any
from urllib.parse import quote, urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import text_key
from audioarr.core.settings import AudiobookshelfSettings
from audioarr.db.models import Author, BookAuthor, LibraryItem, Series, SeriesBook

ROUTER_BASE_PATH = "/audiobookshelf"


def web_base(settings: AudiobookshelfSettings) -> str | None:
    """Address of the web interface, ``None`` while Audiobookshelf is not configured."""
    base = settings.public_url or settings.url
    if not base:
        return None
    if not urlsplit(base).path.strip("/"):
        base = f"{base}{ROUTER_BASE_PATH}"
    return base


def item_url(base: str, abs_item_id: str) -> str:
    return f"{base}/item/{quote(abs_item_id, safe='')}"


def cover_link(base: str, abs_item_id: str) -> str:
    """The cover of an item. Audiobookshelf hands covers out without a login."""
    return f"{base}/api/items/{quote(abs_item_id, safe='')}/cover"


def ebook_link(settings: AudiobookshelfSettings, abs_item_id: str | None) -> str | None:
    """Link to the page of an e-book, from which its reader opens. Audiobookshelf has no
    address for the reader itself."""
    base = web_base(settings)
    return item_url(base, abs_item_id) if base and abs_item_id else None


def series_url(base: str, abs_library_id: str, abs_series_id: str) -> str:
    library = quote(abs_library_id, safe="")
    return f"{base}/library/{library}/series/{quote(abs_series_id, safe='')}"


def author_url(base: str, abs_author_id: str) -> str:
    return f"{base}/author/{quote(abs_author_id, safe='')}"


async def book_items(session: AsyncSession, book_ids: Iterable[int]) -> dict[int, LibraryItem]:
    """The library item Audiobookshelf shows for each book, the newest if there are several.

    After an upgrade or an M4B conversion this is the current entry. Missing folders and
    items Audiobookshelf does not know (no identifier) are left out.
    """
    ids = set(book_ids)
    if not ids:
        return {}
    rows = await session.scalars(
        select(LibraryItem)
        .where(
            LibraryItem.book_id.in_(ids),
            LibraryItem.abs_item_id.is_not(None),
            LibraryItem.is_missing.is_(False),
        )
        .order_by(LibraryItem.updated_at.desc(), LibraryItem.id.desc())
    )
    items: dict[int, LibraryItem] = {}
    for item in rows:
        if item.book_id is not None:
            items.setdefault(item.book_id, item)
    return items


async def book_links(
    session: AsyncSession, settings: AudiobookshelfSettings, book_ids: Iterable[int]
) -> dict[int, str]:
    """Link to the page of each book in Audiobookshelf, for the books it shows."""
    base = web_base(settings)
    if base is None:
        return {}
    items = await book_items(session, book_ids)
    return {
        book_id: item_url(base, item.abs_item_id)
        for book_id, item in items.items()
        if item.abs_item_id
    }


async def series_link(
    session: AsyncSession, settings: AudiobookshelfSettings, series: Series
) -> str | None:
    """Link to the series page, if a book of the series is in Audiobookshelf under that name.

    The identifier of the series comes from the last library scan (``detected.server``).
    """
    base = web_base(settings)
    if base is None:
        return None
    book_ids = select(SeriesBook.book_id).where(SeriesBook.series_id == series.id)
    wanted = text_key(series.name)
    for item in await _items_of(session, book_ids):
        for entry in _server(item).get("series") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            if text_key(str(entry.get("name") or "")) != wanted:
                continue
            library_id = item.abs_library_id or settings.library_id
            if library_id:
                return series_url(base, library_id, str(entry["id"]))
    return None


async def author_link(
    session: AsyncSession, settings: AudiobookshelfSettings, author: Author
) -> str | None:
    """Link to the author page, if a book of the author is in Audiobookshelf under that name."""
    base = web_base(settings)
    if base is None:
        return None
    book_ids = select(BookAuthor.book_id).where(BookAuthor.author_id == author.id)
    wanted = text_key(author.name)
    for item in await _items_of(session, book_ids):
        ids = _server(item).get("author_ids") or {}
        if not isinstance(ids, dict):
            continue
        for name, author_id in ids.items():
            if author_id and text_key(str(name)) == wanted:
                return author_url(base, str(author_id))
    return None


async def _items_of(session: AsyncSession, book_ids: Any) -> list[LibraryItem]:
    return list(
        await session.scalars(
            select(LibraryItem)
            .where(
                LibraryItem.book_id.in_(book_ids),
                LibraryItem.abs_item_id.is_not(None),
                LibraryItem.is_missing.is_(False),
            )
            .order_by(LibraryItem.updated_at.desc(), LibraryItem.id.desc())
            .limit(200)
        )
    )


def _server(item: LibraryItem) -> dict[str, Any]:
    server = (item.detected or {}).get("server")
    return server if isinstance(server, dict) else {}
