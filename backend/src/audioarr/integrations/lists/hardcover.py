"""Hardcover lists (AP-202): a reading status ("Want to Read") or an own list of the token's user.

Uses ``HardcoverClient`` with its shared limit of one request per second. A list of 100 books
costs three requests: the user, one page of books and their audiobook editions.
"""

from datetime import UTC, datetime, time
from enum import IntEnum
from urllib.parse import quote

from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationResponseError
from audioarr.integrations.lists.base import ListEdition, ListEntry
from audioarr.integrations.metadata.hardcover import HardcoverClient, HardcoverShelfBook

SYSTEM = "Hardcover"
BOOK_URL = "https://hardcover.app/books/{slug}"


class HardcoverStatus(IntEnum):
    """Reading statuses of Hardcover (``user_books.status_id``) a list can follow."""

    WANT_TO_READ = 1
    CURRENTLY_READING = 2


class HardcoverListSource:
    """Reads the books with ``status`` or, with ``list_id``, the books of that list."""

    name = SYSTEM

    def __init__(
        self,
        client: HardcoverClient,
        *,
        status: HardcoverStatus = HardcoverStatus.WANT_TO_READ,
        list_id: int | None = None,
        owns_client: bool = False,
    ) -> None:
        self._client = client
        self._status = status
        self._list_id = list_id
        self._owns_client = owns_client

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def entries(self) -> list[ListEntry]:
        if self._list_id is not None:
            books = await self._client.list_books(self._list_id)
        else:
            me = await self._client.me()
            books = await self._client.status_books(me.id, int(self._status))
        editions: dict[int, list[ListEdition]] = {}
        if books:
            for found in await self._client.audio_editions([book.book_id for book in books]):
                editions.setdefault(found.book_id, []).append(
                    ListEdition(asin=found.asin, language=_language(found.language))
                )
        return [_entry(book, editions.get(book.book_id, [])) for book in books]

    async def lists(self) -> list[tuple[int, str, int]]:
        """The own lists of the token's user: id, name, number of books."""
        me = await self._client.me()
        found = await self._client.own_lists(me.id)
        return [(entry.id, entry.name, entry.books_count) for entry in found]


def _language(code: str | None) -> Language | None:
    try:
        return Language(code) if code else None
    except ValueError:
        return None


def _entry(book: HardcoverShelfBook, editions: list[ListEdition]) -> ListEntry:
    if not book.title:
        raise IntegrationResponseError(f"{SYSTEM}: Buch {book.book_id} hat keinen Titel")
    return ListEntry(
        external_id=str(book.book_id),
        title=book.title,
        authors=book.authors,
        editions=tuple(editions),
        added_at=(
            datetime.combine(book.date_added, time(12), tzinfo=UTC) if book.date_added else None
        ),
        url=BOOK_URL.format(slug=quote(book.slug)) if book.slug else None,
    )
