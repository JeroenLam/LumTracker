"""The :class:`MetadataProvider` interface every data source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

from lumtracker.models.enums import MediaType
from lumtracker.providers.discovery import DiscoveryKind, Season
from lumtracker.providers.dto import LatestChapter, MediaDetails, SearchResult, UnitInfo
from lumtracker.providers.errors import UnsupportedMediaType, UnsupportedOperation
from lumtracker.providers.watch import WatchAvailability


@dataclass(frozen=True)
class ProviderCapabilities:
    """What a provider can do. The UI and aggregation use this to decide whom to ask."""

    media_types: frozenset[MediaType]
    #: ``get_units`` returns real per-episode/chapter data.
    has_units: bool = False
    #: Release/airing dates are available, so it can drive "new episode" detection.
    has_schedule: bool = False
    has_images: bool = True
    #: The credential option (``credential_option``, ``api_key`` unless overridden) is mandatory.
    requires_api_key: bool = False
    #: Name of the mandatory credential option (MyAnimeList calls its key ``client_id``).
    credential_option: str = "api_key"
    #: Priority used when the configuration sets none (lower = preferred when merging).
    default_priority: int = 100
    #: Option names the provider understands (documented in the settings UI).
    options: tuple[str, ...] = field(default=())
    #: Lists :meth:`MetadataProvider.discover` can produce (empty: no discovery). Declaring any
    #: kind requires overriding ``discover``; the registry checks this at registration time.
    discovery: frozenset[DiscoveryKind] = frozenset()
    #: :meth:`MetadataProvider.recommendations` is implemented ("similar works").
    has_recommendations: bool = False
    #: :meth:`MetadataProvider.watch_providers` is implemented (streaming availability).
    has_watch_providers: bool = False
    #: :meth:`MetadataProvider.latest_chapter` is implemented (newest released chapter number
    #: of a manga, for works whose total is not announced while they are running).
    has_latest_chapter: bool = False


class MetadataProvider(ABC):
    """A source of metadata (AniList, MangaDex, TMDB, ...).

    Subclass, set the class attributes, implement the three async methods and register with
    :func:`lumtracker.providers.registry.register_provider`. See ``docs/providers.md``.

    Contract:

    * Methods are async and must not block the event loop.
    * Raise only :class:`~lumtracker.providers.errors.ProviderError` subclasses. Never leak
      ``httpx`` or parsing exceptions.
    * ``external_id`` is always a string, whatever the provider uses internally.
    * Results use ``self.name`` in their ``provider`` field.
    """

    #: Stable machine identifier, lowercase (``"anilist"``). Used as the ``ExternalId.provider``.
    name: ClassVar[str]
    #: Human-friendly name for the UI.
    display_name: ClassVar[str]
    capabilities: ClassVar[ProviderCapabilities]

    def __init__(self, options: Mapping[str, Any] | None = None) -> None:
        self.options: Mapping[str, Any] = dict(options or {})

    def supports(self, media_type: MediaType) -> bool:
        """Whether this provider serves ``media_type``."""
        return media_type in self.capabilities.media_types

    def require_support(self, media_type: MediaType) -> None:
        """Raise :class:`UnsupportedMediaType` if ``media_type`` is not served."""
        if not self.supports(media_type):
            raise UnsupportedMediaType(
                f"{self.display_name} does not support {media_type.value}", provider=self.name
            )

    @abstractmethod
    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        """Search by free text. Returns best matches first; empty list when nothing matches."""

    @abstractmethod
    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        """Fetch full details. Raises :class:`NotFound` for an unknown id."""

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        """Fetch episodes/chapters/volumes. Default: none (``capabilities.has_units`` is False)."""
        return []

    def can_discover(self, kind: DiscoveryKind, media_type: MediaType) -> bool:
        """Whether :meth:`discover` serves ``kind`` for ``media_type``.

        Defaults to "declared kind and supported media type"; override when a kind only makes
        sense for some types (seasonal charts exist for anime only).
        """
        return kind in self.capabilities.discovery and self.supports(media_type)

    async def discover(
        self,
        kind: DiscoveryKind,
        media_type: MediaType,
        *,
        season: Season | None = None,
        year: int | None = None,
        limit: int = 20,
    ) -> list[SearchResult]:
        """A seasonal/trending/popular list, best first. Optional (``capabilities.discovery``).

        ``season`` and ``year`` only matter for ``SEASONAL`` (default: the current season).
        Raise :class:`UnsupportedOperation` for combinations :meth:`can_discover` rejects.
        """
        raise UnsupportedOperation(
            f"{self.display_name} does not offer {kind.value} lists", provider=self.name
        )

    async def recommendations(
        self, external_id: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        """Works people who liked ``external_id`` also liked, best first.

        Optional (``capabilities.has_recommendations``). An unknown id raises
        :class:`NotFound`; a work without recommendations returns ``[]``.
        """
        raise UnsupportedOperation(
            f"{self.display_name} does not offer recommendations", provider=self.name
        )

    async def watch_providers(
        self, external_id: str, media_type: MediaType, region: str
    ) -> WatchAvailability:
        """Where ``external_id`` can be watched in ``region`` (ISO 3166-1 alpha-2, uppercase).

        Optional (``capabilities.has_watch_providers``). A work with no availability in the
        region returns an empty :class:`WatchAvailability`; an unknown id raises
        :class:`NotFound`.
        """
        raise UnsupportedOperation(
            f"{self.display_name} does not offer watch providers", provider=self.name
        )

    async def latest_chapter(self, external_id: str, media_type: MediaType) -> LatestChapter | None:
        """The highest chapter number released so far, or ``None`` when the source has none.

        Optional (``capabilities.has_latest_chapter``). Use the highest chapter *number*, not
        a count of rows (releases repeat per group and have gaps); ignore chapter 0 and
        one-shots. An unknown id raises :class:`NotFound`.
        """
        raise UnsupportedOperation(
            f"{self.display_name} does not offer the latest chapter", provider=self.name
        )

    async def probe(self) -> None:
        """A tiny live request for *Settings > Sources > Test* when the provider serves no media
        type (so there is no media-type search to probe). Optional; the default raises."""
        raise UnsupportedOperation(
            f"{self.display_name} has no connection test", provider=self.name
        )

    async def aclose(self) -> None:
        """Release resources (HTTP clients, ...). Called on shutdown."""
        return None
