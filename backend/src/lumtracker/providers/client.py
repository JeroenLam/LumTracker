"""Shared HTTP client for providers: timeouts, retries, rate limiting and response caching.

Everything time-related is injectable (``clock`` / ``sleep``) so tests are fast and
deterministic.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import logging
import socket
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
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

#: Successful responses slower than this are logged at INFO (everything else at DEBUG).
SLOW_RESPONSE_SECONDS = 3.0
#: Minimum seconds between two DNS reports for the same host.
DNS_LOG_INTERVAL = 1800.0
_DNS_LOGGED: dict[str, float] = {}
_BACKGROUND: set[asyncio.Task[None]] = set()

#: Upper bound for honouring ``Retry-After`` so a hostile/buggy server cannot stall us.
MAX_RETRY_AFTER = 60.0


def _timeout_hint(exc: httpx.TimeoutException) -> str:
    """What an httpx timeout class means in practice, for the log line."""
    return {
        "ConnectTimeout": "could not open a connection: DNS, firewall or IPv6 route",
        "ReadTimeout": "connected, but the server sent no answer in time",
        "WriteTimeout": "could not send the request in time",
        "PoolTimeout": "all connections busy",
    }.get(type(exc).__name__, "timeout")


#: Set while a forced refresh runs: cache reads are skipped, fresh responses still stored.
_BYPASS_CACHE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "provider_cache_bypass", default=False
)


@contextmanager
def bypass_caches() -> Iterator[None]:
    """Make every provider request in this context re-fetch instead of reading its cache.

    Scoped to the current task (and the tasks it spawns), so concurrent normal traffic keeps
    using the caches. Fresh responses are still written, so the run also refreshes them.
    """
    token = _BYPASS_CACHE.set(True)
    try:
        yield
    finally:
        _BYPASS_CACHE.reset(token)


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
    :class:`ProviderConfigError` raised on HTTP 401, or on any status in ``auth_statuses``,
    instead of a generic error).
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
        auth_statuses: Sequence[int] = (401,),
        force_ipv4: bool = False,
    ) -> None:
        self.provider = provider
        self._default_params = dict(default_params or {})
        self._secrets = tuple(s for s in secrets if s)
        self._auth_error = auth_error
        self._auth_statuses = tuple(auth_statuses)
        self._retries = retries
        self._timeout = timeout
        self._deadline = deadline
        self._clock = clock
        self._backoff = backoff
        self._rate_limiter = rate_limiter
        self._cache = cache
        self._sleep = sleep
        logger.info(
            "%s: HTTP client for %s (timeout %.0fs, retries %d, deadline %s)",
            provider,
            base_url or "-",
            timeout,
            retries,
            f"{deadline:.0f}s" if deadline is not None else "none",
        )
        if transport is None and force_ipv4:
            # Binding the local side to 0.0.0.0 makes the socket IPv4-only, so a host whose AAAA
            # record resolves but whose IPv6 route is dead (common in Docker) cannot stall us.
            logger.info("%s: forcing IPv4 connections", provider)
            transport = httpx.AsyncHTTPTransport(local_address="0.0.0.0")  # noqa: S104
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
        if use_cache and self._cache is not None and not _BYPASS_CACHE.get():
            hit, value = self._cache.get(key)
            if hit:
                return value

        data = await self._send_with_retries(method, url, params, json_body)
        if use_cache and self._cache is not None:
            self._cache.set(key, data, cache_ttl)
        return data

    async def get_text(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        retry_accepted: bool = False,
        cache_ttl: float | None = None,
    ) -> str:
        """GET ``url`` and return the body as text (cached like :meth:`get_json`).

        For XML APIs. With ``retry_accepted`` an HTTP 202 ("queued, try again shortly") is
        retried with the usual backoff inside the deadline instead of being returned.
        """
        key = self._cache_key("GET-text", url, params, None)
        if self._cache is not None and not _BYPASS_CACHE.get():
            hit, value = self._cache.get(key)
            if hit:
                return str(value)
        text = await self._send_with_retries(
            "GET", url, params, None, as_text=True, retry_accepted=retry_accepted
        )
        if self._cache is not None:
            self._cache.set(key, text, cache_ttl)
        return str(text)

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
        self,
        method: str,
        url: str,
        params: Mapping[str, Any] | None,
        body: Any,
        *,
        as_text: bool = False,
        retry_accepted: bool = False,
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
            where = f"{method} {self._scrub(url.split('?', 1)[0])}"  # path only: no query/keys
            tries = f"attempt {attempt + 1}/{self._retries + 1}"
            began = self._clock()
            logger.debug(
                "%s: %s -> sending (%s, timeout %.1fs)", self.provider, where, tries, budget
            )
            try:
                response = await self._client.request(
                    method, url, params=sent_params, json=body, timeout=budget
                )
            except httpx.TimeoutException as exc:
                # ``str(exc)`` is empty for httpx timeouts, so name the phase: a ConnectTimeout
                # means the address could not be reached (DNS, IPv6, firewall), a ReadTimeout
                # that the server accepted the connection but never answered.
                last_error = ProviderUnavailable(
                    self._scrub(f"timeout calling {url}"), provider=self.provider
                )
                logger.warning(
                    "%s: %s on %s after %.1fs (%s, limit %.1fs, %s)",
                    self.provider,
                    type(exc).__name__,
                    where,
                    self._clock() - began,
                    tries,
                    budget,
                    _timeout_hint(exc),
                )
                self._note_host_problem()
            except httpx.HTTPError as exc:
                last_error = ProviderUnavailable(
                    self._scrub(f"network error calling {url}: {exc.__class__.__name__}"),
                    provider=self.provider,
                )
                cause = exc.__cause__ or exc.__context__
                logger.warning(
                    "%s: %s on %s after %.1fs (%s): %s%s",
                    self.provider,
                    type(exc).__name__,
                    where,
                    self._clock() - began,
                    tries,
                    self._scrub(exc) or "no message",
                    f" (caused by {type(cause).__name__}: {self._scrub(cause)})" if cause else "",
                )
                self._note_host_problem()
            else:
                status = response.status_code
                elapsed = self._clock() - began
                self._log_response(where, tries, response, elapsed)
                if status in self._auth_statuses and self._auth_error is not None:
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
                elif status == 202 and retry_accepted:
                    last_error = ProviderUnavailable(
                        self._scrub(f"{url} is still being prepared (HTTP 202)"),
                        provider=self.provider,
                    )
                elif status >= 500:
                    last_error = ProviderUnavailable(
                        self._scrub(f"{url} returned HTTP {status}"), provider=self.provider
                    )
                elif status >= 400:
                    raise ProviderError(
                        self._scrub(f"{url} returned HTTP {status}"), provider=self.provider
                    )
                elif as_text:
                    return response.text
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

    def _log_response(
        self, where: str, tries: str, response: httpx.Response, elapsed: float
    ) -> None:
        """One line per response: slow or unhealthy ones at INFO/WARNING, the rest at DEBUG."""
        status = response.status_code
        if status < 400 and elapsed < SLOW_RESPONSE_SECONDS:
            logger.debug("%s: %s -> %d in %.2fs (%s)", self.provider, where, status, elapsed, tries)
            return
        server = {
            k: response.headers[k]
            for k in ("server", "cf-ray", "cf-cache-status", "retry-after", "x-request-id")
            if k in response.headers
        }
        snippet = self._scrub(response.text[:200]).replace("\n", " ") if status >= 400 else ""
        logger.log(
            logging.WARNING if status >= 400 else logging.INFO,
            "%s: %s -> %d in %.2fs (%s) headers=%s%s",
            self.provider,
            where,
            status,
            elapsed,
            tries,
            server or "-",
            f" body={snippet!r}" if snippet else "",
        )

    def _note_host_problem(self) -> None:
        """After a network failure, log once per half hour what the host name resolves to.

        Docker hosts with a broken IPv6 route resolve an AAAA record and then wait for a
        connect timeout; this makes that visible without any extra tooling.
        """
        host = self._client.base_url.host
        now = time.monotonic()
        if not host or now - _DNS_LOGGED.get(host, -DNS_LOG_INTERVAL) < DNS_LOG_INTERVAL:
            return
        _DNS_LOGGED[host] = now
        task = asyncio.get_running_loop().create_task(self._log_dns(host))
        _BACKGROUND.add(task)
        task.add_done_callback(_BACKGROUND.discard)

    async def _log_dns(self, host: str) -> None:
        began = time.monotonic()
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            logger.warning("%s: DNS lookup of %s failed after %.1fs: %s", self.provider, host,
                           time.monotonic() - began, exc)  # fmt: skip
            return
        v4 = sorted({i[4][0] for i in infos if i[0] == socket.AF_INET})
        v6 = sorted({i[4][0] for i in infos if i[0] == socket.AF_INET6})
        logger.warning(
            "%s: %s resolves (in %.2fs) to IPv4 %s and IPv6 %s. If it only times out while the "
            "IPv6 list is not empty, the container may have no IPv6 route; "
            "run `python -m lumtracker.providers.diagnose` inside the container.",
            self.provider, host, time.monotonic() - began, v4 or "none", v6 or "none",
        )  # fmt: skip

    async def aclose(self) -> None:
        """Close the underlying connection pool."""
        await self._client.aclose()
