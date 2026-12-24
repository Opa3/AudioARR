"""Interface for library targets."""

import unicodedata
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from audioarr.integrations.base import ConnectionTestResult


def normalize_rel_path(rel_path: str) -> str:
    """Bring a path relative to the library folder into the form used to compare folders.

    Forward slashes, no leading or trailing slash, and composed Unicode: "ü" can be stored as
    one or as two code points depending on where the folder was created.
    """
    return unicodedata.normalize("NFC", rel_path.replace("\\", "/").strip("/"))


class LibraryInfo(BaseModel):
    id: str
    name: str
    media_type: str
    folders: list[str] = Field(default_factory=list)
    """Folder paths as the library server sees them (for Audiobookshelf e.g. /media/books)."""


class LibrarySeriesRef(BaseModel):
    name: str
    sequence: str | None = None
    id: str | None = None
    """Identifier of the series at the library server, for links to its page."""


class LibraryAuthorRef(BaseModel):
    name: str
    id: str | None = None
    """Identifier of the author at the library server, for links to their page."""


class LibraryItem(BaseModel):
    id: str
    library_id: str
    path: str
    """Folder of the item as the library server sees it."""
    rel_path: str | None = None
    """Path relative to the library folder, as ``normalize_rel_path`` returns it.

    This is the stable key between AudioARR and the library server, because both see the same
    library under different mount points (e.g. /srv/media/books and /media/books).
    """
    title: str
    subtitle: str | None = None
    authors: list[str] = Field(default_factory=list)
    author_refs: list[LibraryAuthorRef] = Field(default_factory=list)
    """``authors`` with their identifiers, where the server sends them."""
    narrators: list[str] = Field(default_factory=list)
    series: list[LibrarySeriesRef] = Field(default_factory=list)
    language: str | None = None
    asin: str | None = None
    isbn: str | None = None
    duration_seconds: float | None = None
    audio_file_count: int | None = None
    is_missing: bool = False
    tags: list[str] = Field(default_factory=list)
    """Tags of the item, exactly as the server stores them (case and spaces kept)."""


class LibraryMatch(BaseModel):
    """Answer of the library server to a quick match."""

    updated: bool = False
    """The server changed something (details, cover, authors or series)."""
    warning: str | None = None
    """Set when the provider had nothing for the book, as the server words it."""


class LibrarySearchHit(BaseModel):
    """A book that the library server found at a metadata provider (not in the library)."""

    title: str
    subtitle: str | None = None
    author: str | None = None
    """As the provider writes it, several authors in one text."""
    cover: str | None = None
    """Link to the cover image at the provider."""
    # Only the Audible providers ("audible", "audible.de", ...) fill the fields below.
    asin: str | None = None
    narrator: str | None = None
    """Several narrators in one text, like ``author``."""
    series: list[tuple[str, str | None]] = []
    """(name, position) of each series."""
    language: str | None = None
    """As the provider writes it ("German", "English")."""
    duration_minutes: int | None = None
    abridged: bool | None = None
    publisher: str | None = None
    description: str | None = None


@runtime_checkable
class LibraryTarget(Protocol):
    name: str

    async def test(self) -> ConnectionTestResult: ...

    async def list_libraries(self) -> list[LibraryInfo]: ...

    async def list_items(self, library_id: str) -> list[LibraryItem]: ...

    async def get_item(self, item_id: str) -> LibraryItem | None: ...

    async def find_item_by_rel_path(self, library_id: str, rel_path: str) -> LibraryItem | None:
        """Find the item whose folder is ``rel_path`` (relative to the library folder).

        Used after an import to check that the book arrived with the right series and sequence.
        """
        ...

    async def list_ebooks(self, library_id: str) -> dict[str, str]:
        """The items of a library that can be read there and are not missing: their folder
        relative to the library folder (as ``normalize_rel_path`` returns it) with their
        identifier.

        Only the light listing, no details: used to find e-books AudioARR filed.
        """
        ...

    async def scan(self, library_id: str, *, force: bool = False) -> None:
        """Ask the library server to pick up new and changed folders.

        Returns as soon as the server accepted the request; the scan itself runs in the
        background. ``force`` rescans items that have not changed on disk as well.
        """
        ...

    async def match_item(
        self, item_id: str, *, provider: str, asin: str | None = None
    ) -> LibraryMatch:
        """Let the library server look the book up at ``provider`` and fill in its details.

        For Audiobookshelf this is the quick match ("Match" in an item's editor). Whether details
        the item already has are overwritten is the server's own setting.
        """
        ...

    async def search_books(
        self, title: str, author: str | None, *, provider: str
    ) -> list[LibrarySearchHit]:
        """Let the library server search ``provider`` (e.g. ``itunes``) for a book.

        For Audiobookshelf this is the search of the "Match" tab. Nothing is changed.
        """
        ...

    async def aclose(self) -> None:
        """Release the HTTP connections. The adapter cannot be used afterwards."""
        ...


# --- Tools of the library server: metadata, chapters, M4B encoder (UP-07) ----------------------


class LibraryChapter(BaseModel):
    """A chapter in seconds from the start of the book (or of one file)."""

    start: float
    end: float
    title: str = ""


class LibraryAudioFile(BaseModel):
    """One audio file of an item, as the library server sees it."""

    index: int
    ino: str | None = None
    """Inode number on the server's file system. The same file seen by AudioARR has the same
    number, which proves that both look at the same file."""
    rel_path: str
    """Path relative to the item folder, e.g. "CD1/01.mp3"."""
    size: int | None = None
    duration: float | None = None
    """Seconds."""
    bitrate: int | None = None
    """Bits per second."""
    codec: str | None = None
    channels: int | None = None
    tag_title: str | None = None
    chapters: list[LibraryChapter] = Field(default_factory=list)
    """Chapters embedded in this file, in seconds from its start."""

    @property
    def extension(self) -> str:
        name = self.rel_path.rsplit("/", 1)[-1]
        return name.rsplit(".", 1)[-1].lower() if "." in name else ""


class LibraryItemDetail(BaseModel):
    """An item with the files the server plays, in play order (excluded files left out)."""

    item: LibraryItem
    audio_files: list[LibraryAudioFile] = Field(default_factory=list)
    chapters: list[LibraryChapter] = Field(default_factory=list)
    """Chapters of the book as the server plays them."""
    is_file: bool = False
    """The item is a single file directly in the library folder, not a folder."""
    genres: list[str] = Field(default_factory=list)
    publisher: str | None = None
    published_year: str | None = None
    description: str | None = None


class LibraryTask(BaseModel):
    """A running task of the library server (encoder, metadata embedding)."""

    id: str
    action: str
    item_id: str | None = None
    is_finished: bool = False
    is_failed: bool = False
    error: str | None = None


class LibraryMetadataUpdate(BaseModel):
    """Details to set on an item. ``None`` leaves a field as it is."""

    title: str | None = None
    subtitle: str | None = None
    authors: list[str] | None = None
    narrators: list[str] | None = None
    series: list[LibrarySeriesRef] | None = None
    language: str | None = None
    """As the server writes it after its own Audible match ("German", "English")."""
    asin: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    published_year: str | None = None
    description: str | None = None
    abridged: bool | None = None


class EncodeOptions(BaseModel):
    codec: str = "aac"
    """``copy`` joins AAC files without encoding them again, ``aac`` encodes."""
    bitrate: str = "128k"
    channels: int = 2


@runtime_checkable
class LibraryTools(Protocol):
    """The tools of the library server AudioARR uses for M4B (``docs/m4b.md``).

    Separate from ``LibraryTarget``: these calls change items, the target only reads and scans.
    """

    name: str

    async def get_item_detail(self, item_id: str) -> LibraryItemDetail | None: ...

    async def get_item_details(self, item_ids: Sequence[str]) -> list[LibraryItemDetail]:
        """Several items in one request, in the order asked for. Unknown ids are left out."""
        ...

    async def rescan_item(self, item_id: str) -> str:
        """Scan one item now and wait for the result (e.g. ``UPDATED``, ``NOTHING``)."""
        ...

    async def update_metadata(self, item_id: str, update: LibraryMetadataUpdate) -> bool:
        """Set details of an item. Returns whether the server changed anything."""
        ...

    async def set_chapters(self, item_id: str, chapters: list[LibraryChapter]) -> bool: ...

    async def start_m4b_encode(self, item_id: str, options: EncodeOptions) -> None:
        """Start the server's M4B encoder. Returns once the task is started."""
        ...

    async def cancel_m4b_encode(self, item_id: str) -> bool:
        """Cancel a running encode. ``False`` if none was running."""
        ...

    async def list_tasks(self) -> list[LibraryTask]: ...

    async def embed_metadata(self, item_id: str, *, force_chapters: bool = True) -> None:
        """Write details and chapters into the audio files, in place.

        Never for files that are hardlinked to a download (AP-077): the server overwrites them.
        """
        ...

    async def purge_item_cache(self) -> None:
        """Delete the backups the encoder left on the server, for all items."""
        ...

    async def aclose(self) -> None: ...


@runtime_checkable
class LibraryTags(Protocol):
    """Tags of items in the library server, set with the admin token (``docs/bibliothek.md``).

    AudioARR tags each book with the people who requested it ("Angefragt von anna").
    """

    name: str

    async def item_tags(self, item_ids: Sequence[str]) -> dict[str, list[str]]:
        """The tags of these items. Items the server does not know are left out."""
        ...

    async def set_item_tags(self, item_id: str, tags: Sequence[str]) -> bool:
        """Replace all tags of one item with ``tags``. Returns whether the server changed
        anything. The server has no "add": keep the tags the item has and append to them."""
        ...

    async def aclose(self) -> None: ...


class AbsUser(BaseModel):
    """An account in Audiobookshelf (AP-173). Never its token."""

    id: str
    username: str
    email: str | None = None
    type: str = "user"
    """``root``, ``admin``, ``user`` or ``guest``."""
    is_active: bool = True
    has_openid_link: bool = False
    """Audiobookshelf knows the account from an OpenID login (Keycloak)."""
    access_all_tags: bool = True
    """Sees every book, whatever its tags. ``False``: only books with one of ``tags``, or with
    ``tags_denied`` all books without any of them."""
    tags_denied: bool = False
    """``tags`` are the ones the account may not see (``selectedTagsNotAccessible``)."""
    tags: list[str] = Field(default_factory=list)
    """The tags of the permission (``itemTagsSelected``)."""


class ListeningProgress(BaseModel):
    """How far one account got with one book (AP-175)."""

    library_item_id: str
    progress: float = 0.0
    """0 to 1; 1 once finished."""
    is_finished: bool = False
    last_update: datetime | None = None
    current_seconds: float | None = None
    """Where the account stopped."""
    duration_seconds: float | None = None
    """Length of the book as the server played it; ``None`` if it does not know (a book marked
    as finished without listening)."""
    hidden: bool = False
    """The account took the book off its "continue listening" shelf."""
    finished_at: datetime | None = None


class ListenedBook(BaseModel):
    """How long one account listened to one book, all sessions together (AP-222)."""

    library_item_id: str
    seconds: float = 0.0
    title: str = ""
    authors: list[str] = Field(default_factory=list)
    narrators: list[str] = Field(default_factory=list)
    asin: str | None = None


class ListeningStats(BaseModel):
    """What one account heard, as the library server counts it (AP-222)."""

    total_seconds: float = 0.0
    """All listening time of the account, podcasts included."""
    days: dict[str, float] = Field(default_factory=dict)
    """Seconds per day (``YYYY-MM-DD`` in the server's time zone), podcasts included."""
    books: list[ListenedBook] = Field(default_factory=list)
    """Books only, the most listened first."""


@runtime_checkable
class LibraryAccess(Protocol):
    """What limiting the accounts to their own books needs (``core/library/abs_access.py``):
    the accounts, what they listened to, the tags of books and the tag permission.

    ``account`` reads one account as it is now, with the items it started or finished: books
    and podcasts, in every library.
    ``set_tag_access`` with ``all_tags`` lets the account see every book again; otherwise it
    sees only books with one of ``tags``. Both raise an ``IntegrationError`` when the account
    is unknown, ``set_tag_access`` also for the server's root, or when the server fails.
    """

    name: str

    async def list_users(self) -> list[AbsUser]: ...

    async def account(self, user_id: str) -> tuple[AbsUser, list[str]]: ...

    async def item_tags(self, item_ids: Sequence[str]) -> dict[str, list[str]]: ...

    async def set_item_tags(self, item_id: str, tags: Sequence[str]) -> bool: ...

    async def set_tag_access(
        self, user_id: str, *, all_tags: bool, tags: Sequence[str]
    ) -> None: ...

    async def aclose(self) -> None: ...


@runtime_checkable
class LibraryAccounts(Protocol):
    """The accounts of the library server, read with the admin token.

    ``listening_progress`` lists what one account started or finished, books only, the newest
    first. ``listening_stats`` sums up its listening sessions (AP-222). Both raise an
    ``IntegrationError`` when the account is unknown or the server fails.
    """

    async def list_users(self) -> list[AbsUser]: ...

    async def listening_progress(self, user_id: str) -> list[ListeningProgress]: ...

    async def listening_stats(self, user_id: str) -> ListeningStats: ...

    async def aclose(self) -> None: ...
