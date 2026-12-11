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

from pydantic import Field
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


class Settings(BaseSettings):
    """LumTracker runtime configuration."""

    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore")

    data_dir: Path = Path(DEFAULT_DATA_DIR)
    static_dir: Path = Path("/app/static")
    database_url: str | None = None  # default: sqlite file in data_dir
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
