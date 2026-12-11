"""The :class:`MetadataProvider` interface every data source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

from lumtracker.models.enums import MediaType
from lumtracker.providers.dto import MediaDetails, SearchResult, UnitInfo
from lumtracker.providers.errors import UnsupportedMediaType


@dataclass(frozen=True)
class ProviderCapabilities:
    """What a provider can do. The UI and aggregation use this to decide whom to ask."""

    media_types: frozenset[MediaType]
    #: ``get_units`` returns real per-episode/chapter data.
    has_units: bool = False
    #: Release/airing dates are available, so it can drive "new episode" detection.
    has_schedule: bool = False
    has_images: bool = True
    #: ``options['api_key']`` is mandatory.
    requires_api_key: bool = False
    #: Option names the provider understands (documented in the settings UI).
    options: tuple[str, ...] = field(default=())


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

    async def aclose(self) -> None:
        """Release resources (HTTP clients, ...). Called on shutdown."""
        return None
