"""Empty the trash folders of the library once a day (``core/library/emptying.py``).

Shares the lock of ``library.sync`` and ``library.move``: a folder is not brought back while it
is being deleted. What goes, or is gone already, is noted at its database row
(``detected.trashed.emptied_at``), so the page no longer offers to bring it back. The note that
it was put away stays: a deleted book must not come back by itself (``core.library.deletion``).
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.history import record
from audioarr.core.library import trash
from audioarr.core.library.emptying import empty_trash
from audioarr.core.settings import SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import LibraryItem
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

EMPTY_TRASH = "library.empty_trash"
EMPTY_EVERY = timedelta(days=1)

__all__ = ["EMPTY_TRASH", "TrashEmptier"]


class TrashEmptier:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        lock: asyncio.Lock,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._lock = lock
        self._clock = clock

    def register(self, registry: JobRegistry) -> None:
        registry.register(EMPTY_TRASH, self.run, max_attempts=1, concurrency=1)
        registry.add_recurring(EMPTY_TRASH, EMPTY_TRASH, every=EMPTY_EVERY, run_at_start=True)

    async def run(self, _context: JobContext) -> JobResult:
        settings = self._store.current.library
        days = settings.trash_days
        if not days:
            return {"removed": 0, "failed": 0}
        now = self._clock()
        async with self._lock, self._sessions() as session:
            put_away: dict[str, LibraryItem] = {}
            known: dict[str, datetime] = {}
            for row in await session.scalars(
                select(LibraryItem).where(LibraryItem.is_missing.is_(True))
            ):
                trashed = (row.detected or {}).get("trashed")
                if not trashed or trashed.get("emptied_at"):
                    continue
                path = trashed.get("path") or trash.trash_path(row.path)
                put_away[path] = row
                at = trashed.get("at")
                # Without a date the folder counts from when the file system says it came.
                if at:
                    known[path] = datetime.fromisoformat(at)
            result = await asyncio.to_thread(
                empty_trash, Path(settings.root), days=days, known=known, now=now
            )
            for path in (*result.removed, *result.gone):
                if (item := put_away.get(path)) is not None:
                    item.detected = {
                        **item.detected,
                        "trashed": {**item.detected["trashed"], "emptied_at": now.isoformat()},
                    }
            if result.removed:
                record(
                    session,
                    "library.trash_emptied",
                    f"Papierkorb geleert, nach {days} Tagen endgültig gelöscht: "
                    + ", ".join(result.removed),
                    data={"folders": result.removed},
                )
            await session.commit()
        for path, reason in result.failed:
            logger.warning("Could not delete %s from the trash: %s", path, reason)
        return {"removed": len(result.removed), "failed": len(result.failed)}
