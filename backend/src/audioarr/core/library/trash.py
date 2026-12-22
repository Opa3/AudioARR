"""Papierkorb for book folders: put a folder away without deleting it, and get it back.

Meant for folders AudioARR cannot manage, such as books in another language than German or
English, but open to every folder without a book. A folder goes to
``.audioarr-papierkorb/<its path>`` inside the library folder, by rename only, like every move
(``core.library.moves``): hardlinks to downloads that still seed stay hardlinks, nothing is
copied or deleted. The trash folder holds a ``.ignore`` file, so Audiobookshelf and the scan
skip everything in it; it is created with that file before the first folder goes in.

Getting a folder back renames it to where it was. Emptying the trash is up to the person, by
hand on the server. All functions block on the disk: call them through ``asyncio.to_thread``.
"""

import errno
import os
import stat
from pathlib import Path

from audioarr.core.library.moves import TRASH_FOLDER, MoveCode, MoveError, execute_move

IGNORE_FILENAME = ".ignore"
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def trash_path(rel_path: str) -> str:
    """Where ``rel_path`` lies in the trash, relative to the library folder."""
    return f"{TRASH_FOLDER}/{rel_path}"


def ensure_trash(root: Path, *, folder_mode: int) -> None:
    """Create the trash folder with its ``.ignore`` file, if missing. Never follows links."""
    try:
        root_fd = os.open(root, _DIRECTORY_FLAGS)
    except OSError as exc:
        raise MoveError(MoveCode.IO_ERROR, f"Bibliotheksordner: {exc.strerror}") from exc
    try:
        try:
            os.mkdir(TRASH_FOLDER, 0o700, dir_fd=root_fd)
            created = True
        except FileExistsError:
            created = False
        except OSError as exc:
            raise _error(exc) from exc
        info = os.stat(TRASH_FOLDER, dir_fd=root_fd, follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode):
            raise MoveError(MoveCode.UNSAFE_PATH, f"{TRASH_FOLDER} ist kein echter Ordner")
        try:
            trash_fd = os.open(TRASH_FOLDER, _DIRECTORY_FLAGS, dir_fd=root_fd)
        except OSError as exc:
            raise _error(exc) from exc
        try:
            if created:
                os.fchmod(trash_fd, folder_mode)
            try:
                fd = os.open(
                    IGNORE_FILENAME,
                    os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                    0o644,
                    dir_fd=trash_fd,
                )
            except OSError as exc:
                raise _error(exc) from exc
            os.close(fd)
        finally:
            os.close(trash_fd)
    finally:
        os.close(root_fd)


def move_to_trash(root: Path, rel_path: str, *, folder_mode: int) -> str:
    """Put the book folder ``rel_path`` into the trash. Returns its path there."""
    if rel_path.split("/")[0] == TRASH_FOLDER:
        raise MoveError(MoveCode.UNSAFE_PATH, "liegt schon im Papierkorb")
    ensure_trash(root, folder_mode=folder_mode)
    target = trash_path(rel_path)
    execute_move(root, rel_path, target, folder_mode=folder_mode, trash=True)
    return target


def restore(root: Path, rel_path: str, *, folder_mode: int) -> None:
    """Move the folder of ``rel_path`` out of the trash back to ``rel_path``."""
    if rel_path.split("/")[0] == TRASH_FOLDER:
        raise MoveError(MoveCode.UNSAFE_PATH, "Ziel liegt im Papierkorb")
    execute_move(root, trash_path(rel_path), rel_path, folder_mode=folder_mode, trash=True)


def _error(exc: OSError) -> MoveError:
    code = MoveCode.NO_PERMISSION if exc.errno in (errno.EACCES, errno.EPERM) else MoveCode.IO_ERROR
    return MoveError(code, exc.strerror or str(exc))


__all__ = [
    "IGNORE_FILENAME",
    "TRASH_FOLDER",
    "ensure_trash",
    "move_to_trash",
    "restore",
    "trash_path",
]


_TEXT = {
    MoveCode.SOURCE_MISSING: "Der Ordner ist nicht mehr da",
    MoveCode.TARGET_EXISTS: "Am Ziel liegt schon ein Ordner",
    MoveCode.UNSAFE_PATH: "Ungültiger Pfad",
    MoveCode.OTHER_FILESYSTEM: "Ziel liegt auf einem anderen Dateisystem",
    MoveCode.NO_PERMISSION: "AudioARR darf den Ordner nicht verschieben (Rechte)",
    MoveCode.IO_ERROR: "Fehler beim Zugriff auf die Platte",
}


def describe(error: MoveError) -> str:
    """German text for the page."""
    text = _TEXT.get(error.code, str(error.code))
    detail = str(error)
    return f"{text}: {detail}" if detail else text


__all__ = [
    "IGNORE_FILENAME",
    "TRASH_FOLDER",
    "describe",
    "ensure_trash",
    "move_to_trash",
    "restore",
    "trash_path",
]
