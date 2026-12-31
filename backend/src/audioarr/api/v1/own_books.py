"""Books Audible does not sell, for a folder without a book: hits of the book databases, and
the book a person creates from such a hit or from the folder itself."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, StringConstraints, field_validator

from audioarr.api.deps import AdaptersDep, CurrentUserDep, SessionDep, SettingsStoreDep
from audioarr.api.v1.inventory import LinkResult
from audioarr.core.catalog import OwnBook, add_own_book, clean_position
from audioarr.core.importer.naming import without_language_suffix
from audioarr.core.library.inventory import link_by_hand
from audioarr.core.library.other_sources import search_other_sources
from audioarr.core.library.review import check_library
from audioarr.core.types import Language
from audioarr.db.base import utcnow
from audioarr.db.models import LibraryItem
from audioarr.integrations.metadata.books import BookHit, BookSource

router = APIRouter()

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class OwnBookRequest(BaseModel):
    """The book a folder holds, when Audible does not list it."""

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    authors: list[Name] = Field(min_length=1, max_length=20)
    language: Language
    series: str | None = Field(default=None, max_length=255)
    position: str | None = Field(default=None, max_length=32)
    """Volume number in the series; ignored without a series."""
    isbn: str | None = Field(default=None, max_length=32)
    publisher: str | None = Field(default=None, max_length=255)
    cover_url: str | None = Field(default=None, max_length=2048, pattern=r"^https://")
    source: BookSource | None = None
    """The book database the data came from."""

    @field_validator("series")
    @classmethod
    def _series_name(cls, value: str | None) -> str | None:
        """Without the language suffix of a folder ("(DE)"): the language is its own field."""
        return without_language_suffix(" ".join((value or "").split())) or None

    @field_validator("position")
    @classmethod
    def _volume(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        position = clean_position(value)
        if position is None:
            raise ValueError("a volume number such as 3, 2.5 or 1-3")
        return position


class OwnBookResult(LinkResult):
    title: str
    """The title of the book the folder is linked to now."""
    created: bool
    """``False``: the catalog had this book already (same volume or same title)."""


@router.post("/items/{item_id}/own-book")
async def create_own_book(
    item_id: int,
    body: OwnBookRequest,
    session: SessionDep,
    user: CurrentUserDep,
    store: SettingsStoreDep,
) -> OwnBookResult:
    """Create the book of a folder without a book and link the two."""
    item = await session.get(LibraryItem, item_id)
    if item is None or item.is_missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Ordner {item_id} gibt es nicht")
    if item.book_id is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Der Ordner hat schon ein Buch")
    book, edition, created = await add_own_book(
        session,
        OwnBook(
            title=body.title,
            authors=body.authors,
            language=body.language,
            series=body.series,
            position=body.position if body.series else None,
            isbn=body.isbn,
            publisher=body.publisher,
            cover_url=body.cover_url,
            source=body.source,
        ),
    )
    edition_id = edition.id if edition else None
    fulfilled = await link_by_hand(session, item, book.id, edition_id, by=user.name)
    # The book is known now: where it belongs may have changed (UP-24).
    await check_library(session, store.current.library, now=utcnow())
    await session.commit()
    return OwnBookResult(
        id=item.id,
        path=item.path,
        book_id=book.id,
        edition_id=edition_id,
        wishes_fulfilled=fulfilled,
        title=book.title,
        created=created,
    )


class OtherSources(BaseModel):
    hits: list[BookHit]
    problems: list[str]
    """Why a database did not answer."""


@router.get("/other-sources")
async def other_sources(
    store: SettingsStoreDep,
    adapters: AdaptersDep,
    query: Annotated[str, Query(min_length=2, max_length=200)],
    language: Language | None = None,
) -> OtherSources:
    """Books matching ``query`` in the other book databases: the German National Library,
    and Hardcover if it is set up and switched on."""
    hits, problems = await search_other_sources(
        query, language, settings=store.current.hardcover, adapters=adapters
    )
    return OtherSources(hits=hits, problems=problems)
