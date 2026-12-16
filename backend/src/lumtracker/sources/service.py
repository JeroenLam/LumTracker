"""Per-user source preferences and the connection test."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import MediaType, UserProviderPreference
from lumtracker.providers import MetadataProvider, ProviderError

#: One short, well-known query per media type; the test asks for a single hit.
TEST_QUERIES: dict[MediaType, str] = {
    MediaType.ANIME: "one piece",
    MediaType.MANGA: "one piece",
    MediaType.MOVIE: "dune",
    MediaType.SERIES: "dune",
    MediaType.BOOK: "dune",
}
#: Minimum seconds between two connection tests of one provider by one user.
TEST_INTERVAL = 5.0

_SECRET_PARAM = re.compile(r"(?i)\b(api[_-]?key|apikey|key|token|secret|password)=[^&\s'\"]+")


async def disabled_providers(session: AsyncSession, user_id: int) -> frozenset[str]:
    """Names of the providers ``user_id`` has explicitly turned off."""
    rows = await session.scalars(
        select(UserProviderPreference.provider).where(
            UserProviderPreference.user_id == user_id,
            UserProviderPreference.enabled.is_(False),
        )
    )
    return frozenset(rows)


async def set_preference(session: AsyncSession, user_id: int, provider: str, enabled: bool) -> None:
    """Store an explicit choice; re-enabling deletes the row (absent means enabled)."""
    row = await session.get(UserProviderPreference, (user_id, provider))
    if enabled:
        if row is not None:
            await session.delete(row)
    elif row is None:
        session.add(UserProviderPreference(user_id=user_id, provider=provider, enabled=False))
    else:
        row.enabled = False
    await session.commit()


def probe_media_type(provider: MetadataProvider, requested: MediaType | None) -> MediaType | None:
    """The media type to probe: ``requested`` if served, else the first one served."""
    if requested is not None:
        return requested if provider.supports(requested) else None
    for media_type in MediaType:
        if provider.supports(media_type):
            return media_type
    return None


def scrub(message: str, provider: MetadataProvider) -> str:
    """Remove credentials from an error text (configured option values, ``key=...`` params)."""
    for value in provider.options.values():
        if isinstance(value, str) and len(value) >= 4:
            message = message.replace(value, "***")
    return _SECRET_PARAM.sub(lambda m: f"{m.group(1)}=***", message)


@dataclass(frozen=True)
class ProbeResult:
    """Result of one connection test."""

    ok: bool
    latency_ms: int
    error: str | None
    #: ``None`` for a provider that serves no media type (it was probed with :meth:`probe`).
    media_type: MediaType | None


async def run_probe(
    provider: MetadataProvider, media_type: MediaType | None, limit_seconds: float
) -> ProbeResult:
    """Search for a fixed short query (limit 1) and report latency or the error.

    A provider without media types (``media_type`` is ``None``) runs its own :meth:`probe`.
    """
    started = time.perf_counter()
    error: str | None = None
    try:
        if media_type is None:
            await asyncio.wait_for(provider.probe(), limit_seconds)
        else:
            await asyncio.wait_for(
                provider.search(TEST_QUERIES[media_type], media_type, limit=1), limit_seconds
            )
    except TimeoutError:
        error = f"timed out after {limit_seconds:g}s"
    except ProviderError as exc:
        error = scrub(str(exc), provider) or type(exc).__name__
    except Exception as exc:  # noqa: BLE001  (never leak internals of a misbehaving provider)
        error = f"unexpected error: {type(exc).__name__}"
    latency = round((time.perf_counter() - started) * 1000)
    return ProbeResult(ok=error is None, latency_ms=latency, error=error, media_type=media_type)


class ProbeThrottle:
    """Allows one test per ``(user, provider)`` every ``interval`` seconds (per process)."""

    def __init__(
        self,
        interval: float = TEST_INTERVAL,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        self.interval = interval
        self._clock = clock
        self._max_keys = max_keys
        self._last: dict[tuple[int, str], float] = {}

    def acquire(self, user_id: int, provider: str) -> float | None:
        """Record a test and return ``None``, or the seconds to wait if it is too soon."""
        now = self._clock()
        key = (user_id, provider)
        last = self._last.get(key)
        if last is not None and now - last < self.interval:
            return self.interval - (now - last)
        if len(self._last) >= self._max_keys:
            self._last = {k: t for k, t in self._last.items() if now - t < self.interval}
        self._last[key] = now
        return None
