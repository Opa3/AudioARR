"""What can be done with an e-book request, and the rules for each step."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.ebooks.people import ebook_event, follow, let_go
from audioarr.core.importer.naming import clean_title, name_key, person_key
from audioarr.core.types import Language, known_day
from audioarr.db.models import EbookRequest, EbookStatus
from audioarr.integrations.metadata.base import EditionMetadata

OPEN_STATUSES = frozenset(
    {
        EbookStatus.AWAITING_APPROVAL,
        EbookStatus.SEARCHING,
        EbookStatus.NOT_FOUND,
        EbookStatus.DOWNLOADING,
        EbookStatus.FAILED,
    }
)
"""Still being worked on, or waiting for someone."""
WITHDRAWABLE = frozenset(
    {
        EbookStatus.AWAITING_APPROVAL,
        EbookStatus.SEARCHING,
        EbookStatus.NOT_FOUND,
        EbookStatus.FAILED,
    }
)
"""Nothing is downloading: the person who asked may take it back."""
NOT_COUNTED_PER_WEEK = (EbookStatus.REJECTED, EbookStatus.CANCELLED)
AWAITING_MESSAGE = "Wartet auf Freigabe durch einen Admin"


class EbookError(Exception):
    """A request cannot be created or changed. The message is shown to the user."""


class EbookExistsError(EbookError):
    def __init__(self, message: str, request_id: int) -> None:
        super().__init__(message)
        self.request_id = request_id


@dataclass(frozen=True)
class WantedEbook:
    """The book of a new request."""

    title: str
    authors: Sequence[str]
    language: Language
    series: str | None = None
    series_position: str | None = None
    year: int | None = None
    cover_url: str | None = None
    asin: str | None = None


def from_edition(metadata: EditionMetadata) -> WantedEbook:
    """The book of an audio edition of the catalog, as an e-book would be called."""
    if metadata.language is None:
        raise EbookError("Dieses Buch ist weder Deutsch noch Englisch")
    first = metadata.series[0] if metadata.series else None
    released = known_day(metadata.release_date)
    cover = metadata.cover_url
    return WantedEbook(
        title=clean_title(metadata.title, first.name if first else None),
        authors=list(metadata.authors),
        language=metadata.language,
        series=first.name if first else None,
        series_position=first.position if first else None,
        year=released.year if released else None,
        cover_url=cover if cover and cover.startswith("https://") else None,
        asin=metadata.asin or metadata.provider_id,
    )


async def find_same(session: AsyncSession, wanted: WantedEbook) -> EbookRequest | None:
    """A request for this book that is open or done: by ASIN, else by title, first author
    and language."""
    return (await find_each(session, [wanted]))[0]


async def find_each(
    session: AsyncSession, wanted: Sequence[WantedEbook]
) -> list[EbookRequest | None]:
    """``find_same`` for several books at once, in their order."""
    rows = list(
        await session.scalars(
            select(EbookRequest)
            .where(
                EbookRequest.status.in_(OPEN_STATUSES | {EbookStatus.DONE}),
                or_(
                    EbookRequest.language.in_({book.language for book in wanted}),
                    EbookRequest.asin.in_({book.asin for book in wanted if book.asin}),
                ),
            )
            .order_by(EbookRequest.id)
        )
    )
    return [next((row for row in rows if _is_same(row, book)), None) for book in wanted]


def _is_same(row: EbookRequest, wanted: WantedEbook) -> bool:
    if wanted.asin and row.asin == wanted.asin:
        return True
    return (
        row.language is wanted.language
        and name_key(row.title) == name_key(wanted.title)
        and (person_key(row.authors[0]) if row.authors else ())
        == (person_key(wanted.authors[0]) if wanted.authors else ())
    )


async def create_request(
    session: AsyncSession,
    wanted: WantedEbook,
    *,
    requested_by: str | None,
    needs_approval: bool,
) -> EbookRequest:
    """A new request, flushed. Refuses a book that is asked for already or there."""
    if not wanted.title.strip() or not name_key(wanted.title):
        raise EbookError("Der Titel fehlt")
    existing = await find_same(session, wanted)
    if existing is not None:
        message = (
            "Dieses E-Book ist schon da"
            if existing.status is EbookStatus.DONE
            else "Dieses E-Book ist schon angefragt"
        )
        raise EbookExistsError(message, existing.id)
    request = EbookRequest(
        requested_by=requested_by,
        title=wanted.title.strip(),
        authors=[name.strip() for name in wanted.authors if name.strip()],
        series=wanted.series,
        series_position=wanted.series_position,
        language=wanted.language,
        year=wanted.year,
        cover_url=wanted.cover_url,
        asin=wanted.asin,
        status=EbookStatus.AWAITING_APPROVAL if needs_approval else EbookStatus.SEARCHING,
        status_message=AWAITING_MESSAGE if needs_approval else None,
    )
    session.add(request)
    await session.flush()
    await ebook_event(
        session,
        "ebook.requested",
        f"E-Book angefragt: {request.title}",
        request,
        by=requested_by,
        data={"awaiting": True} if needs_approval else None,
    )
    return request


async def request_or_join(
    session: AsyncSession, wanted: WantedEbook, *, login: str, needs_approval: bool
) -> tuple[EbookRequest, bool]:
    """Like ``create_request``, for a person: a book someone else asked for (or that is there)
    becomes theirs too. The second value says so. Raises only when they asked for it before."""
    try:
        request = await create_request(
            session, wanted, requested_by=login, needs_approval=needs_approval
        )
    except EbookExistsError as exc:
        existing = await session.get(EbookRequest, exc.request_id)
        if existing is None or not await follow(session, existing, login):
            raise
        # Their own request would not have waited, so this one does not have to either.
        if existing.status is EbookStatus.AWAITING_APPROVAL and not needs_approval:
            await approve_request(session, existing, by=login)
        return existing, True
    return request, False


async def approve_request(session: AsyncSession, request: EbookRequest, *, by: str) -> None:
    _expect(request, {EbookStatus.AWAITING_APPROVAL}, "Die Anfrage wartet nicht auf Freigabe")
    request.status = EbookStatus.SEARCHING
    request.status_message = None
    await ebook_event(
        session, "ebook.approved", f"E-Book freigegeben: {request.title}", request, by=by
    )


async def reject_request(
    session: AsyncSession, request: EbookRequest, reason: str, *, by: str
) -> None:
    _expect(request, {EbookStatus.AWAITING_APPROVAL}, "Die Anfrage wartet nicht auf Freigabe")
    reason = " ".join(reason.split())
    request.status = EbookStatus.REJECTED
    request.status_message = f"Abgelehnt: {reason}" if reason else "Abgelehnt"
    await ebook_event(
        session,
        "ebook.rejected",
        f"E-Book abgelehnt: {request.title}",
        request,
        by=by,
        data={"reason": reason} if reason else None,
    )


async def cancel_request(session: AsyncSession, request: EbookRequest, *, by: str) -> None:
    _expect(request, OPEN_STATUSES, "Die Anfrage ist abgeschlossen")
    request.status = EbookStatus.CANCELLED
    request.status_message = None
    await ebook_event(
        session, "ebook.cancelled", f"E-Book zurückgezogen: {request.title}", request, by=by
    )


async def withdraw(session: AsyncSession, request: EbookRequest, login: str) -> bool:
    """Someone takes their request back. The book is still fetched while others want it; then
    ``False``. ``True``: they were the last one, the request is cancelled."""
    _expect(request, WITHDRAWABLE, "Die Anfrage lädt schon oder ist abgeschlossen")
    if await let_go(session, request, login):
        return False
    await cancel_request(session, request, by=login)
    return True


async def retry_request(session: AsyncSession, request: EbookRequest, *, by: str) -> None:
    """Search again, forgetting a download that led nowhere."""
    _expect(
        request,
        {EbookStatus.NOT_FOUND, EbookStatus.FAILED, EbookStatus.CANCELLED},
        "Diese Anfrage wird gerade bearbeitet oder ist erledigt",
    )
    request.status = EbookStatus.SEARCHING
    request.status_message = None
    request.download_id = None
    request.release_id = None
    request.searched_at = None


def _expect(
    request: EbookRequest, allowed: frozenset[EbookStatus] | set[EbookStatus], message: str
) -> None:
    if request.status not in allowed:
        raise EbookError(message)
