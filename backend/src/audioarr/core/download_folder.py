"""Existing downloads (AP-056): what lies in the download folders, for an import by hand.

AudioARR imports its own downloads by itself. Audiobooks that were downloaded before AudioARR
or by hand lie in the same folders. This module lists them, so that a person can say which
book one is and import it (``POST /api/v1/imports``). It only reads: no file is changed.

What is listed, for one folder below a download folder (``download_roots``):

- Its folders, and audio files that lie in it directly. Hidden entries are left out, symbolic
  links are not followed, and nothing inside the library folder is listed.
- Per entry the audio files below it, their size and the folders directly inside (a folder
  with many of them is a category or a series: open it rather than import it). At most
  ``MAX_FILES_PER_ENTRY`` files are looked at per entry and ``MAX_FILES`` per listing, the
  counts of an entry cut short are marked as incomplete.
- What the release parser reads from the name, and what AudioARR knows about the entry: the
  last import from exactly this path, whether it is one of AudioARR's own downloads, and an
  open wish whose book the name fits (a suggestion, never imported without a person).

Folders without audio files (films, comics) and what the parser takes for something other than
an audiobook are only listed with ``everything``.
"""

import asyncio
import os
import posixpath
import stat
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.imports import client_list, download_roots
from audioarr.core.library.scanner import AUDIO_EXTENSIONS
from audioarr.core.releases.parser import ParsedRelease, parse_release_name
from audioarr.core.releases.scoring import name_fits_book
from audioarr.core.settings import DownloadClientSettings, LibrarySettings, SabnzbdSettings
from audioarr.db.models import Book, BookAuthor, Download, ImportJob, Wish, WishStatus
from audioarr.integrations.download_clients.paths import PathMapping, to_local_path

MAX_FILES_PER_ENTRY = 2_000
"""Files and folders looked at below one entry."""
MAX_FILES = 50_000
"""Files and folders looked at for one listing."""
MAX_DEPTH = 6
"""Folder levels below an entry that are looked into."""

WAITING_WISHES = frozenset({WishStatus.PENDING, WishStatus.NOT_FOUND})
"""Wishes offered as suggestions: nothing works on them right now."""


class FolderError(Exception):
    """The folder may not be listed, or does not exist."""


@dataclass(frozen=True)
class FolderEntry:
    """A folder or an audio file directly in the listed folder."""

    name: str
    path: str
    """Absolute, as AudioARR sees it."""
    is_dir: bool
    audio_files: int = 0
    audio_bytes: int = 0
    subfolders: int = 0
    """Folders directly inside."""
    modified_at: datetime | None = None
    complete: bool = True
    """``False``: there were too many files to look at all, the counts are too low."""


@dataclass(frozen=True)
class Suggestion:
    """An open wish whose book the name of an entry fits."""

    wish_id: int
    book_id: int
    title: str
    authors: tuple[str, ...]


@dataclass(frozen=True)
class Source:
    entry: FolderEntry
    parsed: ParsedRelease
    last_import: ImportJob | None = None
    """The newest import from exactly this path."""
    download_id: int | None = None
    """One of AudioARR's own downloads: it is imported on its own."""
    suggestion: Suggestion | None = None


@dataclass(frozen=True)
class Listing:
    roots: list[str]
    """Download folders. An entry is never one of them."""
    root: str
    """The download folder the listed folder is in."""
    folder: str
    sources: list[Source]
    hidden: int = 0
    """Entries left out without ``everything``."""
    complete: bool = True
    """``False``: ``MAX_FILES`` was reached."""


@dataclass
class _Budget:
    left: int = MAX_FILES
    exhausted: bool = field(default=False)


def listing_roots(clients: DownloadClientSettings | Sequence[DownloadClientSettings]) -> list[str]:
    """Download folders to browse, as AudioARR sees them: the local side of the path mappings
    and the download folder of AudioARR's category, for qBittorrent and SABnzbd. A folder
    inside another one is not listed on its own (AudioARR's category folder usually lies in
    the folder with the older downloads). The folder that holds AudioARR's torrents comes
    first."""
    found = list(dict.fromkeys(download_roots(clients)))
    roots = [root for root in found if not any(_below(root, other) for other in found)]
    first = client_list(clients)[0] if client_list(clients) else None
    if first is not None and first.save_path:
        mappings = [PathMapping(remote=m.remote, local=m.local) for m in first.path_mappings]
        save = posixpath.normpath(to_local_path(first.save_path, mappings))
        roots.sort(key=lambda root: not _inside(save, root))
    return roots


def check_folder(
    path: str | None,
    qbittorrent: DownloadClientSettings | Sequence[DownloadClientSettings],
    library: LibrarySettings,
) -> tuple[list[str], str, str]:
    """``(roots, root, folder)`` for a folder that may be listed, else ``FolderError``.

    ``None``: the first download folder. Only download folders and folders below them, never
    inside the library, and not through a symbolic link that leads out of them.
    """
    roots = listing_roots(qbittorrent)
    if not roots:
        raise FolderError(
            "Kein Download-Ordner bekannt: in den qBittorrent-Einstellungen den Speicherort "
            "oder eine Pfadzuordnung angeben"
        )
    if path is None:
        folder = roots[0]
    else:
        if not path.startswith("/"):
            raise FolderError("Bitte einen absoluten Pfad angeben")
        folder = posixpath.normpath(path)
    root = next((root for root in roots if _inside(folder, root)), None)
    if root is None:
        raise FolderError(f"Nur Ordner in {', '.join(roots)} sind erlaubt")
    library_root = posixpath.normpath(library.root)
    if _inside(folder, library_root):
        raise FolderError("Der Ordner liegt in der Bibliothek")
    real = os.path.realpath(folder)
    if not _inside(real, os.path.realpath(root)):
        raise FolderError("Der Ordner führt aus dem Download-Ordner heraus")
    if not Path(folder).is_dir():
        raise FolderError(f"Den Ordner {folder} gibt es nicht")
    return roots, root, folder


def scan_folder(
    folder: str, *, skip: Sequence[str] = (), budget: _Budget | None = None
) -> list[FolderEntry]:
    """The entries of ``folder``, sorted by name. Blocking: run it in a thread.

    ``skip``: folders whose content is never listed (the library).
    """
    budget = budget if budget is not None else _Budget()
    try:
        with os.scandir(folder) as found:
            children = sorted(
                (child for child in found if not child.name.startswith(".")),
                key=lambda child: (child.name.casefold(), child.name),
            )
    except OSError as exc:
        raise FolderError(f"Der Ordner {folder} lässt sich nicht lesen: {exc.strerror}") from None
    entries: list[FolderEntry] = []
    for child in children:
        path = posixpath.join(folder, child.name)
        if any(_inside(path, skipped) for skipped in skip):
            continue
        try:
            info = child.stat(follow_symlinks=False)
        except OSError:
            continue
        modified = datetime.fromtimestamp(info.st_mtime, UTC)
        if stat.S_ISDIR(info.st_mode):
            entries.append(_folder_entry(child.name, path, modified, budget))
        elif stat.S_ISREG(info.st_mode) and _is_audio(child.name):
            entries.append(
                FolderEntry(
                    name=child.name,
                    path=path,
                    is_dir=False,
                    audio_files=1,
                    audio_bytes=info.st_size,
                    modified_at=modified,
                )
            )
    return entries


def _folder_entry(name: str, path: str, modified: datetime, budget: _Budget) -> FolderEntry:
    audio_files = audio_bytes = subfolders = 0
    seen = 0
    complete = True
    stack: list[tuple[str, int]] = [(path, 0)]
    while stack:
        current, depth = stack.pop()
        try:
            with os.scandir(current) as found:
                children = list(found)
        except OSError:
            continue
        for child in children:
            if seen >= MAX_FILES_PER_ENTRY or budget.left <= 0:
                complete = False
                budget.exhausted = budget.exhausted or budget.left <= 0
                break
            seen += 1
            budget.left -= 1
            if child.name.startswith("."):
                continue
            try:
                info = child.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(info.st_mode):
                if depth == 0:
                    subfolders += 1
                if depth + 1 < MAX_DEPTH:
                    stack.append((posixpath.join(current, child.name), depth + 1))
                else:
                    complete = False
            elif stat.S_ISREG(info.st_mode) and _is_audio(child.name):
                audio_files += 1
                audio_bytes += info.st_size
        if not complete:
            break
    return FolderEntry(
        name=name,
        path=path,
        is_dir=True,
        audio_files=audio_files,
        audio_bytes=audio_bytes,
        subfolders=subfolders,
        modified_at=modified,
        complete=complete,
    )


def _is_audio(name: str) -> bool:
    return posixpath.splitext(name)[1].lower() in AUDIO_EXTENSIONS


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _below(path: str, folder: str) -> bool:
    return path != folder and _inside(path, folder)


async def list_existing(
    session: AsyncSession,
    qbittorrent: DownloadClientSettings | Sequence[DownloadClientSettings],
    library: LibrarySettings,
    path: str | None = None,
    *,
    everything: bool = False,
) -> Listing:
    """What lies in a download folder, with what AudioARR knows about it."""
    roots, root, folder = check_folder(path, qbittorrent, library)
    budget = _Budget()
    entries = await asyncio.to_thread(
        scan_folder, folder, skip=[posixpath.normpath(library.root)], budget=budget
    )
    parsed = {entry.path: parse_release_name(_stem(entry)) for entry in entries}
    shown = [
        entry
        for entry in entries
        if everything
        or ((entry.audio_files > 0 or not entry.complete) and not parsed[entry.path].foreign_media)
    ]
    imports = await _last_imports(session, [entry.path for entry in shown])
    downloads = await _own_downloads(session, qbittorrent)
    wishes = await _waiting_wishes(session)
    sources = []
    for entry in shown:
        last = imports.get(entry.path)
        sources.append(
            Source(
                entry=entry,
                parsed=parsed[entry.path],
                last_import=last,
                download_id=downloads.get(entry.path),
                suggestion=None
                if last is not None
                else _suggest(entry, parsed[entry.path], wishes),
            )
        )
    return Listing(
        roots=roots,
        root=root,
        folder=folder,
        sources=sources,
        hidden=len(entries) - len(shown),
        complete=not budget.exhausted,
    )


def _stem(entry: FolderEntry) -> str:
    return entry.name if entry.is_dir else posixpath.splitext(entry.name)[0]


async def _last_imports(session: AsyncSession, paths: list[str]) -> dict[str, ImportJob]:
    if not paths:
        return {}
    newest: dict[str, ImportJob] = {}
    jobs = await session.scalars(
        select(ImportJob)
        .where(ImportJob.source_path.in_(paths))
        .order_by(ImportJob.created_at, ImportJob.id)
    )
    for job in jobs:
        newest[job.source_path] = job
    return newest


async def _own_downloads(
    session: AsyncSession, clients: DownloadClientSettings | Sequence[DownloadClientSettings]
) -> dict[str, int]:
    """AudioARR's downloads by their content path as AudioARR sees it."""
    mappings = {
        ("sabnzbd" if isinstance(settings, SabnzbdSettings) else "qbittorrent"): [
            PathMapping(remote=m.remote, local=m.local) for m in settings.path_mappings
        ]
        for settings in client_list(clients)
    }
    rows = await session.execute(
        select(Download.content_path, Download.id, Download.client).where(
            Download.content_path.is_not(None)
        )
    )
    return {
        posixpath.normpath(to_local_path(content_path, mappings.get(client, []))): download_id
        for content_path, download_id, client in rows
        if content_path
    }


async def _waiting_wishes(session: AsyncSession) -> list[tuple[Wish, Book, tuple[str, ...]]]:
    wishes = await session.scalars(
        select(Wish)
        .where(
            Wish.book_id.is_not(None),
            Wish.status.in_(WAITING_WISHES),
            Wish.replaces_item_id.is_(None),
        )
        .options(
            selectinload(Wish.book).selectinload(Book.author_links).selectinload(BookAuthor.author)
        )
        .order_by(Wish.id)
    )
    found = []
    for wish in wishes:
        if wish.book is None:
            continue
        authors = tuple(link.author.name for link in wish.book.author_links)
        found.append((wish, wish.book, authors))
    return found


def _suggest(
    entry: FolderEntry,
    parsed: ParsedRelease,
    wishes: list[tuple[Wish, Book, tuple[str, ...]]],
) -> Suggestion | None:
    if entry.audio_files == 0 and entry.complete:
        return None
    name = _stem(entry)
    fitting = [
        (wish, book, authors)
        for wish, book, authors in wishes
        if (parsed.language is None or parsed.language is wish.language)
        and name_fits_book(name, book.title, authors)
    ]
    if not fitting:
        return None
    # The longest title is the most specific one ("Die Jagd beginnt" over "Die Jagd").
    wish, book, authors = max(fitting, key=lambda found: (len(found[1].title), -found[0].id))
    return Suggestion(wish_id=wish.id, book_id=book.id, title=book.title, authors=authors)
