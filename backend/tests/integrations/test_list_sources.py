"""List sources (UP-20): Goodreads shelves and export, Hardcover statuses and lists."""

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationAuthError, IntegrationResponseError
from audioarr.integrations.lists.base import ListEdition
from audioarr.integrations.lists.goodreads import (
    GoodreadsExportError,
    GoodreadsLinkError,
    GoodreadsShelf,
    GoodreadsShelfSource,
    parse_export,
    parse_feed,
    parse_link,
)
from audioarr.integrations.lists.hardcover import HardcoverListSource, HardcoverStatus
from audioarr.logging import redact
from tests.integrations.metadata.test_hardcover import FakeGraphql, client

pytestmark = pytest.mark.integration


# --- Goodreads links -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        ("12345678", GoodreadsShelf("12345678")),
        (
            "https://www.goodreads.com/review/list/12345678-alex?shelf=to-read",
            GoodreadsShelf("12345678", "to-read"),
        ),
        (
            "goodreads.com/review/list/12345678?shelf=hoerbuecher&ref=nav_mybooks",
            GoodreadsShelf("12345678", "hoerbuecher"),
        ),
        (
            "https://www.goodreads.com/review/list_rss/12345678?key=AbC-xyz_123&shelf=to-read",
            GoodreadsShelf("12345678", "to-read", "AbC-xyz_123"),
        ),
        ("https://m.goodreads.com/user/show/12345678-alex", GoodreadsShelf("12345678")),
    ],
)
def test_goodreads_links(link: str, expected: GoodreadsShelf) -> None:
    assert parse_link(link) == expected


def test_goodreads_shelf_argument_wins() -> None:
    shelf = parse_link("https://www.goodreads.com/review/list/1-x?shelf=read", shelf="To-Read")
    assert shelf == GoodreadsShelf("1", "to-read")
    assert shelf.page_url == "https://www.goodreads.com/review/list/1?shelf=to-read"


@pytest.mark.parametrize(
    "link",
    ["", "https://example.org/review/list/1", "https://www.goodreads.com/book/show/1-dune"],
)
def test_goodreads_links_refused(link: str) -> None:
    with pytest.raises(GoodreadsLinkError):
        parse_link(link)


# --- Goodreads feed ------------------------------------------------------------------------


def _item(book_id: int, title: str, author: str = "Patrick Rothfuss", isbn: str = "") -> str:
    return f"""
    <item>
      <guid><![CDATA[https://www.goodreads.com/review/show/9{book_id}]]></guid>
      <title>{title}</title>
      <book_id>{book_id}</book_id>
      <book_image_url><![CDATA[https://i.gr-assets.com/{book_id}._SY75_.jpg]]></book_image_url>
      <book_large_image_url><![CDATA[https://i.gr-assets.com/{book_id}.jpg]]></book_large_image_url>
      <author_name>{author}</author_name>
      <isbn>{isbn}</isbn>
      <user_date_added><![CDATA[Thu, 13 Nov 2025 03:32:50 -0800]]></user_date_added>
      <user_shelves>to-read</user_shelves>
    </item>"""


def _feed(*items: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
        "<title>Alex's bookshelf: to-read</title>" + "".join(items) + "</channel></rss>"
    )


def test_goodreads_feed_entries() -> None:
    entries = parse_feed(
        _feed(
            _item(186074, "Der Name des Windes (Die Königsmörder-Chronik, #1)", isbn="3608938141"),
            _item(7, "", author="Nobody"),
            _item(13, "Ohne Nummer").replace("<book_id>13</book_id>", "<book_id></book_id>"),
        )
    )

    assert len(entries) == 1
    entry = entries[0]
    assert entry.external_id == "186074"
    assert entry.title == "Der Name des Windes (Die Königsmörder-Chronik, #1)"
    assert entry.authors == ("Patrick Rothfuss",)
    assert entry.isbn == "3608938141"
    assert entry.added_at == datetime(2025, 11, 13, 11, 32, 50, tzinfo=UTC)
    assert entry.url == "https://www.goodreads.com/book/show/186074"
    assert entry.cover_url == "https://i.gr-assets.com/186074.jpg"


@pytest.mark.parametrize(
    "text",
    [
        "<!DOCTYPE html><html><body>Sign in</body></html>",
        "<html><body>Sign in</body></html>",
        '{"error": "nope"}',
    ],
)
def test_goodreads_login_page_means_private(text: str) -> None:
    with pytest.raises(IntegrationAuthError, match="privat"):
        parse_feed(text)


def test_goodreads_feed_with_entities_is_refused() -> None:
    bomb = '<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]><rss>&a;</rss>'
    with pytest.raises(IntegrationResponseError):
        parse_feed(bomb)


async def test_goodreads_pages_through_the_shelf() -> None:
    seen: list[httpx.Request] = []
    first = [_item(index, f"Buch {index}") for index in range(1, 101)]
    second = [_item(index, f"Buch {index}") for index in range(101, 131)]

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        page = int(request.url.params["page"])
        return httpx.Response(200, text=_feed(*(first if page == 1 else second)))

    shelf = GoodreadsShelf("42", "to-read", "secret-feed-key-0815")
    async with GoodreadsShelfSource(shelf, transport=httpx.MockTransport(answer)) as source:
        entries = await source.entries()

    assert len(entries) == 130
    assert [request.url.params["page"] for request in seen] == ["1", "2"]
    assert seen[0].url.path == "/review/list_rss/42"
    assert seen[0].url.params["shelf"] == "to-read"
    assert seen[0].url.params["key"] == "secret-feed-key-0815"
    assert "secret-feed-key-0815" not in redact("key=secret-feed-key-0815")


async def test_goodreads_stops_when_a_page_repeats() -> None:
    page = [_item(index, f"Buch {index}") for index in range(1, 101)]
    calls = 0

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, text=_feed(*page))

    async with GoodreadsShelfSource(
        GoodreadsShelf("42"), transport=httpx.MockTransport(answer)
    ) as source:
        assert len(await source.entries()) == 100
    assert calls == 2


@pytest.mark.parametrize("code", [401, 403, 404])
async def test_goodreads_refusal_explains_the_key(code: int) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(code))
    async with GoodreadsShelfSource(GoodreadsShelf("42"), transport=transport) as source:
        with pytest.raises(IntegrationAuthError, match="key="):
            await source.entries()


# --- Goodreads export ----------------------------------------------------------------------

EXPORT_HEADER = (
    "Book Id,Title,Author,Author l-f,Additional Authors,ISBN,ISBN13,My Rating,"
    "Average Rating,Publisher,Binding,Number of Pages,Year Published,"
    "Original Publication Year,Date Read,Date Added,Bookshelves,"
    "Bookshelves with positions,Exclusive Shelf,My Review,Spoiler,Private Notes,"
    "Read Count,Owned Copies\n"
)


def _row(book_id: int, title: str, *, exclusive: str, shelves: str = "", extra: str = "") -> str:
    return (
        f'{book_id},"{title}",Brandon Sanderson,"Sanderson, Brandon","{extra}",'
        f'="0765326353",="9780765326355",0,4.65,Tor,Hardcover,1007,2010,2010,,'
        f'2025/11/13,"{shelves}","",{exclusive},,,,0,0\n'
    )


def test_goodreads_export_takes_one_shelf() -> None:
    data = (
        EXPORT_HEADER
        + _row(1, "The Way of Kings (The Stormlight Archive, #1)", exclusive="to-read")
        + _row(2, "Words of Radiance", exclusive="read")
        + _row(3, "Oathbringer", exclusive="read", shelves="hoerbuecher")
        + _row(4, "Mistborn", exclusive="to-read", extra="Anna Autorin, Ben Autor")
    ).encode()

    to_read = parse_export(data)
    assert [entry.title for entry in to_read] == [
        "The Way of Kings (The Stormlight Archive, #1)",
        "Mistborn",
    ]
    assert to_read[0].isbn == "9780765326355"
    assert to_read[0].added_at == datetime(2025, 11, 13, tzinfo=UTC)
    assert to_read[1].authors == ("Brandon Sanderson", "Anna Autorin", "Ben Autor")
    assert [entry.external_id for entry in parse_export(data, shelf="hoerbuecher")] == ["3"]


@pytest.mark.parametrize(
    "data",
    [b"Title,Author\nDune,Herbert\n", b"\xff\xfe\x00", b""],
)
def test_goodreads_export_refuses_other_files(data: bytes) -> None:
    with pytest.raises(GoodreadsExportError):
        parse_export(data)


# --- Hardcover -----------------------------------------------------------------------------

ME = {"me": [{"id": 77, "username": "alex"}]}
CONTRIBUTORS = [
    {"author": {"name": "Patrick Rothfuss"}, "contribution": None},
    {"author": {"name": "Jochen Malms"}, "contribution": "Narrator"},
]


def _books(count: int, start: int = 1) -> list[dict[str, Any]]:
    return [
        {
            "book_id": start + index,
            "date_added": "2025-11-13",
            "book": {
                "title": f"Buch {start + index}",
                "slug": f"buch-{start + index}",
                "cached_contributors": CONTRIBUTORS,
            },
        }
        for index in range(count)
    ]


async def test_hardcover_want_to_read() -> None:
    api = FakeGraphql(
        Me=ME,
        UserBooks=lambda body: httpx.Response(
            200,
            json={
                "data": {
                    "user_books": _books(
                        100 if body["variables"]["offset"] == 0 else 3,
                        1 + body["variables"]["offset"],
                    )
                }
            },
        ),
        AudioEditions={
            "editions": [
                {"book_id": 1, "asin": "b0name0001", "language": {"code2": "de"}},
                {"book_id": 1, "asin": "B0NAME0002", "language": {"code2": "EN"}},
                {"book_id": 2, "asin": "B0NAME0003", "language": {"code2": "fr"}},
                {"book_id": 3, "asin": "kurz", "language": None},
            ]
        },
    )
    source = HardcoverListSource(client(api), status=HardcoverStatus.WANT_TO_READ, owns_client=True)
    try:
        entries = await source.entries()
    finally:
        await source.aclose()

    assert len(entries) == 103
    first = entries[0]
    assert first.external_id == "1"
    assert first.authors == ("Patrick Rothfuss",)
    assert first.url == "https://hardcover.app/books/buch-1"
    assert first.added_at == datetime(2025, 11, 13, 12, tzinfo=UTC)
    assert first.editions == (
        ListEdition(asin="B0NAME0001", language=Language.DE),
        ListEdition(asin="B0NAME0002", language=Language.EN),
    )
    assert entries[1].editions == (ListEdition(asin="B0NAME0003", language=None),)
    assert entries[2].editions == ()
    user_books = [body for body in api.bodies if "UserBooks" in body["query"]]
    assert [body["variables"] for body in user_books] == [
        {"user": 77, "status": 1, "offset": 0},
        {"user": 77, "status": 1, "offset": 100},
    ]
    editions = [body for body in api.bodies if "AudioEditions" in body["query"]]
    assert [len(body["variables"]["books"]) for body in editions] == [100, 3]


async def test_hardcover_own_list_and_list_choice() -> None:
    api = FakeGraphql(
        Me=ME,
        Lists={"lists": [{"id": 5, "name": "Hörbücher", "books_count": 2}]},
        ListBooks={
            "list_books": [
                {
                    "book_id": 9,
                    "date_added": "2025-11-13T10:00:00+00:00",
                    "book": {
                        "title": "Der Name des Windes",
                        "slug": None,
                        "cached_contributors": [],
                    },
                }
            ]
        },
        AudioEditions={"editions": []},
    )
    source = HardcoverListSource(client(api), list_id=5)
    assert await source.lists() == [(5, "Hörbücher", 2)]
    entries = await source.entries()
    assert [(entry.external_id, entry.title, entry.url) for entry in entries] == [
        ("9", "Der Name des Windes", None)
    ]
    assert entries[0].added_at == datetime(2025, 11, 13, 12, tzinfo=UTC)
    assert "Me" not in [body["query"].split()[1] for body in api.bodies[2:]]
