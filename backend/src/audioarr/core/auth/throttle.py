"""Limits failed login attempts, in memory.

Per client address and in total: after ``max_failures`` failed attempts within ``window``
seconds, further attempts are refused until the oldest failure is older than the window. A
correct password does not get through while blocked, otherwise guessing could simply go on.
A restart forgets everything, which is fine for this purpose.

The home network has a total of its own, a higher one: anyone on the internet can use up the
other, and the local admin login has to work when Keycloak does not.
"""

import ipaddress
import time
from collections import OrderedDict, deque
from collections.abc import Callable

_TOTAL = "*"
_TOTAL_AT_HOME = "home"
_HOME_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        *("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"),
        *("::1/128", "fc00::/7", "fe80::/10"),
    )
)


def _at_home(client: str) -> bool:
    try:
        address = ipaddress.ip_address(client)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return any(address in network for network in _HOME_NETWORKS)


def _total_for(client: str) -> str:
    return _TOTAL_AT_HOME if _at_home(client) else _TOTAL


class LoginThrottle:
    def __init__(
        self,
        *,
        max_failures: int = 5,
        max_total_failures: int = 50,
        max_home_failures: int = 200,
        window: float = 15 * 60,
        max_clients: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_failures = max_failures
        self._totals = {_TOTAL: max_total_failures, _TOTAL_AT_HOME: max_home_failures}
        self._window = window
        self._max_clients = max_clients
        self._clock = clock
        self._failures: OrderedDict[str, deque[float]] = OrderedDict()

    def retry_after(self, client: str) -> int | None:
        """Seconds until ``client`` may try again, ``None`` if it may try now."""
        now = self._clock()
        total = _total_for(client)
        limits = [(client, self._max_failures), (total, self._totals[total])]
        waits = [self._wait(key, limit, now) for key, limit in limits]
        longest = max((wait for wait in waits if wait is not None), default=None)
        return None if longest is None else max(1, round(longest))

    def record_failure(self, client: str) -> None:
        now = self._clock()
        for key in (client, _total_for(client)):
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
