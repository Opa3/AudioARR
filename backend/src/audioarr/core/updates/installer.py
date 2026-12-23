"""Asks ``arr`` on the server to install a newer release of AudioARR (``docs/updates.md``).

AudioARR can be open to the internet, and whoever controls Docker controls the server. So it has
no Docker access and does not update itself: it puts a small file into a folder, "please bring me
to version X", and ``arr`` (https://github.com/Opa3/arr) finds it there, checks it against the
releases on GitHub, copies the settings, starts the new version and goes back to the old one if
that does not run. How far it is stands in a second folder, which AudioARR can only read.

Both folders are there only if somebody switched that on at the server (``arr updater on``).
Without them there is no button, and nothing in here does anything.
"""

import contextlib
import json
import os
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast, get_args

from audioarr.core.updates.checker import parse_version

PROTOCOL = 1
"""Of the two files. ``arr`` knows the same number (``src/arrcli/updater.py`` there)."""
MAX_STATUS = 64 * 1024
MAX_DETAIL = 4000

type InstallJobState = Literal["running", "done", "failed", "rolled_back", "broken"]
"""``failed``: nothing was replaced, the old version runs. ``rolled_back``: the new one did not
run, the old one does again. ``broken``: neither ran."""

type InstallStep = Literal["check", "pull", "backup", "start", "verify", "rollback"]

_CODE = re.compile(r"[a-z_]{1,40}")
_ID = re.compile(r"[0-9A-Za-z-]{0,64}")


class InstallerBusyError(Exception):
    """An update is under way or asked for already."""


class InstallerUnavailableError(Exception):
    """``arr`` does not listen here, or the request could not be written."""


@dataclass(frozen=True)
class InstallJob:
    """The last update ``arr`` worked on."""

    id: str
    old: str
    new: str
    state: InstallJobState
    step: InstallStep
    code: str
    """Why it did not go well, empty otherwise: one of the reasons in ``docs/updates.md``."""
    detail: str
    """What Docker or the log said about it. Text, never HTML."""
    started_at: datetime | None
    finished_at: datetime | None


@dataclass(frozen=True)
class InstallState:
    """Whether ``arr`` can be asked, and how far it is."""

    available: bool
    arr: str = ""
    """Version of ``arr``."""
    waiting_id: str | None = None
    """The request that ``arr`` has not taken yet."""
    waiting_since: datetime | None = None
    job: InstallJob | None = None

    @property
    def busy(self) -> bool:
        return self.waiting_id is not None or (self.job is not None and self.job.state == "running")


def _read(path: Path, limit: int) -> Any:
    """A small JSON file; ``None`` if it is not there or not one."""
    try:
        with path.open("rb") as handle:
            return json.loads(handle.read(limit))
    except (OSError, ValueError, RecursionError):
        return None


def _time(value: object) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _version(value: object) -> str:
    numbers = parse_version(value)
    return ".".join(map(str, numbers)) if numbers else ""


def _job(raw: object) -> InstallJob | None:
    if not isinstance(raw, dict):
        return None
    state, step, code = raw.get("state"), raw.get("step"), str(raw.get("code") or "")
    if state not in get_args(InstallJobState.__value__):
        return None
    if step not in get_args(InstallStep.__value__):
        step = "check"
    request = str(raw.get("id") or "")
    return InstallJob(
        id=request if _ID.fullmatch(request) else "",
        old=_version(raw.get("old")),
        new=_version(raw.get("new")),
        state=cast(InstallJobState, state),
        step=cast(InstallStep, step),
        code=code if _CODE.fullmatch(code) else "",
        detail=str(raw.get("detail") or "").strip()[:MAX_DETAIL],
        started_at=_time(raw.get("started_at")),
        finished_at=_time(raw.get("finished_at")),
    )


class UpdateInstaller:
    """The two folders that ``arr`` shares with AudioARR."""

    def __init__(self, folder: Path) -> None:
        self.request_file = folder / "inbox" / "request.json"
        self.status_file = folder / "status" / "status.json"
        self._lock = threading.Lock()

    def state(self) -> InstallState:
        raw = _read(self.status_file, MAX_STATUS)
        if not isinstance(raw, dict) or raw.get("protocol") != PROTOCOL:
            return InstallState(available=False)
        waiting_id, waiting_since = None, None
        with contextlib.suppress(OSError):
            since = self.request_file.stat().st_mtime
            waiting_since = datetime.fromtimestamp(since, UTC)
            mine = _read(self.request_file, MAX_STATUS)
            waiting_id = str(mine.get("id") or "") if isinstance(mine, dict) else ""
        return InstallState(
            available=os.access(self.request_file.parent, os.W_OK),
            arr=str(raw.get("arr") or "")[:40],
            waiting_id=waiting_id,
            waiting_since=waiting_since,
            job=_job(raw.get("job")),
        )

    def request(self, version: str) -> str:
        """Ask for a version. Returns the id under which ``arr`` answers.

        The file appears as a whole: it gets its name when it is written."""
        with self._lock:
            state = self.state()
            if not state.available:
                raise InstallerUnavailableError("arr does not listen here")
            if state.busy:
                raise InstallerBusyError
            request_id = secrets.token_hex(16)
            data = {"protocol": PROTOCOL, "id": request_id, "action": "update", "version": version}
            unfinished = self.request_file.with_name("request.tmp")
            try:
                unfinished.write_text(json.dumps(data), encoding="utf-8")
                unfinished.replace(self.request_file)
            except OSError as error:
                raise InstallerUnavailableError(str(error)) from error
            return request_id

    def withdraw(self) -> bool:
        """Take back a request that ``arr`` has not taken yet. False: there is none any more."""
        with self._lock:
            try:
                self.request_file.unlink()
            except OSError:
                return False
            return True
