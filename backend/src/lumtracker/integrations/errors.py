"""Exceptions of the integration framework."""

from __future__ import annotations


class IntegrationError(Exception):
    """An expected failure of a connector (remote down, bad credentials, rejected request).

    Connectors raise this (or a subclass) with a message that is safe and useful to show an
    administrator. Any *other* exception escaping a connector is still caught by the engine
    and reported, but as ``ExceptionType: message``. Either way the message is redacted
    (stored secrets removed) before it reaches the sync log or the API.
    """


class NotSupported(IntegrationError):
    """The connector does not implement the requested operation."""


class CredentialError(IntegrationError):
    """Stored credentials cannot be used (missing key, wrong key, corrupted token)."""


class UnknownInstance(LookupError):
    """No integration instance with that id."""


class UnknownIntegration(LookupError):
    """No connector with that id is installed."""


class InstanceDisabled(RuntimeError):
    """The instance is switched off."""


class IntegrationBusy(RuntimeError):
    """A run of this instance is already in progress."""


class WebhookQueueFull(RuntimeError):
    """Too many webhook deliveries are already waiting for this instance."""


class ConfigInvalid(ValueError):
    """Submitted configuration does not satisfy the connector's schema.

    ``errors`` holds ``{"field": ..., "message": ...}`` entries. Never contains the submitted
    values (which may be secrets).
    """

    def __init__(self, errors: list[dict[str, str]]) -> None:
        super().__init__("; ".join(f"{e['field']}: {e['message']}" for e in errors))
        self.errors = errors
