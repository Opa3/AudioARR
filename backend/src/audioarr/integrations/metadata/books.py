"""Book databases: they know books, not audiobook editions.

Asked when Audible does not list a book (``docs/bibliothek.md``). Their hits describe a work
well enough to create it in the catalog: title, authors, sometimes series and volume number.
"""

from typing import Literal, Protocol

from pydantic import BaseModel, Field

from audioarr.core.types import Language

type BookSource = Literal["dnb", "hardcover"]


class BookHit(BaseModel):
    """A book as a book database describes it."""

    source: BookSource
    title: str
    subtitle: str | None = None
    authors: list[str] = Field(default_factory=list)
    series: str | None = None
    position: str | None = None
    language: Language | None = None
    """``None``: the database files works, not editions in a language."""
    year: int | None = None
    isbn: str | None = None
    publisher: str | None = None
    cover_url: str | None = None


class BookDatabase(Protocol):
    """``search`` returns only hits in ``language`` or without one. Failures raise an
    ``IntegrationError``; nothing found is an empty list."""

    async def search(self, query: str, *, language: Language | None = None) -> list[BookHit]: ...

    async def aclose(self) -> None: ...
