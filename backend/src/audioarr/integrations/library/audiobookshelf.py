"""Audiobookshelf as a library target.

API reference: https://api.audiobookshelf.org. Endpoints used:

- ``POST /api/authorize``              who the token belongs to, and the server version
- ``GET  /api/libraries``              libraries with their folders
- ``GET  /api/libraries/{id}/items``   item listing (ids and paths only)
- ``POST /api/items/batch/get``        full items, with series as name plus sequence
- ``POST /api/libraries/{id}/scan``    start a scan (admin only)
- ``POST /api/items/{id}/match``       quick match of one book (needs the "update" permission)

For M4B (``LibraryTools``, ``docs/m4b.md``), all admin only:

- ``POST   /api/items/{id}/scan``                 rescan one item, answers when done
- ``PATCH  /api/items/{id}/media``                set details
- ``POST   /api/items/{id}/chapters``             set chapters
- ``POST   /api/tools/item/{id}/encode-m4b``      start the M4B encoder
- ``DELETE /api/tools/item/{id}/encode-m4b``      cancel it
- ``POST   /api/tools/item/{id}/embed-metadata``  write details into the audio files
- ``GET    /api/tasks``                           running tasks
- ``POST   /api/cache/items/purge``               delete the encoder's backups

For tags (``LibraryTags``, "Angefragt von anna"):

- ``POST  /api/items/batch/get``     the tags an item has
- ``PATCH /api/items/{id}/media``    ``{"tags": [...]}`` replaces all tags of the item

For accounts (``LibraryAccounts``, ``LibraryAccess``), admin only:

- ``GET   /api/users``                        all accounts (AP-173), with their tag permission
- ``GET   /api/users/{id}``                   one account with its listening progress (AP-175)
                                              and its tag permission
- ``GET   /api/users/{id}/listening-stats``   its listening time per book and per day (AP-222)
- ``PATCH /api/users/{id}``                   ``{"permissions": {"accessAllTags": ...},
                                              "itemTagsSelected": [...]}``: which books it sees

The first two answers and the last carry the accounts' tokens, the third one the devices and IP
addresses of the recent sessions; the parsing below never reads them.

The item listing only carries series as display text ("Name #1, Other #2"), which cannot be
split reliably. Series and sequence are the whole point of this adapter, so full items are
always fetched through the batch endpoint, where they are structured.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import batched
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationError,
    IntegrationResponseError,
)
from audioarr.integrations.http import build_client, request, request_json
from audioarr.integrations.library.base import (
    AbsUser,
    EncodeOptions,
    LibraryAudioFile,
    LibraryAuthorRef,
    LibraryChapter,
    LibraryInfo,
    LibraryItem,
    LibraryItemDetail,
    LibraryMatch,
    LibraryMetadataUpdate,
    LibrarySearchHit,
    LibrarySeriesRef,
    LibraryTask,
    ListenedBook,
    ListeningProgress,
    ListeningStats,
    normalize_rel_path,
)
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

SYSTEM = "Audiobookshelf"

_ADMIN_USER_TYPES = frozenset({"root", "admin"})
_BOOK_MEDIA_TYPE = "book"
_PAGE_SIZE = 200
_BATCH_SIZE = 50
"""Full items are large (one entry per audio file), so they are fetched in small groups."""
_MAX_PAGES = 5000
_SCAN_TIMEOUT = httpx.Timeout(300.0, connect=10.0)
"""Rescanning one item probes every audio file; a book with hundreds of files takes a while."""


class _Wire(BaseModel):
    """The parts of Audiobookshelf's JSON this adapter reads. Everything else is ignored."""

    model_config = ConfigDict(extra="ignore")


class _WireUser(_Wire):
    username: str = ""
    type: str = ""
    is_active: bool = Field(default=True, alias="isActive")


class _WirePermissions(_Wire):
    access_all_tags: bool = Field(default=True, alias="accessAllTags")
    tags_denied: bool = Field(default=False, alias="selectedTagsNotAccessible")


class _WireAccount(_Wire):
    id: str
    username: str = ""
    email: str | None = None
    type: str = "user"
    is_active: bool = Field(default=True, alias="isActive")
    has_openid_link: bool = Field(default=False, alias="hasOpenIDLink")
    permissions: _WirePermissions = Field(default_factory=_WirePermissions)
    item_tags_selected: list[Any] = Field(default_factory=list, alias="itemTagsSelected")


class _WireAccounts(_Wire):
    users: list[_WireAccount] = Field(default_factory=list)


class _WireProgress(_Wire):
    library_item_id: str = Field(alias="libraryItemId")
    episode_id: str | None = Field(default=None, alias="episodeId")
    progress: float = 0.0
    is_finished: bool = Field(default=False, alias="isFinished")
    last_update: int | None = Field(default=None, alias="lastUpdate")
    """Milliseconds since the epoch."""
    current_time: float | None = Field(default=None, alias="currentTime")
    """Seconds."""
    duration: float | None = None
    """Seconds; 0 for a book marked as finished without listening."""
    hide_from_continue_listening: bool = Field(default=False, alias="hideFromContinueListening")
    finished_at: int | None = Field(default=None, alias="finishedAt")


class _WireAccountProgress(_Wire):
    """Only the progress of ``GET /api/users/{id}``: not the token, not the bookmarks."""

    media_progress: list[_WireProgress] = Field(default_factory=list, alias="mediaProgress")


class _WireAccountNow(_WireAccount, _WireAccountProgress):
    """``GET /api/users/{id}``: the account with its permission and its progress."""


def _from_millis(value: int | None) -> datetime | None:
    return datetime.fromtimestamp(value / 1000, tz=UTC) if value else None


def _account(account: _WireAccount) -> AbsUser:
    return AbsUser(
        id=account.id,
        username=account.username,
        email=_blank_to_none(account.email),
        type=account.type,
        is_active=account.is_active,
        has_openid_link=account.has_openid_link,
        access_all_tags=account.permissions.access_all_tags,
        tags_denied=account.permissions.tags_denied,
        tags=[tag for tag in account.item_tags_selected if isinstance(tag, str)],
    )


def _progress(wire: _WireAccountProgress) -> list[ListeningProgress]:
    """Books only, newest first."""
    found = [
        ListeningProgress(
            library_item_id=entry.library_item_id,
            progress=entry.progress,
            is_finished=entry.is_finished,
            last_update=_from_millis(entry.last_update),
            current_seconds=entry.current_time,
            duration_seconds=entry.duration or None,
            hidden=entry.hide_from_continue_listening,
            finished_at=_from_millis(entry.finished_at),
        )
        for entry in wire.media_progress
        if entry.episode_id is None
    ]
    oldest = datetime.min.replace(tzinfo=UTC)
    return sorted(found, key=lambda entry: entry.last_update or oldest, reverse=True)


class _WireNamed(_Wire):
    name: str = ""


class _WireListenedMetadata(_Wire):
    """``mediaMetadata`` of a session. Books have a list of ``authors``; podcasts have one
    ``author`` text instead, so a missing list marks something that is not a book."""

    title: str | None = None
    authors: list[_WireNamed] | None = None
    narrators: list[str] | None = None
    asin: str | None = None

    @field_validator("narrators", mode="before")
    @classmethod
    def _only_texts(cls, value: Any) -> Any:
        return (
            [entry for entry in value if isinstance(entry, str)]
            if isinstance(value, list)
            else value
        )


class _WireListenedItem(_Wire):
    time_listening: float | None = Field(default=None, alias="timeListening")
    media_metadata: _WireListenedMetadata | None = Field(default=None, alias="mediaMetadata")


class _WireListeningStats(_Wire):
    """``GET /api/users/{id}/listening-stats``. ``recentSessions`` is not read: it carries
    device details and IP addresses."""

    total_time: float | None = Field(default=None, alias="totalTime")
    items: dict[str, _WireListenedItem] = Field(default_factory=dict)
    days: dict[str, float | None] = Field(default_factory=dict)


class _WireServerSettings(_Wire):
    version: str | None = None


class _WireAuthorize(_Wire):
    user: _WireUser
    server_settings: _WireServerSettings | None = Field(default=None, alias="serverSettings")


class _WireFolder(_Wire):
    full_path: str = Field(alias="fullPath")


class _WireLibrary(_Wire):
    id: str
    name: str
    media_type: str = Field(default=_BOOK_MEDIA_TYPE, alias="mediaType")
    folders: list[_WireFolder] = Field(default_factory=list)


class _WireLibraries(_Wire):
    libraries: list[_WireLibrary]


class _WireListMedia(_Wire):
    ebook_format: str | None = Field(default=None, alias="ebookFormat")
    """Set when the item has an e-book the reader of Audiobookshelf opens."""


class _WireListEntry(_Wire):
    id: str
    media_type: str = Field(default=_BOOK_MEDIA_TYPE, alias="mediaType")
    rel_path: str | None = Field(default=None, alias="relPath")
    is_missing: bool = Field(default=False, alias="isMissing")
    media: _WireListMedia = Field(default_factory=_WireListMedia)


class _WireItemsPage(_Wire):
    results: list[_WireListEntry]
    total: int = 0


class _WireAuthor(_Wire):
    name: str
    id: str | None = None


class _WireSeries(_Wire):
    name: str
    sequence: str | int | float | None = None
    id: str | None = None


class _WireMetadata(_Wire):
    title: str | None = None
    subtitle: str | None = None
    authors: list[_WireAuthor] = Field(default_factory=list)
    narrators: list[str] = Field(default_factory=list)
    series: list[_WireSeries] = Field(default_factory=list)
    language: str | None = None
    asin: str | None = None
    isbn: str | None = None

    @field_validator("authors", "narrators", "series", mode="before")
    @classmethod
    def _as_list(cls, value: Any) -> Any:
        if value is None:
            return []
        # A listing filtered by series carries a single series object instead of a list.
        if isinstance(value, dict):
            return [value]
        return value


class _WireMedia(_Wire):
    metadata: _WireMetadata
    tags: list[Any] | None = None
    duration: float | None = None
    audio_files: list[Any] | None = Field(default=None, alias="audioFiles")
    num_audio_files: int | None = Field(default=None, alias="numAudioFiles")


class _WireItem(_Wire):
    id: str
    library_id: str = Field(alias="libraryId")
    path: str
    rel_path: str | None = Field(default=None, alias="relPath")
    is_missing: bool = Field(default=False, alias="isMissing")
    media_type: str = Field(default=_BOOK_MEDIA_TYPE, alias="mediaType")
    media: _WireMedia


class _WireBatch(_Wire):
    library_items: list[_WireItem] = Field(alias="libraryItems")


class _WireSearchHit(_Wire):
    """One entry of ``GET /api/search/books``. The fields differ per provider: the first four
    are common to all of them, the rest come from the Audible providers. Those are read
    leniently, a field of an unexpected type is left out."""

    title: str | None = None
    subtitle: str | None = None
    author: str | None = None
    cover: str | None = None
    asin: Any = None
    narrator: Any = None
    series: Any = None
    language: Any = None
    duration: Any = None
    abridged: Any = None
    publisher: Any = None
    description: Any = None


class _WireMatch(_Wire):
    """``{"updated", "libraryItem"}``, or ``{"warning"}`` when the provider found nothing."""

    updated: bool = False
    warning: str | None = None


def _parse[T: BaseModel](model: type[T], data: Any) -> T:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        # Only field names go into the message. The validation error itself quotes the values
        # it rejected, and the authorize response contains a user token.
        fields = sorted({".".join(str(part) for part in error["loc"]) for error in exc.errors()})
        raise IntegrationResponseError(
            f"{SYSTEM}: unerwartetes Antwortformat ({', '.join(fields[:5])})"
        ) from None


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _sequence(value: str | int | float | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return _blank_to_none(str(value))


def _to_library_item(wire: _WireItem) -> LibraryItem:
    metadata = wire.media.metadata
    audio_file_count = (
        len(wire.media.audio_files)
        if wire.media.audio_files is not None
        else wire.media.num_audio_files
    )
    return LibraryItem(
        id=wire.id,
        library_id=wire.library_id,
        path=wire.path,
        rel_path=normalize_rel_path(wire.rel_path) if wire.rel_path is not None else None,
        title=_blank_to_none(metadata.title) or wire.path.rstrip("/").rsplit("/", 1)[-1],
        subtitle=_blank_to_none(metadata.subtitle),
        authors=[author.name for author in metadata.authors if author.name.strip()],
        author_refs=[
            LibraryAuthorRef(name=author.name, id=_blank_to_none(author.id))
            for author in metadata.authors
            if author.name.strip()
        ],
        narrators=[narrator for narrator in metadata.narrators if narrator.strip()],
        series=[
            LibrarySeriesRef(
                name=series.name, sequence=_sequence(series.sequence), id=_blank_to_none(series.id)
            )
            for series in metadata.series
            if series.name.strip()
        ],
        language=_blank_to_none(metadata.language),
        asin=_blank_to_none(metadata.asin),
        isbn=_blank_to_none(metadata.isbn),
        duration_seconds=wire.media.duration,
        audio_file_count=audio_file_count,
        is_missing=wire.is_missing,
        # Kept exactly: Audiobookshelf compares tags as they are, and writing them back must
        # not change the ones AudioARR did not set.
        tags=[tag for tag in wire.media.tags or [] if isinstance(tag, str)],
    )


# --- Wire models for the M4B tools -------------------------------------------------------------


class _WireChapter(_Wire):
    start: float = 0.0
    end: float = 0.0
    title: str | None = None


class _WireFileMetadata(_Wire):
    filename: str | None = None
    path: str | None = None
    rel_path: str | None = Field(default=None, alias="relPath")
    size: int | None = None


class _WireMetaTags(_Wire):
    tag_title: str | None = Field(default=None, alias="tagTitle")


class _WireAudioFile(_Wire):
    index: int | None = None
    ino: str | int | None = None
    metadata: _WireFileMetadata = Field(default_factory=_WireFileMetadata)
    duration: float | None = None
    bit_rate: int | None = Field(default=None, alias="bitRate")
    codec: str | None = None
    channels: int | None = None
    exclude: bool = False
    chapters: list[_WireChapter] | None = None
    meta_tags: _WireMetaTags | None = Field(default=None, alias="metaTags")


class _WireDetailMetadata(_WireMetadata):
    genres: list[str] = Field(default_factory=list)
    publisher: str | None = None
    published_year: str | int | None = Field(default=None, alias="publishedYear")
    description: str | None = None

    @field_validator("genres", mode="before")
    @classmethod
    def _genres(cls, value: Any) -> Any:
        return [] if value is None else value


class _WireDetailMedia(_WireMedia):
    metadata: _WireDetailMetadata
    audio_files: list[_WireAudioFile] | None = Field(default=None, alias="audioFiles")
    chapters: list[_WireChapter] | None = None


class _WireDetailItem(_WireItem):
    is_file: bool = Field(default=False, alias="isFile")
    media: _WireDetailMedia


class _WireDetailBatch(_Wire):
    library_items: list[_WireDetailItem] = Field(alias="libraryItems")


class _WireTaskData(_Wire):
    library_item_id: str | None = Field(default=None, alias="libraryItemId")


class _WireTask(_Wire):
    id: str
    action: str | None = None
    data: _WireTaskData | None = None
    is_finished: bool = Field(default=False, alias="isFinished")
    is_failed: bool = Field(default=False, alias="isFailed")
    error: str | None = None


class _WireTasks(_Wire):
    tasks: list[_WireTask] = Field(default_factory=list)


class _WireScan(_Wire):
    result: str | None = None


class _WireUpdated(_Wire):
    updated: bool = False


def _chapter(wire: _WireChapter) -> LibraryChapter:
    return LibraryChapter(start=wire.start, end=wire.end, title=(wire.title or "").strip())


def _file_rel_path(item_path: str, wire: _WireAudioFile) -> str:
    """Path of the file inside the item folder.

    Taken from the full path where possible, because that is unambiguous; ``relPath`` and the
    file name are the fallbacks.
    """
    full = (wire.metadata.path or "").replace("\\", "/")
    folder = item_path.replace("\\", "/").rstrip("/") + "/"
    if full.startswith(folder):
        return normalize_rel_path(full[len(folder) :])
    return normalize_rel_path(wire.metadata.rel_path or wire.metadata.filename or "")


def _to_detail(wire: _WireDetailItem) -> LibraryItemDetail:
    files = [audio for audio in wire.media.audio_files or [] if not audio.exclude]
    files.sort(key=lambda audio: audio.index if audio.index is not None else 0)
    metadata = wire.media.metadata
    return LibraryItemDetail(
        item=_to_library_item(wire),
        audio_files=[
            LibraryAudioFile(
                index=audio.index if audio.index is not None else position,
                ino=str(audio.ino) if audio.ino is not None else None,
                rel_path=_file_rel_path(wire.path, audio),
                size=audio.metadata.size,
                duration=audio.duration,
                bitrate=audio.bit_rate,
                codec=_blank_to_none(audio.codec),
                channels=audio.channels,
                tag_title=_blank_to_none(audio.meta_tags.tag_title if audio.meta_tags else None),
                chapters=[_chapter(chapter) for chapter in audio.chapters or []],
            )
            for position, audio in enumerate(files, start=1)
        ],
        chapters=[_chapter(chapter) for chapter in wire.media.chapters or []],
        is_file=wire.is_file,
        genres=[genre for genre in metadata.genres if genre.strip()],
        publisher=_blank_to_none(metadata.publisher),
        published_year=_blank_to_none(
            str(metadata.published_year) if metadata.published_year is not None else None
        ),
        description=_blank_to_none(metadata.description),
    )


def _metadata_body(update: LibraryMetadataUpdate) -> dict[str, Any]:
    """The ``metadata`` object of ``PATCH /api/items/{id}/media``. Left-out fields stay."""
    body: dict[str, Any] = {}
    for field, key in (
        ("title", "title"),
        ("subtitle", "subtitle"),
        ("language", "language"),
        ("asin", "asin"),
        ("isbn", "isbn"),
        ("publisher", "publisher"),
        ("published_year", "publishedYear"),
        ("description", "description"),
    ):
        value = getattr(update, field)
        if value is not None:
            body[key] = value
    if update.abridged is not None:
        body["abridged"] = update.abridged
    if update.narrators is not None:
        body["narrators"] = list(update.narrators)
    if update.authors is not None:
        body["authors"] = [{"name": name} for name in update.authors]
    if update.series is not None:
        # Audiobookshelf only takes the sequence as a string; anything else clears it.
        body["series"] = [
            {"name": ref.name, "sequence": ref.sequence} if ref.sequence else {"name": ref.name}
            for ref in update.series
        ]
    return body


class AudiobookshelfTarget:
    """Reads libraries and items from Audiobookshelf, triggers scans and quick matches.

    As ``LibraryTarget``, nothing apart from a scan and the quick match of a book AudioARR
    imported changes anything in Audiobookshelf. The methods of ``LibraryTools`` (M4B) do, and
    are only called by the M4B jobs.
    """

    name = SYSTEM

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        token = token.strip()
        register_secret(token)
        self._client = build_client(
            base_url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def test(self) -> ConnectionTestResult:
        try:
            data = await request_json(self._client, "POST", "/api/authorize", system=SYSTEM)
            authorized = _parse(_WireAuthorize, data)
        except IntegrationError as exc:
            return ConnectionTestResult.failed(exc)

        version = authorized.server_settings.version if authorized.server_settings else None
        if not authorized.user.is_active:
            return ConnectionTestResult(
                ok=False,
                message=f"{SYSTEM}: der Nutzer zu diesem Token ist deaktiviert",
                version=version,
                refused=True,
            )
        if authorized.user.type not in _ADMIN_USER_TYPES:
            return ConnectionTestResult(
                ok=False,
                message=(
                    f"{SYSTEM}: das Token funktioniert, aber sein Nutzer ist kein Admin. "
                    "Ein Scan braucht einen Admin."
                ),
                version=version,
            )
        return ConnectionTestResult(ok=True, message=f"{SYSTEM}: verbunden", version=version)

    async def list_libraries(self) -> list[LibraryInfo]:
        data = await request_json(self._client, "GET", "/api/libraries", system=SYSTEM)
        return [
            LibraryInfo(
                id=library.id,
                name=library.name,
                media_type=library.media_type,
                folders=[folder.full_path for folder in library.folders],
            )
            for library in _parse(_WireLibraries, data).libraries
        ]

    async def list_items(self, library_id: str) -> list[LibraryItem]:
        """Return all books of a library. Podcast episodes are left out."""
        entries = await self._list_entries(library_id)
        items: list[LibraryItem] = []
        for chunk in batched([entry.id for entry in entries], _BATCH_SIZE, strict=False):
            items.extend(await self._get_items(chunk))
        return items

    async def get_item(self, item_id: str) -> LibraryItem | None:
        # The batch endpoint answers an unknown id with an empty list, where the single-item
        # endpoint answers 404. It also returns exactly the shape used for whole libraries.
        items = await self._get_items([item_id])
        return items[0] if items else None

    async def find_item_by_rel_path(self, library_id: str, rel_path: str) -> LibraryItem | None:
        wanted = normalize_rel_path(rel_path)
        for entry in await self._list_entries(library_id):
            if entry.rel_path is not None and normalize_rel_path(entry.rel_path) == wanted:
                return await self.get_item(entry.id)
        return None

    async def list_ebooks(self, library_id: str) -> dict[str, str]:
        return {
            normalize_rel_path(entry.rel_path): entry.id
            for entry in await self._list_entries(library_id)
            if entry.rel_path and entry.media.ebook_format and not entry.is_missing
        }

    async def scan(self, library_id: str, *, force: bool = False) -> None:
        await request(
            self._client,
            "POST",
            f"/api/libraries/{quote(library_id, safe='')}/scan",
            system=SYSTEM,
            params={"force": 1} if force else None,
        )

    async def match_item(
        self, item_id: str, *, provider: str, asin: str | None = None
    ) -> LibraryMatch:
        # Without overrideCover/overrideDetails, Audiobookshelf applies its own setting
        # "Prefer matched metadata": off fills only empty details, on overwrites them.
        body = {"provider": provider}
        if asin:
            body["asin"] = asin
        data = await request_json(
            self._client,
            "POST",
            f"/api/items/{quote(item_id, safe='')}/match",
            system=SYSTEM,
            json=body,
        )
        match = _parse(_WireMatch, data)
        return LibraryMatch(updated=match.updated, warning=_blank_to_none(match.warning))

    async def search_books(
        self, title: str, author: str | None, *, provider: str
    ) -> list[LibrarySearchHit]:
        params = {"title": title, "provider": provider}
        if author:
            params["author"] = author
        data = await request_json(
            self._client, "GET", "/api/search/books", system=SYSTEM, params=params
        )
        if isinstance(data, dict):
            # Some versions wrap the list.
            data = data.get("results", [])
        if not isinstance(data, list):
            raise IntegrationResponseError(f"{SYSTEM}: unerwartetes Antwortformat (search)")
        hits: list[LibrarySearchHit] = []
        for entry in data:
            if not isinstance(entry, dict):
                continue
            wire = _parse(_WireSearchHit, entry)
            found = _blank_to_none(wire.title)
            if found is None:
                continue
            hits.append(
                LibrarySearchHit(
                    title=found,
                    subtitle=_blank_to_none(wire.subtitle),
                    author=_blank_to_none(wire.author),
                    cover=_blank_to_none(wire.cover),
                    asin=_text(wire.asin),
                    narrator=_text(wire.narrator),
                    series=_search_series(wire.series),
                    language=_text(wire.language),
                    duration_minutes=_minutes(wire.duration),
                    abridged=wire.abridged if isinstance(wire.abridged, bool) else None,
                    publisher=_text(wire.publisher),
                    description=_text(wire.description),
                )
            )
        return hits

    # --- M4B tools (``LibraryTools``) ------------------------------------------------------

    async def get_item_detail(self, item_id: str) -> LibraryItemDetail | None:
        data = await request_json(
            self._client,
            "POST",
            "/api/items/batch/get",
            system=SYSTEM,
            json={"libraryItemIds": [item_id]},
        )
        for wire in _parse(_WireDetailBatch, data).library_items:
            if wire.id == item_id and wire.media_type == _BOOK_MEDIA_TYPE:
                return _to_detail(wire)
        return None

    async def get_item_details(self, item_ids: Sequence[str]) -> list[LibraryItemDetail]:
        if not item_ids:
            return []
        data = await request_json(
            self._client,
            "POST",
            "/api/items/batch/get",
            system=SYSTEM,
            json={"libraryItemIds": list(item_ids)},
        )
        by_id = {
            wire.id: _to_detail(wire)
            for wire in _parse(_WireDetailBatch, data).library_items
            if wire.media_type == _BOOK_MEDIA_TYPE
        }
        return [by_id[item_id] for item_id in item_ids if item_id in by_id]

    async def rescan_item(self, item_id: str) -> str:
        data = await request_json(
            self._client,
            "POST",
            f"/api/items/{quote(item_id, safe='')}/scan",
            system=SYSTEM,
            timeout=_SCAN_TIMEOUT,
        )
        return _parse(_WireScan, data).result or ""

    async def update_metadata(self, item_id: str, update: LibraryMetadataUpdate) -> bool:
        data = await request_json(
            self._client,
            "PATCH",
            f"/api/items/{quote(item_id, safe='')}/media",
            system=SYSTEM,
            json={"metadata": _metadata_body(update)},
        )
        return _parse(_WireUpdated, data).updated

    async def item_tags(self, item_ids: Sequence[str]) -> dict[str, list[str]]:
        tags: dict[str, list[str]] = {}
        for chunk in batched(dict.fromkeys(item_ids), _BATCH_SIZE, strict=False):
            for item in await self._get_items(chunk):
                tags[item.id] = item.tags
        return tags

    async def set_item_tags(self, item_id: str, tags: Sequence[str]) -> bool:
        # "tags" belongs at the top level: inside "metadata" Audiobookshelf ignores it.
        data = await request_json(
            self._client,
            "PATCH",
            f"/api/items/{quote(item_id, safe='')}/media",
            system=SYSTEM,
            json={"tags": list(tags)},
        )
        return _parse(_WireUpdated, data).updated

    async def set_chapters(self, item_id: str, chapters: list[LibraryChapter]) -> bool:
        body = {
            "chapters": [
                {"id": index, "start": chapter.start, "end": chapter.end, "title": chapter.title}
                for index, chapter in enumerate(chapters)
            ]
        }
        data = await request_json(
            self._client,
            "POST",
            f"/api/items/{quote(item_id, safe='')}/chapters",
            system=SYSTEM,
            json=body,
        )
        return _parse(_WireUpdated, data).updated

    async def start_m4b_encode(self, item_id: str, options: EncodeOptions) -> None:
        # The options travel in the query string, exactly as Audiobookshelf's own page sends
        # them.
        await request(
            self._client,
            "POST",
            f"/api/tools/item/{quote(item_id, safe='')}/encode-m4b",
            system=SYSTEM,
            params={
                "codec": options.codec,
                "bitrate": options.bitrate,
                "channels": str(options.channels),
            },
        )

    async def cancel_m4b_encode(self, item_id: str) -> bool:
        try:
            await request(
                self._client,
                "DELETE",
                f"/api/tools/item/{quote(item_id, safe='')}/encode-m4b",
                system=SYSTEM,
            )
        except IntegrationResponseError as exc:
            if exc.status_code == 404:
                return False
            raise
        return True

    async def list_tasks(self) -> list[LibraryTask]:
        data = await request_json(self._client, "GET", "/api/tasks", system=SYSTEM)
        return [
            LibraryTask(
                id=task.id,
                action=task.action or "",
                item_id=task.data.library_item_id if task.data else None,
                is_finished=task.is_finished,
                is_failed=task.is_failed,
                error=_blank_to_none(task.error),
            )
            for task in _parse(_WireTasks, data).tasks
        ]

    async def embed_metadata(self, item_id: str, *, force_chapters: bool = True) -> None:
        await request(
            self._client,
            "POST",
            f"/api/tools/item/{quote(item_id, safe='')}/embed-metadata",
            system=SYSTEM,
            params={"forceEmbedChapters": "1" if force_chapters else "0", "backup": "0"},
        )

    async def purge_item_cache(self) -> None:
        await request(self._client, "POST", "/api/cache/items/purge", system=SYSTEM)

    async def list_users(self) -> list[AbsUser]:
        """All accounts (AP-173). Needs the admin token; tokens in the answer are dropped."""
        data = await request_json(self._client, "GET", "/api/users", system=SYSTEM)
        return [_account(account) for account in _parse(_WireAccounts, data).users]

    async def set_tag_access(self, user_id: str, *, all_tags: bool, tags: Sequence[str]) -> None:
        """Which books the account sees: all, or only those with one of ``tags``.

        Audiobookshelf changes only the permissions named and keeps the others. The answer
        carries the account's token and is not read.
        """
        await request(
            self._client,
            "PATCH",
            f"/api/users/{quote(user_id, safe='')}",
            system=SYSTEM,
            json={
                "permissions": {"accessAllTags": all_tags, "selectedTagsNotAccessible": False},
                "itemTagsSelected": list(tags),
            },
        )

    async def listening_progress(self, user_id: str) -> list[ListeningProgress]:
        """What the account started or finished, books only, newest first (AP-175)."""
        url = f"/api/users/{quote(user_id, safe='')}"
        data = await request_json(self._client, "GET", url, system=SYSTEM)
        return _progress(_parse(_WireAccountProgress, data))

    async def account(self, user_id: str) -> tuple[AbsUser, list[str]]:
        """One account as it is now, with its tag permission, and the items it started or
        finished: books and podcasts (the item of an episode), each once, newest first. The
        answer's token is not read."""
        url = f"/api/users/{quote(user_id, safe='')}"
        wire = _parse(_WireAccountNow, await request_json(self._client, "GET", url, system=SYSTEM))
        newest = sorted(wire.media_progress, key=lambda entry: entry.last_update or 0, reverse=True)
        return _account(wire), list(dict.fromkeys(entry.library_item_id for entry in newest))

    async def listening_stats(self, user_id: str) -> ListeningStats:
        """Listening time of the account per book and per day (AP-222)."""
        url = f"/api/users/{quote(user_id, safe='')}/listening-stats"
        data = await request_json(self._client, "GET", url, system=SYSTEM)
        wire = _parse(_WireListeningStats, data)
        books = [
            ListenedBook(
                library_item_id=item_id,
                seconds=max(0.0, item.time_listening or 0.0),
                title=_blank_to_none(meta.title) or "",
                authors=[name for author in meta.authors if (name := author.name.strip())],
                narrators=[name for entry in meta.narrators or [] if (name := entry.strip())],
                asin=_blank_to_none(meta.asin),
            )
            for item_id, item in wire.items.items()
            if (meta := item.media_metadata) is not None and meta.authors is not None
        ]
        books.sort(key=lambda book: book.seconds, reverse=True)
        return ListeningStats(
            total_seconds=max(0.0, wire.total_time or 0.0),
            days={day: seconds for day, seconds in wire.days.items() if seconds},
            books=books,
        )

    async def _list_entries(self, library_id: str) -> list[_WireListEntry]:
        """Page through the listing of a library and return its books (ids and paths)."""
        url = f"/api/libraries/{quote(library_id, safe='')}/items"
        entries: dict[str, _WireListEntry] = {}
        seen = 0
        for page_number in range(_MAX_PAGES):
            data = await request_json(
                self._client,
                "GET",
                url,
                system=SYSTEM,
                # A fixed sort order keeps the pages stable while paging through them.
                params={"limit": _PAGE_SIZE, "page": page_number, "minified": 1, "sort": "addedAt"},
            )
            page = _parse(_WireItemsPage, data)
            for entry in page.results:
                if entry.media_type == _BOOK_MEDIA_TYPE:
                    entries.setdefault(entry.id, entry)
            seen += len(page.results)
            if not page.results or seen >= page.total:
                return list(entries.values())
        raise IntegrationResponseError(f"{SYSTEM}: die Liste der Einträge endet nicht")

    async def _get_items(self, item_ids: Sequence[str]) -> list[LibraryItem]:
        """Fetch full items in the order of ``item_ids``. Unknown ids are skipped."""
        data = await request_json(
            self._client,
            "POST",
            "/api/items/batch/get",
            system=SYSTEM,
            json={"libraryItemIds": list(item_ids)},
        )
        by_id = {
            wire.id: _to_library_item(wire)
            for wire in _parse(_WireBatch, data).library_items
            if wire.media_type == _BOOK_MEDIA_TYPE
        }
        missing = [item_id for item_id in item_ids if item_id not in by_id]
        if missing:
            logger.debug("%s did not return %d of %d items", SYSTEM, len(missing), len(item_ids))
        return [by_id[item_id] for item_id in item_ids if item_id in by_id]


def _text(value: Any) -> str | None:
    return _blank_to_none(value) if isinstance(value, str) else None


def _minutes(value: Any) -> int | None:
    """Audiobookshelf gives the runtime of an Audible search hit in whole minutes, 0 if unknown."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return round(value)


def _search_series(value: Any) -> list[tuple[str, str | None]]:
    """``[{"series": name, "sequence": "2"}]``; the API documentation calls the name ``name``."""
    if not isinstance(value, list):
        return []
    found: list[tuple[str, str | None]] = []
    for entry in value:
        if not isinstance(entry, dict):
            continue
        name = _text(entry.get("series")) or _text(entry.get("name"))
        sequence = entry.get("sequence")
        if isinstance(sequence, int | float) and not isinstance(sequence, bool):
            sequence = str(sequence)
        if name is not None:
            found.append((name, _text(sequence)))
    return found
