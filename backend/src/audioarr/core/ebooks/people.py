"""Who gets an e-book: the person who asked first and everyone who asked for it afterwards.

The first person owns the request (``ebook_requests.requested_by``, their limits count it), the
others follow it (``ebook_followers``). All of them see it among their books, get its messages
and, where Audiobookshelf shows each person only their own books, their tag on it. Taking a
request back lets go of one person; it ends when nobody is left.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.history import record
from audioarr.db.models import EbookFollower, EbookRequest, HistoryEvent, User


async def followers_of(session: AsyncSession, ids: Collection[int]) -> dict[int, list[str]]:
    """Logins of those who asked for each request after its owner, in the order they came."""
    found: dict[int, list[str]] = defaultdict(list)
    if ids:
        rows = await session.execute(
            select(EbookFollower.request_id, EbookFollower.login)
            .where(EbookFollower.request_id.in_(ids))
            .order_by(EbookFollower.id)
        )
        for request_id, login in rows:
            found[request_id].append(login)
    return dict(found)


async def people_of(session: AsyncSession, request: EbookRequest) -> list[str]:
    """Logins of everyone who asked for this request, its owner first."""
    followers = (await followers_of(session, [request.id])).get(request.id, [])
    return [login for login in (request.requested_by, *followers) if login]


async def readers(session: AsyncSession, requests: Collection[EbookRequest]) -> dict[int, set[str]]:
    """The people of each request who have an account in AudioARR, by the id of the request."""
    followers = await followers_of(session, [request.id for request in requests])
    people = {
        request.id: {
            login for login in (request.requested_by, *followers.get(request.id, ())) if login
        }
        for request in requests
    }
    logins = {login for names in people.values() for login in names}
    if not logins:
        return {}
    known = set(await session.scalars(select(User.login).where(User.login.in_(logins))))
    return {request_id: names & known for request_id, names in people.items() if names & known}


async def follow(session: AsyncSession, request: EbookRequest, login: str) -> bool:
    """Add someone to the request. ``False`` if they asked for it already."""
    if login in await people_of(session, request):
        return False
    session.add(EbookFollower(request_id=request.id, login=login))
    await session.flush()
    await ebook_event(
        session,
        "ebook.followed",
        f"E-Book ebenfalls angefragt: {request.title}",
        request,
        by=login,
        logins=[login],
    )
    return True


async def let_go(session: AsyncSession, request: EbookRequest, login: str) -> bool:
    """Take one person off the request. The next one becomes its owner when the owner leaves.
    ``False`` if nobody else asked for it: then the request itself has to end."""
    followers = (await followers_of(session, [request.id])).get(request.id, [])
    if login in followers:
        leaving = login
    elif followers:
        leaving = request.requested_by = followers[0]
    else:
        return False
    await session.execute(
        delete(EbookFollower).where(
            EbookFollower.request_id == request.id, EbookFollower.login == leaving
        )
    )
    await session.flush()
    return True


async def ebook_event(
    session: AsyncSession,
    event: str,
    message: str,
    request: EbookRequest,
    *,
    by: str | None = None,
    logins: Collection[str] | None = None,
    download_id: int | None = None,
    data: Mapping[str, object] | None = None,
) -> HistoryEvent:
    """Write an event of the request into the history. ``data.logins`` names its people: they
    see it live and get the personal messages (``core/notifications/personal.py``)."""
    people = await people_of(session, request) if logins is None else list(logins)
    return record(
        session,
        event,
        message,
        actor=f"user:{by}" if by else "system",
        download_id=download_id,
        data={
            "ebook_request_id": request.id,
            "requested_by": request.requested_by,
            "title": request.title,
            "logins": people,
            **(data or {}),
        },
    )
