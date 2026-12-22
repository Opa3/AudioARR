"""Protection of the files that are still seeded (AP-077).

Audiobookshelf's encoder writes the finished M4B into the first audio file of the book (it opens
it for writing and renames it afterwards), and "embed metadata" rewrites every file in place.
A file in the library that is a hardlink of a seeded download shares its data with it: writing
into it would break the torrent.

So before an encode the first file gets its own copy (``break_link``), and the files in the
download folder are recorded (``snapshot``) and checked afterwards (``changed_files``). Files with
more than one link are never given to "embed metadata" (``can_embed``).

Blocking file work: call it with ``asyncio.to_thread``.
"""

import contextlib
import errno
import os
import shutil
import stat
from collections.abc import Iterable, Sequence
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ConfigDict

from audioarr.integrations.library.base import LibraryAudioFile

_CHUNK = 1024 * 1024
_SPACE_MARGIN = 256 * 1024 * 1024
"""Bytes kept free on top of what a copy or the merged file needs."""
_COPY_SUFFIX = ".audioarr-copy"
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_NEW_FILE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


class ProtectionError(Exception):
    """A file is not where it should be, or not safe to hand to the encoder.

    ``code``: ``unsafe_path``, ``missing``, ``not_a_file``, ``other_file``, ``no_space``,
    ``io_error``.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class LocalFile(BaseModel):
    """An audio file of the book as AudioARR sees it."""

    model_config = ConfigDict(frozen=True)

    rel_path: str
    """Inside the book folder."""
    path: str
    dev: int
    ino: int
    nlink: int
    size: int
    mtime_ns: int

    @property
    def is_linked(self) -> bool:
        """Shares its data with another name, usually the seeded download."""
        return self.nlink > 1


class FileState(BaseModel):
    """A file in the download folder as it was before the encode."""

    model_config = ConfigDict(frozen=True)

    path: str
    dev: int
    ino: int
    size: int
    mtime_ns: int


def _safe_parts(rel_path: str) -> list[str]:
    parts = [part for part in PurePosixPath(rel_path.replace("\\", "/")).parts if part != "/"]
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ProtectionError("unsafe_path", f"unusable path: {rel_path!r}")
    return parts


def book_folder(library_root: Path, rel_path: str) -> Path:
    """The book's folder below the library folder. Links on the way are refused."""
    folder = library_root.joinpath(*_safe_parts(rel_path))
    try:
        real_root = library_root.resolve(strict=True)
        real = folder.resolve(strict=True)
    except OSError as exc:
        raise ProtectionError("missing", f"book folder not found: {rel_path}") from exc
    if real != real_root.joinpath(*_safe_parts(rel_path)):
        raise ProtectionError("unsafe_path", f"the book folder goes through a link: {rel_path}")
    if not real.is_dir():
        raise ProtectionError("not_a_file", f"not a folder: {rel_path}")
    return real


def _describe(info: os.stat_result, rel_path: str, path: Path) -> LocalFile:
    return LocalFile(
        rel_path=rel_path,
        path=str(path),
        dev=info.st_dev,
        ino=info.st_ino,
        nlink=info.st_nlink,
        size=info.st_size,
        mtime_ns=info.st_mtime_ns,
    )


def locate_files(folder: Path, files: Sequence[LibraryAudioFile]) -> list[LocalFile]:
    """The library server's audio files in AudioARR's view of the book folder.

    Where the server tells its inode number, it must be the same: then both are certainly
    looking at the same file, and copying the right one protects the download.
    """
    found = []
    for audio in files:
        path = folder.joinpath(*_safe_parts(audio.rel_path))
        try:
            info = os.lstat(path)
        except FileNotFoundError as exc:
            raise ProtectionError(
                "missing", f"AudioARR does not see {audio.rel_path} in the book folder"
            ) from exc
        if not stat.S_ISREG(info.st_mode):
            raise ProtectionError("not_a_file", f"not a regular file: {audio.rel_path}")
        if audio.ino is not None and audio.ino.isdigit() and int(audio.ino) != info.st_ino:
            raise ProtectionError(
                "other_file",
                f"{audio.rel_path}: Audiobookshelf and AudioARR see different files",
            )
        found.append(_describe(info, audio.rel_path, path))
    return found


def free_space(folder: Path) -> int:
    return shutil.disk_usage(folder).free


def check_space(folder: Path, needed: int) -> None:
    free = free_space(folder)
    if free < needed + _SPACE_MARGIN:
        raise ProtectionError(
            "no_space",
            f"not enough free space in the library: {(needed + _SPACE_MARGIN) // 2**20} MiB "
            f"needed, {free // 2**20} MiB free",
        )


def break_link(file: LocalFile, *, mode: int) -> LocalFile:
    """Give the library file its own data: copy it next to itself and put the copy in place.

    The download keeps the original inode, untouched. A file without other links is returned
    as it is. The copy keeps the content and the modification time; it gets ``mode``.
    """
    if not file.is_linked:
        return file
    path = Path(file.path)
    check_space(path.parent, file.size)
    temp = f".{path.name}{_COPY_SUFFIX}"
    folder_fd = os.open(path.parent, _DIRECTORY_FLAGS)
    try:
        source_fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder_fd)
        try:
            opened = os.fstat(source_fd)
            if (opened.st_dev, opened.st_ino) != (file.dev, file.ino):
                raise ProtectionError("other_file", f"{file.rel_path} changed meanwhile")
            _remove_quietly(temp, folder_fd)
            target_fd = os.open(temp, _NEW_FILE_FLAGS, 0o600, dir_fd=folder_fd)
            try:
                _copy_data(source_fd, target_fd)
                os.fchmod(target_fd, mode)
                os.utime(target_fd, ns=(opened.st_atime_ns, opened.st_mtime_ns))
                os.fsync(target_fd)
            finally:
                os.close(target_fd)
        finally:
            os.close(source_fd)
        os.replace(temp, path.name, src_dir_fd=folder_fd, dst_dir_fd=folder_fd)
        os.fsync(folder_fd)
        info = os.stat(path.name, dir_fd=folder_fd, follow_symlinks=False)
    except ProtectionError:
        _remove_quietly(temp, folder_fd)
        raise
    except OSError as exc:
        _remove_quietly(temp, folder_fd)
        if exc.errno == errno.ENOSPC:
            raise ProtectionError("no_space", "the library ran out of space") from exc
        raise ProtectionError(
            "io_error", f"copy of {file.rel_path} failed: {exc.strerror}"
        ) from exc
    finally:
        os.close(folder_fd)
    return _describe(info, file.rel_path, path)


def _copy_data(source_fd: int, target_fd: int) -> None:
    while True:
        chunk = os.read(source_fd, _CHUNK)
        if not chunk:
            return
        view = memoryview(chunk)
        while view:
            written = os.write(target_fd, view)
            view = view[written:]


def _remove_quietly(name: str, folder_fd: int) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(name, dir_fd=folder_fd)


def snapshot(paths: Iterable[str | Path]) -> list[FileState]:
    """The state of files in the download folder. Missing files are left out."""
    states = []
    for path in paths:
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            states.append(
                FileState(
                    path=str(path),
                    dev=info.st_dev,
                    ino=info.st_ino,
                    size=info.st_size,
                    mtime_ns=info.st_mtime_ns,
                )
            )
    return states


def changed_files(states: Iterable[FileState]) -> list[str]:
    """Files of the snapshot whose content may have changed. A deleted file does not count:
    the download may have been removed meanwhile, which harms nothing."""
    changed = []
    for state in states:
        try:
            info = os.lstat(state.path)
        except FileNotFoundError:
            continue
        except OSError:
            changed.append(state.path)
            continue
        if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != (
            state.dev,
            state.ino,
            state.size,
            state.mtime_ns,
        ):
            changed.append(state.path)
    return changed


def can_embed(paths: Iterable[str | Path]) -> bool:
    """Whether the library server may write into these files: none shares its data."""
    for path in paths:
        try:
            info = os.lstat(path)
        except OSError:
            return False
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            return False
    return True
