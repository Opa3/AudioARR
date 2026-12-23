"""Status and option enums used by the ORM models.

Stored by value in plain string columns (see ``audioarr.db.columns.StrEnumType``), so new
members need no migration. ``Language`` and ``EditionKind`` live in ``audioarr.core.types``
because adapters use them as well.
"""

from enum import StrEnum


class AudioFormat(StrEnum):
    M4B = "m4b"
    M4A = "m4a"
    MP3 = "mp3"
    FLAC = "flac"
    OPUS = "opus"
    OGG = "ogg"
    OTHER = "other"


class Mp3Policy(StrEnum):
    """What a quality profile does with releases that consist of MP3 files."""

    KEEP = "keep"
    """Import as a multi-file book, no conversion."""
    CONVERT = "convert"
    """Import and let the library server convert to M4B (re-encodes, lossy)."""
    REJECT = "reject"
    """Do not pick MP3 releases."""


class WishVersion(StrEnum):
    """The version the person asking wants (``Wish.wanted_version``)."""

    UNABRIDGED = "unabridged"
    ABRIDGED = "abridged"
    ANY = "any"
    """Abridged is fine too, unabridged still wins: what "Ja, gekürzt" on a question sets
    (``core/questions.py``). Unlike ``None`` it lets an abridged release in whatever the
    quality profile says."""


class FallbackState(StrEnum):
    """What AudioARR knows about the same work in the fallback language of a wish
    (``core/language_fallback.py``)."""

    SUGGESTED = "suggested"
    """The language model named it and the catalog has it: waits for a person."""
    READY = "ready"
    """Sure without the language model, or a person accepted it: searched when the wished
    book finds no release."""
    DECLINED = "declined"
    """A person said no. Not looked up again."""
    UNKNOWN = "unknown"
    """Looked up and not found. Looked up again after a while."""


class WishStatus(StrEnum):
    AWAITING_APPROVAL = "awaiting_approval"
    """Wished by a portal user: nothing happens until an admin approves it."""
    PENDING = "pending"
    """Accepted, nothing has happened yet."""
    SEARCHING = "searching"
    NOT_FOUND = "not_found"
    """No acceptable release at the moment. The wish stays open and is searched again."""
    DOWNLOADING = "downloading"
    IMPORTING = "importing"
    NEEDS_ATTENTION = "needs_attention"
    """A person has to decide something, for example in a manual import."""
    CONVERTING = "converting"
    FULFILLED = "fulfilled"
    """The book is in the library and the library server shows it in the right place."""
    FAILED = "failed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    """An admin turned the wish down; ``status_message`` says why. The user may wish again."""


class QuestionReason(StrEnum):
    """Why a request asks the person who asked for it (``core/questions.py``).

    The first five AudioARR finds by itself, the others an admin picks instead of rejecting.
    """

    ABRIDGED_ONLY = "abridged_only"
    """Only abridged releases: is the abridged version fine too?"""
    OTHER_LANGUAGE = "other_language"
    """Only in the other language: is that fine too?"""
    NOT_RELEASED = "not_released"
    """Comes out later: fetch it then?"""
    IN_LIBRARY = "in_library"
    """The same work is in the library already, in another language or as another book."""
    LONG_NOT_FOUND = "long_not_found"
    """Not found for a long time: keep searching?"""
    AUDIO_DRAMA_ONLY = "audio_drama_only"
    """Only as an audio drama (admin)."""
    OTHER_NARRATOR = "other_narrator"
    """The narration asked for is not there (admin)."""
    COLLECTION_ONLY = "collection_only"
    """The volume only comes in a collection (admin)."""
    OWN_QUESTION = "own_question"
    """An admin asks in own words."""
    NOT_POSSIBLE = "not_possible"
    """An admin says no, with a reason: the wish is rejected underneath."""


class QuestionState(StrEnum):
    OPEN = "open"
    ANSWERED = "answered"
    WITHDRAWN = "withdrawn"
    """An admin took it back."""
    OBSOLETE = "obsolete"
    """The reason went away before an answer, for example the book was found after all."""


class QuestionAnswer(StrEnum):
    """The two buttons of a question: the first (light) one and the second."""

    YES = "yes"
    NO = "no"


class EbookStatus(StrEnum):
    """Lifecycle of an e-book request (``core/ebooks``)."""

    AWAITING_APPROVAL = "awaiting_approval"
    """Asked by a portal user: nothing happens until an admin approves it."""
    SEARCHING = "searching"
    """Accepted: searched now, or waiting for its turn."""
    NOT_FOUND = "not_found"
    """No release that is surely the book. Searched again now and then."""
    DOWNLOADING = "downloading"
    DONE = "done"
    """The file is in the e-book folder."""
    FAILED = "failed"
    """Something a person has to look at, for example a download without an e-book in it."""
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class HermesAccess(StrEnum):
    """What the chat agent does for a person who writes to it (``core/hermes/caller.py``)."""

    NONE = "none"
    """Nothing: the agent gets a clear no for them."""
    REQUEST = "request"
    """What the person may do in the request app: search, request within their rights and
    limits, look at, answer for and take back their own requests."""
    ADMIN = "admin"
    """Everything the agent can do, for every request."""


class DownloadStage(StrEnum):
    """Lifecycle of a download as AudioARR tracks it.

    Mirrors ``integrations.download_clients.base.DownloadState`` and adds the two states that
    only AudioARR knows: before the client has the download, and after AudioARR removed it.
    """

    PENDING = "pending"
    """Recorded, not handed to the download client yet."""
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    STALLED = "stalled"
    PAUSED = "paused"
    CHECKING = "checking"
    SEEDING = "seeding"
    """Files are complete and still being seeded."""
    COMPLETED = "completed"
    """Files are complete and no longer seeded."""
    ERROR = "error"
    MISSING = "missing"
    """The client does not know the download any more, although AudioARR did not remove it."""
    REMOVED = "removed"
    """Removed from the client by AudioARR."""


class ImportStatus(StrEnum):
    PENDING = "pending"
    ANALYZING = "analyzing"
    NEEDS_ATTENTION = "needs_attention"
    """Book, series, volume or language are not certain: waits for a manual decision."""
    IMPORTING = "importing"
    """Files are being linked into the library."""
    VERIFYING = "verifying"
    """Library scan requested, waiting until the item shows up in the right place."""
    CONVERTING = "converting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
