import asyncio

import pytest

from audioarr.integrations.metadata.cache import MISSING, TTLCache


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_entry_expires_after_its_ttl() -> None:
    clock = FakeClock()
    cache = TTLCache(clock=clock)
    cache.set("key", "value", ttl=10)

    clock.now += 9.9
    assert cache.get("key") == "value"
    clock.now += 0.1
    assert cache.get("key") is MISSING
    assert len(cache) == 0


def test_none_is_a_valid_cached_value() -> None:
    cache = TTLCache()
    cache.set("key", None, ttl=10)

    assert cache.get("key") is None
    assert cache.get("other") is MISSING


def test_non_positive_ttl_stores_nothing_and_drops_the_old_value() -> None:
    cache = TTLCache()
    cache.set("key", "old", ttl=10)
    cache.set("key", "new", ttl=0)

    assert cache.get("key") is MISSING


def test_full_cache_drops_the_least_recently_used_entry() -> None:
    cache = TTLCache(max_entries=2)
    cache.set("a", 1, ttl=10)
    cache.set("b", 2, ttl=10)
    assert cache.get("a") == 1  # "a" is now the most recently used

    cache.set("c", 3, ttl=10)

    assert cache.get("b") is MISSING
    assert cache.get("a") == 1
    assert cache.get("c") == 3


def test_full_cache_drops_expired_entries_before_live_ones() -> None:
    clock = FakeClock()
    cache = TTLCache(max_entries=2, clock=clock)
    cache.set("old", 1, ttl=100)
    cache.set("short", 2, ttl=1)
    clock.now += 5

    cache.set("new", 3, ttl=100)

    assert cache.get("old") == 1
    assert cache.get("new") == 3
    assert len(cache) == 2


def test_invalidate_and_clear() -> None:
    cache = TTLCache()
    cache.set("a", 1, ttl=10)
    cache.set("b", 2, ttl=10)

    cache.invalidate("a")
    assert cache.get("a") is MISSING
    cache.clear()
    assert len(cache) == 0


def test_max_entries_must_be_positive() -> None:
    with pytest.raises(ValueError, match="max_entries"):
        TTLCache(max_entries=0)


async def test_get_or_load_loads_once_and_then_serves_from_cache() -> None:
    cache = TTLCache()
    calls = 0

    async def loader() -> str:
        nonlocal calls
        calls += 1
        return "value"

    assert await cache.get_or_load("key", loader, ttl=10) == "value"
    assert await cache.get_or_load("key", loader, ttl=10) == "value"
    assert calls == 1


async def test_concurrent_callers_share_one_load() -> None:
    cache = TTLCache()
    calls = 0
    release = asyncio.Event()

    async def loader() -> str:
        nonlocal calls
        calls += 1
        await release.wait()
        return "value"

    first = asyncio.create_task(cache.get_or_load("key", loader, ttl=10))
    second = asyncio.create_task(cache.get_or_load("key", loader, ttl=10))
    await asyncio.sleep(0)
    release.set()

    assert list(await asyncio.gather(first, second)) == ["value", "value"]
    assert calls == 1


async def test_failed_load_is_not_cached() -> None:
    cache = TTLCache()
    attempts = 0

    async def loader() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("boom")
        return "value"

    with pytest.raises(RuntimeError):
        await cache.get_or_load("key", loader, ttl=10)

    assert await cache.get_or_load("key", loader, ttl=10) == "value"
    assert attempts == 2


async def test_ttl_can_depend_on_the_loaded_value() -> None:
    clock = FakeClock()
    cache = TTLCache(clock=clock)

    async def found() -> str | None:
        return "value"

    async def not_found() -> str | None:
        return None

    def ttl(value: str | None) -> float:
        return 100 if value else 5

    await cache.get_or_load("found", found, ttl=ttl)
    await cache.get_or_load("missing", not_found, ttl=ttl)
    clock.now += 10

    assert cache.get("found") == "value"
    assert cache.get("missing") is MISSING


async def test_cancelled_caller_does_not_cancel_the_load_for_others() -> None:
    cache = TTLCache()
    release = asyncio.Event()

    async def loader() -> str:
        await release.wait()
        return "value"

    first = asyncio.create_task(cache.get_or_load("key", loader, ttl=10))
    second = asyncio.create_task(cache.get_or_load("key", loader, ttl=10))
    await asyncio.sleep(0)
    first.cancel()
    release.set()

    assert await second == "value"
    with pytest.raises(asyncio.CancelledError):
        await first
    assert cache.get("key") == "value"
