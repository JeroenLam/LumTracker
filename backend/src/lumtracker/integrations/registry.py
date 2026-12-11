"""Connector registry: the classes that exist in the code, discovered automatically.

Mirrors :mod:`lumtracker.providers.registry`. Every module in
:mod:`lumtracker.integrations.connectors` is imported at startup, so a connector only has to
apply :func:`register_integration`; no central list needs editing.
"""

from __future__ import annotations

import logging
from typing import Any

from lumtracker.integrations.base import Integration
from lumtracker.integrations.schema import IntegrationConfig

logger = logging.getLogger(__name__)

_CLASSES: dict[str, type[Integration[Any]]] = {}


def check_integration_class(cls: type[Integration[Any]]) -> None:
    """Raise ``ValueError`` if ``cls`` breaks the connector contract (static checks only)."""
    ident = getattr(cls, "id", None)
    if not isinstance(ident, str) or not ident or ident != ident.lower():
        raise ValueError(f"{cls.__name__}.id must be a non-empty lowercase string")
    if not ident.replace("_", "").isalnum():
        raise ValueError(f"integration id {ident!r} must be lowercase alphanumeric/underscore")
    for attr in ("name", "description"):
        if not isinstance(getattr(cls, attr, None), str) or not getattr(cls, attr):
            raise ValueError(f"{cls.__name__}.{attr} must be a non-empty string")
    model = getattr(cls, "config_model", None)
    if not (isinstance(model, type) and issubclass(model, IntegrationConfig)):
        raise ValueError(f"{cls.__name__}.config_model must subclass IntegrationConfig")
    caps = getattr(cls, "capabilities", None)
    if caps is None or not (
        caps.supports_in
        or caps.supports_out
        or caps.supports_webhook
        or caps.supports_media_info
        or caps.supports_search
    ):
        raise ValueError(f"{cls.__name__}.capabilities must enable at least one operation")
    for flag, method in (
        (caps.supports_in, "sync_in"),
        (caps.supports_out, "sync_out"),
        (caps.supports_webhook, "handle_webhook"),
        (caps.supports_media_info, "media_info"),
        (caps.supports_search, "search_units"),
    ):
        implemented = getattr(cls, method) is not getattr(Integration, method)
        if flag and not implemented:
            raise ValueError(f"{cls.__name__} declares {method} support but does not implement it")
        if implemented and not flag:
            raise ValueError(f"{cls.__name__} implements {method} but does not declare it")


def register_integration[C: type[Integration[Any]]](cls: C) -> C:
    """Class decorator adding a connector to the global registry."""
    check_integration_class(cls)
    existing = _CLASSES.get(cls.id)
    if existing is not None and existing is not cls:
        raise ValueError(f"integration {cls.id!r} is already registered by {existing.__name__}")
    _CLASSES[cls.id] = cls
    return cls


def registered_integration_classes() -> dict[str, type[Integration[Any]]]:
    """A copy of the registry (id -> class), ordered by id."""
    return dict(sorted(_CLASSES.items()))


def load_builtin_integrations() -> list[str]:
    """Import every module in :mod:`lumtracker.integrations.connectors` so they self-register.

    Returns the imported module names. A module that fails to import is logged and skipped, so
    one broken connector can never prevent the application from starting.
    """
    import importlib
    import pkgutil

    from lumtracker.integrations import connectors

    loaded: list[str] = []
    for info in pkgutil.iter_modules(connectors.__path__):
        module = f"{connectors.__name__}.{info.name}"
        try:
            importlib.import_module(module)
        except Exception:
            logger.exception("Could not load integration module %s", module)
        else:
            loaded.append(module)
    return sorted(loaded)
