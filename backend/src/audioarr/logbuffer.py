"""The latest log lines in memory, for the system page (docs/betrieb.md#systemseite).

The container log stays the real log. This buffer holds only what happened since the start,
so the page can show recent warnings without access to Docker. Lines pass through ``redact``
like every other log output, so secrets never reach it.
"""

import itertools
import logging
import threading
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

from audioarr.logging import redact

DEFAULT_CAPACITY = 2000
# Every HTTP request is logged by uvicorn.access. The system page asks every few seconds, so
# these lines would push out everything else.
_SKIPPED_LOGGERS = frozenset({"uvicorn.access"})
_MAX_MESSAGE_LENGTH = 4000


@dataclass(frozen=True)
class LogLine:
    id: int
    """Rising number since the start. ``after`` asks for newer lines."""
    time: datetime
    level: str
    levelno: int
    logger: str
    message: str
    exception: str | None


class LogBuffer(logging.Handler):
    """Keeps the newest ``capacity`` records. Thread-safe, attach with ``install``."""

    def __init__(self, capacity: int = DEFAULT_CAPACITY, level: int = logging.INFO) -> None:
        super().__init__(level)
        self._lines: deque[LogLine] = deque(maxlen=capacity)
        self._ids = itertools.count(1)
        self._guard = threading.Lock()
        self._formatter = logging.Formatter()

    def install(self, logger: logging.Logger | None = None) -> None:
        (logger or logging.getLogger()).addHandler(self)

    def uninstall(self, logger: logging.Logger | None = None) -> None:
        (logger or logging.getLogger()).removeHandler(self)

    def emit(self, record: logging.LogRecord) -> None:
        if record.name in _SKIPPED_LOGGERS:
            return
        try:
            message = redact(record.getMessage())[:_MAX_MESSAGE_LENGTH]
            exception = (
                redact(self._formatter.formatException(record.exc_info))
                if record.exc_info
                else None
            )
        except Exception:
            self.handleError(record)
            return
        with self._guard:
            self._lines.append(
                LogLine(
                    id=next(self._ids),
                    time=datetime.fromtimestamp(record.created, tz=UTC),
                    level=record.levelname,
                    levelno=record.levelno,
                    logger=record.name,
                    message=message,
                    exception=exception,
                )
            )

    def lines(
        self, *, min_level: int = logging.NOTSET, after: int = 0, limit: int = 200
    ) -> list[LogLine]:
        """The newest ``limit`` lines at or above ``min_level`` with an ID above ``after``,
        oldest first."""
        with self._guard:
            snapshot = list(self._lines)
        chosen = [line for line in snapshot if line.id > after and line.levelno >= min_level]
        return chosen[-limit:] if limit > 0 else []

    def counts(self) -> dict[str, int]:
        """Lines per level in the buffer."""
        with self._guard:
            snapshot = list(self._lines)
        counts: dict[str, int] = {}
        for line in snapshot:
            counts[line.level] = counts.get(line.level, 0) + 1
        return counts
