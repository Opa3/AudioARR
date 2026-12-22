"""Goodreads shelves (AP-201).

Goodreads closed its API in 2020. What is left:

- The RSS feed of a shelf, ``/review/list_rss/<user id>?shelf=<shelf>``. It works without a
  login for public profiles. For a private profile the link at the bottom of the shelf page
  carries a ``key``, which opens the feed of that one person. A page has at most 100 entries,
  newest first; ``page=2`` and on give the older ones.
- The export of all books as CSV ("My Books → Import and export"). It is complete, but it is a
  file someone downloads by hand, so it is imported once (``parse_export``).

Each entry gives the Goodreads book id, the title (with the series in brackets, "The Way of
Kings (The Stormlight Archive, #1)"), the author and often an ISBN of a printed edition. There
is no ASIN of an audiobook: AudioARR searches the Audible catalog (AP-204).
"""

import csv
import io
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import Self
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

import httpx

from audioarr.integrations.base import IntegrationAuthError, IntegrationResponseError
from audioarr.integrations.http import build_client, request
from audioarr.integrations.lists.base import ListEntry
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

SYSTEM = "Goodreads"
BASE_URL = "https://www.goodreads.com"
DEFAULT_SHELF = "to-read"
MAX_PAGES = 20
"""2000 entries. The export covers longer shelves."""
MAX_EXPORT_BYTES = 10 * 1024 * 1024

_SHELF = re.compile(r"^[^\s/?&#]{1,100}$")
_USER_PATH = re.compile(r"^/(?:review/list(?:_rss)?|user/show)/(\d+)(?:[-/]|$)")


class GoodreadsLinkError(ValueError):
    """The text is no link to a Goodreads profile or shelf. The message is for the UI."""


@dataclass(frozen=True, slots=True)
class GoodreadsShelf:
    user_id: str
    shelf: str = DEFAULT_SHELF
    key: str | None = None
    """From the RSS link of a private profile. Kept like a password."""

    @property
    def page_url(self) -> str:
        return f"{BASE_URL}/review/list/{self.user_id}?shelf={self.shelf}"


def parse_link(text: str, *, shelf: str | None = None) -> GoodreadsShelf:
    """The shelf a pasted link (or a bare user id) points to.

    Accepts the profile (``/user/show/123-name``), the shelf page (``/review/list/123-name?
    shelf=to-read``) and the RSS link (``/review/list_rss/123?key=…&shelf=to-read``). ``shelf``
    wins over the one in the link; without either it is "Want to Read" (``to-read``).
    """
    raw = text.strip()
    if not raw:
        raise GoodreadsLinkError("Bitte den Link zum Goodreads-Profil oder -Regal eintragen")
    if raw.isdigit():
        return _shelf(raw, shelf, None)
    if "://" not in raw:
        raw = f"https://{raw}"
    parts = urlsplit(raw)
    host = (parts.hostname or "").casefold()
    if host != "goodreads.com" and not host.endswith(".goodreads.com"):
        raise GoodreadsLinkError("Das ist kein Link zu goodreads.com")
    query = parse_qs(parts.query)
    match = _USER_PATH.match(parts.path)
    user_id = match.group(1) if match else None
    if not user_id:
        raise GoodreadsLinkError(
            "Im Link fehlt die Nummer des Profils, zum Beispiel goodreads.com/review/list/12345"
        )
    link_shelf = next(iter(query.get("shelf", [])), None)
    key = next(iter(query.get("key", [])), None)
    return _shelf(user_id, shelf or link_shelf, key)


def _shelf(user_id: str, shelf: str | None, key: str | None) -> GoodreadsShelf:
    name = (shelf or DEFAULT_SHELF).strip().casefold()
    if not _SHELF.match(name):
        raise GoodreadsLinkError(f"„{shelf}“ ist kein Regalname")
    return GoodreadsShelf(user_id=user_id, shelf=name, key=key.strip() if key else None)


class GoodreadsShelfSource:
    """Reads one shelf through its RSS feed."""

    name = SYSTEM

    def __init__(
        self, shelf: GoodreadsShelf, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._shelf = shelf
        if shelf.key:
            register_secret(shelf.key)
        self._client = build_client(BASE_URL, transport=transport)
        # Goodreads forwards old profile links; a login page at the end is caught by the parser.
        self._client.follow_redirects = True

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def entries(self) -> list[ListEntry]:
        """Every entry of the shelf, newest first, at most ``MAX_PAGES`` pages."""
        found: dict[str, ListEntry] = {}
        for page in range(1, MAX_PAGES + 1):
            items = await self._page(page)
            new = [item for item in items if item.external_id not in found]
            for item in new:
                found[item.external_id] = item
            if len(items) < 100 or not new:
                break
        return list(found.values())

    async def _page(self, page: int) -> list[ListEntry]:
        params: dict[str, str | int] = {"shelf": self._shelf.shelf, "page": page}
        if self._shelf.key:
            params["key"] = self._shelf.key
        try:
            response = await request(
                self._client,
                "GET",
                f"/review/list_rss/{self._shelf.user_id}",
                system=SYSTEM,
                params=params,
            )
        except (IntegrationAuthError, IntegrationResponseError) as exc:
            if exc.status_code in (401, 403, 404):
                raise IntegrationAuthError(_PRIVATE, status_code=exc.status_code) from None
            raise
        return parse_feed(response.text)


_PRIVATE = (
    "Goodreads: Das Regal ist nicht lesbar. Ist das Profil privat? Dann den RSS-Link unten auf "
    "der Regalseite eintragen, er enthält einen Schlüssel (key=…)."
)


def parse_feed(text: str) -> list[ListEntry]:
    """The entries of one RSS page."""
    # Entities need a DTD; the feed never has one. Refusing it rules out entity expansion.
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        if "<rss" not in text[:2000]:
            raise IntegrationAuthError(_PRIVATE)  # An HTML page: the login, an error.
        raise IntegrationResponseError(f"{SYSTEM}: Antwort ist kein gültiger RSS-Feed")
    try:
        root = ElementTree.fromstring(text.strip())  # noqa: S314 - no entities, see above
    except ElementTree.ParseError:
        # A login page or an error page instead of the feed.
        raise IntegrationAuthError(_PRIVATE) from None
    if root.tag != "rss":
        raise IntegrationAuthError(_PRIVATE)
    entries: list[ListEntry] = []
    for item in root.iter("item"):
        entry = _entry(item)
        if entry is not None:
            entries.append(entry)
    return entries


def _text(item: ElementTree.Element, tag: str) -> str:
    found = item.find(tag)
    return " ".join((found.text or "").split()) if found is not None else ""


def _entry(item: ElementTree.Element) -> ListEntry | None:
    book_id = _text(item, "book_id")
    title = _text(item, "title")
    if not book_id.isdigit() or not title:
        return None
    author = _text(item, "author_name")
    cover = _text(item, "book_large_image_url") or _text(item, "book_image_url")
    return ListEntry(
        external_id=book_id,
        title=title,
        authors=(author,) if author else (),
        isbn=_isbn(_text(item, "isbn")),
        added_at=_rfc822(_text(item, "user_date_added")),
        url=f"{BASE_URL}/book/show/{book_id}",
        cover_url=cover if cover.startswith("https://") and "nophoto" not in cover else None,
    )


def _rfc822(value: str) -> datetime | None:
    if not value:
        return None
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _isbn(value: str) -> str | None:
    digits = re.sub(r"[^0-9Xx]", "", value)
    return digits.upper() if len(digits) in (10, 13) else None


# --- The export (CSV) ----------------------------------------------------------------------


class GoodreadsExportError(ValueError):
    """The file is no Goodreads export. The message is for the UI."""


_EXPORT_COLUMNS = {"Book Id", "Title", "Author"}


def parse_export(data: bytes, *, shelf: str = DEFAULT_SHELF) -> list[ListEntry]:
    """The books of one shelf in a Goodreads export ("goodreads_library_export.csv").

    A book is on ``shelf`` if it is its exclusive shelf (``to-read``, ``currently-reading``,
    ``read``) or one of its other shelves.
    """
    if len(data) > MAX_EXPORT_BYTES:
        raise GoodreadsExportError("Die Datei ist größer als 10 MB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise GoodreadsExportError("Die Datei ist kein Goodreads-Export (kein UTF-8)") from None
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None or not set(reader.fieldnames) >= _EXPORT_COLUMNS:
        raise GoodreadsExportError(
            "Die Datei ist kein Goodreads-Export: es fehlen die Spalten Book Id, Title, Author"
        )
    wanted = shelf.strip().casefold() or DEFAULT_SHELF
    entries: dict[str, ListEntry] = {}
    for row in reader:
        shelves = {
            name.strip().casefold()
            for name in (row.get("Bookshelves") or "").split(",")
            if name.strip()
        }
        exclusive = (row.get("Exclusive Shelf") or "").strip().casefold()
        if wanted != exclusive and wanted not in shelves:
            continue
        book_id = (row.get("Book Id") or "").strip()
        title = " ".join((row.get("Title") or "").split())
        if not book_id.isdigit() or not title:
            continue
        authors = [(row.get("Author") or "").strip()]
        authors += [name.strip() for name in (row.get("Additional Authors") or "").split(",")]
        entries[book_id] = ListEntry(
            external_id=book_id,
            title=title,
            authors=tuple(dict.fromkeys(name for name in authors if name)),
            isbn=_isbn(row.get("ISBN13") or "") or _isbn(row.get("ISBN") or ""),
            added_at=_export_date(row.get("Date Added") or ""),
            url=f"{BASE_URL}/book/show/{book_id}",
        )
    return list(entries.values())


def _export_date(value: str) -> datetime | None:
    try:
        return datetime.strptime(value.strip(), "%Y/%m/%d").replace(tzinfo=UTC)
    except ValueError:
        return None
