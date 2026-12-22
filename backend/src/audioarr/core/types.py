"""Small domain types shared across modules."""

from enum import StrEnum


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
