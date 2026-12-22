"""Questions of a request in words (``core/questions.py``), for push, mail, chat and history.

The request app words questions itself (``lib/i18n/messages/questions.*.ts``); these are the
same sentences for the messages AudioARR sends. Kept apart from ``core/questions.py`` so the
notifications can use them without importing the wish logic.
"""

from datetime import date
from typing import Any

from audioarr.core.types import Language
from audioarr.db.models import QuestionAnswer, QuestionReason

LONG_NOT_FOUND_DAYS = 30
"""Default of ``params.days`` (``core/questions.py``, ``LONG_NOT_FOUND_AFTER``)."""

# --- Words --------------------------------------------------------------------------------

REASON_WORDS: dict[QuestionReason, str] = {
    QuestionReason.ABRIDGED_ONLY: "Nur gekürzt",
    QuestionReason.OTHER_LANGUAGE: "Nur in der anderen Sprache",
    QuestionReason.NOT_RELEASED: "Erscheint später",
    QuestionReason.IN_LIBRARY: "Schon in Audiobookshelf",
    QuestionReason.LONG_NOT_FOUND: "Lange nicht gefunden",
    QuestionReason.AUDIO_DRAMA_ONLY: "Nur als Hörspiel",
    QuestionReason.OTHER_NARRATOR: "Andere Lesung",
    QuestionReason.COLLECTION_ONLY: "Nur als Sammlung",
    QuestionReason.OWN_QUESTION: "Rückfrage",
    QuestionReason.NOT_POSSIBLE: "Geht gerade nicht",
}
"""For the history and the admin area (German, like the rest of the history)."""

ANSWER_WORDS: dict[QuestionReason, dict[QuestionAnswer, str]] = {
    QuestionReason.ABRIDGED_ONLY: {
        QuestionAnswer.YES: "Ja, gekürzt",
        QuestionAnswer.NO: "Nein, lieber warten",
    },
    QuestionReason.OTHER_LANGUAGE: {
        QuestionAnswer.YES: "Ja, in der anderen Sprache",
        QuestionAnswer.NO: "Nein, lieber warten",
    },
    QuestionReason.NOT_RELEASED: {
        QuestionAnswer.YES: "Ja, dann holen",
        QuestionAnswer.NO: "Nein, danke",
    },
    QuestionReason.IN_LIBRARY: {
        QuestionAnswer.YES: "Ja, jetzt hören",
        QuestionAnswer.NO: "Nein, das Original",
    },
    QuestionReason.LONG_NOT_FOUND: {
        QuestionAnswer.YES: "Ja, weitersuchen",
        QuestionAnswer.NO: "Anfrage beenden",
    },
    QuestionReason.AUDIO_DRAMA_ONLY: {
        QuestionAnswer.YES: "Ja, Hörspiel ist okay",
        QuestionAnswer.NO: "Nein, danke",
    },
    QuestionReason.OTHER_NARRATOR: {
        QuestionAnswer.YES: "Ja, andere Lesung",
        QuestionAnswer.NO: "Nur diese Lesung",
    },
    QuestionReason.COLLECTION_ONLY: {
        QuestionAnswer.YES: "Ja, die Sammlung",
        QuestionAnswer.NO: "Nur diesen Band",
    },
    QuestionReason.OWN_QUESTION: {
        QuestionAnswer.YES: "Antwort",
        QuestionAnswer.NO: "Ist mir egal",
    },
    QuestionReason.NOT_POSSIBLE: {
        QuestionAnswer.YES: "Für später merken",
        QuestionAnswer.NO: "Okay",
    },
}

ANSWER_WORDS_EN: dict[QuestionReason, dict[QuestionAnswer, str]] = {
    QuestionReason.ABRIDGED_ONLY: {
        QuestionAnswer.YES: "Yes, abridged",
        QuestionAnswer.NO: "No, rather wait",
    },
    QuestionReason.OTHER_LANGUAGE: {
        QuestionAnswer.YES: "Yes, in the other language",
        QuestionAnswer.NO: "No, rather wait",
    },
    QuestionReason.NOT_RELEASED: {
        QuestionAnswer.YES: "Yes, get it then",
        QuestionAnswer.NO: "No, thanks",
    },
    QuestionReason.IN_LIBRARY: {
        QuestionAnswer.YES: "Yes, listen now",
        QuestionAnswer.NO: "No, the original",
    },
    QuestionReason.LONG_NOT_FOUND: {
        QuestionAnswer.YES: "Yes, keep searching",
        QuestionAnswer.NO: "End the request",
    },
    QuestionReason.AUDIO_DRAMA_ONLY: {
        QuestionAnswer.YES: "Yes, an audio drama is fine",
        QuestionAnswer.NO: "No, thanks",
    },
    QuestionReason.OTHER_NARRATOR: {
        QuestionAnswer.YES: "Yes, another narration",
        QuestionAnswer.NO: "Only this narration",
    },
    QuestionReason.COLLECTION_ONLY: {
        QuestionAnswer.YES: "Yes, the collection",
        QuestionAnswer.NO: "Only this volume",
    },
    QuestionReason.OWN_QUESTION: {
        QuestionAnswer.YES: "Answer",
        QuestionAnswer.NO: "I do not mind",
    },
    QuestionReason.NOT_POSSIBLE: {
        QuestionAnswer.YES: "Keep in mind for later",
        QuestionAnswer.NO: "Okay",
    },
}
"""The same buttons in English, for the chat agent (``core/hermes``)."""


def answer_words(reason: QuestionReason, language: str) -> dict[QuestionAnswer, str]:
    """The two buttons of a question, in ``language`` (``de`` or ``en``)."""
    return (ANSWER_WORDS_EN if language == "en" else ANSWER_WORDS)[reason]


_LANGUAGE_NAMES = {
    "de": {Language.DE: "Deutsch", Language.EN: "Englisch"},
    "en": {Language.DE: "German", Language.EN: "English"},
}
_ADJECTIVES = {
    "de": {Language.DE: "deutsche", Language.EN: "englische"},
    "en": {Language.DE: "German", Language.EN: "English"},
}

_SENTENCES: dict[str, dict[str, str]] = {
    "de": {
        "abridged_only": (
            "Ungekürzt gibt es „{title}“ noch nicht. Ist die gekürzte Fassung{runtime} auch okay?"
        ),
        "other_language": (
            "Auf {wanted} gibt es „{title}“ noch nicht. Ist die {offered} Lesung auch okay?"
        ),
        "not_released": "„{title}“ erscheint erst am {date}. Sollen wir es dann holen?",
        "in_library": (
            "Auf {offered_name} gibt es das Buch schon in Audiobookshelf, als „{offer}“. "
            "Reicht dir das?"
        ),
        "in_library.same": (
            "„{title}“ gibt es schon in Audiobookshelf, als „{offer}“. Reicht dir das?"
        ),
        "long_not_found": (
            "Wir suchen seit {days} Tagen nach „{title}“ und finden es nirgends. "
            "Sollen wir weitersuchen?"
        ),
        "audio_drama_only": (
            "„{title}“ gibt es nur als Hörspiel mit verteilten Rollen, nicht vorgelesen. "
            "Ist das auch okay?"
        ),
        "other_narrator": (
            "Die Lesung aus deiner Anfrage gibt es nicht. Ist eine andere Lesung auch okay?"
        ),
        "collection_only": (
            "„{title}“ gibt es nur in der Sammlung „{offer}“. Sollen wir die Sammlung holen?"
        ),
        "own_question": "Ein Admin fragt: „{text}“",
        "not_possible": "Ein Admin schreibt: „{text}“",
        "not_possible.plain": "Ein Admin schreibt: Das geht gerade leider nicht.",
        "runtime": " ({hours} Std.)",
    },
    "en": {
        "abridged_only": (
            "“{title}” is not out unabridged yet. Is the abridged version{runtime} fine too?"
        ),
        "other_language": "“{title}” is not out in {wanted} yet. Is the {offered} one fine too?",
        "not_released": "“{title}” comes out on {date}. Shall we get it then?",
        "in_library": (
            "The book is already in Audiobookshelf in {offered_name}, as “{offer}”. "
            "Is that enough for you?"
        ),
        "in_library.same": (
            "“{title}” is already in Audiobookshelf, as “{offer}”. Is that enough for you?"
        ),
        "long_not_found": (
            "We have been looking for “{title}” for {days} days and cannot find it anywhere. "
            "Shall we keep searching?"
        ),
        "audio_drama_only": (
            "“{title}” only exists as an audio drama with a full cast, not read aloud. "
            "Is that fine too?"
        ),
        "other_narrator": (
            "The narration from your request does not exist. Is another narration fine too?"
        ),
        "collection_only": (
            "“{title}” only comes in the collection “{offer}”. Shall we get the collection?"
        ),
        "own_question": "An admin asks: “{text}”",
        "not_possible": "An admin writes: “{text}”",
        "not_possible.plain": "An admin writes: that is not possible right now, sorry.",
        "runtime": " ({hours} h)",
    },
}


def question_sentence(
    reason: QuestionReason | str,
    params: dict[str, Any],
    *,
    text: str | None,
    title: str,
    language: str,
) -> str:
    """The question in words, for push, mail and chat. The app words it itself."""
    texts = _SENTENCES[language if language in _SENTENCES else "de"]
    reason = QuestionReason(reason)
    if reason is QuestionReason.OWN_QUESTION or reason is QuestionReason.NOT_POSSIBLE:
        if not text:
            return texts["not_possible.plain"] if reason is QuestionReason.NOT_POSSIBLE else title
        return texts[reason.value].format(text=text)
    if text:
        return text
    lang = "en" if language == "en" else "de"
    offered = _language(params.get("language"))
    wanted = _language(params.get("wanted_language"))
    minutes = params.get("runtime_minutes")
    hours = round(int(minutes) / 60) if isinstance(minutes, int | float) and minutes else None
    released = params.get("release_date")
    values = {
        "title": title,
        "offer": params.get("title") or title,
        "offered": _ADJECTIVES[lang].get(offered, "") if offered else "",
        "offered_name": _LANGUAGE_NAMES[lang].get(offered, "") if offered else "",
        "wanted": _LANGUAGE_NAMES[lang].get(wanted, "") if wanted else "",
        "days": params.get("days") or LONG_NOT_FOUND_DAYS,
        "date": _date_words(str(released), lang) if released else "",
        "runtime": texts["runtime"].format(hours=hours) if hours else "",
    }
    key = reason.value
    if reason is QuestionReason.IN_LIBRARY and (params.get("same_language") or not offered):
        key = "in_library.same"
    return texts[key].format(**values)


def _language(value: object) -> Language | None:
    try:
        return Language(str(value)) if value else None
    except ValueError:
        return None


_MONTHS = {
    "de": (
        "Januar",
        "Februar",
        "März",
        "April",
        "Mai",
        "Juni",
        "Juli",
        "August",
        "September",
        "Oktober",
        "November",
        "Dezember",
    ),
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}


def _date_words(value: str, language: str) -> str:
    try:
        day = date.fromisoformat(value[:10])
    except ValueError:
        return value
    month = _MONTHS[language][day.month - 1]
    if language == "de":
        return f"{day.day}. {month} {day.year}"
    return f"{month} {day.day}, {day.year}"
