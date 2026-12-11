"""In-memory throttle for failed logins."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable


class LoginThrottle:
    """Blocks a key after ``max_failures`` failures within ``window`` seconds.

    Keys are ``(client address, username)`` pairs, so one attacker cannot lock the real user
    out from elsewhere, and guessing many users from one address is still slowed per user.
    State is per process (SQLite deployments are single-process) and is lost on restart.
    """

    def __init__(
        self,
        max_failures: int,
        window: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        self.max_failures = max_failures
        self.window = window
        self._clock = clock
        self._max_keys = max_keys
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str) -> deque[float]:
        events = self._failures[key]
        cutoff = self._clock() - self.window
        while events and events[0] <= cutoff:
            events.popleft()
        if not events:
            self._failures.pop(key, None)
        return events

    def retry_after(self, key: str) -> float | None:
        """Seconds until ``key`` may try again, or ``None`` if it is not blocked."""
        if key not in self._failures:
            return None
        events = self._prune(key)
        if len(events) < self.max_failures:
            return None
        return max(events[0] + self.window - self._clock(), 1.0)

    def record_failure(self, key: str) -> None:
        """Count a failed attempt."""
        if len(self._failures) >= self._max_keys and key not in self._failures:
            self._evict_oldest()
        self._failures[key].append(self._clock())

    def reset(self, key: str) -> None:
        """Forget failures for ``key`` (after a successful login)."""
        self._failures.pop(key, None)

    def _evict_oldest(self) -> None:
        """Bound memory: drop the key whose latest failure is oldest."""
        oldest = min(self._failures, key=lambda k: self._failures[k][-1], default=None)
        if oldest is not None:
            del self._failures[oldest]
