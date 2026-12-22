"""Limits failed login attempts, in memory.

Per client address and in total: after ``max_failures`` failed attempts within ``window``
seconds, further attempts are refused until the oldest failure is older than the window. A
correct password does not get through while blocked, otherwise guessing could simply go on.
A restart forgets everything, which is fine for this purpose.
"""

import time
from collections import OrderedDict, deque
from collections.abc import Callable

_TOTAL = "*"


class LoginThrottle:
    def __init__(
        self,
        *,
        max_failures: int = 5,
        max_total_failures: int = 50,
        window: float = 15 * 60,
        max_clients: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_failures = max_failures
        self._max_total = max_total_failures
        self._window = window
        self._max_clients = max_clients
        self._clock = clock
        self._failures: OrderedDict[str, deque[float]] = OrderedDict()

    def retry_after(self, client: str) -> int | None:
        """Seconds until ``client`` may try again, ``None`` if it may try now."""
        now = self._clock()
        waits = [
            self._wait(key, limit, now)
            for key, limit in ((client, self._max_failures), (_TOTAL, self._max_total))
        ]
        longest = max((wait for wait in waits if wait is not None), default=None)
        return None if longest is None else max(1, round(longest))

    def record_failure(self, client: str) -> None:
        now = self._clock()
        for key in (client, _TOTAL):
            failures = self._failures.setdefault(key, deque())
            failures.append(now)
            self._failures.move_to_end(key)
        while len(self._failures) > self._max_clients:
            self._failures.popitem(last=False)

    def record_success(self, client: str) -> None:
        self._failures.pop(client, None)

    def _wait(self, key: str, limit: int, now: float) -> float | None:
        failures = self._failures.get(key)
        if failures is None:
            return None
        while failures and failures[0] <= now - self._window:
            failures.popleft()
        if not failures:
            del self._failures[key]
            return None
        if len(failures) < limit:
            return None
        return failures[-limit] + self._window - now
