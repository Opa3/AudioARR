"""In-memory cache shared by the metadata providers.

Provider answers change rarely, and the public APIs behind them are rate limited. Every lookup
therefore goes through a ``TTLCache``. The cache lives in the process only; a restart empties it.
"""

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable
from typing import Any, Final, cast


class _Missing:
    def __repr__(self) -> str:
        return "MISSING"


MISSING: Final = _Missing()
"""Returned by ``TTLCache.get`` when there is no live entry. ``None`` is a valid cached value."""


class TTLCache:
    """Cache with a lifetime per entry, a size bound and single-flight loading.

    - Entries expire ``ttl`` seconds after they were stored.
    - When the cache is full, expired entries go first, then the least recently used ones.
    - ``get_or_load`` runs the loader once per key, even if several callers ask at the same time.
      A failing loader caches nothing; every waiting caller gets the exception.

    Values are returned as stored. Callers that hand them out must copy mutable values.
    """

    def __init__(
        self, *, max_entries: int = 2048, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
        self._pending: dict[Hashable, asyncio.Future[Any]] = {}

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: Hashable) -> Any:
        """Return the cached value, or ``MISSING`` if there is none or it has expired."""
        entry = self._entries.get(key)
        if entry is None:
            return MISSING
        expires_at, value = entry
        if expires_at <= self._clock():
            del self._entries[key]
            return MISSING
        self._entries.move_to_end(key)
        return value

    def set(self, key: Hashable, value: Any, ttl: float) -> None:
        """Store ``value`` for ``ttl`` seconds. A ``ttl`` of zero or less stores nothing."""
        self._entries.pop(key, None)
        if ttl <= 0:
            return
        self._entries[key] = (self._clock() + ttl, value)
        if len(self._entries) > self._max_entries:
            self._evict()

    def invalidate(self, key: Hashable) -> None:
        self._entries.pop(key, None)

    def clear(self) -> None:
        self._entries.clear()

    async def get_or_load[T](
        self,
        key: Hashable,
        loader: Callable[[], Awaitable[T]],
        *,
        ttl: float | Callable[[T], float],
    ) -> T:
        """Return the cached value or load, store and return it.

        ``ttl`` may be a function of the loaded value, for example to keep "not found" for a
        shorter time than a real answer.
        """
        cached = self.get(key)
        if cached is not MISSING:
            return cast(T, cached)

        pending = self._pending.get(key)
        if pending is None:
            pending = asyncio.ensure_future(self._load(key, loader, ttl))
            self._pending[key] = pending
            pending.add_done_callback(lambda done: self._finish(key, done))
        # Shielded: one cancelled caller must not cancel the load the others are waiting for.
        return cast(T, await asyncio.shield(pending))

    async def _load[T](
        self,
        key: Hashable,
        loader: Callable[[], Awaitable[T]],
        ttl: float | Callable[[T], float],
    ) -> T:
        value = await loader()
        self.set(key, value, ttl(value) if callable(ttl) else ttl)
        return value

    def _finish(self, key: Hashable, done: asyncio.Future[Any]) -> None:
        if self._pending.get(key) is done:
            del self._pending[key]
        if not done.cancelled():
            # Mark the exception as retrieved, in case every caller was cancelled meanwhile.
            done.exception()

    def _evict(self) -> None:
        now = self._clock()
        for key in [key for key, (expires_at, _) in self._entries.items() if expires_at <= now]:
            del self._entries[key]
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
