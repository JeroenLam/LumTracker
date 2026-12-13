"""Metadata providers: pluggable data sources behind a single interface."""

from lumtracker.providers.base import MetadataProvider, ProviderCapabilities
from lumtracker.providers.client import ProviderHttpClient, RateLimiter, TTLCache
from lumtracker.providers.discovery import DiscoveryKind, Season, season_of
from lumtracker.providers.dto import (
    ChapterRelease,
    CreditDTO,
    ImageDTO,
    LatestChapter,
    MediaDetails,
    RelationDTO,
    SearchResult,
    TagDTO,
    TitleDTO,
    UnitInfo,
)
from lumtracker.providers.errors import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
    UnsupportedMediaType,
    UnsupportedOperation,
)
from lumtracker.providers.registry import (
    ProviderRegistry,
    load_builtin_providers,
    register_provider,
    registered_provider_classes,
)
from lumtracker.providers.watch import WatchAvailability, WatchProvider

__all__ = [
    "ChapterRelease",
    "CreditDTO",
    "DiscoveryKind",
    "ImageDTO",
    "LatestChapter",
    "MediaDetails",
    "MetadataProvider",
    "NotFound",
    "ProviderCapabilities",
    "ProviderConfigError",
    "ProviderError",
    "ProviderHttpClient",
    "ProviderRegistry",
    "ProviderUnavailable",
    "RateLimited",
    "RateLimiter",
    "RelationDTO",
    "SearchResult",
    "Season",
    "TTLCache",
    "TagDTO",
    "TitleDTO",
    "UnitInfo",
    "WatchAvailability",
    "WatchProvider",
    "UnsupportedMediaType",
    "UnsupportedOperation",
    "load_builtin_providers",
    "register_provider",
    "season_of",
    "registered_provider_classes",
]
