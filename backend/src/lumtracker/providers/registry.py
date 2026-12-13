"""Provider registry: discovers provider classes and builds configured instances.

Two separate things live here:

* the *class registry* (``register_provider``): which providers exist in the code, and
* :class:`ProviderRegistry`: the *instances* for this installation, built from
  ``Settings.providers`` (enabled flag, priority, options such as API keys).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from lumtracker.config import ProviderConfig
from lumtracker.models.enums import MediaType
from lumtracker.providers.base import MetadataProvider
from lumtracker.providers.errors import ProviderConfigError

logger = logging.getLogger(__name__)

_PROVIDER_CLASSES: dict[str, type[MetadataProvider]] = {}


def check_discovery_support(cls: type[MetadataProvider]) -> None:
    """Raise ``ValueError`` unless declared discovery capabilities match the implementation.

    Mirrors the integrations' ``supports_*`` rule: a flag without an override would fail at
    runtime, an override without a flag would be silently ignored by the discovery service.
    """
    caps = cls.capabilities
    for declared, method in (
        (bool(caps.discovery), "discover"),
        (caps.has_recommendations, "recommendations"),
        (caps.has_watch_providers, "watch_providers"),
        (caps.has_latest_chapter, "latest_chapter"),
    ):
        implemented = getattr(cls, method) is not getattr(MetadataProvider, method)
        if declared and not implemented:
            raise ValueError(f"{cls.__name__} declares {method} support but does not implement it")
        if implemented and not declared:
            raise ValueError(f"{cls.__name__} implements {method} but does not declare it")


def register_provider[P: type[MetadataProvider]](cls: P) -> P:
    """Class decorator adding a provider to the global class registry."""
    check_discovery_support(cls)
    name = cls.name
    if name != name.lower() or not name.replace("_", "").isalnum():
        raise ValueError(f"provider name {name!r} must be lowercase alphanumeric/underscore")
    existing = _PROVIDER_CLASSES.get(name)
    if existing is not None and existing is not cls:
        raise ValueError(f"provider {name!r} is already registered by {existing.__name__}")
    _PROVIDER_CLASSES[name] = cls
    return cls


def registered_provider_classes() -> dict[str, type[MetadataProvider]]:
    """A copy of the class registry (name -> class)."""
    return dict(_PROVIDER_CLASSES)


def _article(word: str) -> str:
    return "an" if word[:1] in "aeiou" else "a"


class ProviderRegistry:
    """The set of provider instances for this installation."""

    def __init__(
        self,
        configs: Mapping[str, ProviderConfig] | None = None,
        classes: Mapping[str, type[MetadataProvider]] | None = None,
        *,
        factory: Callable[[type[MetadataProvider], Mapping[str, Any]], MetadataProvider]
        | None = None,
    ) -> None:
        self._configs = dict(configs or {})
        self._classes = dict(classes if classes is not None else _PROVIDER_CLASSES)
        self._factory = factory or (lambda cls, options: cls(options))
        self._instances: dict[str, MetadataProvider] = {}
        self._enabled: dict[str, bool] = {}
        self._priority: dict[str, int] = {}
        self._errors: dict[str, str] = {}
        for unknown in sorted(set(self._configs) - set(self._classes)):
            logger.warning("Configuration for unknown provider %r ignored", unknown)
        for name, cls in self._classes.items():
            cfg = self._configs.get(name, ProviderConfig())
            explicit = "priority" in cfg.model_fields_set
            self._priority[name] = cfg.priority if explicit else cls.capabilities.default_priority
            self._enabled[name] = cfg.enabled
            if cfg.enabled:
                self._build(name, cls, cfg)

    def _build(self, name: str, cls: type[MetadataProvider], cfg: ProviderConfig) -> None:
        options = cfg.options
        credential = cls.capabilities.credential_option
        if cls.capabilities.requires_api_key and not options.get(credential):
            msg = (
                f"{cls.display_name} requires {_article(credential)} {credential}: set "
                f"providers.{name}.{credential} in config.toml or "
                f"LUMTRACKER_PROVIDERS__{name.upper()}__{credential.upper()}"
            )
            self._errors[name] = msg
            logger.warning("Provider %s disabled: %s", name, msg)
            self._enabled[name] = False
            return
        self._instances[name] = self._factory(cls, options)
        self._errors.pop(name, None)

    # -- queries ---------------------------------------------------------------------

    def names(self) -> list[str]:
        """All known provider names, in priority order."""
        return sorted(self._classes, key=lambda n: (self._priority[n], n))

    def is_enabled(self, name: str) -> bool:
        """Whether ``name`` is enabled *and* usable (configured correctly)."""
        return self._enabled.get(name, False) and name in self._instances

    def get(self, name: str) -> MetadataProvider:
        """Return an enabled provider or raise :class:`ProviderConfigError`."""
        if name not in self._classes:
            raise ProviderConfigError(f"unknown provider {name!r}")
        if not self.is_enabled(name):
            raise ProviderConfigError(f"provider {name!r} is not enabled", provider=name)
        return self._instances[name]

    def enabled(self, media_type: MediaType | None = None) -> list[MetadataProvider]:
        """Enabled providers in priority order, optionally filtered by media type."""
        result = [self._instances[n] for n in self.names() if self.is_enabled(n)]
        if media_type is not None:
            result = [p for p in result if p.supports(media_type)]
        return result

    def priority(self, name: str) -> int:
        """Configured priority (lower = preferred)."""
        return self._priority[name]

    def status(self) -> list[dict[str, Any]]:
        """Serialisable overview for the API/settings UI. Never includes option values."""
        out = []
        for name in self.names():
            cls = self._classes[name]
            caps = cls.capabilities
            out.append(
                {
                    "name": name,
                    "display_name": cls.display_name,
                    "enabled": self.is_enabled(name),
                    "priority": self._priority[name],
                    "media_types": sorted(t.value for t in caps.media_types),
                    "has_units": caps.has_units,
                    "has_schedule": caps.has_schedule,
                    "requires_api_key": caps.requires_api_key,
                    "discovery": sorted(k.value for k in caps.discovery),
                    "has_recommendations": caps.has_recommendations,
                    "has_watch_providers": caps.has_watch_providers,
                    "has_latest_chapter": caps.has_latest_chapter,
                    "options": list(caps.options),
                    "error": self._errors.get(name),
                }
            )
        return out

    # -- runtime changes --------------------------------------------------------------

    def set_enabled(self, name: str, enabled: bool) -> None:
        """Enable or disable a provider at runtime (builds it on first enable)."""
        if name not in self._classes:
            raise ProviderConfigError(f"unknown provider {name!r}")
        self._enabled[name] = enabled
        if enabled and name not in self._instances:
            self._build(name, self._classes[name], self._configs.get(name, ProviderConfig()))

    def set_priority(self, name: str, priority: int) -> None:
        """Change a provider's priority (lower = preferred)."""
        if name not in self._classes:
            raise ProviderConfigError(f"unknown provider {name!r}")
        self._priority[name] = priority

    async def aclose(self, names: Iterable[str] | None = None) -> None:
        """Close the given (default: all) provider instances."""
        for name in list(names if names is not None else self._instances):
            instance = self._instances.pop(name, None)
            if instance is not None:
                await instance.aclose()


def load_builtin_providers() -> list[str]:
    """Import every module in :mod:`lumtracker.providers.sources` so they self-register.

    Returns the imported module names. A provider module that fails to import is logged and
    skipped, so one broken source can never prevent the application from starting.
    """
    import importlib
    import pkgutil

    from lumtracker.providers import sources

    loaded: list[str] = []
    for info in pkgutil.iter_modules(sources.__path__):
        module = f"{sources.__name__}.{info.name}"
        try:
            importlib.import_module(module)
        except Exception:
            logger.exception("Could not load provider module %s", module)
        else:
            loaded.append(module)
    return sorted(loaded)
