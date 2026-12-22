"""What people heard in Audiobookshelf, for the rows that follow their taste (AP-175).

Audiobookshelf knows the listening progress per account; AudioARR reads it with its admin token
for people linked with an account (AP-173, ``core/abs_accounts.py``). The four rows of the
discover page that follow the taste each ask, so the answer stays in memory for a few minutes.
"""

import logging
from collections.abc import Callable
from contextlib import aclosing
from functools import partial

from audioarr.connections import NotConfiguredError
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import LibraryAccounts, ListeningProgress
from audioarr.integrations.metadata.cache import TTLCache

logger = logging.getLogger(__name__)

HISTORY_TTL = 5 * 60.0
FAILED_TTL = 60.0
"""A failing Audiobookshelf is asked again after a minute, not on every row."""


class ListeningHistory:
    """Listening progress per Audiobookshelf account, a few minutes in memory."""

    def __init__(self) -> None:
        self._cache = TTLCache(max_entries=512)

    async def of(
        self, abs_user_id: str, accounts: Callable[[], LibraryAccounts]
    ) -> list[ListeningProgress]:
        """What the account started or finished, newest first.

        Never fails: without Audiobookshelf, or when it does not answer, the list is empty and
        the rows go on with the requests alone. ``accounts`` builds the client and raises
        ``NotConfiguredError`` without one.
        """
        try:
            found = await self._cache.get_or_load(
                abs_user_id,
                partial(self._load, abs_user_id, accounts),
                ttl=lambda value: HISTORY_TTL if value is not None else FAILED_TTL,
            )
        except NotConfiguredError:
            # Not kept: once Audiobookshelf is set up, the next row asks it.
            return []
        return list(found or [])

    @staticmethod
    async def _load(
        abs_user_id: str, accounts: Callable[[], LibraryAccounts]
    ) -> list[ListeningProgress] | None:
        try:
            async with aclosing(accounts()) as target:
                return await target.listening_progress(abs_user_id)
        except IntegrationError as exc:
            logger.warning("Listening history of Audiobookshelf account not read: %s", exc)
            return None
