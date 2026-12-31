"""Hardcover (hardcover.app), the second source for the order of a series (AP-032).

GraphQL at ``https://api.hardcover.app/v1/graphql`` with a personal token from the account
settings ("Hardcover API"). What matters here, from Hardcover's documentation (2026):

- 60 requests per minute, a burst of 10, 5000 a day on the free plan. Every top-level field
  of a query counts as one request, so each query here has exactly one. A shared
  ``RateLimiter`` keeps AudioARR at one request per second.
- Queries may be at most three levels deep, ``_like``/``_ilike``/``_regex`` are disabled.
  Hence two flat queries instead of one nested one.
- Tokens expire (by default after a year); an expired token answers 401 or 403.

Hardcover files *books* (works) in series. Below a book are its editions, which carry ASIN and
ISBN. AudioARR finds the position of an Audible edition in a series through its ASIN (or ISBN):
editions → book → ``book_series``.
"""

import logging
import time
from collections.abc import Sequence
from datetime import date
from types import TracebackType
from typing import Any, Self

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from audioarr.core.types import Language
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationError,
    IntegrationResponseError,
)
from audioarr.integrations.http import build_client, request_json
from audioarr.integrations.metadata.books import BookHit
from audioarr.integrations.metadata.cache import MISSING, TTLCache
from audioarr.integrations.metadata.ratelimit import RateLimiter
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

SYSTEM = "Hardcover"
BASE_URL = "https://api.hardcover.app"
GRAPHQL_PATH = "/v1/graphql"
CACHE_SECONDS = 12 * 3600.0
MAX_IDS = 50
"""ASINs or ISBNs per query. A series has rarely more volumes than this."""


def shared_limiter() -> RateLimiter:
    """One request per second: below the 60 per minute, and never a burst."""
    return RateLimiter(1, 1.0)


class HardcoverPosition(BaseModel):
    """A book of Hardcover in a series, found through one of its editions."""

    model_config = ConfigDict(frozen=True)

    asins: tuple[str, ...] = ()
    isbns: tuple[str, ...] = ()
    """The identifiers asked for that belong to this book."""
    book_id: int
    book_title: str
    series_id: int
    series_name: str
    position: str | None
    """"2", "2.5"; ``None`` if Hardcover lists the book without a position."""
    compilation: bool = False
    """The book collects several volumes."""


class HardcoverBook(BaseModel):
    """A book in a series of Hardcover, one per position."""

    model_config = ConfigDict(frozen=True)

    book_id: int
    title: str
    position: str | None
    release_year: int | None = None


_POSITIONS_EDITIONS = """
query Editions($asins: [String!], $isbns: [String!]) {
  editions(where: {_or: [{asin: {_in: $asins}}, {isbn_13: {_in: $isbns}}]}, limit: 200) {
    asin
    isbn_13
    book_id
  }
}
"""

_POSITIONS_SERIES = """
query BookSeries($books: [Int!]) {
  book_series(
    where: {book_id: {_in: $books}, series: {canonical_id: {_is_null: true}}}
    limit: 200
  ) {
    book_id
    position
    compilation
    series { id name }
    book { title }
  }
}
"""

_SERIES_BOOKS = """
query SeriesBooks($id: Int!) {
  book_series(
    distinct_on: position
    order_by: [{position: asc}, {book: {users_count: desc}}]
    where: {
      series_id: {_eq: $id}
      compilation: {_eq: false}
      book: {canonical_id: {_is_null: true}, is_partial_book: {_eq: false}}
    }
    limit: 200
  ) {
    book_id
    position
    book { title release_year }
  }
}
"""


_ME = "query Me { me { id username } }"

_USER_BOOKS = """
query UserBooks($user: Int!, $status: Int!, $offset: Int!) {
  user_books(
    where: {user_id: {_eq: $user}, status_id: {_eq: $status}}
    order_by: {id: desc}
    limit: 100
    offset: $offset
  ) {
    book_id
    date_added
    book { title slug cached_contributors }
  }
}
"""

_OWN_LISTS = """
query Lists($user: Int!) {
  lists(where: {user_id: {_eq: $user}}, order_by: {name: asc}, limit: 100) {
    id
    name
    books_count
  }
}
"""

_LIST_BOOKS = """
query ListBooks($list: Int!, $offset: Int!) {
  list_books(where: {list_id: {_eq: $list}}, order_by: {id: desc}, limit: 100, offset: $offset) {
    book_id
    date_added
    book { title slug cached_contributors }
  }
}
"""

_AUDIO_EDITIONS = """
query AudioEditions($books: [Int!]) {
  editions(
    where: {book_id: {_in: $books}, reading_format_id: {_eq: 2}, asin: {_is_null: false}}
    limit: 500
  ) {
    book_id
    asin
    language { code2 }
  }
}
"""

_SEARCH = """
query Search($query: String!, $perPage: Int!) {
  search(query: $query, query_type: "Book", per_page: $perPage) {
    results
  }
}
"""

PAGE_SIZE = 100
"""Rows per page of ``user_books`` and ``list_books``."""


class HardcoverUser(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    username: str


class HardcoverList(BaseModel):
    """A list of the token's user."""

    model_config = ConfigDict(frozen=True)

    id: int
    name: str
    books_count: int = 0


class HardcoverShelfBook(BaseModel):
    """A book on a status shelf ("Want to Read") or in a list."""

    model_config = ConfigDict(frozen=True)

    book_id: int
    title: str
    slug: str | None = None
    """For the link ``https://hardcover.app/books/<slug>``."""
    authors: tuple[str, ...] = ()
    date_added: date | None = None


class HardcoverAudioEdition(BaseModel):
    model_config = ConfigDict(frozen=True)

    book_id: int
    asin: str
    language: str | None
    """ISO 639-1 (``de``, ``en``) if Hardcover knows it."""


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _WireEdition(_Wire):
    asin: str | None = None
    isbn_13: str | None = None
    book_id: int


class _WireSeries(_Wire):
    id: int
    name: str


class _WireBook(_Wire):
    title: str | None = None
    release_year: int | None = None


class _WireBookSeries(_Wire):
    book_id: int
    position: float | None = None
    compilation: bool | None = False
    series: _WireSeries | None = None
    book: _WireBook | None = None


class _WireListedBook(_Wire):
    title: str | None = None
    slug: str | None = None
    cached_contributors: Any = None


class _WireShelfBook(_Wire):
    book_id: int
    date_added: Any = None
    """A date at ``user_books``, possibly a timestamp at ``list_books``."""
    book: _WireListedBook | None = None


def _day(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


class _WireLanguage(_Wire):
    code2: str | None = None


class _WireAudioEdition(_Wire):
    book_id: int
    asin: str | None = None
    language: _WireLanguage | None = None


class _WireList(_Wire):
    id: int
    name: str | None = None
    books_count: int | None = 0


def _contributors(value: Any) -> tuple[str, ...]:
    """Author names from ``cached_contributors``: ``[{"author": {"name": …}, "contribution":
    null}, …]``. Narrators, translators and the like (a ``contribution``) are left out."""
    if not isinstance(value, list):
        return ()
    names: list[str] = []
    for entry in value:
        if not isinstance(entry, dict):
            continue
        role = entry.get("contribution")
        if role not in (None, "", "Author"):
            continue
        author = entry.get("author")
        name = author.get("name") if isinstance(author, dict) else entry.get("name")
        if isinstance(name, str) and name.strip():
            names.append(" ".join(name.split()))
    return tuple(dict.fromkeys(names))


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _search_documents(results: Any) -> list[dict[str, Any]]:
    """The books of a search answer: Typesense's ``{"hits": [{"document": …}]}`` as it is."""
    hits = results.get("hits") if isinstance(results, dict) else results
    if not isinstance(hits, list):
        return []
    documents = (hit.get("document", hit) for hit in hits if isinstance(hit, dict))
    return [document for document in documents if isinstance(document, dict)]


def _search_authors(document: dict[str, Any]) -> list[str]:
    """``author_names`` also lists translators and narrators; ``contributions`` tells them
    apart where it is there."""
    authors = _contributors(document.get("contributions"))
    if authors:
        return list(authors)
    names = document.get("author_names")
    return [_text(name) for name in names if _text(name)] if isinstance(names, list) else []


def search_hit(document: dict[str, Any]) -> BookHit | None:
    title = _text(document.get("title"))
    authors = _search_authors(document)
    if not title or not authors or document.get("compilation") is True:
        return None
    featured = document.get("featured_series")
    featured = featured if isinstance(featured, dict) else {}
    series = featured.get("series")
    names = document.get("series_names")
    name = _text(series.get("name")) if isinstance(series, dict) else ""
    name = name or (_text(names[0]) if isinstance(names, list) and names else "")
    position = featured.get("position", document.get("featured_series_position"))
    numbered = isinstance(position, int | float) and not isinstance(position, bool)
    isbns = document.get("isbns")
    image = document.get("image")
    cover = image.get("url") if isinstance(image, dict) else None
    year = document.get("release_year")
    return BookHit(
        source="hardcover",
        title=title,
        subtitle=_text(document.get("subtitle")) or None,
        authors=authors,
        series=name or None,
        position=_position(position) if name and numbered else None,
        year=year if isinstance(year, int) else None,
        isbn=next((isbn for isbn in isbns if isinstance(isbn, str) and len(isbn) == 13), None)
        if isinstance(isbns, list)
        else None,
        cover_url=cover if isinstance(cover, str) and cover.startswith("https://") else None,
    )


def _position(value: float | None) -> str | None:
    if value is None:
        return None
    return str(int(value)) if float(value).is_integer() else str(value)


def _token(raw: str) -> str:
    """The token as pasted, without a leading "Bearer " and blanks."""
    token = raw.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


class HardcoverClient:
    """Reads series positions and the books of a series. Changes nothing at Hardcover."""

    name = SYSTEM

    def __init__(
        self,
        token: str,
        *,
        limiter: RateLimiter | None = None,
        cache: TTLCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        token = _token(token)
        register_secret(token)
        self._client = build_client(
            BASE_URL,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            transport=transport,
        )
        self._limiter = limiter or shared_limiter()
        self._cache = cache if cache is not None else TTLCache(max_entries=512)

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

    async def test(self) -> ConnectionTestResult:
        try:
            data = await self._query("query Me { me { username } }", {})
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        me = data.get("me")
        # ``me`` is a list with the token's user in Hasura's style, or the user itself.
        user = me[0] if isinstance(me, list) and me else me
        if not isinstance(user, dict) or not user.get("username"):
            return ConnectionTestResult(
                ok=False, message=f"{SYSTEM}: zu dem Token gehört kein Nutzer"
            )
        return ConnectionTestResult(ok=True, message=f"{SYSTEM}: verbunden als {user['username']}")

    async def positions(
        self, asins: Sequence[str], isbns: Sequence[str] = ()
    ) -> list[HardcoverPosition]:
        """Series positions of the books whose editions have one of these ASINs or ISBN-13."""
        asins = sorted({asin.strip().upper() for asin in asins if asin.strip()})[:MAX_IDS]
        isbns = sorted({isbn.strip() for isbn in isbns if isbn.strip()})[:MAX_IDS]
        if not asins and not isbns:
            return []
        key = ("positions", tuple(asins), tuple(isbns))
        cached = self._cache.get(key)
        if cached is not MISSING:
            return list(cached)

        data = await self._query(_POSITIONS_EDITIONS, {"asins": asins, "isbns": isbns})
        editions = [_parse(_WireEdition, entry) for entry in _rows(data, "editions")]
        by_book: dict[int, tuple[set[str], set[str]]] = {}
        for edition in editions:
            found = by_book.setdefault(edition.book_id, (set(), set()))
            if edition.asin and edition.asin.upper() in asins:
                found[0].add(edition.asin.upper())
            if edition.isbn_13 and edition.isbn_13 in isbns:
                found[1].add(edition.isbn_13)
        result: list[HardcoverPosition] = []
        if by_book:
            data = await self._query(_POSITIONS_SERIES, {"books": sorted(by_book)})
            for entry in _rows(data, "book_series"):
                row = _parse(_WireBookSeries, entry)
                if row.series is None:
                    continue
                found_asins, found_isbns = by_book.get(row.book_id, (set(), set()))
                result.append(
                    HardcoverPosition(
                        asins=tuple(sorted(found_asins)),
                        isbns=tuple(sorted(found_isbns)),
                        book_id=row.book_id,
                        book_title=(row.book.title if row.book else None) or "",
                        series_id=row.series.id,
                        series_name=row.series.name,
                        position=_position(row.position),
                        compilation=bool(row.compilation),
                    )
                )
        self._cache.set(key, tuple(result), CACHE_SECONDS)
        return result

    async def series_books(self, series_id: int) -> list[HardcoverBook]:
        """The books of a series, one per position, without compilations and partial books."""
        key = ("series", series_id)
        cached = self._cache.get(key)
        if cached is not MISSING:
            return list(cached)
        data = await self._query(_SERIES_BOOKS, {"id": series_id})
        books: list[HardcoverBook] = []
        for entry in _rows(data, "book_series"):
            row = _parse(_WireBookSeries, entry)
            title = (row.book.title if row.book else None) or ""
            if not title.strip():
                continue
            books.append(
                HardcoverBook(
                    book_id=row.book_id,
                    title=title.strip(),
                    position=_position(row.position),
                    release_year=row.book.release_year if row.book else None,
                )
            )
        self._cache.set(key, tuple(books), CACHE_SECONDS)
        return books

    async def search_books(self, query: str, *, per_page: int = 10) -> list[BookHit]:
        """Books matching ``query``, as Hardcover's website search finds them."""
        data = await self._query(_SEARCH, {"query": query, "perPage": per_page})
        found = data.get("search")
        results = found.get("results") if isinstance(found, dict) else None
        hits = (search_hit(document) for document in _search_documents(results))
        return [hit for hit in hits if hit is not None]

    async def search(self, query: str, *, language: Language | None = None) -> list[BookHit]:
        """``BookDatabase``: Hardcover files works, so no language narrows the hits."""
        return await self.search_books(query)

    # --- Lists of the token's user (UP-20, AP-202) ------------------------------------------

    async def me(self) -> HardcoverUser:
        data = await self._query(_ME, {})
        me = data.get("me")
        user = me[0] if isinstance(me, list) and me else me
        if not isinstance(user, dict) or not isinstance(user.get("id"), int):
            raise IntegrationResponseError(f"{SYSTEM}: zu dem Token gehört kein Nutzer")
        return HardcoverUser(id=user["id"], username=str(user.get("username") or user["id"]))

    async def own_lists(self, user_id: int) -> list[HardcoverList]:
        data = await self._query(_OWN_LISTS, {"user": user_id})
        lists = [_parse(_WireList, entry) for entry in _rows(data, "lists")]
        return [
            HardcoverList(
                id=row.id, name=(row.name or "").strip(), books_count=row.books_count or 0
            )
            for row in lists
        ]

    async def status_books(
        self, user_id: int, status_id: int, *, max_pages: int = 20
    ) -> list[HardcoverShelfBook]:
        """The books with this reading status (1 Want to Read, 2 Currently Reading, …)."""
        return await self._shelf_pages(
            _USER_BOOKS, "user_books", {"user": user_id, "status": status_id}, max_pages
        )

    async def list_books(self, list_id: int, *, max_pages: int = 20) -> list[HardcoverShelfBook]:
        """The books of a list that is public or belongs to the token's user."""
        return await self._shelf_pages(_LIST_BOOKS, "list_books", {"list": list_id}, max_pages)

    async def audio_editions(self, book_ids: Sequence[int]) -> list[HardcoverAudioEdition]:
        """Audiobook editions with an ASIN of these books."""
        result: dict[tuple[int, str], HardcoverAudioEdition] = {}
        ids = sorted(set(book_ids))
        for start in range(0, len(ids), PAGE_SIZE):
            data = await self._query(_AUDIO_EDITIONS, {"books": ids[start : start + PAGE_SIZE]})
            for entry in _rows(data, "editions"):
                row = _parse(_WireAudioEdition, entry)
                asin = (row.asin or "").strip().upper()
                if len(asin) != 10:
                    continue
                code = (row.language.code2 if row.language else None) or None
                result.setdefault(
                    (row.book_id, asin),
                    HardcoverAudioEdition(
                        book_id=row.book_id, asin=asin, language=code.casefold() if code else None
                    ),
                )
        return list(result.values())

    async def _shelf_pages(
        self, query: str, field: str, variables: dict[str, Any], max_pages: int
    ) -> list[HardcoverShelfBook]:
        books: dict[int, HardcoverShelfBook] = {}
        for page in range(max_pages):
            data = await self._query(query, {**variables, "offset": page * PAGE_SIZE})
            rows = [_parse(_WireShelfBook, entry) for entry in _rows(data, field)]
            for row in rows:
                title = " ".join(((row.book.title if row.book else None) or "").split())
                if not title or row.book_id in books:
                    continue
                books[row.book_id] = HardcoverShelfBook(
                    book_id=row.book_id,
                    title=title,
                    slug=(row.book.slug if row.book else None) or None,
                    authors=_contributors(row.book.cached_contributors if row.book else None),
                    date_added=_day(row.date_added),
                )
            if len(rows) < PAGE_SIZE:
                break
        return list(books.values())

    async def _query(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        async with self._limiter:
            started = time.monotonic()
            body = await request_json(
                self._client,
                "POST",
                GRAPHQL_PATH,
                system=SYSTEM,
                json={"query": query, "variables": variables},
            )
        logger.debug("Hardcover answered in %.2f s", time.monotonic() - started)
        if not isinstance(body, dict):
            raise IntegrationResponseError(f"{SYSTEM}: unerwartetes Antwortformat")
        errors = body.get("errors")
        if errors:
            # GraphQL reports problems with HTTP 200. The messages name fields, not values.
            messages = [
                str(error.get("message", ""))[:200] for error in errors if isinstance(error, dict)
            ]
            raise IntegrationResponseError(
                f"{SYSTEM}: {'; '.join(messages) or 'Abfrage fehlgeschlagen'}"
            )
        data = body.get("data")
        if not isinstance(data, dict):
            raise IntegrationResponseError(f"{SYSTEM}: unerwartetes Antwortformat")
        return data


def _rows(data: dict[str, Any], field: str) -> list[Any]:
    rows = data.get(field)
    if not isinstance(rows, list):
        raise IntegrationResponseError(f"{SYSTEM}: unerwartetes Antwortformat ({field})")
    return rows


def _parse[T: BaseModel](model: type[T], data: Any) -> T:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        fields = sorted({".".join(str(part) for part in error["loc"]) for error in exc.errors()})
        raise IntegrationResponseError(
            f"{SYSTEM}: unerwartetes Antwortformat ({', '.join(fields[:5])})"
        ) from None
