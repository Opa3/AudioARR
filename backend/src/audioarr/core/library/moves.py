"""Move book folders inside the library to where they belong (UP-25, AP-250, AP-251, AP-253).

Only ever with ``rename`` inside the library folder, never by copying and deleting:

- A rename keeps every inode. Files in the library that are hardlinks of files in the download
  folder stay hardlinks, the torrent client keeps seeding its own copy and notices nothing.
- Audiobookshelf finds a moved folder again by its inode and keeps the item with its id and
  everyone's listening progress (checked in its source, ``LibraryScanner``, v2.38.0).
- A target on another file system cannot be reached by a rename. That book is refused, there
  is no fallback to copying.
- An existing target is never replaced: the rename uses ``RENAME_NOREPLACE`` where the kernel
  has it and checks right before it everywhere else.

``plan_moves`` only reads (the dry run). ``execute_move`` creates missing author and series
folders, renames the book folder and removes folders that became empty, up to the library
folder. Every folder below the library folder is opened without following links. Both block on
the disk: call them through ``asyncio.to_thread``.
"""

import ctypes
import errno
import os
import stat
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from audioarr.core.importer.naming import is_safe_name

_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_RENAME_NOREPLACE = 1

TRASH_FOLDER = ".audioarr-papierkorb"
"""Folder in the library for book folders put away by hand (see ``core.library.trash``). Hidden
and with a ``.ignore`` file, so Audiobookshelf and the scan skip it."""


class MoveCode(StrEnum):
    SOURCE_MISSING = "source_missing"
    """The book folder is not there any more."""
    TARGET_EXISTS = "target_exists"
    """Something lies at the target path already."""
    UNSAFE_PATH = "unsafe_path"
    """A link or a file where a folder should be, an invalid name, or a target inside the book."""
    OTHER_FILESYSTEM = "other_filesystem"
    """Source and target are on different file systems: a rename is impossible."""
    NO_PERMISSION = "no_permission"
    """AudioARR may not change one of the folders (e.g. owned by root)."""
    BUSY = "busy"
    """An import or an M4B conversion works on the book right now."""
    DUPLICATE_TARGET = "duplicate_target"
    """Another book of the same run goes to the same target."""
    NOT_PROPOSED = "not_proposed"
    """The check proposes no other place for this book."""
    IO_ERROR = "io_error"


class MoveWarning(StrEnum):
    LINKED_FILES = "linked_files"
    """Files are hardlinks (usually of a download that is still seeding). A rename keeps them."""
    UNSURE = "unsure"
    """The check is not sure about the target."""
    IGNORED = "ignored"
    """A person chose to leave the book as it is."""


@dataclass(frozen=True)
class MoveNote:
    code: MoveCode | MoveWarning
    detail: str = ""


@dataclass
class MoveStep:
    """One planned move, with everything that speaks against it."""

    item_id: int
    source: str
    target: str
    problems: list[MoveNote] = field(default_factory=list)
    warnings: list[MoveNote] = field(default_factory=list)
    create: list[str] = field(default_factory=list)
    """Folders the move creates (author, series), relative to the library folder."""
    files: int = 0
    linked_files: int = 0

    @property
    def can_move(self) -> bool:
        return not self.problems


@dataclass(frozen=True)
class MoveOutcome:
    created: list[str]
    """Folders created for the target."""
    removed: list[str]
    """Folders removed because the move left them empty."""


class MoveError(Exception):
    def __init__(self, code: MoveCode, message: str) -> None:
        super().__init__(message)
        self.code = code


# --- dry run ------------------------------------------------------------------------------


def plan_moves(root: Path, moves: Sequence[tuple[int, str, str]]) -> list[MoveStep]:
    """Check ``(item_id, source, target)`` moves on the disk without changing anything."""
    steps = [
        MoveStep(item_id=item_id, source=source, target=target) for item_id, source, target in moves
    ]
    seen: dict[str, MoveStep] = {}
    for step in steps:
        key = step.target.casefold()
        if key in seen:
            step.problems.append(MoveNote(MoveCode.DUPLICATE_TARGET, seen[key].source))
            continue
        seen[key] = step
        _check_step(Path(root), step)
    return steps


def _check_step(root: Path, step: MoveStep) -> None:
    source_parts = step.source.split("/")
    target_parts = step.target.split("/")
    if not all(is_safe_name(part) for part in (*source_parts, *target_parts)):
        step.problems.append(MoveNote(MoveCode.UNSAFE_PATH, "ungültiger Name"))
        return
    if step.source == step.target:
        step.problems.append(MoveNote(MoveCode.NOT_PROPOSED))
        return
    if target_parts[: len(source_parts)] == source_parts:
        step.problems.append(MoveNote(MoveCode.UNSAFE_PATH, "Ziel liegt im Buchordner"))
        return

    try:
        source_info = _lstat(root, source_parts)
    except FileNotFoundError:
        step.problems.append(MoveNote(MoveCode.SOURCE_MISSING))
        return
    except _NotAFolder as exc:
        step.problems.append(MoveNote(MoveCode.UNSAFE_PATH, str(exc)))
        return
    except OSError as exc:
        step.problems.append(MoveNote(MoveCode.IO_ERROR, _describe(exc)))
        return
    if stat.S_ISLNK(source_info.st_mode):
        step.problems.append(MoveNote(MoveCode.UNSAFE_PATH, "Buchordner ist eine Verknüpfung"))
        return

    # The deepest folder of the target path that exists already.
    existing = 0
    parent_info = root.stat()
    for index in range(len(target_parts) - 1):
        try:
            info = _lstat(root, target_parts[: index + 1])
        except FileNotFoundError:
            break
        except (_NotAFolder, OSError) as exc:
            step.problems.append(MoveNote(MoveCode.UNSAFE_PATH, str(exc)))
            return
        if not stat.S_ISDIR(info.st_mode):
            step.problems.append(
                MoveNote(
                    MoveCode.UNSAFE_PATH, f"keine Ordner: {'/'.join(target_parts[: index + 1])}"
                )
            )
            return
        parent_info = info
        existing = index + 1
    step.create = [
        "/".join(target_parts[: index + 1]) for index in range(existing, len(target_parts) - 1)
    ]
    if not step.create:
        try:
            _lstat(root, target_parts)
        except FileNotFoundError:
            pass
        except (_NotAFolder, OSError) as exc:
            step.problems.append(MoveNote(MoveCode.UNSAFE_PATH, str(exc)))
            return
        else:
            step.problems.append(MoveNote(MoveCode.TARGET_EXISTS, step.target))
            return

    if parent_info.st_dev != source_info.st_dev:
        step.problems.append(MoveNote(MoveCode.OTHER_FILESYSTEM))
        return

    source_parent = root.joinpath(*source_parts[:-1])
    target_parent = root.joinpath(*target_parts[:existing])
    denied = [
        path
        for path in dict.fromkeys((source_parent, target_parent))
        if not os.access(path, os.W_OK | os.X_OK)
    ]
    if (
        stat.S_ISDIR(source_info.st_mode)
        and source_parts[:-1] != target_parts[:-1]
        and not os.access(root.joinpath(*source_parts), os.W_OK)
    ):
        # Moving a folder into another one changes its "..": that needs write access to it.
        denied.append(root.joinpath(*source_parts))
    if denied:
        step.problems.append(
            MoveNote(MoveCode.NO_PERMISSION, "; ".join(_owner(root, path) for path in denied))
        )
        return

    step.files, step.linked_files = _count_files(root.joinpath(*source_parts))
    if step.linked_files:
        step.warnings.append(MoveNote(MoveWarning.LINKED_FILES, str(step.linked_files)))


class _NotAFolder(Exception):
    pass


def _lstat(root: Path, parts: Sequence[str]) -> os.stat_result:
    """``lstat`` of ``root/parts`` where every folder on the way must be a real folder."""
    path = root
    for index, part in enumerate(parts):
        path = path / part
        info = path.lstat()
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise _NotAFolder(f"keine Ordner: {'/'.join(parts[: index + 1])}")
    return info


def _count_files(folder: Path) -> tuple[int, int]:
    """Files below ``folder`` and how many of them are hardlinks. Links are not followed."""
    files = linked = 0
    if not folder.is_dir():
        info = folder.lstat()
        return 1, int(info.st_nlink > 1)
    for directory, _dirs, names in os.walk(folder, followlinks=False):
        for name in names:
            try:
                info = (Path(directory) / name).lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                files += 1
                linked += info.st_nlink > 1
    return files, linked


def _owner(root: Path, path: Path) -> str:
    try:
        info = path.stat()
    except OSError:
        return str(path.relative_to(root)) or "."
    rel = str(path.relative_to(root)) if path != root else "Bibliotheksordner"
    return f"„{rel}“ gehört {info.st_uid}:{info.st_gid} ({stat.S_IMODE(info.st_mode):o})"


# --- moving -------------------------------------------------------------------------------


def execute_move(
    root: Path, source: str, target: str, *, folder_mode: int, trash: bool = False
) -> MoveOutcome:
    """Move the book folder ``source`` to ``target``, both relative to ``root``.

    With ``trash`` one of them may start with ``TRASH_FOLDER``. Raises ``MoveError`` and leaves
    the library as it was if the move is not possible.
    """
    source_parts = source.split("/")
    target_parts = target.split("/")
    if not (_safe_parts(source_parts, trash=trash) and _safe_parts(target_parts, trash=trash)):
        raise MoveError(MoveCode.UNSAFE_PATH, "ungültiger Name")
    if target_parts[: len(source_parts)] == source_parts:
        raise MoveError(MoveCode.UNSAFE_PATH, "Ziel liegt im Buchordner")

    with ExitStack() as stack:
        root_fd = stack.enter_context(_opened_root(root))
        try:
            source_parent = _walk(root_fd, source_parts[:-1], stack)
        except FileNotFoundError as exc:
            raise MoveError(MoveCode.SOURCE_MISSING, source) from exc
        name = source_parts[-1]
        try:
            info = os.stat(name, dir_fd=source_parent, follow_symlinks=False)
        except FileNotFoundError as exc:
            raise MoveError(MoveCode.SOURCE_MISSING, source) from exc
        if stat.S_ISLNK(info.st_mode):
            raise MoveError(MoveCode.UNSAFE_PATH, "Buchordner ist eine Verknüpfung")

        created: list[str] = []
        try:
            target_parent = _create(root_fd, target_parts[:-1], stack, created, folder_mode)
            if os.fstat(target_parent).st_dev != info.st_dev:
                raise MoveError(MoveCode.OTHER_FILESYSTEM, target)
            try:
                _rename_noreplace(source_parent, name, target_parent, target_parts[-1])
            except OSError as exc:
                if exc.errno in (errno.EEXIST, errno.ENOTEMPTY):
                    raise MoveError(MoveCode.TARGET_EXISTS, target) from exc
                if exc.errno == errno.EXDEV:
                    raise MoveError(MoveCode.OTHER_FILESYSTEM, target) from exc
                if exc.errno in (errno.EACCES, errno.EPERM):
                    raise MoveError(MoveCode.NO_PERMISSION, _describe(exc)) from exc
                raise MoveError(MoveCode.IO_ERROR, _describe(exc)) from exc
            _sync(target_parent, source_parent)
        except BaseException:
            _remove_empty(root_fd, created)
            raise
    with ExitStack() as stack:
        root_fd = stack.enter_context(_opened_root(root))
        removed = _remove_empty_parents(root_fd, source_parts[:-1], keep=target_parts[:-1])
    return MoveOutcome(created=created, removed=removed)


def _safe_parts(parts: Sequence[str], *, trash: bool) -> bool:
    if trash and len(parts) > 1 and parts[0] == TRASH_FOLDER:
        parts = parts[1:]
    return all(is_safe_name(part) for part in parts)


@contextmanager
def _opened_root(root: Path) -> Iterator[int]:
    try:
        fd = os.open(root, _DIRECTORY_FLAGS)
    except OSError as exc:
        raise MoveError(MoveCode.IO_ERROR, f"Bibliotheksordner: {_describe(exc)}") from exc
    try:
        yield fd
    finally:
        os.close(fd)


def _open_dir(parent_fd: int, name: str, stack: ExitStack) -> int:
    try:
        fd = os.open(name, _DIRECTORY_FLAGS, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise MoveError(MoveCode.UNSAFE_PATH, f"kein echter Ordner: {name}") from exc
        raise
    stack.callback(os.close, fd)
    return fd


def _walk(root_fd: int, parts: Sequence[str], stack: ExitStack) -> int:
    fd = root_fd
    for part in parts:
        fd = _open_dir(fd, part, stack)
    return fd


def _create(
    root_fd: int, parts: Sequence[str], stack: ExitStack, created: list[str], mode: int
) -> int:
    fd = root_fd
    for index, part in enumerate(parts):
        try:
            os.mkdir(part, 0o700, dir_fd=fd)
        except FileExistsError:
            fd = _open_dir(fd, part, stack)
            continue
        except OSError as exc:
            code = (
                MoveCode.NO_PERMISSION
                if exc.errno in (errno.EACCES, errno.EPERM)
                else MoveCode.IO_ERROR
            )
            raise MoveError(code, _describe(exc)) from exc
        created.append("/".join(parts[: index + 1]))
        fd = _open_dir(fd, part, stack)
        os.fchmod(fd, mode)
    return fd


def _remove_empty(root_fd: int, created: Sequence[str]) -> None:
    """Remove folders created for a move that did not happen, deepest first."""
    for rel_path in reversed(created):
        *parents, name = rel_path.split("/")
        with ExitStack() as stack:
            try:
                os.rmdir(name, dir_fd=_walk(root_fd, parents, stack))
            except (OSError, MoveError):
                return


def _remove_empty_parents(root_fd: int, parts: Sequence[str], *, keep: Sequence[str]) -> list[str]:
    """Remove the folders above a moved book that are empty now, up to the library folder.

    Only truly empty folders go (``rmdir``): a leftover cover or notes file keeps its folder.
    Folders on the way to the target stay.
    """
    removed: list[str] = []
    current = list(parts)
    while current:
        if list(keep[: len(current)]) == current:
            break
        *parents, name = current
        with ExitStack() as stack:
            try:
                os.rmdir(name, dir_fd=_walk(root_fd, parents, stack))
            except (OSError, MoveError):
                break
        removed.append("/".join(current))
        current = parents
    return removed


def _load_renameat2() -> object | None:
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        function = libc.renameat2
    except (OSError, AttributeError):
        return None
    function.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    function.restype = ctypes.c_int
    return function


_renameat2 = _load_renameat2()


def _rename_noreplace(source_fd: int, source: str, target_fd: int, target: str) -> None:
    """Rename that never replaces an existing target."""
    if _renameat2 is not None:
        result = _renameat2(  # type: ignore[operator]
            source_fd, os.fsencode(source), target_fd, os.fsencode(target), _RENAME_NOREPLACE
        )
        if result == 0:
            return
        code = ctypes.get_errno()
        if code not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
            raise OSError(code, os.strerror(code), source)
    # No RENAME_NOREPLACE (old kernel, file system without it): check right before.
    try:
        os.stat(target, dir_fd=target_fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target)
    os.rename(source, target, src_dir_fd=source_fd, dst_dir_fd=target_fd)


def _sync(*fds: int) -> None:
    """Write the changed folders to the disk. The rename happened already, so a file system
    that cannot sync folders is no reason to report the move as failed."""
    for fd in fds:
        with suppress(OSError):
            os.fsync(fd)


def _describe(exc: OSError) -> str:
    name = Path(exc.filename).name if isinstance(exc.filename, str) else ""
    reason = exc.strerror or exc.__class__.__name__
    return f"{reason}: {name}" if name else reason


__all__ = [
    "TRASH_FOLDER",
    "MoveCode",
    "MoveError",
    "MoveNote",
    "MoveOutcome",
    "MoveStep",
    "MoveWarning",
    "execute_move",
    "plan_moves",
]
