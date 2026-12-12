"""Application settings.

Values come from (highest priority first) environment variables prefixed with
``LUMTRACKER_``, then an optional ``<data_dir>/config.toml``, then defaults.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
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


class AuthSettings(BaseModel):
    """Authentication (``[auth]`` in config.toml)."""

    #: ``local``: username/password accounts. ``proxy``: trust a reverse proxy's user header
    #: (Authelia, Authentik, ...); local login and first-run setup are then disabled.
    mode: Literal["local", "proxy"] = "local"
    session_ttl_days: float = Field(default=30, gt=0)
    cookie_name: str = "lumtracker_session"
    #: ``None``: set the Secure flag whenever the request arrived over HTTPS.
    cookie_secure: bool | None = None
    #: If set, first-run setup requires this token, so nobody else who reaches a freshly
    #: deployed instance first can claim the admin account.
    setup_token: SecretStr | None = None

    @field_validator("setup_token", mode="before")
    @classmethod
    def _blank_setup_token_is_unset(cls, value: object) -> object:
        # ``LUMTRACKER_AUTH__SETUP_TOKEN=`` (an empty compose placeholder) means "no token".
        if isinstance(value, str) and not value.strip():
            return None
        return value

    min_password_length: int = Field(default=10, ge=8)
    #: Failed logins allowed per (username, client address) within the window.
    login_max_failures: int = Field(default=5, ge=1)
    login_window_minutes: float = Field(default=15, gt=0)
    #: Header carrying the authenticated username in proxy mode.
    proxy_header: str = "Remote-User"
    #: Only requests from these networks (CIDR or address) may use the proxy header.
    #: Empty means *nobody* is trusted, so a misconfiguration fails closed.
    proxy_trusted_networks: list[str] = Field(default_factory=list)
    proxy_auto_create: bool = True
    #: Proxy usernames that become admins when first created.
    proxy_admins: list[str] = Field(default_factory=list)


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
    provider_timeout: float = Field(default=30.0, gt=0)
    #: Seconds a provider's discovery list (seasonal/trending/popular/recommendations) is
    #: reused before asking again; ``0`` disables the cache.
    discovery_cache_seconds: float = Field(default=900.0, ge=0)
    #: Hours before metadata/units are considered stale, per release status
    #: (``releasing``, ``finished``, ...). Missing statuses use built-in defaults.
    metadata_ttl_hours: dict[str, float] = Field(default_factory=dict)
    units_ttl_hours: dict[str, float] = Field(default_factory=dict)
    #: Download and cache covers/banners under ``<data_dir>/images``.
    cache_images: bool = True


NotificationEvent = Literal["new_episode", "new_chapter", "new_volume", "new_movie"]


def _default_events() -> list[NotificationEvent]:
    return ["new_episode", "new_chapter"]


class NotificationChannel(BaseModel):
    """One place to send notifications to (``[[notifications.channels]]``).

    ``type`` picks the wire format: ``webhook`` posts a JSON document, ``discord`` a Discord
    webhook message, ``ntfy`` a plain-text ntfy publish. Templates may use ``$title``,
    ``$kind``, ``$kinds``, ``$count``, ``$numbers``, ``$labels`` (season-aware: ``S2E1-3``),
    ``$first``, ``$last`` and ``$media_type``.
    """

    name: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    type: Literal["webhook", "discord", "ntfy"] = "webhook"
    url: SecretStr
    token: SecretStr | None = None  # ntfy bearer token
    enabled: bool = True
    events: list[NotificationEvent] = Field(default_factory=_default_events)
    #: Only notify for these media types; empty means all.
    media_types: list[str] = Field(default_factory=list)
    #: Skip the broadcast of every event; only automation rules (``notify`` action) use this
    #: channel. See ``docs/automation.md``.
    rules_only: bool = False
    title_template: str = "$title"
    message_template: str = "New $kinds: $labels"

    @field_validator("media_types")
    @classmethod
    def _known_media_types(cls, values: list[str]) -> list[str]:
        # Imported lazily: the models package imports this module.
        from lumtracker.models.enums import MediaType

        known = {m.value for m in MediaType}
        unknown = sorted(set(values) - known)
        if unknown:
            raise ValueError(f"unknown media type(s): {', '.join(unknown)}")
        return values


class NotificationSettings(BaseModel):
    """Notification channels (``[notifications]`` in config.toml)."""

    channels: list[NotificationChannel] = Field(default_factory=list)
    timeout_seconds: float = Field(default=10.0, gt=0, le=120)

    @model_validator(mode="after")
    def _unique_names(self) -> Self:
        names = [c.name for c in self.channels]
        if len(names) != len(set(names)):
            raise ValueError("notification channel names must be unique")
        return self


class SchedulerSettings(BaseModel):
    """In-process background jobs (``[scheduler]`` in config.toml)."""

    #: Run jobs automatically. Disable to only allow manual runs via the admin API.
    enabled: bool = True
    #: Delay before the first run of a job that is due at startup, seconds.
    startup_delay_seconds: float = Field(default=30.0, ge=0)
    #: Refresh library items that are releasing/on hiatus/upcoming (per the refresh policy).
    refresh_airing_interval_minutes: float = Field(default=30.0, gt=0)
    #: Announce units found by on-demand refreshes (database only, no provider calls).
    detect_new_units_interval_minutes: float = Field(default=15.0, gt=0)
    #: Refresh stale metadata of finished/cancelled library items.
    refresh_stale_interval_hours: float = Field(default=24.0, gt=0)
    #: How often to look for integration instances whose own interval has elapsed.
    run_integrations_interval_minutes: float = Field(default=1.0, gt=0)


class IntegrationSettings(BaseModel):
    """Integrations framework (``[integrations]`` in config.toml)."""

    #: Largest accepted webhook body, bytes.
    webhook_max_bytes: int = Field(default=262_144, ge=1_024, le=16_777_216)
    #: Webhook requests per client address and instance per minute (429 beyond that).
    webhook_rate_limit_per_minute: int = Field(default=120, ge=1)
    #: Webhook deliveries that may wait for a running sync of the same instance.
    webhook_max_pending: int = Field(default=20, ge=1)
    #: A single sync run is cancelled (and logged as failed) after this many seconds.
    run_timeout_seconds: float = Field(default=1800.0, gt=0)
    #: Sync log rows kept per instance.
    log_retention: int = Field(default=100, ge=1)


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
    auth: AuthSettings = Field(default_factory=AuthSettings)
    scheduler: SchedulerSettings = Field(default_factory=SchedulerSettings)
    notifications: NotificationSettings = Field(default_factory=NotificationSettings)
    integrations: IntegrationSettings = Field(default_factory=IntegrationSettings)
    #: Master key protecting integration credentials at rest (any long random string). If
    #: unset, a key file is created in ``data_dir`` on first start; see docs/integrations.md.
    secret_key: SecretStr | None = None
    #: Keys that may still *decrypt* stored credentials (key rotation); they are re-encrypted
    #: with ``secret_key`` at startup. Environment form: a JSON list.
    previous_secret_keys: list[SecretStr] = Field(default_factory=list)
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
