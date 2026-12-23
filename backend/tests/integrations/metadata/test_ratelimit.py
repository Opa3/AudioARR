import asyncio

import pytest

from audioarr.integrations.metadata.ratelimit import RateLimiter


class FakeTime:
    """Clock and sleep in one: sleeping only moves the clock forward."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _limiter(time: FakeTime, max_calls: int, period: float) -> RateLimiter:
    return RateLimiter(max_calls, period, clock=time.clock, sleep=time.sleep)


async def test_calls_within_the_budget_do_not_wait() -> None:
    time = FakeTime()
    limiter = _limiter(time, max_calls=3, period=1.0)

    for _ in range(3):
        await limiter.acquire()

    assert time.sleeps == []


async def test_call_over_the_budget_waits_until_the_oldest_call_leaves_the_window() -> None:
    time = FakeTime()
    limiter = _limiter(time, max_calls=2, period=10.0)

    await limiter.acquire()  # t=0
    time.now = 4.0
    await limiter.acquire()  # t=4
    time.now = 5.0
    await limiter.acquire()  # has to wait until t=10

    assert time.sleeps == [5.0]
    assert time.now == 10.0

    await limiter.acquire()  # the call from t=4 leaves the window at t=14
    assert time.sleeps == [5.0, 4.0]


async def test_never_more_than_max_calls_in_any_window() -> None:
    time = FakeTime()
    limiter = _limiter(time, max_calls=3, period=1.0)
    stamps: list[float] = []

    for _ in range(10):
        await limiter.acquire()
        stamps.append(time.now)

    for index, stamp in enumerate(stamps):
        in_window = [other for other in stamps[index:] if other - stamp < 1.0]
        assert len(in_window) <= 3


async def test_waiting_callers_are_served_in_order() -> None:
    time = FakeTime()
    limiter = _limiter(time, max_calls=1, period=1.0)
    order: list[int] = []

    async def call(number: int) -> None:
        async with limiter:
            order.append(number)

    await asyncio.gather(*(call(number) for number in range(4)))

    assert order == [0, 1, 2, 3]
    assert time.now == 3.0


@pytest.mark.parametrize(("max_calls", "period"), [(0, 1.0), (1, 0.0), (1, -1.0)])
def test_invalid_limits_are_rejected(max_calls: int, period: float) -> None:
    with pytest.raises(ValueError, match="must be"):
        RateLimiter(max_calls, period)


async def test_a_call_can_be_tried_without_waiting() -> None:
    time = FakeTime()
    limiter = _limiter(time, max_calls=2, period=10.0)

    assert limiter.try_acquire()
    await limiter.acquire()
    assert not limiter.try_acquire()
    time.now = 10.0

    assert limiter.try_acquire()
    assert time.sleeps == []
