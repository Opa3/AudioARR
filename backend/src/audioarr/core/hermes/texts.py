"""The sentences in the answers of the tools that tell where things stand, and the refusals, in
German and English (``hermes.language``).

Such an answer has a finished sentence (``text``) the agent can pass on as it is, and the
fields next to it for anything else it wants to say. Keys and placeholders are the same in both
languages (``tests/core/test_hermes_texts.py``). The reports have their own (``reports.py``), the
decisions too (``decisions.py``).
"""

from datetime import date
from typing import Any

from audioarr.core.hermes.words import quoted
from audioarr.core.settings import HermesLanguage

_DE: dict[str, str] = {
    "and": "und",
    "label": "„{title}“ von {authors}",
    "label.plain": "„{title}“",
    "label.series": "„{title}“ (Serie)",
    "label.ebook": "{label} (E-Book)",
    "minutes": "{count} Min.",
    "hours": "{count} Std.",
    "days": "{count} Tage",
    # who writes (caller.py)
    "error.who": (
        "AudioARR muss wissen, wer schreibt: gib bei jedem Aufruf in person die Kennung des "
        "Absenders im Chat an."
    ),
    "error.unknown_person": (
        "{person} ist in AudioARR keiner Person zugeordnet, deshalb geht über den Agenten "
        "nichts. Ein Admin trägt den Namen im Chat unter Nutzer ein."
    ),
    "error.not_allowed": "{name} darf über den Agenten nichts tun (Nutzer).",
    "error.admins_only": "Das geht über den Agenten nur für Admins.",
    "error.no_request": "{name} hat keine Anfrage {request_id}.",
    "error.may_not_request": "{name} darf keine Hörbücher anfragen.",
    "error.may_not_request_series": "{name} darf keine ganzen Serien anfragen.",
    "error.limit": "Das geht gerade nicht: {error}",
    "error.not_withdrawable": (
        "Die Anfrage {request_id} lässt sich nicht mehr zurückziehen, sie ist schon in Arbeit "
        "oder abgeschlossen."
    ),
    # request_audiobook, cancel_request
    "request.requested": "{title} ist angefragt, AudioARR sucht jetzt danach.",
    "request.waiting": "{title} ist angefragt und wartet auf die Freigabe.",
    "request.already_requested": "{title} ist schon angefragt.",
    "request.already_requested_other": "{title} ist schon von jemand anderem angefragt.",
    "request.already_available": "{title} ist schon in Audiobookshelf.",
    "request.nothing_to_request": "Von {title} ist schon alles da oder angefragt.",
    "cancel.done": "Die Anfrage für {title} ist abgebrochen.",
    # where a request stands (core/progress.py)
    "stage.awaiting_approval": "wartet auf die Freigabe",
    "stage.searching": "wird gesucht",
    "stage.searching.waiting_for_release": "erscheint am {date}, dann sucht AudioARR danach",
    "stage.searching.not_found": "war noch nicht zu finden, AudioARR sucht regelmäßig weiter",
    "stage.searching.waiting_turn": "ist gefunden und lädt, sobald es an der Reihe ist",
    "stage.downloading": "lädt",
    "stage.downloading.percent": "lädt ({percent} %)",
    "stage.downloading.eta": "lädt ({percent} %, noch etwa {eta})",
    "stage.importing": "ist geladen und wird einsortiert",
    "stage.converting": "wird zu einer M4B zusammengefügt",
    "stage.available": "ist in Audiobookshelf",
    "stage.rejected": "wurde abgelehnt",
    "stage.cancelled": "wurde abgebrochen",
    "ebook.done": "liegt im E-Book-Ordner",
    "hint.queued": "wartet im Download-Client",
    "hint.paused": "ist angehalten ({percent} %)",
    "hint.stalled": "bekommt gerade keine Daten ({percent} %)",
    "hint.admin_checking": "braucht eine Entscheidung in AudioARR",
    "hint.failed": "hat nicht geklappt",
    "volumes": "{available} von {total} Bänden sind da",
    "volumes.downloading": "{count} laden",
    "volumes.searching": "{count} werden gesucht",
    "volumes.problems": "{count} brauchen eine Entscheidung",
    "state": "{title} {state}.",
    "detail": "Meldung: {detail}",
    # list_requests
    "requests.own": "Nur die Anfragen von {name}.",
    "requests.open": "Offene Anfragen: {total}.",
    "requests.problems": "Anfragen mit Problem: {total}.",
    "requests.all": "Anfragen: {total}.",
    "requests.none.open": "Es gibt keine offenen Anfragen.",
    "requests.none.problems": "Keine Anfrage hat ein Problem.",
    "requests.none.all": "Es gibt keine Anfragen.",
    "requests.none.query": "Zu „{query}“ gibt es keine solche Anfrage.",
    "requests.newest": "Die neuesten {shown}:",
    # get_status
    "title.unknown": (
        "„{query}“ ist weder in der Bibliothek noch angefragt. Ob es sich anfragen lässt, zeigt "
        "search_audiobooks."
    ),
    "title.several": "Zu „{query}“ passt mehreres: {titles}. Was ist gemeint?",
    "title.several_more": "Zu „{query}“ passt vieles, darunter {titles}. Was ist gemeint?",
    "title.locked": (
        "Im eigenen Konto in Audiobookshelf ist es noch nicht zu sehen. Eine Anfrage schaltet "
        "es frei."
    ),
    "title.follow": "AudioARR meldet sich, sobald es da ist.",
    # queue
    "queue.none": "Gerade lädt nichts.",
    "queue.none.own": "Gerade lädt nichts, was {name} angefragt hat.",
    "queue.some": "Downloads: {count}.",
    "queue.own": "Nur, was {name} angefragt hat.",
    "queue.shown": "Davon hier aufgeführt: {shown}.",
    "queue_state.downloading": "lädt ({percent} %)",
    "queue_state.downloading_eta": "lädt ({percent} %, noch etwa {eta})",
    "queue_state.queued": "wartet im Download-Client",
    "queue_state.paused": "ist angehalten ({percent} %)",
    "queue_state.stalled": "bekommt keine Daten ({percent} %)",
    "queue_state.importing": "ist geladen und wird einsortiert",
    "queue_state.converting": "wird zu einer M4B zusammengefügt",
    "queue_state.import_blocked": "ist geladen, der Import wartet auf eine Entscheidung",
    # whats_new
    "new.none": "In den letzten {days} Tagen ist nichts Neues in Audiobookshelf angekommen.",
    "new.some": "Neu in den letzten {days} Tagen: {titles}.",
    "new.more": "Insgesamt sind es {total}.",
    # whats_coming
    "coming.none": (
        "In den nächsten {days} Tagen erscheint nichts, was angefragt ist oder zu den Serien "
        "und Autoren der Bibliothek gehört."
    ),
    "coming.some": "In den nächsten {days} Tagen: {items}.",
    "coming.more": "Insgesamt sind es {total}.",
    "coming.item": "{date} {title}",
    "coming.item_why": "{date} {title} ({why})",
    "why.requested": "angefragt",
    "why.watchlist": "auf der Merkliste",
    "why.monitored": "wird automatisch geholt",
    "why.series": "Serie {series}",
    # service_status
    "status.ok": "Alle verbundenen Dienste sind erreichbar.",
    "status.some": "{ok} von {count} Diensten sind erreichbar.",
    "status.nothing": "In AudioARR ist noch kein Dienst verbunden.",
    "status.not_set_up": "Nicht eingerichtet: {names}.",
    "status.down": "{name} ist nicht erreichbar",
    "status.detail": "{name}: {error}",
    # pause_downloads, resume_downloads
    "downloads.paused": "Angehalten: {counts}.",
    "downloads.resumed": "Fortgesetzt: {counts}.",
    "downloads.count": "{count} in {client}",
    "downloads.nothing.paused": "Gerade lädt nichts, es gibt nichts anzuhalten.",
    "downloads.nothing.resumed": "Kein Download ist angehalten.",
    "downloads.failed": "{client} hat nicht geantwortet: {error}",
}

_EN: dict[str, str] = {
    "and": "and",
    "label": "“{title}” by {authors}",
    "label.plain": "“{title}”",
    "label.series": "“{title}” (series)",
    "label.ebook": "{label} (e-book)",
    "minutes": "{count} min",
    "hours": "{count} h",
    "days": "{count} days",
    "error.who": (
        "AudioARR has to know who writes: pass the sender's user id in the chat as person with "
        "every call."
    ),
    "error.unknown_person": (
        "{person} belongs to nobody in AudioARR, so nothing can be done through the agent. An "
        "admin enters the name in the chat under Users."
    ),
    "error.not_allowed": "{name} may not do anything through the agent (Users).",
    "error.admins_only": "Only admins can do that through the agent.",
    "error.no_request": "{name} has no request {request_id}.",
    "error.may_not_request": "{name} may not request audiobooks.",
    "error.may_not_request_series": "{name} may not request whole series.",
    "error.limit": "That is not possible right now: {error}",
    "error.not_withdrawable": (
        "Request {request_id} can no longer be taken back, it is being worked on or closed already."
    ),
    "request.requested": "{title} is requested, AudioARR searches for it now.",
    "request.waiting": "{title} is requested and waits for approval.",
    "request.already_requested": "{title} is requested already.",
    "request.already_requested_other": "{title} is requested by someone else already.",
    "request.already_available": "{title} is in Audiobookshelf already.",
    "request.nothing_to_request": "Everything of {title} is there or requested already.",
    "cancel.done": "The request for {title} is cancelled.",
    "stage.awaiting_approval": "waits for approval",
    "stage.searching": "is being searched",
    "stage.searching.waiting_for_release": (
        "comes out on {date}, AudioARR searches for it from then on"
    ),
    "stage.searching.not_found": "could not be found yet, AudioARR keeps searching",
    "stage.searching.waiting_turn": "is found and downloads once it is its turn",
    "stage.downloading": "is downloading",
    "stage.downloading.percent": "is downloading ({percent} %)",
    "stage.downloading.eta": "is downloading ({percent} %, about {eta} left)",
    "stage.importing": "is downloaded and being filed",
    "stage.converting": "is being merged into one M4B",
    "stage.available": "is in Audiobookshelf",
    "stage.rejected": "was rejected",
    "stage.cancelled": "was cancelled",
    "ebook.done": "is in the e-book folder",
    "hint.queued": "waits in the download client",
    "hint.paused": "is paused ({percent} %)",
    "hint.stalled": "gets no data right now ({percent} %)",
    "hint.admin_checking": "needs a decision in AudioARR",
    "hint.failed": "did not work out",
    "volumes": "{available} of {total} volumes are there",
    "volumes.downloading": "{count} downloading",
    "volumes.searching": "{count} being searched",
    "volumes.problems": "{count} need a decision",
    "state": "{title} {state}.",
    "detail": "Message: {detail}",
    "requests.own": "Only the requests of {name}.",
    "requests.open": "Open requests: {total}.",
    "requests.problems": "Requests with a problem: {total}.",
    "requests.all": "Requests: {total}.",
    "requests.none.open": "There are no open requests.",
    "requests.none.problems": "No request has a problem.",
    "requests.none.all": "There are no requests.",
    "requests.none.query": "There is no such request for “{query}”.",
    "requests.newest": "The newest {shown}:",
    "title.unknown": (
        "“{query}” is neither in the library nor requested. search_audiobooks shows whether it "
        "can be requested."
    ),
    "title.several": "Several things fit “{query}”: {titles}. Which one is meant?",
    "title.several_more": "Many things fit “{query}”, among them {titles}. Which one is meant?",
    "title.locked": (
        "The person's own account in Audiobookshelf does not show it yet. Requesting it unlocks it."
    ),
    "title.follow": "AudioARR will report once it is there.",
    "queue.none": "Nothing is downloading right now.",
    "queue.none.own": "Nothing {name} requested is downloading right now.",
    "queue.some": "Downloads: {count}.",
    "queue.own": "Only what {name} requested.",
    "queue.shown": "Listed here: {shown}.",
    "queue_state.downloading": "is downloading ({percent} %)",
    "queue_state.downloading_eta": "is downloading ({percent} %, about {eta} left)",
    "queue_state.queued": "waits in the download client",
    "queue_state.paused": "is paused ({percent} %)",
    "queue_state.stalled": "gets no data ({percent} %)",
    "queue_state.importing": "is downloaded and being filed",
    "queue_state.converting": "is being merged into one M4B",
    "queue_state.import_blocked": "is downloaded, the import waits for a decision",
    "new.none": "Nothing new arrived in Audiobookshelf in the last {days} days.",
    "new.some": "New in the last {days} days: {titles}.",
    "new.more": "{total} in all.",
    "coming.none": (
        "Nothing that is requested or belongs to the series and authors of the library comes "
        "out in the next {days} days."
    ),
    "coming.some": "In the next {days} days: {items}.",
    "coming.more": "{total} in all.",
    "coming.item": "{date} {title}",
    "coming.item_why": "{date} {title} ({why})",
    "why.requested": "requested",
    "why.watchlist": "on the watchlist",
    "why.monitored": "fetched automatically",
    "why.series": "series {series}",
    "status.ok": "All connected services are reachable.",
    "status.some": "{ok} of {count} services are reachable.",
    "status.nothing": "No service is connected in AudioARR yet.",
    "status.not_set_up": "Not set up: {names}.",
    "status.down": "{name} is not reachable",
    "status.detail": "{name}: {error}",
    "downloads.paused": "Paused: {counts}.",
    "downloads.resumed": "Resumed: {counts}.",
    "downloads.count": "{count} in {client}",
    "downloads.nothing.paused": "Nothing is downloading, there is nothing to pause.",
    "downloads.nothing.resumed": "No download is paused.",
    "downloads.failed": "{client} did not answer: {error}",
}

TEXTS: dict[HermesLanguage, dict[str, str]] = {HermesLanguage.DE: _DE, HermesLanguage.EN: _EN}

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_NAMED_AUTHORS = 2


def say(language: HermesLanguage, key: str, **params: Any) -> str:
    text = TEXTS[language][key].format(**params)
    # A sentence that ends in an abbreviation ("2 Std.", "15.12.") gets no second full stop.
    if text.endswith("..") and not text.endswith("..."):
        return text[:-1]
    return text


def listing(language: HermesLanguage, items: list[str]) -> str:
    """``1, 2 und 3``."""
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} {say(language, 'and')} {items[-1]}"


def label(language: HermesLanguage, title: str, authors: list[str]) -> str:
    """``„Dune“ von Frank Herbert``, with the first two authors at most."""
    title, authors = quoted(title), [quoted(author) for author in authors]
    if not authors:
        return say(language, "label.plain", title=title)
    return say(language, "label", title=title, authors=listing(language, authors[:_NAMED_AUTHORS]))


def duration(language: HermesLanguage, seconds: float) -> str:
    """``12 Min.``, ``3 Std.``, ``2 Tage``: rounded up, at least a minute."""
    minutes = max(1, -(-int(seconds) // 60))
    if minutes < 60:
        return say(language, "minutes", count=minutes)
    hours = round(minutes / 60)
    if hours < 48:
        return say(language, "hours", count=hours)
    return say(language, "days", count=round(hours / 24))


def day(language: HermesLanguage, when: date) -> str:
    """``15.12.`` or ``Dec 15``."""
    if language is HermesLanguage.DE:
        return f"{when.day}.{when.month}."
    return f"{_MONTHS[when.month - 1]} {when.day}"


def percent(progress: float | None) -> int:
    return min(100, max(0, int((progress or 0.0) * 100)))
