"""Shared HTTP client for providers: timeouts, retries, rate limiting and response caching.

Everything time-related is injectable (``clock`` / ``sleep``) so tests are fast and
deterministic.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

import httpx

from lumtracker.providers.errors import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)

logger = logging.getLogger(__name__)

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]

#: Upper bound for honouring ``Retry-After`` so a hostile/buggy server cannot stall us.
MAX_RETRY_AFTER = 60.0


class RateLimiter:
    """Sliding-window limiter: at most ``max_calls`` per ``period`` seconds."""

    def __init__(
        self,
        max_calls: int,
        period: float = 1.0,
        *,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if max_calls < 1 or period <= 0:
            raise ValueError("max_calls must be >= 1 and period > 0")
        self.max_calls = max_calls
        self.period = period
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until a call is allowed, then record it."""
        async with self._lock:
            while True:
                now = self._clock()
                while self._calls and now - self._calls[0] >= self.period:
                    self._calls.popleft()
                if len(self._calls) < self.max_calls:
                    self._calls.append(now)
                    return
                await self._sleep(self.period - (now - self._calls[0]))


class TTLCache:
    """Small in-memory LRU cache with per-entry expiry."""

    def __init__(
        self, ttl: float = 300.0, max_entries: int = 512, *, clock: Clock = time.monotonic
    ) -> None:
        self.ttl = ttl
        self.max_entries = max_entries
        self._clock = clock
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> tuple[bool, Any]:
        """Return ``(hit, value)``; expired entries count as misses."""
        item = self._data.get(key)
        if item is None:
            return False, None
        expires, value = item
        if self._clock() >= expires:
            del self._data[key]
            return False, None
        self._data.move_to_end(key)
        return True, value

    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        """Store ``value``, evicting the least recently used entry when full."""
        self._data[key] = (self._clock() + (self.ttl if ttl is None else ttl), value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)

    def __len__(self) -> int:
        return len(self._data)


class ProviderHttpClient:
    """JSON-over-HTTP client with retry/backoff, rate limiting and caching.

    Retries (``retries`` extra attempts) on transport errors, timeouts, 429 and 5xx, with
    exponential backoff (``backoff * 2**attempt``) or the server's ``Retry-After``.

    ``timeout`` bounds one attempt; ``deadline`` bounds the whole call including retries and
    waits (``None``: no overall limit). A slow or flaky server therefore gets its retries, yet
    the call always ends with a clear :class:`ProviderUnavailable` inside the budget instead of
    being cancelled from outside with no explanation.
    Error mapping: 404 -> :class:`NotFound`; exhausted 429 -> :class:`RateLimited`;
    exhausted 5xx/network -> :class:`ProviderUnavailable`; other 4xx / bad JSON ->
    :class:`ProviderError`.

    Providers that authenticate can pass ``default_params`` (added to every request but kept out
    of cache keys), ``secrets`` (substrings scrubbed from every log line and exception message,
    in case a library echoes a URL) and ``auth_error`` (message of the
    :class:`ProviderConfigError` raised on HTTP 401 instead of a generic error).
    """

    def __init__(
        self,
        provider: str,
        *,
        base_url: str = "",
        user_agent: str = "LumTracker",
        timeout: float = 15.0,
        deadline: float | None = 25.0,
        clock: Clock = time.monotonic,
        retries: int = 3,
        backoff: float = 0.5,
        rate_limiter: RateLimiter | None = None,
        cache: TTLCache | None = None,
        headers: Mapping[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        default_params: Mapping[str, Any] | None = None,
        secrets: Sequence[str] = (),
        auth_error: str | None = None,
    ) -> None:
        self.provider = provider
        self._default_params = dict(default_params or {})
        self._secrets = tuple(s for s in secrets if s)
        self._auth_error = auth_error
        self._retries = retries
        self._timeout = timeout
        self._deadline = deadline
        self._clock = clock
        self._backoff = backoff
        self._rate_limiter = rate_limiter
        self._cache = cache
        self._sleep = sleep
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            headers={"User-Agent": user_agent, "Accept": "application/json", **(headers or {})},
            transport=transport,
            follow_redirects=True,
        )

    def _scrub(self, text: object) -> str:
        """``text`` with every configured secret replaced, for logs and error messages."""
        out = str(text)
        for secret in self._secrets:
            out = out.replace(secret, "***")
        return out

    @staticmethod
    def _cache_key(method: str, url: str, params: Any, body: Any) -> str:
        raw = json.dumps([method, url, params, body], sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if value is None:
            return None
        try:
            return min(max(float(value), 0.0), MAX_RETRY_AFTER)
        except ValueError:
            return None  # HTTP-date form: fall back to our own backoff

    async def request_json(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
        cache: bool | None = None,
        cache_ttl: float | None = None,
    ) -> Any:
        """Perform a request and return the decoded JSON body.

        ``cache`` defaults to on for GET (and for POST when explicitly requested, e.g.
        GraphQL queries). Only successful responses are cached.
        """
        use_cache = self._cache is not None and (cache if cache is not None else method == "GET")
        key = self._cache_key(method, url, params, json_body)
        if use_cache and self._cache is not None:
            hit, value = self._cache.get(key)
            if hit:
                return value

        data = await self._send_with_retries(method, url, params, json_body)
        if use_cache and self._cache is not None:
            self._cache.set(key, data, cache_ttl)
        return data

    async def get_json(self, url: str, *, params: Mapping[str, Any] | None = None) -> Any:
        """GET ``url`` and decode JSON (cached by default)."""
        return await self.request_json("GET", url, params=params)

    async def post_json(
        self, url: str, body: Any, *, cache: bool = False, cache_ttl: float | None = None
    ) -> Any:
        """POST a JSON body and decode the JSON response."""
        return await self.request_json(
            "POST", url, json_body=body, cache=cache, cache_ttl=cache_ttl
        )

    async def _send_with_retries(
        self, method: str, url: str, params: Mapping[str, Any] | None, body: Any
    ) -> Any:
        last_error: ProviderError | None = None
        started = self._clock()
        out_of_time = False

        def remaining() -> float | None:
            if self._deadline is None:
                return None
            return self._deadline - (self._clock() - started)

        sent_params = {**self._default_params, **(params or {})} or None
        for attempt in range(self._retries + 1):
            if self._rate_limiter is not None:
                await self._rate_limiter.acquire()
            delay = self._backoff * (2**attempt)
            left = remaining()
            if left is not None and left <= 0:
                out_of_time = True
                break
            budget = self._timeout if left is None else min(self._timeout, left)
            try:
                response = await self._client.request(
                    method, url, params=sent_params, json=body, timeout=budget
                )
            except httpx.TimeoutException as exc:
                last_error = ProviderUnavailable(
                    self._scrub(f"timeout calling {url}"), provider=self.provider
                )
                logger.warning(
                    "%s: timeout (%s), attempt %d", self.provider, self._scrub(exc), attempt + 1
                )
            except httpx.HTTPError as exc:
                last_error = ProviderUnavailable(
                    self._scrub(f"network error calling {url}: {exc.__class__.__name__}"),
                    provider=self.provider,
                )
                logger.warning(
                    "%s: network error (%s), attempt %d",
                    self.provider,
                    self._scrub(exc),
                    attempt + 1,
                )
            else:
                status = response.status_code
                if status == 401 and self._auth_error is not None:
                    raise ProviderConfigError(self._auth_error, provider=self.provider)
                if status == 404:
                    raise NotFound(self._scrub(f"{url} not found"), provider=self.provider)
                if status == 429:
                    retry_after = self._retry_after(response)
                    last_error = RateLimited(
                        "rate limited", provider=self.provider, retry_after=retry_after
                    )
                    if retry_after is not None:
                        delay = retry_after
                elif status >= 500:
                    last_error = ProviderUnavailable(
                        self._scrub(f"{url} returned HTTP {status}"), provider=self.provider
                    )
                elif status >= 400:
                    raise ProviderError(
                        self._scrub(f"{url} returned HTTP {status}"), provider=self.provider
                    )
                else:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise ProviderError(
                            self._scrub(f"{url} returned invalid JSON"), provider=self.provider
                        ) from exc
            if attempt < self._retries:
                left = remaining()
                if left is not None and left <= delay:
                    out_of_time = True  # no time left for another attempt
                    break
                await self._sleep(delay)
        assert last_error is not None
        if out_of_time:
            raise ProviderUnavailable(
                f"gave up after {self._deadline:g}s ({last_error})", provider=self.provider
            ) from last_error
        raise last_error

    async def aclose(self) -> None:
        """Close the underlying connection pool."""
        await self._client.aclose()
