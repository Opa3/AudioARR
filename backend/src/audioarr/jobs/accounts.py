"""Link people with their Audiobookshelf accounts as a job (AP-173).

users.link_abs:  GET /api/users of Audiobookshelf ──> core.abs_accounts.link_accounts

Runs at start, every hour and when asked through the API. Reads Audiobookshelf only.
"""

import logging
from contextlib import aclosing
from datetime import timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.abs_accounts import LinkResult, link_accounts
from audioarr.core.settings import SettingsStore
from audioarr.db.models import Job
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import AbsUser
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult

logger = logging.getLogger(__name__)

LINK_ABS = "users.link_abs"
LINK_EVERY = timedelta(hours=1)


class AccountsNotReadableError(Exception):
    """Audiobookshelf did not answer. The message says why."""


class AccountsNotConfiguredError(AccountsNotReadableError):
    """Audiobookshelf is not set up."""


class AccountLinks:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        queue: JobQueue,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._queue = queue

    def register(self, registry: JobRegistry) -> None:
        registry.register(LINK_ABS, self.run, max_attempts=2, concurrency=1)
        registry.add_recurring(LINK_ABS, LINK_ABS, every=LINK_EVERY, run_at_start=True)

    async def enqueue(self) -> Job:
        return await self._queue.enqueue(LINK_ABS, {"manual": True}, dedupe_key=LINK_ABS)

    async def accounts(self) -> list[AbsUser]:
        """The accounts of Audiobookshelf, raises ``AccountsNotReadableError``."""
        settings = self._store.current.audiobookshelf
        try:
            client = self._adapters.library_accounts(settings)
        except NotConfiguredError as exc:
            raise AccountsNotConfiguredError("Audiobookshelf ist nicht eingerichtet") from exc
        try:
            async with aclosing(client) as target:
                return await target.list_users()
        except IntegrationError as exc:
            raise AccountsNotReadableError(f"Audiobookshelf: {exc}") from exc

    async def link_now(self) -> LinkResult:
        """Read the accounts and link. Raises ``AccountsNotReadableError``."""
        accounts = await self.accounts()
        async with self._sessions() as session:
            result = await link_accounts(session, accounts)
            await session.commit()
        if result.linked or result.unlinked:
            logger.info(
                "Audiobookshelf accounts: %d linked, %d unlinked",
                len(result.linked),
                len(result.unlinked),
            )
        return result

    async def run(self, context: JobContext) -> JobResult:
        try:
            result = await self.link_now()
        except AccountsNotReadableError as exc:
            # Nothing to do without Audiobookshelf; the next run tries again.
            summary: dict[str, Any] = {"skipped": str(exc)}
            return summary
        return result.as_dict()
