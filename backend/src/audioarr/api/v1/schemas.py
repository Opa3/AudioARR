"""Output models shared by several resources."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from audioarr.core.progress import Hint, Stage
from audioarr.core.types import EditionKind, FallbackLanguage, Language
from audioarr.core.wishes import WishAction
from audioarr.db.models import (
    FallbackState,
    QuestionAnswer,
    QuestionReason,
    QuestionState,
    WishStatus,
    WishVersion,
)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AuthorRef(_Out):
    id: int
    name: str


class SeriesRefOut(_Out):
    id: int
    name: str
    language: Language
    position: str | None = None
    is_primary: bool = True


class EditionOut(_Out):
    id: int
    asin: str | None
    title: str
    subtitle: str | None
    language: Language
    abridged: bool | None
    kind: EditionKind
    narrators: list[str]
    runtime_minutes: int | None
    release_date: date | None
    publisher: str | None
    cover_url: str | None


class WishRef(_Out):
    id: int
    status: WishStatus
    mine: bool = False
    """The viewer asked for it (or for its series). Filled only where the request portal
    shows hits (catalog search, discover, book page, gaps): elsewhere, such as the library,
    upgrades and the admin book and series pages, it is always ``false``. Never says who else
    asked."""
    asks_you: bool = False
    """A question about the request waits for the viewer's answer (``core/questions.py``):
    about the wish, one of its volumes or its series. Only where ``mine`` is ``true``."""


class BookSummary(_Out):
    id: int
    title: str
    subtitle: str | None
    language: Language
    authors: list[AuthorRef]
    series: list[SeriesRefOut]
    cover_url: str | None = None
    asin: str | None = None
    """The edition for the book page of the request app (``/app/books/{asin}``): the pinned
    one of a wish, else the best one (``rank_editions``)."""


class BookRef(_Out):
    id: int
    title: str
    language: Language


class WishFallbackOut(_Out):
    """The same work in the fallback language (``general.fallback_language``), which the wish
    takes when its own book finds no release."""

    state: FallbackState
    """``suggested``: named by the language model, waits for a person. ``ready``: searched
    whenever the wished book is not found."""
    book: BookRef


class ReplacedItem(_Out):
    """The library item an upgrade wish replaces."""

    library_item_id: int
    path: str
    quality: str
    """What is known about it, e.g. "MP3, 64 kbit/s"."""


class VolumeCountsOut(_Out):
    """Volumes of a series request per stage. ``total`` leaves out rejected and cancelled ones;
    volumes with a problem count in ``problems`` only."""

    total: int
    available: int
    converting: int
    importing: int
    downloading: int
    searching: int
    awaiting_approval: int
    problems: int


class RequestProgressOut(_Out):
    """Where a request stands, for everyone who may see it (AP-190). No release names,
    indexers or paths."""

    stage: Stage
    hint: Hint | None = None
    percent: int | None = None
    """Download or M4B conversion, 0 to 100."""
    eta_seconds: int | None = None
    next_search_at: datetime | None = None
    release_date: date | None = None
    library_url: str | None = None
    """The book (series request: the series) in Audiobookshelf, once it is available (AP-191)."""
    volumes: VolumeCountsOut | None = None


class QuestionOut(BaseModel):
    """A question to the person who asked for a request (``core/questions.py``)."""

    id: int
    wish_id: int
    """The wish asked about: the request, or one volume of a series request."""
    request_id: int
    """The request the person sees: the series wish for a question about a volume."""
    reason: QuestionReason
    state: QuestionState
    """``obsolete`` also for an open question whose reason went away."""
    asked_by: Literal["admin", "audioarr"]
    asked_by_login: str | None = None
    """Only for whoever manages requests."""
    text: str | None
    """An admin's own words, shown as they are. ``None``: worded from ``reason`` and
    ``params`` by the app."""
    params: dict[str, Any]
    title: str
    """Book title or series name of the wish asked about."""
    book: BookSummary | None
    offer: BookSummary | None
    """What "yes" switches the wish to."""
    offer_edition: EditionOut | None
    """What "yes" pins: the audio drama or another narration."""
    answer: QuestionAnswer | None
    answer_text: str | None
    asked_at: datetime
    answered_at: datetime | None
    reminded: bool
    undo_until: datetime | None
    """Until then the app offers "Rückgängig" right after the answer."""
    can_change: bool
    """The answer can still be changed or taken back."""


class WishOut(_Out):
    id: int
    status: WishStatus
    status_message: str | None
    """Admins: what the backend says. Portal users: only while waiting for approval and the
    reason of a rejection; the rest is in ``progress`` (the message can name releases)."""
    language: Language
    book: BookSummary | None
    series: SeriesRefOut | None
    edition_id: int | None
    parent_id: int | None
    quality_profile_id: int | None
    requested_by: str | None
    last_searched_at: datetime | None
    fulfilled_at: datetime | None
    created_at: datetime
    updated_at: datetime
    actions: list[WishAction]
    volumes: list["WishOut"] = []
    """Child wishes of a series wish, in reading order. Empty for book wishes."""
    replaces: ReplacedItem | None = None
    """Upgrade: the book is in the library, the wish looks for a better release."""
    progress: RequestProgressOut | None = None
    """Stage, percent, remaining time and link to Audiobookshelf. Only in the answers of
    ``/wishes``."""
    notify_me: bool | None = None
    """"Notify me" of the person asking (AP-192). Only on top wishes in ``/wishes``."""
    fallback: WishFallbackOut | None = None
    """Admins only, and only while the wish has not taken it."""
    preferred_book: BookRef | None = None
    """The wish took the fallback: the book that was wished first. ``book`` is the edition in
    the fallback language."""
    note: str | None = None
    """What the person asking wrote with the request."""
    wanted_version: WishVersion | None = None
    """Chosen with the request: only this version fulfils the wish."""
    wanted_narrator: str | None = None
    """Chosen with the request: a release that names other narrators is not taken."""
    fallback_language: FallbackLanguage | None = None
    """Chosen with the request: the language the wish falls back to, ``none`` for never.
    ``None``: the setting applies."""
    question: QuestionOut | None = None
    """The open question about this wish, else the latest answered one while its answer can
    still be changed. Only in the answers of ``/wishes`` and of the answers to questions;
    volumes carry their own."""
