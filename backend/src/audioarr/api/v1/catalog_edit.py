"""Correct catalog entries by hand: book fields and volume numbers (used by AP-103).

The metadata assistant only suggests; its suggestions are applied here, after a person
confirmed them, like any other correction by hand.

- Book fields: the Audible fetch fills only empty fields, so a correction stays. The language
  is not editable here: open wishes, the series language and folder names depend on it.
- Volume numbers: a fetch of the series from Audible would overwrite them, so a number set
  here is locked (``position_locked``) until it is unlocked again.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from audioarr.api.deps import CurrentUserDep, SessionDep, SettingsStoreDep
from audioarr.api.v1.catalog import BookDetail, SeriesDetail, get_book, get_series
from audioarr.core.catalog import POSITION_PATTERN, clean_position, position_sort
from audioarr.core.history import record
from audioarr.db.models import Book, SeriesBook

router = APIRouter()


class BookChanges(BaseModel):
    """Only the fields that are sent change. ``null`` empties a field (not the title)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=500)
    subtitle: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=20_000)
    release_date: date | None = None


class PositionChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position: str | None = Field(default=None, pattern=POSITION_PATTERN)
    """Volume number such as ``"3"``, ``"2.5"`` or ``"1-3"``; ``null``: no number. Left out:
    the number stays as it is."""
    locked: bool = True
    """``false``: the next fetch from Audible decides the number again."""


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


@router.patch("/books/{book_id}")
async def change_book(
    book_id: int,
    changes: Annotated[BookChanges, Body()],
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> BookDetail:
    """Correct title, subtitle, description or release date of a book."""
    book = await session.get(Book, book_id)
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {book_id} gibt es nicht")
    sent = changes.model_dump(exclude_unset=True)
    if "title" in sent and not _clean(sent["title"]):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Der Titel darf nicht leer sein")
    changed: list[str] = []
    for name, value in sent.items():
        new = _clean(value) if isinstance(value, str) or value is None else value
        if getattr(book, name) != new:
            setattr(book, name, new)
            changed.append(name)
    if changed:
        record(
            session,
            "book.edited",
            f"Angaben zu „{book.title}“ geändert: {', '.join(changed)}",
            actor=user.name,
            data={"fields": changed},
            book_id=book.id,
        )
        await session.commit()
    return await get_book(book_id, session, store)


@router.patch("/series/{series_id}/books/{book_id}")
async def change_position(
    series_id: int,
    book_id: int,
    change: Annotated[PositionChange, Body()],
    session: SessionDep,
    store: SettingsStoreDep,
    user: CurrentUserDep,
) -> SeriesDetail:
    """Set the volume number of a book in a series, kept against later fetches."""
    link = await session.scalar(
        select(SeriesBook).where(SeriesBook.series_id == series_id, SeriesBook.book_id == book_id)
    )
    if link is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Buch {book_id} gehört nicht zur Serie {series_id}"
        )
    before = (link.position, link.position_locked)
    if "position" in change.model_fields_set:
        position = clean_position(change.position)
        link.position = position
        link.position_sort = position_sort(position)
    link.position_locked = change.locked
    if (link.position, link.position_locked) != before:
        book = await session.get_one(Book, book_id)
        message = (
            f"Band von „{book.title}“ auf {link.position or 'keinen'} gesetzt"
            if link.position_locked
            else f"Band von „{book.title}“ wieder von Audible"
        )
        record(
            session,
            "series.position_changed",
            message,
            actor=user.name,
            data={"position": link.position, "before": before[0], "locked": link.position_locked},
            series_id=series_id,
            book_id=book_id,
        )
        await session.commit()
    return await get_series(series_id, session, store)
