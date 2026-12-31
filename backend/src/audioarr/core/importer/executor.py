"""Carry out an ``ImportPlan``: put the files into the library, safely and repeatably.

How:

1. The book folder is assembled in a work folder inside the library
   (``.audioarr-import/``, hidden and marked with ``.ignore``, so Audiobookshelf skips it).
   Audio files are hardlinked from the download, a copy is made only where a hardlink is
   impossible. ``metadata.json`` and the cover are written there too.
2. Only the finished folder is moved to its place, with one rename. Audiobookshelf never sees
   a half-imported book. Missing author and series folders are created just before.
3. A second run with the same plan finds the folder with the same files and changes nothing.
   A folder with other content is never touched or overwritten.
4. An upgrade (``ImportPlan.replaces``) moves the old book folder (or file) to the recycle
   folder (``.audioarr-recycle/<time>-<id>/``, hidden and marked with ``.ignore``) just before
   the new folder takes its place. The import deletes nothing. If the new folder cannot be put in
   place, the old one is moved back.

Safety:

- The download is only ever read. No rename, no chmod, no write; a hardlink shares the data
  with the seeding torrent, so permissions of linked files stay as they are.
- Every folder below the library folder is opened without following links (``O_NOFOLLOW``),
  and all writes go through these folder handles. A link planted in the library cannot
  redirect the import elsewhere, not even between the check and the write.
- Folder and file names must be single, non-hidden path parts.

It blocks on disk. Call it through ``asyncio.to_thread`` from async code.
"""

import errno
import hashlib
import json
import os
import shutil
import stat
import time
from collections.abc import Collection, Iterator
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from audioarr.core.importer.models import (
    ImportOutcome,
    ImportPlan,
    ImportProblem,
    ImportStatus,
    PlannedFile,
    ProblemCode,
    TransferMethod,
    TransferredFile,
)
from audioarr.core.importer.naming import is_safe_name
from audioarr.core.library.scanner import AUDIO_EXTENSIONS
from audioarr.core.settings.schema import TransferMode
from audioarr.integrations.library.base import normalize_rel_path

WORK_FOLDER = ".audioarr-import"
RECYCLE_FOLDER = ".audioarr-recycle"
"""Replaced books go here. An import never deletes them; ``core.library.emptying`` does after
``library.trash_days``."""
METADATA_FILE = "metadata.json"
SPACE_RESERVE_BYTES = 256 * 1024 * 1024
"""Copies must leave at least this much free space in the library."""

_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_NEW_FILE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
# A hardlink is impossible across file systems (EXDEV), on file systems without links
# (EPERM, ENOTSUP), for files the user may not link (EPERM with fs.protected_hardlinks) and
# when a file has too many links (EMLINK). Then the file is copied.
_COPY_INSTEAD = frozenset({errno.EXDEV, errno.EPERM, errno.EMLINK, errno.ENOTSUP, errno.EOPNOTSUPP})
_CHUNK = 4 * 1024 * 1024


class ImportErrorCode(StrEnum):
    BLOCKED = "blocked"
    """The plan has problems the user has not accepted."""
    TARGET_EXISTS = "target_exists"
    SOURCE_CHANGED = "source_changed"
    UNSAFE_PATH = "unsafe_path"
    NO_SPACE = "no_space"
    IO_ERROR = "io_error"


class ImportFailedError(Exception):
    def __init__(
        self,
        code: ImportErrorCode,
        message: str,
        problems: list[ImportProblem] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.problems = problems or []


def execute_import(plan: ImportPlan, *, accept: Collection[ProblemCode] = ()) -> ImportOutcome:
    """Import according to ``plan``. ``accept`` lists problem codes the user confirmed.

    Raises ``ImportFailedError``. After a failure the library is as it was before, apart
    from at most an empty author or series folder that could not be removed again.
    """
    blocking = plan.blocking_problems(accept)
    if blocking:
        codes = ", ".join(sorted({problem.code.value for problem in blocking}))
        raise ImportFailedError(ImportErrorCode.BLOCKED, f"plan has problems: {codes}", blocking)
    if not plan.folders or not all(is_safe_name(name) for name in plan.folders):
        raise ImportFailedError(ImportErrorCode.UNSAFE_PATH, "invalid folder name in plan")
    names = [planned.name for planned in plan.files]
    if plan.cover:
        names.append(plan.cover.name)
    if not all(is_safe_name(name) for name in names) or len(set(names)) != len(names):
        raise ImportFailedError(ImportErrorCode.UNSAFE_PATH, "invalid file name in plan")
    if not plan.files:
        raise ImportFailedError(ImportErrorCode.BLOCKED, "plan has no audio files")

    try:
        root_fd = os.open(plan.library_root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as exc:
        raise ImportFailedError(
            ImportErrorCode.IO_ERROR, f"library folder not usable: {exc.strerror}"
        ) from exc
    try:
        return _Import(plan, root_fd).run()
    except OSError as exc:
        raise ImportFailedError(ImportErrorCode.IO_ERROR, _describe(exc)) from exc
    finally:
        os.close(root_fd)


@dataclass(frozen=True)
class _Recycled:
    """A replaced book in the recycle folder, with what it takes to move it back."""

    parent_fd: int
    bin_fd: int
    holder: str
    holder_fd: int
    name: str
    rel_path: str


class _Import:
    def __init__(self, plan: ImportPlan, root_fd: int) -> None:
        self.plan = plan
        self.root_fd = root_fd
        self.warnings: list[ImportProblem] = []
        self.copy_checked = False
        self.replaced = self._replaced_parts()

    def _replaced_parts(self) -> list[str] | None:
        if not self.plan.replaces:
            return None
        parts = self.plan.replaces.strip("/").split("/")
        if not all(is_safe_name(part) for part in parts):
            raise ImportFailedError(
                ImportErrorCode.UNSAFE_PATH, "invalid path of the book to replace"
            )
        return parts

    def run(self) -> ImportOutcome:
        plan = self.plan
        parents, book = plan.folders[:-1], plan.folders[-1]
        replaces_target = self.replaced is not None and normalize_rel_path(
            "/".join(self.replaced)
        ) == normalize_rel_path(plan.rel_path)
        with ExitStack() as stack:
            parent_fd = self._open_existing(parents, stack)
            if parent_fd is not None and self._book_is_present(
                parent_fd, book, replaced=replaces_target
            ):
                return ImportOutcome(
                    status=ImportStatus.ALREADY_PRESENT,
                    rel_path=plan.rel_path,
                    path=plan.path,
                )

        with ExitStack() as stack:
            work_fd = self._work_folder(stack)
            job = "import-" + hashlib.sha256(plan.rel_path.encode()).hexdigest()[:16]
            _remove_tree(work_fd, job)
            os.mkdir(job, 0o700, dir_fd=work_fd)
            created: list[str] = []
            recycled: _Recycled | None = None
            try:
                job_fd = _open_dir(work_fd, job, stack)
                os.mkdir(book, 0o700, dir_fd=job_fd)
                book_fd = _open_dir(job_fd, book, stack)
                files = self._fill(book_fd)
                os.fchmod(book_fd, plan.folder_mode)
                os.fsync(book_fd)

                parent_fd = self._create_parents(parents, stack, created)
                if self.replaced is not None:
                    recycled = self._recycle(self.replaced, job, stack)
                try:
                    os.rename(book, book, src_dir_fd=job_fd, dst_dir_fd=parent_fd)
                except OSError as exc:
                    if exc.errno in (errno.EEXIST, errno.ENOTEMPTY, errno.EISDIR, errno.ENOTDIR):
                        raise ImportFailedError(
                            ImportErrorCode.TARGET_EXISTS,
                            f"target folder appeared during the import: {plan.rel_path}",
                        ) from exc
                    raise
                os.fsync(parent_fd)
            except BaseException:
                if recycled is not None:
                    _restore(recycled)
                _remove_tree(work_fd, job)
                self._remove_created(created)
                raise
            os.rmdir(job, dir_fd=work_fd)

        return ImportOutcome(
            status=ImportStatus.IMPORTED,
            rel_path=plan.rel_path,
            path=plan.path,
            files=files,
            created_folders=created,
            warnings=self.warnings,
            recycled=recycled.rel_path if recycled is not None else None,
        )

    # -------------------------------------------------------------- folders

    def _open_existing(self, parts: list[str], stack: ExitStack) -> int | None:
        """Open the folder ``parts`` below the library folder, ``None`` if it does not exist."""
        fd = self.root_fd
        for part in parts:
            try:
                fd = _open_dir(fd, part, stack)
            except FileNotFoundError:
                return None
        return fd

    def _create_parents(self, parts: list[str], stack: ExitStack, created: list[str]) -> int:
        """Open the parent folders, creating missing ones. ``created`` collects new folders."""
        fd = self.root_fd
        for index, part in enumerate(parts):
            try:
                os.mkdir(part, 0o700, dir_fd=fd)
            except FileExistsError:
                fd = _open_dir(fd, part, stack)
                continue
            created.append("/".join(parts[: index + 1]))
            fd = _open_dir(fd, part, stack)
            os.fchmod(fd, self.plan.folder_mode)
        return fd

    def _remove_created(self, created: list[str]) -> None:
        """Remove folders this run created, deepest first, as long as they are empty."""
        for rel_path in reversed(created):
            *parents, name = rel_path.split("/")
            with ExitStack() as stack:
                try:
                    fd = self._open_existing(parents, stack)
                    if fd is not None:
                        os.rmdir(name, dir_fd=fd)
                except (OSError, ImportFailedError):
                    return

    def _recycle(self, parts: list[str], job: str, stack: ExitStack) -> _Recycled | None:
        """Move the book to replace into the recycle folder. ``None`` if it is not there."""
        *parents, name = parts
        parent_fd = self._open_existing(parents, stack)
        if parent_fd is None:
            return None
        try:
            info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise ImportFailedError(
                ImportErrorCode.UNSAFE_PATH, f"the book to replace is not a real folder: {name}"
            )
        bin_fd = self._work_folder(stack, RECYCLE_FOLDER)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        holder = f"{stamp}-{job.removeprefix('import-')}"
        os.mkdir(holder, 0o700, dir_fd=bin_fd)
        holder_fd = _open_dir(bin_fd, holder, stack)
        os.rename(name, name, src_dir_fd=parent_fd, dst_dir_fd=holder_fd)
        return _Recycled(
            parent_fd, bin_fd, holder, holder_fd, name, f"{RECYCLE_FOLDER}/{holder}/{name}"
        )

    def _work_folder(self, stack: ExitStack, name: str = WORK_FOLDER) -> int:
        """A hidden folder in the library root that Audiobookshelf skips (``.ignore``)."""
        with suppress(FileExistsError):
            os.mkdir(name, self.plan.folder_mode, dir_fd=self.root_fd)
        fd = _open_dir(self.root_fd, name, stack)
        try:
            marker = os.open(".ignore", _NEW_FILE_FLAGS, 0o644, dir_fd=fd)
        except FileExistsError:
            pass
        else:
            os.close(marker)
        return fd

    # ---------------------------------------------------------------- files

    def _book_is_present(self, parent_fd: int, book: str, *, replaced: bool = False) -> bool:
        """Whether the book folder holds exactly the planned audio files (an earlier run).

        Raises if the folder exists with anything else in it, unless it is the one the import
        replaces (``replaced``).
        """
        with ExitStack() as stack:
            try:
                book_fd = _open_dir(parent_fd, book, stack)
            except FileNotFoundError:
                return False
            entries = os.listdir(book_fd)  # noqa: PTH208 - listed through the folder handle
            if not entries:
                return False
            planned = {planned.name: planned for planned in self.plan.files}
            audio_names = {
                name for name in entries if Path(name).suffix.lower() in _audio_suffixes(self.plan)
            }
            if audio_names == set(planned) and all(
                _same_content(planned[name], book_fd) for name in planned
            ):
                return True
        if replaced:
            return False
        raise ImportFailedError(
            ImportErrorCode.TARGET_EXISTS,
            f"target folder exists with other content: {self.plan.rel_path}",
        )

    def _fill(self, book_fd: int) -> list[TransferredFile]:
        plan = self.plan
        transferred = [
            self._transfer(planned.source, planned.name, planned.size, book_fd)
            for planned in plan.files
        ]
        if plan.cover is not None:
            if plan.cover.data is not None:
                _write_new(book_fd, plan.cover.name, plan.cover.data, plan.file_mode)
                transferred.append(
                    TransferredFile(
                        name=plan.cover.name,
                        method=TransferMethod.WRITTEN,
                        size=len(plan.cover.data),
                    )
                )
            elif plan.cover.source is not None:
                size = os.lstat(plan.cover.source).st_size
                transferred.append(
                    self._transfer(plan.cover.source, plan.cover.name, size, book_fd)
                )
        content = (json.dumps(plan.metadata, ensure_ascii=False, indent=2) + "\n").encode()
        _write_new(book_fd, METADATA_FILE, content, plan.file_mode)
        transferred.append(
            TransferredFile(name=METADATA_FILE, method=TransferMethod.WRITTEN, size=len(content))
        )
        return transferred

    def _transfer(self, source: Path, name: str, size: int, book_fd: int) -> TransferredFile:
        info = os.lstat(source)
        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
            raise ImportFailedError(
                ImportErrorCode.SOURCE_CHANGED,
                f"download changed since the analysis: {source.name}",
            )
        if self.plan.transfer_mode is TransferMode.HARDLINK:
            try:
                os.link(source, name, dst_dir_fd=book_fd, follow_symlinks=False)
            except OSError as exc:
                if exc.errno not in _COPY_INSTEAD:
                    raise
            else:
                linked = os.stat(name, dir_fd=book_fd, follow_symlinks=False)
                if (linked.st_dev, linked.st_ino) != (info.st_dev, info.st_ino):
                    # The source was swapped between the check and the link.
                    os.unlink(name, dir_fd=book_fd)
                    raise ImportFailedError(
                        ImportErrorCode.SOURCE_CHANGED,
                        f"download changed during the import: {source.name}",
                    )
                if not info.st_mode & (stat.S_IRGRP | stat.S_IROTH):
                    self.warnings.append(
                        ImportProblem(
                            code=ProblemCode.SOURCE_PERMISSIONS,
                            detail="linked file is readable only by its owner",
                            rel_path=name,
                        )
                    )
                return TransferredFile(name=name, method=TransferMethod.HARDLINK, size=size)
        self._check_space(book_fd)
        _copy(source, info, name, book_fd, self.plan.file_mode)
        return TransferredFile(name=name, method=TransferMethod.COPY, size=size)

    def _check_space(self, book_fd: int) -> None:
        """Before the first copy: is there room for copying everything that is left?"""
        if self.copy_checked:
            return
        self.copy_checked = True
        needed = sum(planned.size for planned in self.plan.files) + SPACE_RESERVE_BYTES
        fs = os.statvfs(book_fd)
        if fs.f_bavail * fs.f_frsize < needed:
            raise ImportFailedError(
                ImportErrorCode.NO_SPACE,
                f"not enough free space in the library for a copy ({needed // 2**20} MiB needed)",
            )


@contextmanager
def _opened(path: Path) -> Iterator[int]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        yield fd
    finally:
        os.close(fd)


def _open_dir(parent_fd: int, name: str, stack: ExitStack) -> int:
    """Open the folder ``name`` inside ``parent_fd``. A link or a file there is refused."""
    try:
        fd = os.open(name, _DIRECTORY_FLAGS, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ImportFailedError(
                ImportErrorCode.UNSAFE_PATH, f"not a real folder: {name}"
            ) from exc
        raise
    stack.callback(os.close, fd)
    return fd


def _write_new(dir_fd: int, name: str, data: bytes, mode: int) -> None:
    fd = os.open(name, _NEW_FILE_FLAGS, 0o600, dir_fd=dir_fd)
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fchmod(fd, mode)
        os.fsync(fd)
    finally:
        os.close(fd)


def _copy(source: Path, info: os.stat_result, name: str, dir_fd: int, mode: int) -> None:
    with _opened(source) as source_fd:
        opened = os.fstat(source_fd)
        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            raise ImportFailedError(
                ImportErrorCode.SOURCE_CHANGED, f"download changed during the import: {source.name}"
            )
        target_fd = os.open(name, _NEW_FILE_FLAGS, 0o600, dir_fd=dir_fd)
        try:
            while True:
                chunk = os.read(source_fd, _CHUNK)
                if not chunk:
                    break
                view = memoryview(chunk)
                while view:
                    written = os.write(target_fd, view)
                    view = view[written:]
            os.fchmod(target_fd, mode)
            os.utime(target_fd, ns=(info.st_atime_ns, info.st_mtime_ns))
            os.fsync(target_fd)
        finally:
            os.close(target_fd)


def _same_content(planned: PlannedFile, dir_fd: int) -> bool:
    """The file in the library is the planned one: the same inode, or the same bytes."""
    try:
        existing = os.stat(planned.name, dir_fd=dir_fd, follow_symlinks=False)
        source = os.lstat(planned.source)
    except OSError:
        return False
    if not stat.S_ISREG(existing.st_mode) or existing.st_size != planned.size:
        return False
    if (existing.st_dev, existing.st_ino) == (source.st_dev, source.st_ino):
        return True
    fd = os.open(planned.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    try:
        with _opened(planned.source) as source_fd:
            while True:
                left = os.read(fd, _CHUNK)
                right = os.read(source_fd, _CHUNK)
                if left != right:
                    return False
                if not left:
                    return True
    finally:
        os.close(fd)


def _audio_suffixes(plan: ImportPlan) -> set[str]:
    return set(AUDIO_EXTENSIONS) | {Path(planned.name).suffix.lower() for planned in plan.files}


def _restore(recycled: _Recycled) -> None:
    """Move a replaced book back to where it was."""
    os.rename(
        recycled.name,
        recycled.name,
        src_dir_fd=recycled.holder_fd,
        dst_dir_fd=recycled.parent_fd,
    )
    with suppress(OSError):
        os.rmdir(recycled.holder, dir_fd=recycled.bin_fd)


def _remove_tree(dir_fd: int, name: str) -> None:
    """Remove ``name`` inside ``dir_fd`` without following links. Missing is fine."""
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(info.st_mode):
        shutil.rmtree(name, dir_fd=dir_fd)
    else:
        os.unlink(name, dir_fd=dir_fd)


def _describe(exc: OSError) -> str:
    name = Path(exc.filename).name if isinstance(exc.filename, str) else ""
    reason = exc.strerror or exc.__class__.__name__
    return f"{reason}: {name}" if name else reason
