"""Exceptions raised by metadata providers.

Callers (search fan-out, refresh jobs) catch :class:`ProviderError` to isolate one failing
source from the others; the subclasses let them react differently (skip, retry later, ...).
"""

from __future__ import annotations


class ProviderError(Exception):
    """Base class for every provider failure."""

    def __init__(self, message: str, *, provider: str | None = None) -> None:
        super().__init__(message)
        self.provider = provider


class NotFound(ProviderError):  # noqa: N818  (reads better as a domain term)
    """The requested item does not exist at the provider."""


class RateLimited(ProviderError):
    """The provider kept answering 429 after all retries."""

    def __init__(
        self, message: str, *, provider: str | None = None, retry_after: float | None = None
    ) -> None:
        super().__init__(message, provider=provider)
        self.retry_after = retry_after


class ProviderUnavailable(ProviderError):
    """Network failure, timeout or persistent 5xx: try again later."""


class ProviderConfigError(ProviderError):
    """The provider is misconfigured (e.g. missing API key)."""


class UnsupportedMediaType(ProviderError):  # noqa: N818
    """The provider does not serve the requested media type."""


class UnsupportedOperation(ProviderError):
    """The provider does not offer the requested optional operation (e.g. discovery)."""
