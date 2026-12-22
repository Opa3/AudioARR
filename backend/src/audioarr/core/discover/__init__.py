"""The discover page: rows of covers, narrators, detail pages (UP-17, ``docs/entdecken.md``)."""

from audioarr.core.discover.books import (
    AuthorWorks,
    Person,
    SeriesGroup,
    author_page,
    editions_of,
    find_people,
    one_per_book,
    same_work,
    similar_to,
)
from audioarr.core.discover.calendar import (
    Calendar,
    CalendarEntry,
    CalendarRequest,
    Reason,
    load_calendar,
)
from audioarr.core.discover.continue_listening import Listened, continue_listening
from audioarr.core.discover.favorites import (
    MAX_FAVORITES,
    TooManyFavoritesError,
    clean_name,
    follow,
    unfollow,
)
from audioarr.core.discover.listening import ListeningHistory
from audioarr.core.discover.other_language import OtherLanguage, OtherLanguages
from audioarr.core.discover.rows import (
    RowRequest,
    Viewer,
    edition_metadata,
    favorite_narrators,
    load_row,
    narrator_books,
    reads,
    viewer_of,
)
from audioarr.core.discover.taste import (
    TASTE_ROWS,
    Liked,
    Suggestion,
    Taste,
    has_taste,
    load_taste_row,
    taste_of,
)

__all__ = [
    "MAX_FAVORITES",
    "TASTE_ROWS",
    "AuthorWorks",
    "Calendar",
    "CalendarEntry",
    "CalendarRequest",
    "Liked",
    "Listened",
    "ListeningHistory",
    "OtherLanguage",
    "OtherLanguages",
    "Person",
    "Reason",
    "RowRequest",
    "SeriesGroup",
    "Suggestion",
    "Taste",
    "TooManyFavoritesError",
    "Viewer",
    "author_page",
    "clean_name",
    "continue_listening",
    "edition_metadata",
    "editions_of",
    "favorite_narrators",
    "find_people",
    "follow",
    "has_taste",
    "load_calendar",
    "load_row",
    "load_taste_row",
    "narrator_books",
    "one_per_book",
    "reads",
    "same_work",
    "similar_to",
    "taste_of",
    "unfollow",
    "viewer_of",
]
