"""Receive an uploaded backup or move package (AP-231, AP-233).

The file comes as the raw request body (``application/octet-stream``), not as a form: it is
written to disk while it arrives, needs no form parser and can be refused before a single byte
is read. Password and file name travel percent-encoded in headers, because a password may hold
characters that a header cannot carry as they are; neither ends up in a log.
"""

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException, Request
from fastapi import status as http_status

from audioarr.backup import BackupError, BackupInfo
from audioarr.backup_package import (
    MAX_UPLOAD_BYTES,
    DamagedPackageError,
    PasswordError,
    WrongPasswordError,
    store_upload,
)
from audioarr.config import Settings

logger = logging.getLogger(__name__)

PASSWORD_HEADER = "X-Backup-Password"  # noqa: S105 - a header name
FILENAME_HEADER = "X-Backup-Filename"


def header_value(request: Request, name: str) -> str | None:
    raw = request.headers.get(name)
    return unquote(raw) if raw else None


def _too_large() -> HTTPException:
    return HTTPException(
        http_status.HTTP_413_CONTENT_TOO_LARGE,
        f"Die Datei ist größer als {MAX_UPLOAD_BYTES // 1024**3} GB",
    )


def _new_file(directory: Path) -> tuple[int, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=directory, prefix=".upload-")
    return descriptor, Path(name)


def _discard(path: Path) -> None:
    path.unlink(missing_ok=True)


async def receive(request: Request, directory: Path) -> Path:
    """Write the request body into a new file in ``directory`` (readable by the owner only)."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
        raise _too_large()
    descriptor, path = await asyncio.to_thread(_new_file, directory)
    size = 0
    try:
        with os.fdopen(descriptor, "wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise _too_large()
                await asyncio.to_thread(out.write, chunk)
    except BaseException:
        _discard(path)
        raise
    if size == 0:
        _discard(path)
        raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_CONTENT, "Es kam keine Datei an")
    return path


async def store(request: Request, settings: Settings) -> BackupInfo:
    """Receive the upload, check it and keep it as backup ``uploaded``.

    422 for a missing, short or wrong password and for a file that is not a backup, 409 for a
    backup this version cannot use (written by a newer one, damaged), 413 for a file too large.
    """
    upload = await receive(request, settings.backup_dir)
    try:
        return await asyncio.to_thread(
            store_upload,
            settings,
            upload,
            header_value(request, PASSWORD_HEADER),
            filename=header_value(request, FILENAME_HEADER) or "",
        )
    except (PasswordError, WrongPasswordError, DamagedPackageError) as exc:
        raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except BackupError as exc:
        raise HTTPException(http_status.HTTP_409_CONFLICT, str(exc)) from exc
    finally:
        _discard(upload)
