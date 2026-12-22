"""Interface for list sources (UP-20).

A source reads one list as it is now: a Goodreads shelf, the "Want to Read" books of Hardcover,
an Audible wishlist. AudioARR compares it with what it saw before; the source itself remembers
nothing and changes nothing at the other end.
"""

from datetime import datetime
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from audioarr.core.types import Language


class ListEdition(BaseModel):
    """An audiobook edition the source names for an entry, for example at Hardcover."""

    model_config = ConfigDict(frozen=True)

    asin: str
    language: Language | None = None
    """``None``: the source does not say, or it is a language AudioARR does not manage."""


class ListEntry(BaseModel):
    """One book on the list."""

    model_config = ConfigDict(frozen=True)

    external_id: str = Field(min_length=1, max_length=64)
    """Stays the same for this book at the source: Goodreads or Hardcover book id, ASIN."""
    title: str
    authors: tuple[str, ...] = ()
    isbn: str | None = None
    asin: str | None = None
    """The Audible edition itself (Audible wishlist): no search needed."""
    editions: tuple[ListEdition, ...] = ()
    """Audiobook editions the source knows for this book, tried before a search."""
    added_at: datetime | None = None
    """When it was put on the list at the source."""
    url: str | None = None
    """Where the entry can be seen at the source."""
    cover_url: str | None = None


@runtime_checkable
class ListSource(Protocol):
    """Reads one list. Failures raise an ``IntegrationError`` with a message for the UI."""

    name: str

    async def entries(self) -> list[ListEntry]: ...

    async def aclose(self) -> None: ...
