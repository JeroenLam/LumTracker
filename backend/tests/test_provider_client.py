"""Tests for the shared provider HTTP client, rate limiter and cache."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from lumtracker.providers import (
    NotFound,
    ProviderError,
    ProviderHttpClient,
    ProviderUnavailable,
    RateLimited,
    RateLimiter,
    TTLCache,
)


class FakeClock:
    """Manual clock whose ``sleep`` advances time and records the waits."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(
    handler: httpx.MockTransport | None = None,
    responses: list[httpx.Response] | None = None,
    **kw: Any,
) -> tuple[ProviderHttpClient, FakeClock, list[httpx.Request]]:
    clock = FakeClock()
    kw.setdefault("clock", clock)
    seen: list[httpx.Request] = []
    queue = list(responses or [])

    def default(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    client = ProviderHttpClient(
        "test",
        base_url="https://api.test",
        transport=handler or httpx.MockTransport(default),
        sleep=clock.sleep,
        **kw,
    )
    return client, clock, seen


async def test_get_json_success_and_headers() -> None:
    client, _, seen = make_client(responses=[httpx.Response(200, json={"ok": 1})])
    assert await client.get_json("/x", params={"q": "a"}) == {"ok": 1}
    assert seen[0].url == "https://api.test/x?q=a"
    assert seen[0].headers["user-agent"] == "LumTracker"
    await client.aclose()


async def test_post_json_sends_body() -> None:
    client, _, seen = make_client(responses=[httpx.Response(200, json=[1])])
    assert await client.post_json("/g", {"query": "q"}) == [1]
    assert seen[0].method == "POST" and b'"query"' in seen[0].content


async def test_404_maps_to_not_found_without_retry() -> None:
    client, clock, seen = make_client(responses=[httpx.Response(404)])
    with pytest.raises(NotFound):
        await client.get_json("/x")
    assert len(seen) == 1 and clock.sleeps == []


async def test_other_4xx_is_a_plain_provider_error() -> None:
    client, _, seen = make_client(responses=[httpx.Response(400)])
    with pytest.raises(ProviderError) as info:
        await client.get_json("/x")
    assert type(info.value) is ProviderError and len(seen) == 1


async def test_5xx_retried_with_exponential_backoff_then_succeeds() -> None:
    client, clock, seen = make_client(
        responses=[httpx.Response(503), httpx.Response(502), httpx.Response(200, json="ok")],
        backoff=0.5,
    )
    assert await client.get_json("/x") == "ok"
    assert len(seen) == 3 and clock.sleeps == [0.5, 1.0]


async def test_persistent_5xx_raises_unavailable_after_all_attempts() -> None:
    client, clock, seen = make_client(responses=[httpx.Response(500)], retries=2, backoff=1)
    with pytest.raises(ProviderUnavailable) as info:
        await client.get_json("/x")
    assert len(seen) == 3 and clock.sleeps == [1, 2]
    assert info.value.provider == "test"


async def test_429_honours_retry_after_then_raises_rate_limited() -> None:
    client, clock, _ = make_client(
        responses=[httpx.Response(429, headers={"Retry-After": "7"})], retries=1
    )
    with pytest.raises(RateLimited) as info:
        await client.get_json("/x")
    assert clock.sleeps == [7.0] and info.value.retry_after == 7.0


async def test_retry_after_is_capped_and_garbage_ignored() -> None:
    client, clock, _ = make_client(
        responses=[
            httpx.Response(429, headers={"Retry-After": "99999"}),
            httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}),
            httpx.Response(200, json=1),
        ],
        backoff=0.5,
        deadline=None,
    )
    assert await client.get_json("/x") == 1
    assert clock.sleeps == [60.0, 1.0]  # capped; then own backoff for the date form


async def test_transport_error_and_timeout_are_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("boom")
        if calls["n"] == 2:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json="fine")

    client, _, _ = make_client(httpx.MockTransport(handler))
    assert await client.get_json("/x") == "fine"
    assert calls["n"] == 3


async def test_persistent_network_error_is_unavailable_without_leaking_httpx() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    client, _, _ = make_client(httpx.MockTransport(handler), retries=1)
    with pytest.raises(ProviderUnavailable, match="ConnectError"):
        await client.get_json("/x")


async def test_timeout_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    client, _, _ = make_client(httpx.MockTransport(handler), retries=0)
    with pytest.raises(ProviderUnavailable, match="timeout"):
        await client.get_json("/x")


async def test_invalid_json_is_a_provider_error() -> None:
    client, _, _ = make_client(responses=[httpx.Response(200, content=b"<html>")])
    with pytest.raises(ProviderError, match="invalid JSON"):
        await client.get_json("/x")


async def test_get_responses_are_cached_but_errors_are_not() -> None:
    clock = FakeClock()
    cache = TTLCache(ttl=60, clock=clock)
    client, _, seen = make_client(
        responses=[
            httpx.Response(500),
            httpx.Response(200, json="v1"),
            httpx.Response(200, json="v2"),
        ],
        cache=cache,
        retries=1,
    )
    assert await client.get_json("/x") == "v1"  # first attempt 500 -> retry -> 200
    assert await client.get_json("/x") == "v1"  # served from cache
    assert len(seen) == 2


async def test_cache_key_depends_on_params() -> None:
    client, _, seen = make_client(
        responses=[httpx.Response(200, json=1), httpx.Response(200, json=2)], cache=TTLCache()
    )
    assert await client.get_json("/x", params={"q": "a"}) == 1
    assert await client.get_json("/x", params={"q": "b"}) == 2
    assert len(seen) == 2


async def test_post_not_cached_unless_requested() -> None:
    client, _, seen = make_client(responses=[httpx.Response(200, json=1)], cache=TTLCache())
    await client.post_json("/g", {"a": 1})
    await client.post_json("/g", {"a": 1})
    assert len(seen) == 2
    await client.post_json("/g", {"a": 1}, cache=True)
    await client.post_json("/g", {"a": 1}, cache=True)
    assert len(seen) == 3


async def test_rate_limiter_is_applied_to_every_attempt() -> None:
    clock = FakeClock()
    limiter = RateLimiter(2, 1.0, clock=clock, sleep=clock.sleep)
    client, _, seen = make_client(
        responses=[httpx.Response(200, json=1)], rate_limiter=limiter, cache=None
    )
    for _ in range(3):
        await client.get_json("/x")
    assert len(seen) == 3
    assert clock.sleeps == [1.0]  # the third call had to wait out the window


# --- RateLimiter ---------------------------------------------------------------------


async def test_rate_limiter_allows_burst_then_waits() -> None:
    clock = FakeClock()
    limiter = RateLimiter(3, 10.0, clock=clock, sleep=clock.sleep)
    for _ in range(3):
        await limiter.acquire()
    assert clock.sleeps == []
    await limiter.acquire()
    assert clock.sleeps == [10.0]


async def test_rate_limiter_window_slides() -> None:
    clock = FakeClock()
    limiter = RateLimiter(2, 10.0, clock=clock, sleep=clock.sleep)
    await limiter.acquire()
    clock.now += 6
    await limiter.acquire()
    await limiter.acquire()  # must wait until the first call leaves the window (4s left)
    assert clock.sleeps == [4.0]


def test_rate_limiter_rejects_bad_config() -> None:
    with pytest.raises(ValueError):
        RateLimiter(0)
    with pytest.raises(ValueError):
        RateLimiter(1, 0)


# --- TTLCache ------------------------------------------------------------------------


def test_cache_expiry_and_lru_eviction() -> None:
    clock = FakeClock()
    cache = TTLCache(ttl=10, max_entries=2, clock=clock)
    cache.set("a", 1)
    cache.set("b", 2)
    assert cache.get("a") == (True, 1)  # touch a so b is LRU
    cache.set("c", 3)
    assert cache.get("b") == (False, None) and len(cache) == 2
    clock.now += 11
    assert cache.get("a") == (False, None)


def test_cache_per_entry_ttl() -> None:
    clock = FakeClock()
    cache = TTLCache(ttl=100, clock=clock)
    cache.set("short", 1, ttl=1)
    clock.now += 2
    assert cache.get("short") == (False, None)


# -- overall deadline: a slow server gets its retries, and the call always ends in time ------


def timeouts_then(*after: httpx.Response, timeouts: int) -> httpx.MockTransport:
    """A server that times out ``timeouts`` times, then answers with ``after``."""
    state = {"n": 0}
    queue = list(after)

    def handler(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] <= timeouts:
            raise httpx.ReadTimeout("slow", request=request)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return httpx.MockTransport(handler)


async def test_slow_server_succeeds_on_a_retry_within_the_deadline() -> None:
    client, clock, _ = make_client(
        handler=timeouts_then(httpx.Response(200, json={"ok": 1}), timeouts=2),
        retries=3, backoff=1, deadline=30,
    )  # fmt: skip
    assert await client.get_json("/slow") == {"ok": 1}
    assert clock.sleeps == [1, 2]


async def test_deadline_ends_the_call_with_a_clear_error() -> None:
    client, clock, _ = make_client(
        handler=timeouts_then(httpx.Response(200, json={}), timeouts=99),
        retries=50, backoff=4, deadline=10,
    )  # fmt: skip
    with pytest.raises(ProviderUnavailable, match="gave up after 10s"):
        await client.get_json("/slow")
    assert sum(clock.sleeps) <= 10  # never waits past the budget


async def test_each_attempt_is_capped_to_the_time_left() -> None:
    timeouts: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("slow", request=request)

    client, clock, _ = make_client(
        handler=httpx.MockTransport(handler), retries=2, backoff=1, timeout=20, deadline=25,
    )  # fmt: skip
    with pytest.raises(ProviderUnavailable):
        await client.get_json("/slow")
    assert timeouts[0] == 20 and all(t <= 20 for t in timeouts)


async def test_no_deadline_keeps_the_old_behaviour() -> None:
    client, clock, seen = make_client(
        responses=[httpx.Response(500)], retries=2, backoff=1, deadline=None
    )
    with pytest.raises(ProviderUnavailable, match="HTTP 500"):
        await client.get_json("/x")
    assert len(seen) == 3


def test_force_ipv4_binds_the_local_side_to_an_ipv4_address() -> None:
    client = ProviderHttpClient("x", base_url="https://example.invalid", force_ipv4=True)
    pool = client._client._transport._pool  # type: ignore[attr-defined]
    assert pool._local_address == "0.0.0.0"  # noqa: S104


def test_default_client_does_not_force_an_address_family() -> None:
    client = ProviderHttpClient("x", base_url="https://example.invalid")
    pool = client._client._transport._pool  # type: ignore[attr-defined]
    assert pool._local_address is None


async def test_get_text_returns_body_caches_and_retries_202() -> None:
    cache = TTLCache()
    client, clock, seen = make_client(
        responses=[httpx.Response(202, text="queued"), httpx.Response(200, text="<a/>")],
        cache=cache,
    )
    assert await client.get_text("/x", retry_accepted=True) == "<a/>"
    assert len(seen) == 2 and len(clock.sleeps) == 1
    assert await client.get_text("/x", retry_accepted=True) == "<a/>"
    assert len(seen) == 2


async def test_auth_statuses_raise_config_error() -> None:
    from lumtracker.providers import ProviderConfigError

    client, _, _ = make_client(
        responses=[httpx.Response(403)], auth_statuses=(401, 403), auth_error="no"
    )
    with pytest.raises(ProviderConfigError):
        await client.get_text("/x")
