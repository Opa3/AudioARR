"""Texts of the notifications. German, like the rest of what AudioARR writes for people."""

from dataclasses import dataclass

from audioarr.core.notifications.catalog import ADMIN_EVENTS
from audioarr.core.service_names import outage_page
from audioarr.db.models import HistoryEvent, Wish, WishStatus
from audioarr.integrations.notify.base import Category, Notification


@dataclass(frozen=True, slots=True)
class AdminMessage:
    category: Category
    notification: Notification


@dataclass(frozen=True, slots=True)
class RequesterMail:
    subject: str
    body: str


_FOR_SOMEBODY = frozenset({Category.APPROVAL, Category.ATTENTION, Category.REPORT})
"""Messages that say who asked for the book: somebody waits for the decision."""


def link_base(*candidates: str) -> str:
    """The first configured address of AudioARR, without a trailing slash."""
    return next((value.rstrip("/") for value in candidates if value), "")


def _path(event: HistoryEvent) -> str:
    """The page the message is about."""
    if event.event_type.startswith("report.") and event.data.get("report_id"):
        return f"/reports/{event.data['report_id']}"
    if event.wish_id is not None:
        return f"/wishes/{event.wish_id}"
    if event.event_type.startswith("ebook."):
        return "/ebooks"
    if event.event_type.startswith("service."):
        return outage_page(
            str(event.data.get("service", "")), refused=event.data.get("state") == "refused"
        )
    if event.event_type.startswith(("system.", "job.")):
        return "/system"
    return "/activity"


def admin_message(event: HistoryEvent, wish: Wish | None, *, base_url: str) -> AdminMessage | None:
    """The message for the admin channels, ``None`` if the event is not reported."""
    titles = ADMIN_EVENTS.get(event.event_type)
    if not titles:
        return None
    category = next(iter(titles))
    if event.event_type == "wish.created":
        awaiting = wish is not None and wish.status is WishStatus.AWAITING_APPROVAL
        category = Category.APPROVAL if awaiting else Category.ACTIVITY
    if event.event_type == "ebook.requested":
        category = Category.APPROVAL if event.data.get("awaiting") else Category.ACTIVITY
    message = event.message or ""
    asked_by = wish.requested_by if wish is not None else event.data.get("requested_by")
    if category in _FOR_SOMEBODY and asked_by:
        message = f"{message} (von {asked_by})"
    if event.event_type == "wish.needs_attention" and wish is not None:
        # The reason alone does not say which book it is about.
        message = f"„{wish_title(wish)}“: {message}"
    if event.event_type == "wish.created" and wish is not None and wish.note:
        # What the person asking wrote is for whoever decides about the wish.
        message = f"{message}. Hinweis: „{' '.join(wish.note.split())}“"
    path = _path(event)
    return AdminMessage(
        category=category,
        notification=Notification(
            title=titles[category],
            message=message,
            category=category,
            link=f"{base_url}{path}" if base_url else None,
            path=path,
            event_type=event.event_type,
            key=f"audioarr-history-{event.id}",
        ),
    )


def wish_title(wish: Wish) -> str:
    """Book title or series name of a wish. Relations must be loaded."""
    if wish.book is not None:
        return wish.book.title
    if wish.series is not None:
        return wish.series.name
    return f"Wunsch {wish.id}"


def requester_mail(
    event: HistoryEvent,
    wish: Wish,
    *,
    login: str,
    base_url: str,
    library_url: str | None = None,
) -> RequesterMail | None:
    """Mail to the person who wished, ``None`` if the event is not for them.

    ``library_url``: the book in Audiobookshelf, for "is there" (AP-191).
    """
    title = wish_title(wish)
    link = f"{base_url}/wishes/{wish.id}" if base_url else None
    if event.event_type in ("import.completed", "wish.found_in_library"):
        subject = f"„{title}“ ist da"
        text = f"dein Wunsch „{title}“ ist jetzt in Audiobookshelf und kann gehört werden."
        if library_url:
            text += f"\n\nIn Audiobookshelf öffnen: {library_url}"
    elif event.event_type == "wish.approved":
        subject = f"Wunsch freigegeben: „{title}“"
        text = (
            f"dein Wunsch „{title}“ wurde freigegeben. AudioARR sucht jetzt danach. Sobald es in "
            "Audiobookshelf ist, bekommst du noch eine Nachricht."
        )
    elif event.event_type == "wish.rejected":
        subject = f"Wunsch abgelehnt: „{title}“"
        reason = (event.message or "").removeprefix("Abgelehnt").lstrip(": ").strip()
        text = f"dein Wunsch „{title}“ wurde abgelehnt."
        if reason:
            text += f"\n\nGrund: {reason}"
    else:
        return None
    lines = [f"Hallo {login},", "", text]
    if link:
        lines += ["", link]
    lines += ["", "-- ", "Diese Nachricht hat AudioARR geschickt."]
    return RequesterMail(subject=f"AudioARR: {subject}", body="\n".join(lines))
