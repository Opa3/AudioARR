"""Upright covers of e-books: which hit of the store is the book, and how often it is asked
(core/ebooks/covers.py, integrations/metadata/apple_books.py)."""

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.ebooks.covers import (
    KEEP_MISSING,
    CoverBook,
    EbookCovers,
    cover_book,
    same_book,
)
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import EbookCover
from audioarr.integrations.base import IntegrationAuthError, IntegrationResponseError
from audioarr.integrations.metadata.apple_books import AppleBooks, StoreEbook, parse_ebooks
from audioarr.integrations.metadata.ratelimit import RateLimiter

type Sessions = async_sessionmaker[AsyncSession]

ART = "https://is1-ssl.mzstatic.com/image/thumb/Publication/v4/{name}/100x100bb.jpg"
FOUND = "https://is1-ssl.mzstatic.com/image/thumb/Publication/v4/{name}/600x600bb.jpg"


def _hit(title: str, authors: str = "Robert Jordan", name: str = "a") -> dict[str, Any]:
    return {"trackName": title, "artistName": authors, "artworkUrl100": ART.format(name=name)}


def _book(
    title: str = "Die Jagd beginnt",
    author: str = "Robert Jordan",
    series: str | None = "Das Rad der Zeit",
) -> CoverBook:
    return cover_book(title, [author], Language.DE, series)


@pytest.mark.parametrize(
    "title",
    [
        "Die Jagd beginnt",
        "Die Jagd beginnt: Roman",
        "Die Jagd beginnt (Das Rad der Zeit 2)",
        "Das Rad der Zeit 2. Die Jagd beginnt",
        "Das Rad der Zeit 2 - Die Jagd beginnt",
        "Das Rad der Zeit: Die Jagd beginnt",
        "Die Jagd beginnt - Das Rad der Zeit, Band 2",
    ],
)
def test_the_same_book_under_the_titles_of_the_store(title: str) -> None:
    assert same_book(_book(), StoreEbook(title=title, authors="Robert Jordan", cover_url="x"))


@pytest.mark.parametrize(
    ("title", "authors"),
    [
        ("Die Jagd beginnt", "Holly Jackson"),
        ("Der Drache wiedergeboren", "Robert Jordan"),
        ("Das Rad der Zeit 2", "Robert Jordan"),
        ("Die Jagd beginnt: Leseprobe", "Robert Jordan"),
        ("Die Suche nach dem Auge der Welt - Die Jagd beginnt", "Robert Jordan"),
        ("Das Rad der Zeit 1-3: Die Suche. Die Jagd beginnt", "Robert Jordan"),
    ],
)
def test_another_book_gives_no_cover(title: str, authors: str) -> None:
    assert not same_book(_book(), StoreEbook(title=title, authors=authors, cover_url="x"))


def test_authors_of_the_store_come_in_one_text() -> None:
    hit = StoreEbook(
        title="Der aufziehende Sturm", authors="Robert Jordan & Brandon Sanderson", cover_url="x"
    )

    assert same_book(_book("Der aufziehende Sturm", "Brandon Sanderson"), hit)
    assert not same_book(_book("Der aufziehende Sturm", "Brian Herbert"), hit)


def test_only_pictures_of_the_store_are_taken() -> None:
    payload = {
        "resultCount": 4,
        "results": [
            _hit("Die Jagd beginnt"),
            {**_hit("Fremd"), "artworkUrl100": "https://example.com/100x100bb.jpg"},
            {**_hit("Unsicher"), "artworkUrl100": "http://is1-ssl.mzstatic.com/100x100bb.jpg"},
            {"artistName": "Ohne Titel"},
        ],
    }

    [hit] = parse_ebooks(payload)

    assert hit.cover_url == FOUND.format(name="a")
    with pytest.raises(IntegrationResponseError):
        parse_ebooks({"error": "x"})


class Shop:
    """Apple's search with a few books, and every request it got."""

    def __init__(self, books: list[dict[str, Any]]) -> None:
        self.books = books
        self.terms: list[str] = []
        self.refuse: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        assert request.url.host == "itunes.apple.com"
        assert (params["media"], params["entity"]) == ("ebook", "ebook")
        self.terms.append(params["term"])
        if self.refuse is not None:
            return httpx.Response(self.refuse)
        words = params["term"].casefold().split()
        hits = [
            book
            for book in self.books
            if all(word in f"{book['trackName']} {book['artistName']}".casefold() for word in words)
        ]
        # Apple sends JSON as text/javascript.
        return httpx.Response(
            200,
            headers={"content-type": "text/javascript; charset=utf-8"},
            content=json.dumps({"resultCount": len(hits), "results": hits}),
        )


type Build = Callable[..., EbookCovers]


@pytest.fixture
def build(session_factory: Sessions) -> Build:
    def _build(shop: Shop, **options: Any) -> EbookCovers:
        return EbookCovers(
            AppleBooks(transport=httpx.MockTransport(shop)), session_factory, **options
        )

    return _build


async def test_one_search_covers_a_page_of_results(build: Build) -> None:
    shop = Shop([_hit("Die Jagd beginnt", name="a"), _hit("Der Drache wiedergeboren", name="b")])
    covers = build(shop)
    books = [_book(), _book("Der Drache wiedergeboren")]

    answer = await covers.find(books, query="Robert Jordan")

    assert answer.urls == [FOUND.format(name="a"), FOUND.format(name="b")]
    assert not answer.pending
    assert shop.terms == ["Robert Jordan"]
    assert await covers.find(books) == answer, "kept, not asked again"
    assert len(shop.terms) == 1


async def test_an_author_with_several_books_is_asked_for_once(build: Build) -> None:
    shop = Shop([_hit("Die Jagd beginnt", name="a"), _hit("Der Drache wiedergeboren", name="b")])

    answer = await build(shop).find(
        [_book(), _book("Der Drache wiedergeboren"), _book("Dune", "Frank Herbert", None)]
    )

    assert answer.urls == [FOUND.format(name="a"), FOUND.format(name="b"), None]
    assert shop.terms == ["Robert Jordan", "Dune Frank Herbert"]


async def test_a_book_the_store_lacks_is_remembered_for_a_while(
    build: Build, session_factory: Sessions
) -> None:
    shop = Shop([])
    covers = build(shop)

    answer = await covers.find([_book()])
    await covers.find([_book()])
    assert answer.urls == [None]
    assert not answer.pending
    assert len(shop.terms) == 1

    async with session_factory() as session:
        old = utcnow() - KEEP_MISSING - timedelta(days=1)
        await session.execute(update(EbookCover).values(checked_at=old))
        await session.commit()
    shop.books = [_hit("Die Jagd beginnt")]
    assert (await covers.find([_book()])).urls == [FOUND.format(name="a")]


async def test_what_the_limit_does_not_allow_now_is_pending(build: Build) -> None:
    now = 0.0
    shop = Shop([_hit("Die Jagd beginnt"), _hit("Dune", "Frank Herbert", "d")])
    covers = build(shop, limiter=RateLimiter(1, 60, clock=lambda: now), clock=lambda: now)
    books = [_book(), _book("Dune", "Frank Herbert", None)]

    first = await covers.find(books)
    assert first.urls == [FOUND.format(name="a"), None]
    assert first.pending
    now = 61.0
    second = await covers.find(books)

    assert second.urls == [FOUND.format(name="a"), FOUND.format(name="d")]
    assert not second.pending


@pytest.mark.parametrize("status", [403, 429, 500])
async def test_a_refusal_pauses_the_lookups(
    build: Build, session_factory: Sessions, status: int
) -> None:
    now = 0.0
    shop = Shop([_hit("Die Jagd beginnt")])
    shop.refuse = status
    covers = build(shop, clock=lambda: now)

    answer = await covers.find([_book()])
    await covers.find([_book()])
    assert answer.urls == [None]
    assert not answer.pending, "asking again at once would not help"
    assert len(shop.terms) == 1
    async with session_factory() as session:
        assert await session.scalar(select(EbookCover)) is None, "not kept as missing"

    now, shop.refuse = 11 * 60.0, None
    assert (await covers.find([_book()])).urls == [FOUND.format(name="a")]


async def test_a_book_without_title_or_author_is_not_searched(build: Build) -> None:
    shop = Shop([])

    answer = await build(shop).find([cover_book("???", ["x"], Language.DE), _book(author="")])

    assert answer.urls == [None, None]
    assert not answer.pending
    assert shop.terms == []


async def test_the_country_follows_the_language() -> None:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params["country"])
        return httpx.Response(200, json={"results": []})

    store = AppleBooks(transport=httpx.MockTransport(answer))
    await store.search("x", Language.DE, limit=5)
    await store.search("x", Language.EN, limit=5)
    await store.aclose()

    assert seen == ["DE", "US"]


async def test_a_403_of_the_store_is_an_error_of_the_adapter() -> None:
    store = AppleBooks(transport=httpx.MockTransport(lambda request: httpx.Response(403)))
    with pytest.raises(IntegrationAuthError):
        await store.search("x", Language.DE, limit=5)
