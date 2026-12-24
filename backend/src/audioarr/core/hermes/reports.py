"""What AudioARR tells the agent about the requests it follows.

Like every notification, a report starts from a history event. Only events of followed
requests are reported (``follow.py``), with ``hermes.all_requests`` those of every request, and
only those a person in a chat wants to hear:

- the book is in Audiobookshelf,
- the first search found nothing (AudioARR keeps searching), and later that it found something,
- the wished edition does not exist and the language model suggests the one in the other
  language: a question the person answers through the agent,
- AudioARR or an admin asks something else about a request the agent made
  (``core/questions.py``: for example only abridged, comes out later, already in the library,
  not found for long), and once more a week later if nobody answered: answered through the
  agent too,
- the request took the edition in the fallback language by itself,
- a problem (import needs a decision or failed, download gone or failed),
- someone cancelled or rejected the request.

While the agent decides what waits for an admin (``decisions.decides``), it also hears, for
every request: an import that stopped or failed, and a request that waits for approval. Those
reports carry the options of ``get_decision`` (``decision``), and a stopped import of a followed
request is reported that way instead of as a problem.

E-book requests (``ebooks.py``) are reported by the same rules, with ``ebook_request_id`` in place
of ``request_id``: the e-book can be read, the first search found nothing, it is found after all, a
problem, cancelled, rejected (``EBOOK_KINDS``).

An outage of a service, and its end, is reported whatever the agent follows
(``SERVICE_EVENTS``).

Questions go only to the agent whose request it is: with ``hermes.all_requests`` too, only for
the requests it follows. While the agent tells people apart (``caller.py``), those of its admins
count as its own.

"Nothing found" is no history event of its own, so ``record_not_found`` writes one
(``wish.not_found``) the first time a request stands without a release: once for every request
of a person (the recap of the request app reads the first one, ``core/recap.py``), and for a
request the agent hears about once that is meant for the agent (``data.for_agent``): the same
event when the agent listened already, else one more once it follows and listens. Only those
are reported, and only after one of those is "found after all" news.

Each report carries a finished sentence (``text``) in the language of the settings, so the
agent can pass it on without thinking, and the facts next to it for an agent that words the
message itself.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.hermes.base import compact
from audioarr.core.hermes.caller import agent_logins
from audioarr.core.hermes.decisions import REMINDER_EVENT, Reason, decides, decision_report
from audioarr.core.hermes.follow import FOLLOW_EVENT, followed_ebooks, is_followed
from audioarr.core.hermes.words import quoted
from audioarr.core.history import record
from audioarr.core.library.links import book_links, ebook_link
from audioarr.core.notifications.messages import wish_title
from audioarr.core.question_state import still_open
from audioarr.core.question_words import answer_words, question_sentence
from audioarr.core.service_names import SERVICE_NAMES, outage_page
from audioarr.core.settings import AppSettings, HermesLanguage, HermesSettings
from audioarr.core.system.checks import Reach
from audioarr.core.types import Language
from audioarr.core.wishes import OPEN_STATUSES, owned_item
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    EbookRequest,
    EbookStatus,
    FallbackState,
    HistoryEvent,
    NotificationDelivery,
    QuestionAnswer,
    QuestionReason,
    QuestionState,
    User,
    Wish,
    WishQuestion,
    WishStatus,
)
from audioarr.integrations.notify.base import Channel

NOT_FOUND_EVENT = "wish.not_found"
FOR_AGENT = "for_agent"
"""Key in ``data`` of a ``wish.not_found`` that the agent hears."""
SOURCE = "audioarr"
ANSWER_TOOL = "answer_language_question"
"""Tool the agent answers a question about the other language with (``tools.py``)."""
ANSWER_QUESTION_TOOL = "answer_question"
"""Tool the agent answers the other questions of a request with (``tools.py``)."""
ASKED_EVENTS = frozenset({"wish.asked", "wish.question_reminded"})
NOT_IN_CHAT = frozenset({QuestionReason.OTHER_LANGUAGE, QuestionReason.NOT_POSSIBLE})
"""Questions the agent hears otherwise: the other language as ``wish.fallback_found`` (as a
``wish.asked`` only when it did not hear that one, ``_asked``), "geht gerade nicht" as the
rejection with its reason."""
FALLBACK_FOUND_EVENT = "wish.fallback_found"
AGENT_RECIPIENT = "agent"
"""Recipient of the deliveries to the agent (``NotificationDelivery``, ``jobs/notify.py``)."""
_SENT = "sent"
"""``NotificationDelivery.status`` of a message that arrived (``jobs/notify.py``)."""

_DEFAULT_NOT_FOUND = "Kein passendes Release gefunden"
"""How the search words "nothing there" (``jobs/pipeline.py``). Anything else in the status of
a request without a release is worth telling: a release to pick by hand, a failed search."""
_NO_EBOOK = "Noch kein passendes E-Book gefunden"
"""The same for an e-book (``jobs/ebooks.py``)."""
_STILL_SEARCHING = frozenset({WishStatus.PENDING, WishStatus.SEARCHING})


SERVICE_EVENTS = frozenset({"service.down", "service.up"})
"""What the agent hears whatever it follows: with a service away, nothing it asked for moves
(``core/system/outages.py``)."""


class Kind(StrEnum):
    AVAILABLE = "available"
    NOT_FOUND = "not_found"
    DOWNLOADING = "downloading"
    """Found after all. Only reported after ``not_found``."""
    QUESTION = "question"
    OTHER_LANGUAGE = "other_language"
    """The request took the edition in the fallback language."""
    PROBLEM = "problem"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    DECISION = "decision"
    """An import stopped or failed and waits for an admin (``decisions.py``)."""
    APPROVAL = "approval"
    """A request waits for approval (``decisions.py``)."""
    SERVICE = "service"
    """A service is away, refuses the access, or is back."""
    TEST = "test"


EVENT_KINDS: dict[str, Kind] = {
    "import.completed": Kind.AVAILABLE,
    "wish.found_in_library": Kind.AVAILABLE,
    NOT_FOUND_EVENT: Kind.NOT_FOUND,
    "release.grabbed": Kind.DOWNLOADING,
    FALLBACK_FOUND_EVENT: Kind.QUESTION,
    "wish.asked": Kind.QUESTION,
    "wish.question_reminded": Kind.QUESTION,
    "wish.fell_back": Kind.OTHER_LANGUAGE,
    "import.needs_attention": Kind.PROBLEM,
    "import.failed": Kind.PROBLEM,
    "download.missing": Kind.PROBLEM,
    "download.failed": Kind.PROBLEM,
    "download.healed": Kind.PROBLEM,
    "wish.cancelled": Kind.CANCELLED,
    "wish.rejected": Kind.REJECTED,
}
"""History event → what the agent hears."""

EBOOK_NOT_FOUND_EVENT = "ebook.not_found"
"""Written for the agent only (``record_ebooks_not_found``)."""
EBOOK_KINDS: dict[str, Kind] = {
    "ebook.available": Kind.AVAILABLE,
    EBOOK_NOT_FOUND_EVENT: Kind.NOT_FOUND,
    "ebook.grabbed": Kind.DOWNLOADING,
    "ebook.failed": Kind.PROBLEM,
    "ebook.cancelled": Kind.CANCELLED,
    "ebook.rejected": Kind.REJECTED,
}
"""History event about an e-book request → what the agent hears. They have no wish, the request is
in ``data.ebook_request_id`` (``core/ebooks/people.py``)."""
_NEW_EBOOK = timedelta(days=1)
"""With ``hermes.all_requests``, "nothing found" is told about e-book requests this young that the
agent does not follow: switching it on says nothing about the old ones."""

ADMIN_EVENTS = frozenset(
    {"import.needs_attention", "import.failed", "wish.created", REMINDER_EVENT}
)
"""What the agent hears about every request while it decides (``decides``)."""

_WHOLE_REQUEST = frozenset({Kind.CANCELLED, Kind.REJECTED})
"""Reported for the request itself, not for each volume of a series request."""

_ADJECTIVE = {
    HermesLanguage.DE: {Language.DE: "deutsche", Language.EN: "englische"},
    HermesLanguage.EN: {Language.DE: "German", Language.EN: "English"},
}

_TEXTS: dict[HermesLanguage, dict[str, str]] = {
    HermesLanguage.DE: {
        "available": "„{title}“ ist fertig und liegt in Audiobookshelf.",
        "not_found": (
            "Für „{title}“ habe ich noch kein passendes Release gefunden. AudioARR sucht "
            "regelmäßig weiter, ich melde mich, sobald es klappt."
        ),
        "not_found_detail": "Bei „{title}“ geht es noch nicht weiter: {message}",
        "not_found_series": (
            "Für {missing} von {total} Bänden von „{title}“ habe ich noch nichts gefunden. "
            "AudioARR sucht regelmäßig weiter."
        ),
        "downloading": "Jetzt gefunden: „{title}“ wird geladen.",
        "question": (
            "„{title}“ habe ich in der gewünschten Sprache nicht gefunden. Es gibt die "
            "{adjective} Ausgabe „{other}“. Soll ich die nehmen? (Anfrage {id})"
        ),
        "other_language": (
            "„{preferred}“ war nicht zu finden, ich lade stattdessen die {adjective} Ausgabe "
            "„{title}“."
        ),
        "problem": "Problem bei „{title}“: {message}",
        "needs_decision": "Das braucht eine Entscheidung in AudioARR.",
        "cancelled": "Die Anfrage „{title}“ wurde abgebrochen.",
        "rejected": "Die Anfrage „{title}“ wurde abgelehnt.",
        "reason": "Grund: {reason}",
        "asked": "{question} (Anfrage {id})",
        "asked_again": "Noch offen: {question} (Anfrage {id})",
        "service_down": "{service} ist nicht erreichbar.",
        "service_refused": "{service} lässt AudioARR nicht herein.",
        "service_up": "{service} ist wieder erreichbar.",
        "ebook_available": "Das E-Book „{title}“ ist da.",
        "ebook_available_abs": "Das E-Book „{title}“ ist fertig und liegt in Audiobookshelf.",
        "ebook_not_found": (
            "Für das E-Book „{title}“ habe ich noch nichts Passendes gefunden. AudioARR sucht "
            "regelmäßig weiter, ich melde mich, sobald es klappt."
        ),
        "ebook_not_found_detail": "Beim E-Book „{title}“ geht es noch nicht weiter: {message}",
        "ebook_downloading": "Jetzt gefunden: Das E-Book „{title}“ wird geladen.",
        "ebook_problem": "Problem beim E-Book „{title}“: {message}",
        "ebook_cancelled": "Die Anfrage für das E-Book „{title}“ wurde abgebrochen.",
        "ebook_rejected": "Die Anfrage für das E-Book „{title}“ wurde abgelehnt.",
        "reminder": "Zur Erinnerung: {text}",
        "test": "AudioARR ist mit dem Agenten verbunden. So kommen Rückmeldungen zu Anfragen an.",
    },
    HermesLanguage.EN: {
        "available": "“{title}” is done and waiting in Audiobookshelf.",
        "not_found": (
            "I have not found a fitting release of “{title}” yet. AudioARR keeps searching, "
            "I will tell you as soon as it works out."
        ),
        "not_found_detail": "“{title}” is not moving on yet: {message}",
        "not_found_series": (
            "I have found nothing yet for {missing} of {total} volumes of “{title}”. "
            "AudioARR keeps searching."
        ),
        "downloading": "Found it: “{title}” is downloading now.",
        "question": (
            "I could not find “{title}” in the language you asked for. There is the "
            "{adjective} edition “{other}”. Shall I take that one? (request {id})"
        ),
        "other_language": (
            "“{preferred}” could not be found, I am downloading the {adjective} edition "
            "“{title}” instead."
        ),
        "problem": "Problem with “{title}”: {message}",
        "needs_decision": "This needs a decision in AudioARR.",
        "cancelled": "The request “{title}” was cancelled.",
        "rejected": "The request “{title}” was rejected.",
        "reason": "Reason: {reason}",
        "asked": "{question} (request {id})",
        "asked_again": "Still open: {question} (request {id})",
        "service_down": "{service} is not reachable.",
        "service_refused": "{service} does not let AudioARR in.",
        "service_up": "{service} is reachable again.",
        "ebook_available": "The e-book “{title}” is there.",
        "ebook_available_abs": "The e-book “{title}” is done and waiting in Audiobookshelf.",
        "ebook_not_found": (
            "I have not found anything fitting for the e-book “{title}” yet. AudioARR keeps "
            "searching, I will tell you as soon as it works out."
        ),
        "ebook_not_found_detail": "The e-book “{title}” is not moving on yet: {message}",
        "ebook_downloading": "Found it: the e-book “{title}” is downloading now.",
        "ebook_problem": "Problem with the e-book “{title}”: {message}",
        "ebook_cancelled": "The request for the e-book “{title}” was cancelled.",
        "ebook_rejected": "The request for the e-book “{title}” was rejected.",
        "reminder": "A reminder: {text}",
        "test": "AudioARR is connected to the agent. This is how news about requests arrive.",
    },
}


@dataclass(frozen=True, slots=True)
class Report:
    kind: Kind
    text: str
    """The whole message as a sentence, ready to be passed on."""
    payload: dict[str, Any]
    """What goes to the webhook: ``text`` and the facts."""


def wanted(event: HistoryEvent, settings: HermesSettings) -> bool:
    """Whether ``event`` may become a report. Whether its request is followed is decided when
    sending."""
    if not settings.webhook_enabled:
        return False
    if event.event_type in SERVICE_EVENTS:
        return True
    if event.event_type in EBOOK_KINDS:
        return event.data.get("ebook_request_id") is not None
    if event.wish_id is None:
        return False
    return event.event_type in EVENT_KINDS or (
        event.event_type in ADMIN_EVENTS and decides(settings)
    )


def test_payload(settings: HermesSettings) -> dict[str, Any]:
    """The message of the connection test, in the shape of a report."""
    return {
        "source": SOURCE,
        "event_type": "test",
        "kind": Kind.TEST.value,
        "text": _TEXTS[settings.language]["test"],
        "language": settings.language.value,
    }


async def report_for(
    session: AsyncSession,
    event: HistoryEvent,
    wish: Wish | None,
    settings: AppSettings,
    *,
    base_url: str,
) -> Report | None:
    """The report of ``event`` for the agent, ``None`` if it gets none.

    ``wish`` needs ``book``, ``series`` and ``parent`` loaded.
    """
    hermes = settings.hermes
    if not hermes.webhook_enabled:
        return None
    if event.event_type in SERVICE_EVENTS:
        return _service_report(event, hermes, base_url=base_url)
    if event.event_type in EBOOK_KINDS:
        return await _ebook_report(session, event, settings, base_url=base_url)
    if wish is None:
        return None
    if event.event_type in ADMIN_EVENTS and decides(hermes):
        return await _decision(session, event, wish, hermes, base_url=base_url)
    kind = EVENT_KINDS.get(event.event_type)
    if kind is None:
        return None
    if kind in _WHOLE_REQUEST and wish.parent_id is not None:
        return None
    if not await is_followed(session, wish) and (not hermes.all_requests or kind is Kind.QUESTION):
        return None

    language = hermes.language
    texts = _TEXTS[language]
    title = quoted(wish_title(wish))
    facts: dict[str, Any] = {}
    if kind is Kind.AVAILABLE:
        text = texts["available"].format(title=title)
        if wish.book_id is not None:
            links = await book_links(session, settings.audiobookshelf, [wish.book_id])
            if links.get(wish.book_id):
                facts["library_url"] = links[wish.book_id]
                text = f"{text} {links[wish.book_id]}"
    elif kind is Kind.NOT_FOUND:
        if not event.data.get(FOR_AGENT):
            return None  # written for the person while the agent did not listen
        text = _not_found_text(texts, event, title)
    elif kind is Kind.DOWNLOADING:
        if not await _reported_not_found(session, wish.id, before=event.id):
            return None
        text = texts["downloading"].format(title=title)
    elif kind is Kind.QUESTION and event.event_type in ASKED_EVENTS:
        asked = await _asked(session, event, wish, hermes)
        if asked is None:
            return None
        if asked.reason is QuestionReason.OTHER_LANGUAGE:
            # Not heard as wish.fallback_found: asked the way the agent knows it from there.
            offered = await session.get(Book, asked.offer_book_id or 0)
            if offered is None:
                return None
            text = question_text(hermes, wish, offered)
            facts["question"] = question_facts(offered, text)
        else:
            text = asked_text(hermes, asked, wish, again=event.event_type != "wish.asked")
            facts["question"] = asked_facts(hermes, asked, text)
    elif kind is Kind.QUESTION:
        offered = await _open_question(session, event, wish, hermes)
        if offered is None:
            return None
        adjective = _ADJECTIVE[language][offered.language]
        text = texts["question"].format(
            title=title, adjective=adjective, other=quoted(offered.title), id=wish.id
        )
        facts["question"] = question_facts(offered, text)
    elif kind is Kind.OTHER_LANGUAGE:
        preferred_id = event.data.get("preferred_book_id")
        preferred = await session.get(Book, preferred_id) if preferred_id else None
        book = wish.book
        if book is None:
            return None
        text = texts["other_language"].format(
            preferred=quoted(preferred.title) if preferred is not None else title,
            adjective=_ADJECTIVE[language][book.language],
            title=quoted(book.title),
        )
    elif kind is Kind.PROBLEM:
        text = texts["problem"].format(title=title, message=event.message or "")
        if event.event_type == "import.needs_attention":
            text = f"{text.rstrip('.')}. {texts['needs_decision']}"
    elif kind is Kind.CANCELLED:
        if event.actor in {f"user:{login}" for login in await agent_logins(session, hermes)}:
            return None  # cancelled through the agent: it knows
        text = texts["cancelled"].format(title=title)
    else:
        text = texts["rejected"].format(title=title)
        reason = (event.message or "").removeprefix("Abgelehnt").lstrip(": ").strip()
        if reason:
            text = f"{text} {texts['reason'].format(reason=reason)}"

    link = f"{base_url}/wishes/{wish.id}" if base_url else None
    if link and kind is Kind.PROBLEM:
        text = f"{text} {link}"
    payload: dict[str, Any] = {
        "source": SOURCE,
        "event_type": f"request.{kind.value}",
        "kind": kind.value,
        "text": text,
        "language": language.value,
        "request_id": wish.id,
        "series_request_id": wish.parent_id,
        "title": wish_title(wish),
        "status": wish.status.value,
        "message": event.message,
        "link": link,
        **facts,
    }
    return Report(kind=kind, text=text, payload=payload)


def _service_report(event: HistoryEvent, settings: HermesSettings, *, base_url: str) -> Report:
    """A service went away or is back, in the shape Filmarr reports it."""
    data = event.data
    service = str(data.get("service") or "")
    name = SERVICE_NAMES.get(service) or str(data.get("name") or "?")
    down = event.event_type == "service.down"
    refused = down and data.get("state") == Reach.REFUSED.value
    key = "service_up" if not down else "service_refused" if refused else "service_down"
    text = _TEXTS[settings.language][key].format(service=name)
    link = f"{base_url}{outage_page(service, refused=refused)}" if base_url and down else None
    if link:
        text = f"{text} {link}"
    payload = {
        "source": SOURCE,
        "event_type": event.event_type,
        "kind": Kind.SERVICE.value,
        "text": text,
        "language": settings.language.value,
        "message": event.message,
        "link": link,
        "service": compact(
            {
                "kind": service or None,
                "name": name,
                "state": str(data.get("state") or "down") if down else "ok",
                "since": data.get("since"),
                "problem": (data.get("error") or None) if down else None,
            }
        ),
    }
    return Report(kind=Kind.SERVICE, text=text, payload=payload)


async def _ebook_report(
    session: AsyncSession, event: HistoryEvent, settings: AppSettings, *, base_url: str
) -> Report | None:
    """What becomes of an e-book request the agent follows (``EBOOK_KINDS``)."""
    hermes = settings.hermes
    request = await session.get(EbookRequest, event.data.get("ebook_request_id") or 0)
    if request is None:
        return None
    if not hermes.all_requests and not await followed_ebooks(session, [request.id]):
        return None
    kind = EBOOK_KINDS[event.event_type]
    texts = _TEXTS[hermes.language]
    title = quoted(request.title)
    message = event.message or ""
    library_url = None
    if kind is Kind.AVAILABLE:
        library_url = ebook_link(settings.audiobookshelf, request.abs_item_id)
        text = texts["ebook_available_abs" if request.abs_item_id else "ebook_available"]
        text = text.format(title=title)
        if library_url:
            text = f"{text} {library_url}"
    elif kind is Kind.NOT_FOUND:
        plain = not message or message.startswith(_NO_EBOOK)
        text = texts["ebook_not_found" if plain else "ebook_not_found_detail"].format(
            title=title, message=message
        )
    elif kind is Kind.DOWNLOADING:
        if not await _told_no_ebook(session, request.id, before=event.id):
            return None
        text = texts["ebook_downloading"].format(title=title)
    elif kind is Kind.PROBLEM:
        text = texts["ebook_problem"].format(title=title, message=message)
    elif kind is Kind.CANCELLED:
        if event.actor in {f"user:{login}" for login in await agent_logins(session, hermes)}:
            return None  # cancelled through the agent: it knows
        text = texts["ebook_cancelled"].format(title=title)
    else:
        text = texts["ebook_rejected"].format(title=title)
        if event.data.get("reason"):
            text = f"{text} {texts['reason'].format(reason=event.data['reason'])}"
    link = f"{base_url}/ebooks" if base_url else None
    if link and kind is Kind.PROBLEM:
        text = f"{text} {link}"
    payload: dict[str, Any] = {
        "source": SOURCE,
        "event_type": f"request.{kind.value}",
        "kind": kind.value,
        "text": text,
        "language": hermes.language.value,
        "ebook_request_id": request.id,
        "title": request.title,
        "status": request.status.value,
        "message": event.message,
        "link": link,
    }
    if library_url:
        payload["library_url"] = library_url
    return Report(kind=kind, text=text, payload=payload)


async def _told_no_ebook(session: AsyncSession, request_id: int, *, before: int) -> bool:
    """Whether the agent heard "nothing found" about this e-book before event ``before``."""
    found = await session.scalar(
        select(HistoryEvent.id)
        .where(
            HistoryEvent.event_type == EBOOK_NOT_FOUND_EVENT,
            HistoryEvent.data["ebook_request_id"].as_integer() == request_id,
            HistoryEvent.id < before,
        )
        .limit(1)
    )
    return found is not None


async def _decision(
    session: AsyncSession,
    event: HistoryEvent,
    wish: Wish,
    settings: HermesSettings,
    *,
    base_url: str,
) -> Report | None:
    """The report of an import that stopped or failed, or of a request that waits for approval,
    with its options (``decisions.decision_report``). ``None`` once it is decided."""
    found = await decision_report(session, wish, settings, event)
    if found is None:
        return None
    reason, text, facts = found
    if event.event_type == REMINDER_EVENT:
        text = _TEXTS[settings.language]["reminder"].format(text=text)
    kind = Kind.APPROVAL if reason is Reason.APPROVAL else Kind.DECISION
    link = f"{base_url}/wishes/{wish.id}" if base_url else None
    if link:
        text = f"{text} {link}"
    payload: dict[str, Any] = {
        "source": SOURCE,
        "event_type": f"request.{kind.value}",
        "kind": kind.value,
        "text": text,
        "language": settings.language.value,
        "request_id": wish.id,
        "series_request_id": wish.parent_id,
        "title": wish_title(wish),
        "status": wish.status.value,
        "message": event.message,
        "link": link,
        "decision": facts,
    }
    return Report(kind=kind, text=text, payload=payload)


def question_facts(offered: Book, text: str) -> dict[str, Any]:
    """An open question about the other language, as the agent gets it."""
    return {
        "type": "other_language",
        "text": text,
        "offered_title": offered.title,
        "offered_language": offered.language.value,
        "answer_with": ANSWER_TOOL,
    }


def question_text(settings: HermesSettings, wish: Wish, offered: Book) -> str:
    """The question about the other language as a sentence. ``wish.book`` must be loaded."""
    language = settings.language
    return _TEXTS[language]["question"].format(
        title=quoted(wish_title(wish)),
        adjective=_ADJECTIVE[language][offered.language],
        other=quoted(offered.title),
        id=wish.id,
    )


def for_agent(question: WishQuestion, wish: Wish, logins: Collection[str]) -> bool:
    """Whether the agent hears and answers ``question`` of ``wish``: asked of a login it speaks
    for (``caller.agent_logins``, for a tool ``Caller.logins``), not one it hears otherwise
    (``NOT_IN_CHAT``)."""
    return question.reason not in NOT_IN_CHAT and wish.requested_by in logins


def asked_text(
    settings: HermesSettings, question: WishQuestion, wish: Wish, *, again: bool = False
) -> str:
    """The question as a sentence with the number of the request; ``again``: the reminder.
    ``wish.book`` must be loaded."""
    texts = _TEXTS[settings.language]
    sentence = question_sentence(
        question.reason,
        dict(question.params or {}),
        text=question.text,
        title=quoted(wish_title(wish)),
        language=settings.language.value,
    )
    return texts["asked_again" if again else "asked"].format(question=sentence, id=wish.id)


def asked_facts(settings: HermesSettings, question: WishQuestion, text: str) -> dict[str, Any]:
    """A question AudioARR asks, as the agent gets it: what the two answers mean."""
    words = answer_words(question.reason, settings.language.value)
    facts: dict[str, Any] = {
        "type": question.reason.value,
        "question_id": question.id,
        "text": text,
        "answers": {"yes": words[QuestionAnswer.YES], "no": words[QuestionAnswer.NO]},
        "answer_with": ANSWER_QUESTION_TOOL,
    }
    offered = (question.params or {}).get("title")
    if question.offer_book_id is not None and offered:
        facts["offered_title"] = offered
    if question.reason is QuestionReason.OWN_QUESTION:
        facts["yes_needs_text"] = True
    return facts


async def _asked(
    session: AsyncSession, event: HistoryEvent, wish: Wish, settings: HermesSettings
) -> WishQuestion | None:
    """The question of ``wish`` behind ``event`` while it is open and the agent's
    (``for_agent``). One about the other language too while the agent did not hear it as
    ``wish.fallback_found`` (``_told_suggestion``): the webhook was off or the agent not
    reachable then, the question came first (``_open_question``), or the edition was in the
    library and has left it since."""
    question_id = event.data.get("question_id")
    question = await session.get(WishQuestion, question_id) if question_id else None
    if question is None or question.wish_id != wish.id:
        return None
    if not still_open(question, wish, today=utcnow().date()):
        return None
    logins = await agent_logins(session, settings)
    if for_agent(question, wish, logins):
        return question
    if (
        question.reason is QuestionReason.OTHER_LANGUAGE
        and wish.requested_by in logins
        and not await _told_suggestion(session, wish, question.offer_book_id)
    ):
        return question
    return None


async def _told_suggestion(session: AsyncSession, wish: Wish, book_id: int | None) -> bool:
    """Whether the agent got the question about ``book_id`` as the other language of ``wish``
    (``wish.fallback_found``): a delivery to it arrived. One that failed for good does not
    count, nothing sends it again."""
    if book_id is None:
        return False
    found = await session.scalar(
        select(NotificationDelivery.id)
        .join(HistoryEvent, HistoryEvent.id == NotificationDelivery.history_id)
        .where(
            HistoryEvent.wish_id == wish.id,
            HistoryEvent.event_type == FALLBACK_FOUND_EVENT,
            HistoryEvent.data["fallback_book_id"].as_integer() == book_id,
            NotificationDelivery.channel == Channel.HERMES.value,
            NotificationDelivery.recipient == AGENT_RECIPIENT,
            NotificationDelivery.status == _SENT,
        )
        .limit(1)
    )
    return found is not None


def _not_found_text(texts: dict[str, str], event: HistoryEvent, title: str) -> str:
    missing, total = event.data.get("missing"), event.data.get("total")
    if missing and total:
        return texts["not_found_series"].format(missing=missing, total=total, title=title)
    message = (event.message or "").strip()
    if not message or message.startswith(_DEFAULT_NOT_FOUND):
        return texts["not_found"].format(title=title)
    return texts["not_found_detail"].format(title=title, message=message)


async def _open_question(
    session: AsyncSession, event: HistoryEvent, wish: Wish, settings: HermesSettings
) -> Book | None:
    """The edition the language model suggested, while its question still waits
    (``waiting_suggestion``). Not when the request app asks the agent the same already (an open
    ``other_language`` question of its own request, sent before this report): its
    ``wish.asked`` tells the agent then (``_asked``), and the agent hears the question once."""
    if event.data.get("sure") is not False:
        return None
    book = await waiting_suggestion(session, wish)
    if book is None or wish.requested_by not in await agent_logins(session, settings):
        return book
    asked = await session.scalar(
        select(WishQuestion.id)
        .where(
            WishQuestion.wish_id == wish.id,
            WishQuestion.reason == QuestionReason.OTHER_LANGUAGE,
            WishQuestion.offer_book_id == book.id,
            WishQuestion.state == QuestionState.OPEN,
        )
        .limit(1)
    )
    return book if asked is None else None


async def waiting_suggestion(session: AsyncSession, wish: Wish) -> Book | None:
    """The edition the language model suggested for ``wish`` while the question about it waits
    (``FallbackState.SUGGESTED``). ``None`` when the edition is in the library already: the
    question ``in_library`` asks about it then (``core/questions.py``), if AudioARR asks by
    itself, and one question about one book is enough. An edition that someone else wished
    still counts: a yes waits for that request, then the search takes the edition or
    ``in_library`` offers it."""
    if wish.fallback_state is not FallbackState.SUGGESTED or wish.fallback_book_id is None:
        return None
    book = await session.get(Book, wish.fallback_book_id)
    if book is None or await owned_item(session, book.id) is not None:
        return None
    return book


async def _reported_not_found(session: AsyncSession, wish_id: int, *, before: int) -> bool:
    """Whether the agent heard "nothing found" about ``wish_id`` before event ``before``."""
    found = await session.scalar(
        select(HistoryEvent.id)
        .where(
            HistoryEvent.event_type == NOT_FOUND_EVENT,
            HistoryEvent.wish_id == wish_id,
            HistoryEvent.id < before,
            _heard(),
        )
        .limit(1)
    )
    return found is not None


def _heard() -> ColumnElement[bool]:
    """A ``wish.not_found`` meant for the agent."""
    marked: ColumnElement[bool] = HistoryEvent.data[FOR_AGENT].as_boolean().is_(True)
    return marked


async def record_not_found(
    session: AsyncSession, *, today: date, agent: bool, every: bool = False
) -> int:
    """Write ``wish.not_found`` for requests that stand without a release.

    For a request of a person once. For a request the agent follows once that the agent hears
    (``FOR_AGENT``), while it listens (``agent``: ``hermes.webhook_enabled``): the event of the
    person if the agent followed and listened already, else one more. ``every``: the agent
    hears about every request (``hermes.all_requests``), so the event of a person is meant for it
    too; one written before is not repeated. A book request counts
    when its search found nothing, unless the book is not out yet. While a question about the
    other language waits (``waiting_suggestion``), it says that already: nothing for the agent,
    which hears it as ``wish.fallback_found``, and nothing for the person while the request app
    asks it; the event of a person with an account is written all the same while the request
    app does not (the edition is wished by someone else, or AudioARR does not ask by itself).
    A series request counts once all its volumes were searched and some found nothing.
    Returns how many events were written; does not commit.
    """
    followed = _last_event(FOLLOW_EVENT)
    reported = _last_event(NOT_FOUND_EVENT)
    heard = _last_event(NOT_FOUND_EVENT, heard=True)
    for_person = and_(
        reported.c.last_id.is_(None),
        Wish.requested_by.is_not(None),
        Wish.replaces_item_id.is_(None),
    )
    for_agent = and_(followed.c.last_id.is_not(None), heard.c.last_id.is_(None))
    rows = await session.execute(
        select(Wish, followed.c.last_id, reported.c.last_id)
        .outerjoin(followed, followed.c.wish_id == Wish.id)
        .outerjoin(reported, reported.c.wish_id == Wish.id)
        .outerjoin(heard, heard.c.wish_id == Wish.id)
        .where(
            Wish.parent_id.is_(None),
            Wish.status.in_(OPEN_STATUSES),
            or_(Wish.series_id.is_not(None), Wish.status == WishStatus.NOT_FOUND),
            or_(for_person, for_agent) if agent else for_person,
        )
        .options(
            selectinload(Wish.book),
            selectinload(Wish.children).selectinload(Wish.book),
        )
        .order_by(Wish.id)
    )
    written = 0
    for wish, follow_id, reported_id in rows:
        hears = follow_id is not None or (every and reported_id is None)
        extra = {FOR_AGENT: True} if agent and hears else {}
        if wish.series_id is None:
            if wish.status is not WishStatus.NOT_FOUND or _announced(wish, today):
                continue
            if await waiting_suggestion(session, wish) is not None:
                # The question about the other language says it already: the agent hears it
                # (wish.fallback_found), the person once the request app asks it. Written only
                # for the recap of a person the request app does not ask.
                extra = {}
                if (
                    reported_id is not None
                    or wish.replaces_item_id is not None
                    or not await _has_account(session, wish.requested_by)
                    or await _asked_other_language(session, wish)
                ):
                    continue
            record(
                session,
                NOT_FOUND_EVENT,
                wish.status_message or f"{_DEFAULT_NOT_FOUND}, es wird später erneut gesucht",
                wish_id=wish.id,
                book_id=wish.book_id,
                data=extra,
            )
            written += 1
            continue
        volumes = [child for child in wish.children if child.status in OPEN_STATUSES]
        if any(
            child.status in _STILL_SEARCHING and not _announced(child, today) for child in volumes
        ):
            continue
        missing = [child for child in volumes if child.status is WishStatus.NOT_FOUND]
        if not missing:
            continue
        total = sum(
            child.status not in (WishStatus.CANCELLED, WishStatus.REJECTED)
            for child in wish.children
        )
        record(
            session,
            NOT_FOUND_EVENT,
            f"{len(missing)} von {total} Bänden noch nicht gefunden, es wird weiter gesucht",
            wish_id=wish.id,
            series_id=wish.series_id,
            data={"missing": len(missing), "total": total, **extra},
        )
        written += 1
    return written


async def record_ebooks_not_found(
    session: AsyncSession, *, now: datetime, agent: bool, every: bool = False
) -> int:
    """Write ``ebook.not_found`` once for an e-book request the agent follows whose search found
    nothing, while the agent listens (``agent``); ``every``: also for new ones it does not
    follow (``hermes.all_requests``). Returns how many; does not commit."""
    if not agent:
        return 0
    number = HistoryEvent.data["ebook_request_id"].as_integer()
    told = select(HistoryEvent.id).where(
        HistoryEvent.event_type == EBOOK_NOT_FOUND_EVENT, number == EbookRequest.id
    )
    followed = select(HistoryEvent.id).where(
        HistoryEvent.event_type == FOLLOW_EVENT, number == EbookRequest.id
    )
    heard: ColumnElement[bool] = followed.exists()
    if every:
        heard = or_(heard, EbookRequest.created_at > now - _NEW_EBOOK)
    requests = list(
        await session.scalars(
            select(EbookRequest)
            .where(EbookRequest.status == EbookStatus.NOT_FOUND, ~told.exists(), heard)
            .order_by(EbookRequest.id)
        )
    )
    for request in requests:
        record(
            session,
            EBOOK_NOT_FOUND_EVENT,
            request.status_message or _NO_EBOOK,
            data={"ebook_request_id": request.id, "title": request.title},
        )
    return len(requests)


async def _has_account(session: AsyncSession, login: str | None) -> bool:
    """Whether ``login`` logged in once and sees the request app (``users``)."""
    if login is None:
        return False
    return bool(await session.scalar(select(exists().where(User.login == login))))


async def _asked_other_language(session: AsyncSession, wish: Wish) -> bool:
    """Whether a question about the other language waits in the request app for ``wish``."""
    found = await session.scalar(
        select(WishQuestion.id)
        .where(
            WishQuestion.wish_id == wish.id,
            WishQuestion.reason == QuestionReason.OTHER_LANGUAGE,
            WishQuestion.state == QuestionState.OPEN,
        )
        .limit(1)
    )
    return found is not None


def _last_event(event_type: str, *, heard: bool = False) -> Any:
    """Per wish the id of its newest history event of ``event_type`` (``last_id``); ``heard``:
    only those meant for the agent."""
    query = select(HistoryEvent.wish_id, func.max(HistoryEvent.id).label("last_id")).where(
        HistoryEvent.event_type == event_type, HistoryEvent.wish_id.is_not(None)
    )
    if heard:
        query = query.where(_heard())
    return query.group_by(HistoryEvent.wish_id).subquery()


def _announced(wish: Wish, today: date) -> bool:
    """The book is not out yet: the search starts on its release day."""
    book = wish.book
    return book is not None and book.release_date is not None and book.release_date > today
