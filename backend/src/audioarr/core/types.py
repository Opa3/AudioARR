"""Small domain types shared across modules."""

from datetime import date
from enum import StrEnum

UNKNOWN_DAY_FROM = date(2100, 1, 1)
"""A release day from here on means "announced, no day yet".

Audible lists volumes a publisher only plans as placeholders ("ZZZ - Series Advisor
Placeholder", no cover, no narrator) with the release day 2200-01-01. The day is kept as it is:
like every day ahead it says that the book is not out, so nothing searches for it. It is just
never shown and never taken for a real one (``known_day``).
"""


def known_day(day: date | None) -> date | None:
    """``day``, or ``None`` when it only stands for "no day yet" (``UNKNOWN_DAY_FROM``)."""
    return day if day is not None and day < UNKNOWN_DAY_FROM else None


def is_undated(day: date | None) -> bool:
    """Announced without a release day: ``day`` is the date of a placeholder."""
    return day is not None and day >= UNKNOWN_DAY_FROM


class Language(StrEnum):
    """Languages AudioARR can manage. Series are kept per language."""

    DE = "de"
    EN = "en"


class FallbackLanguage(StrEnum):
    """The language to fall back to when a wished book is not found in its own."""

    NONE = "none"
    """Wishes stay with their book."""
    DE = "de"
    EN = "en"


class EditionKind(StrEnum):
    READING = "reading"
    """A narrated book (Lesung)."""
    AUDIO_DRAMA = "audio_drama"
    """A dramatised production (Hörspiel)."""
