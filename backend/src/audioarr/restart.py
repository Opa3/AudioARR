"""Restart of the running process, from the web UI (AP-232).

``audioarr serve`` (``__main__.serve``) attaches its uvicorn server here. A restart asks that
server to stop the way a ``docker stop`` does (jobs, open live streams, lifespan), and once it
has, ``serve`` replaces the process with a fresh one (``os.execv``): the same PID, so inside a
container nothing else notices, and it works whatever ``restart:`` the Compose entry has. The
new process runs the start as usual, including a planned restore and the migrations.

Without ``audioarr serve`` (tests, ``uvicorn --factory`` in development) there is nothing to
restart and ``request`` says so.
"""

import asyncio
import logging
import os
import sys
from typing import Protocol

logger = logging.getLogger(__name__)

DELAY_SECONDS = 0.5
"""Time for the answer to the request that asked for the restart to reach the browser."""


class _Server(Protocol):
    should_exit: bool


_server: _Server | None = None
_requested = False


def attach(server: _Server | None) -> None:
    global _server, _requested
    _server = server
    _requested = False


def available() -> bool:
    return _server is not None


def requested() -> bool:
    return _requested


def request() -> bool:
    """Stop the server soon and start again. False if this process cannot restart itself."""
    global _requested
    server = _server
    if server is None:
        return False
    _requested = True
    logger.warning("Restart requested, AudioARR stops and starts again")

    def stop() -> None:
        server.should_exit = True

    try:
        asyncio.get_running_loop().call_later(DELAY_SECONDS, stop)
    except RuntimeError:
        stop()
    return True


def replace_process() -> None:  # pragma: no cover - replaces the test process
    """Start AudioARR afresh in this process. Only after the server has stopped."""
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable, "-m", "audioarr", "serve"])  # noqa: S606
