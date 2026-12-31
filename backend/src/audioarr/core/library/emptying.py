"""Empty the two trash folders of the library after a while (``library.trash_days``).

``.audioarr-recycle`` holds replaced books (``core.importer``) and the originals of M4B
conversions (``core.m4b.ffmpeg``), ``.audioarr-papierkorb`` the folders a person put away
(``core.library.trash``). The days count from when something came into the trash, never from the
age of its files: a rename keeps their old dates.

- A replaced book carries that moment in the name of its holder folder.
- For a folder a person put away the database knows it.
- Anything else counts from the newest change of the folder or of a folder inside it. Coming in
  by rename changes that, so this is never earlier than the day it came.

Nothing outside the two folders is touched and no link is followed. All functions block on the
disk: call them through ``asyncio.to_thread``.
"""

import os
import re
import shutil
import stat
from collections.abc import Mapping
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from audioarr.core.importer.executor import RECYCLE_FOLDER
from audioarr.core.importer.naming import is_safe_name
from audioarr.core.library.moves import TRASH_FOLDER

_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_MARKER = ".ignore"
_STAMPED = re.compile(r"(\d{8}-\d{6})-[0-9a-f]{16}")
"""Name of the holder folder of a replaced book (``core.importer.executor``)."""

type Parts = tuple[str, ...]


@dataclass
class Emptied:
    """What one run did. Every path is relative to the library folder."""

    removed: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    """Folders the database has in the trash that are not there any more."""
    failed: list[tuple[str, str]] = field(default_factory=list)
    """What should have gone and could not, with the reason."""


def empty_trash(root: Path, *, days: int, known: Mapping[str, datetime], now: datetime) -> Emptied:
    """Delete what has been in a trash folder for more than ``days`` days. 0 keeps everything.

    ``known``: for each folder the database has in the trash, its path there
    (``.audioarr-papierkorb/...``) and when it was put there.
    """
    result = Emptied()
    if days <= 0:
        return result
    before = (now - timedelta(days=days)).timestamp()
    with ExitStack() as stack:
        try:
            root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        except OSError:
            return result
        stack.callback(os.close, root_fd)
        _empty_recycle(root_fd, before, stack, result)
        _empty_put_away(root_fd, known, before, stack, result)
    return result


def _empty_recycle(root_fd: int, before: float, stack: ExitStack, result: Emptied) -> None:
    folder_fd = _open(root_fd, (RECYCLE_FOLDER,), stack)
    if folder_fd is None:
        return
    for name in sorted(os.listdir(folder_fd)):  # noqa: PTH208 - through the folder handle
        if name == _MARKER:
            continue
        arrived = _stamp(name) or _arrived(folder_fd, name)
        if arrived is not None and arrived < before:
            _remove(folder_fd, name, f"{RECYCLE_FOLDER}/{name}", result)


def _empty_put_away(
    root_fd: int,
    known: Mapping[str, datetime],
    before: float,
    stack: ExitStack,
    result: Emptied,
) -> None:
    trash_fd = _open(root_fd, (TRASH_FOLDER,), stack)
    if trash_fd is None:
        # Not mounted, or never used: nothing is known to be gone then.
        return
    entries: dict[Parts, float] = {}
    for path, at in known.items():
        head, *rest = path.split("/")
        if head != TRASH_FOLDER or not rest or not all(is_safe_name(part) for part in rest):
            continue
        if _exists(trash_fd, tuple(rest)):
            entries[tuple(rest)] = at.timestamp()
        else:
            result.gone.append(path)
    _sweep_unknown(trash_fd, (), entries, before, stack, result)
    # Deepest first: a folder waits as long as a younger one still lies inside it.
    for parts in sorted(entries, key=len, reverse=True):
        if entries[parts] >= before or _holds(entries, parts):
            continue
        with ExitStack() as own:
            parent_fd = _open(trash_fd, parts[:-1], own)
            path = "/".join((TRASH_FOLDER, *parts))
            if parent_fd is None or not _remove(parent_fd, parts[-1], path, result):
                continue
        del entries[parts]
        _prune(trash_fd, parts, entries)


def _sweep_unknown(
    folder_fd: int,
    prefix: Parts,
    entries: Mapping[Parts, float],
    before: float,
    stack: ExitStack,
    result: Emptied,
) -> None:
    """Folders the database does not know: their own dates are all there is."""
    for name in sorted(os.listdir(folder_fd)):
        parts = (*prefix, name)
        if parts in entries or (not prefix and name == _MARKER):
            continue
        if _holds(entries, parts):
            child_fd = _open(folder_fd, (name,), stack)
            if child_fd is not None:
                _sweep_unknown(child_fd, parts, entries, before, stack, result)
            continue
        arrived = _arrived(folder_fd, name)
        if arrived is not None and arrived < before:
            _remove(folder_fd, name, "/".join((TRASH_FOLDER, *parts)), result)


def _holds(entries: Mapping[Parts, float], parts: Parts) -> bool:
    """Whether a known folder lies inside ``parts``."""
    return any(len(entry) > len(parts) and entry[: len(parts)] == parts for entry in entries)


def _open(parent_fd: int, parts: Parts, stack: ExitStack) -> int | None:
    """The folder ``parts`` below ``parent_fd``; ``None`` if there is no real folder there."""
    fd = parent_fd
    for part in parts:
        try:
            fd = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
        except OSError:
            return None
        stack.callback(os.close, fd)
    return fd


def _exists(trash_fd: int, parts: Parts) -> bool:
    """``False`` only if it is certainly not there: an error must not look like "gone"."""
    try:
        os.stat("/".join(parts), dir_fd=trash_fd, follow_symlinks=False)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        pass
    return True


def _stamp(name: str) -> float | None:
    match = _STAMPED.fullmatch(name)
    if match is None:
        return None
    try:
        at = datetime.strptime(match[1], "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
    except ValueError:
        return None
    return at.timestamp()


def _arrived(parent_fd: int, name: str) -> float | None:
    """The newest change of ``name`` or of a folder inside it; ``None`` if it cannot be read."""
    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        newest = max(info.st_mtime, info.st_ctime)
        if stat.S_ISDIR(info.st_mode):
            for _path, _folders, _files, fd in os.fwalk(name, dir_fd=parent_fd):
                inner = os.fstat(fd)
                newest = max(newest, inner.st_mtime, inner.st_ctime)
    except OSError:
        return None
    return newest


def _remove(parent_fd: int, name: str, path: str, result: Emptied) -> bool:
    try:
        if stat.S_ISDIR(os.stat(name, dir_fd=parent_fd, follow_symlinks=False).st_mode):
            shutil.rmtree(name, dir_fd=parent_fd)
        else:
            os.unlink(name, dir_fd=parent_fd)
    except OSError as exc:
        result.failed.append((path, exc.strerror or str(exc)))
        return False
    result.removed.append(path)
    return True


def _prune(trash_fd: int, parts: Parts, entries: Mapping[Parts, float]) -> None:
    """Remove the parent folders that are empty now, up to the trash folder."""
    for depth in range(len(parts) - 1, 0, -1):
        parent = parts[:depth]
        if parent in entries:
            return
        with ExitStack() as stack, suppress(OSError):
            above = _open(trash_fd, parent[:-1], stack)
            if above is not None:
                os.rmdir(parent[-1], dir_fd=above)


__all__ = ["Emptied", "empty_trash"]
