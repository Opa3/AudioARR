"""Problem reports (AP-174), like the issues in Seerr.

Someone reports a problem with a book (reason and free text), and the report becomes a small
conversation between them and the admins. An admin can **search again**: the release the book
came from goes to the blocklist, and a replacement wish looks for another one that takes the
place of the old folder, like an upgrade (``core/upgrades.py``), only that it need not be
better. The reporter follows the replacement ("notify me"), so they hear when it is there.

What the reporter hears about (AP-192): ``report.replied`` (an admin answered) and
``report.resolved``, with the recipients in ``data.logins``. Admins hear about
``report.created`` over the admin channels.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.blocklist import block_release
from audioarr.core.history import record
from audioarr.core.upgrades import wish_upgrade
from audioarr.core.wishes import WishError, owned_item
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Download,
    ImportJob,
    LibraryItem,
    ProblemReport,
    ProblemReportMessage,
    Release,
    ReportReason,
    ReportStatus,
    User,
    Wish,
    WishFollower,
)

REASON_TEXT = {
    ReportReason.WRONG_BOOK: "falsches Buch",
    ReportReason.BROKEN_FILE: "kaputte Datei",
    ReportReason.WRONG_LANGUAGE: "falsche Sprache",
    ReportReason.CHAPTERS: "Kapitel fehlen oder sind falsch",
    ReportReason.QUALITY: "schlechte Qualität",
    ReportReason.OTHER: "sonstiges",
}
"""German, like the history and the blocklist."""


class ReportError(Exception):
    """A step that is not possible for this report. The message is for people."""


def _actor(login: str) -> str:
    return f"user:{login}"


async def create_report(
    session: AsyncSession,
    book: Book,
    *,
    reason: ReportReason,
    text: str,
    by: str,
    wish: Wish | None = None,
) -> ProblemReport:
    """Report a problem with ``book``. Flushes, does not commit."""
    item = await owned_item(session, book.id)
    report = ProblemReport(
        book_id=book.id,
        library_item_id=item.id if item is not None else None,
        wish_id=wish.id if wish is not None else None,
        title=book.title[:500],
        reason=reason,
        text=text.strip(),
        status=ReportStatus.OPEN,
        reported_by=by,
    )
    session.add(report)
    await session.flush()
    record(
        session,
        "report.created",
        f"Problem gemeldet: {book.title} ({REASON_TEXT[reason]}, von {by})",
        actor=_actor(by),
        book_id=book.id,
        wish_id=report.wish_id,
        data={"report_id": report.id, "reason": reason.value},
    )
    return report


async def add_message(
    session: AsyncSession, report: ProblemReport, *, by: str, text: str, from_admin: bool
) -> ProblemReportMessage:
    """A message in the conversation. An admin's answer notifies the reporter (unless it is
    their own report). Flushes, does not commit."""
    message = ProblemReportMessage(
        report_id=report.id, author=by, from_admin=from_admin, text=text.strip()
    )
    session.add(message)
    report.updated_at = utcnow()
    if from_admin and by != report.reported_by:
        record(
            session,
            "report.replied",
            f"Antwort auf die Meldung zu {report.title}",
            actor=_actor(by),
            book_id=report.book_id,
            data={
                "report_id": report.id,
                "logins": [report.reported_by],
                "reply": message.text,
            },
        )
    elif not from_admin:
        record(
            session,
            "report.commented",
            f"{by} hat auf die Meldung zu {report.title} geantwortet",
            actor=_actor(by),
            book_id=report.book_id,
            data={"report_id": report.id},
        )
    await session.flush()
    return message


async def resolve_report(
    session: AsyncSession, report: ProblemReport, *, by: str, text: str = ""
) -> None:
    """Mark the report as done, optionally with a last message. Flushes, does not commit."""
    if report.status is ReportStatus.RESOLVED:
        return
    text = text.strip()
    if text:
        session.add(
            ProblemReportMessage(
                report_id=report.id, author=by, from_admin=by != report.reported_by, text=text
            )
        )
    report.status = ReportStatus.RESOLVED
    report.resolved_by = by
    report.resolved_at = utcnow()
    if by != report.reported_by:
        record(
            session,
            "report.resolved",
            f"Meldung zu {report.title} erledigt",
            actor=_actor(by),
            book_id=report.book_id,
            data={"report_id": report.id, "logins": [report.reported_by], "reply": text},
        )
    await session.flush()


async def reopen_report(session: AsyncSession, report: ProblemReport, *, by: str) -> None:
    if report.status is ReportStatus.OPEN:
        return
    report.status = ReportStatus.OPEN
    report.resolved_by = None
    report.resolved_at = None
    record(
        session,
        "report.reopened",
        f"Meldung zu {report.title} wieder offen",
        actor=_actor(by),
        book_id=report.book_id,
        data={"report_id": report.id},
    )
    await session.flush()


async def reported_release(
    session: AsyncSession, item: LibraryItem
) -> tuple[Release, Download] | None:
    """The release (and its download) a library folder came from, if AudioARR loaded it."""
    job = await session.get(ImportJob, item.import_job_id) if item.import_job_id else None
    download = await session.get(Download, job.download_id) if job and job.download_id else None
    if download is None or download.release_id is None:
        return None
    release = await session.get(Release, download.release_id)
    return (release, download) if release is not None else None


async def search_again(session: AsyncSession, report: ProblemReport, *, by: str) -> Wish:
    """Block the reported release and wish a replacement for the folder. Flushes, does not
    commit; the caller starts the search. Raises ``ReportError``."""
    book = await session.get(Book, report.book_id) if report.book_id else None
    if book is None:
        raise ReportError("Das Buch gibt es nicht mehr")
    item = (
        await session.get(LibraryItem, report.library_item_id) if report.library_item_id else None
    )
    if item is None or item.is_missing:
        item = await owned_item(session, book.id)
    if item is None:
        raise ReportError(f"„{book.title}“ ist nicht in der Bibliothek")
    reason = f"Problem gemeldet: {REASON_TEXT[report.reason]}"
    found = await reported_release(session, item)
    if found is not None:
        release, download = found
        await block_release(session, release, reason, download=download, by=by)
    try:
        wish = await wish_upgrade(
            session, book, requested_by=by, reason=reason, item=item, check_quality=False
        )
    except WishError as exc:
        raise ReportError(str(exc)) from exc
    report.replacement_wish_id = wish.id
    reporter = await session.scalar(select(User).where(User.login == report.reported_by))
    if reporter is not None and reporter.login != by:
        session.add(WishFollower(wish_id=wish.id, user_id=reporter.id, notify=True))
    text = (
        "Neu gesucht: Das Release ist gesperrt, AudioARR sucht ein anderes und ersetzt den Ordner."
        if found is not None
        else "Neu gesucht: AudioARR sucht ein anderes Release und ersetzt den Ordner."
    )
    session.add(
        ProblemReportMessage(report_id=report.id, author="system", from_admin=True, text=text)
    )
    report.updated_at = utcnow()
    record(
        session,
        "report.search_again",
        f"Meldung zu {book.title}: neu gesucht",
        actor=_actor(by),
        book_id=book.id,
        wish_id=wish.id,
        data={"report_id": report.id, "blocked": found is not None},
    )
    await session.flush()
    return wish
