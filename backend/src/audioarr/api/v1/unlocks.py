"""Unlock a book in the library for oneself ("Freischalten", ``core/library/unlocks.py``).

With ``audiobookshelf.only_own_books`` the account of a person in Audiobookshelf sees only the
books with their tag "Angefragt von …" (``core/library/abs_access.py``). A book that is there
already, without a request of their own, gets the tag through this: the row in
``book_unlocks`` counts like a request while that setting is on
(``core/library/request_tags.py``), and a run of ``library.tag_requesters`` for that book
follows at once. Catalog hits say ``locked`` for the books this is for.

Needs ``request``: unlocking a book is asking for one that is there. The API key is nobody and
unlocks nothing. Rows are only added, like the tags.
"""

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel

from audioarr.api.deps import CurrentUserDep, JobsDep, SessionDep, SettingsStoreDep
from audioarr.api.roles import for_users
from audioarr.core.auth import AuthMethod
from audioarr.core.library.links import book_links
from audioarr.core.library.unlocks import UnlockReason, unlock
from audioarr.core.permissions import Permission
from audioarr.core.users import find_user
from audioarr.core.wishes import owned_item
from audioarr.db.models import Book
from audioarr.jobs.kinds import queue_request_tags

router = APIRouter()


class UnlockBody(BaseModel):
    book_id: int


class UnlockOut(BaseModel):
    book_id: int
    new: bool
    """``false``: unlocked before already, nothing changed."""
    library_url: str | None = None
    """The book in Audiobookshelf (AP-191): the account opens it once the tag is there,
    usually within seconds."""


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_200_OK: {"description": "unlocked before already"},
        status.HTTP_404_NOT_FOUND: {"description": "unknown book"},
        status.HTTP_409_CONFLICT: {"description": "not in the library"},
    },
)
@for_users
async def unlock_book(
    body: UnlockBody,
    response: Response,
    session: SessionDep,
    store: SettingsStoreDep,
    jobs: JobsDep,
    user: CurrentUserDep,
) -> UnlockOut:
    """Unlock a book of the library for oneself ("Freischalten"): while each person sees only
    their own books, the own account in Audiobookshelf shows it within a minute. Needs
    ``request``. 404 for an unknown book, 409 if it is not in the library (that one is
    requested instead)."""
    if not user.can(Permission.REQUEST):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Freischalten darf nur, wer anfragen darf")
    person = None if user.method is AuthMethod.API_KEY else await find_user(session, user.name)
    if person is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Freischalten gibt es nur für angemeldete Personen"
        )
    book = await session.get(Book, body.book_id)
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {body.book_id} gibt es nicht")
    if await owned_item(session, book.id) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Das Buch ist nicht in der Bibliothek, frag es an"
        )
    new = await unlock(session, person.id, [book.id], UnlockReason.BUTTON)
    if new:
        await queue_request_tags(jobs, [book.id], session=session)
    else:
        response.status_code = status.HTTP_200_OK
    await session.commit()
    links = await book_links(session, store.current.audiobookshelf, [book.id])
    return UnlockOut(book_id=book.id, new=bool(new), library_url=links.get(book.id))
