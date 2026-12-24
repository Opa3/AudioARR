"""Client-side rate limiting shared by the metadata providers.

The public metadata APIs block clients that ask too fast. Audnexus allows 100 requests per
minute and IP, and Audiobookshelf in the same network draws from the same budget. Each provider
therefore sends its requests through a ``RateLimiter`` that stays well below the limit.
"""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable
from types import TracebackType


class RateLimiter:
    """Allow at most ``max_calls`` calls in any window of ``period`` seconds.

    Callers wait in the order they arrived. Use it as ``async with limiter:`` around a request,
    or call ``acquire()`` directly.
    """

    def __init__(
        self,
        max_calls: int,
        period: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ) -> None:
        if max_calls < 1:
            raise ValueError("max_calls must be at least 1")
        if period <= 0:
            raise ValueError("period must be positive")
        self._max_calls = max_calls
        self._period = period
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until a call is allowed, then count it."""
        async with self._lock:
            while True:
                now = self._clock()
                while self._calls and now - self._calls[0] >= self._period:
                    self._calls.popleft()
                if len(self._calls) < self._max_calls:
                    self._calls.append(now)
                    return
                await self._sleep(self._calls[0] + self._period - now)

    def try_acquire(self) -> bool:
        """Count a call if one is allowed right now, without waiting for it."""
        now = self._clock()
        while self._calls and now - self._calls[0] >= self._period:
            self._calls.popleft()
        if self._lock.locked() or len(self._calls) >= self._max_calls:
            return False
        self._calls.append(now)
        return True

    async def __aenter__(self) -> None:
        await self.acquire()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None
