"""Application settings.

Values come from (highest priority first) environment variables prefixed with
``LUMTRACKER_``, then an optional ``<data_dir>/config.toml``, then defaults.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

ENV_PREFIX = "LUMTRACKER_"
CONFIG_FILENAME = "config.toml"
DEFAULT_DATA_DIR = "/data"


def _resolve_data_dir(init: Mapping[str, Any]) -> Path:
    """Work out the data dir (init kwarg, then env, then default) without validation."""
    raw = init.get("data_dir") or os.environ.get(f"{ENV_PREFIX}DATA_DIR") or DEFAULT_DATA_DIR
    return Path(str(raw))


class _TomlFileSource(PydanticBaseSettingsSource):
    """Settings source reading ``<data_dir>/config.toml`` when it exists."""

    def __init__(self, settings_cls: type[BaseSettings], init: Mapping[str, Any]) -> None:
        super().__init__(settings_cls)
        self._data: dict[str, Any] = {}
        path = _resolve_data_dir(init) / CONFIG_FILENAME
        if path.is_file():
            with path.open("rb") as fh:
                loaded = tomllib.load(fh)
            fields = settings_cls.model_fields
            self._data = {k: v for k, v in loaded.items() if k in fields}

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        """Return the value for one field from the file."""
        return self._data.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        """Return all values found in the file."""
        return dict(self._data)


class ProviderConfig(BaseModel):
    """Per-provider settings: ``[providers.<name>]`` in config.toml.

    Any extra key is a provider option (``api_key`` etc.), reachable via :attr:`options`.
    Environment form: ``LUMTRACKER_PROVIDERS__<NAME>__ENABLED=false``,
    ``LUMTRACKER_PROVIDERS__TMDB__API_KEY=...``.
    """

    model_config = ConfigDict(extra="allow")

    enabled: bool = True
    priority: int = 100  # lower = preferred when merging metadata

    @property
    def options(self) -> dict[str, Any]:
        """Provider-specific options (everything except ``enabled``/``priority``)."""
        return dict(self.model_extra or {})

    def __repr__(self) -> str:  # never print secrets such as API keys
        return f"ProviderConfig(enabled={self.enabled}, priority={self.priority}, options=<hidden>)"


class AggregationSettings(BaseModel):
    """Tuning for how provider data is merged (``[aggregation]`` in config.toml)."""

    #: Per field group, provider names in order of preference, e.g.
    #: ``{"description": ["jikan", "anilist"]}``. Unlisted providers follow in their
    #: configured priority order. Groups: see ``lumtracker.aggregation.merge.FIELD_GROUPS``.
    field_priority: dict[str, list[str]] = Field(default_factory=dict)
    #: Look for the same work at providers that gave no explicit id, by title similarity.
    fuzzy_matching: bool = True
    #: Minimum title similarity (0-1) for the fuzzy fallback to accept a candidate.
    match_threshold: float = Field(default=0.9, ge=0.5, le=1.0)
    #: Per provider call, seconds.
    provider_timeout: float = Field(default=15.0, gt=0)
    #: Hours before metadata/units are considered stale, per release status
    #: (``releasing``, ``finished``, ...). Missing statuses use built-in defaults.
    metadata_ttl_hours: dict[str, float] = Field(default_factory=dict)
    units_ttl_hours: dict[str, float] = Field(default_factory=dict)
    #: Download and cache covers/banners under ``<data_dir>/images``.
    cache_images: bool = True


class Settings(BaseSettings):
    """LumTracker runtime configuration."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, env_nested_delimiter="__", extra="ignore"
    )

    data_dir: Path = Path(DEFAULT_DATA_DIR)
    static_dir: Path = Path("/app/static")
    database_url: str | None = None  # default: sqlite file in data_dir
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    aggregation: AggregationSettings = Field(default_factory=AggregationSettings)
    log_level: str = "INFO"
    log_json: bool = False
    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Order sources: init > env > config.toml > defaults."""
        init_data: Mapping[str, Any] = init_settings()
        return (init_settings, env_settings, _TomlFileSource(settings_cls, init_data))


def get_settings() -> Settings:
    """Load settings from the current environment and config file."""
    return Settings()
