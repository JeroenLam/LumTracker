"""In-memory fake provider used to test the framework itself."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from lumtracker.models.enums import MediaType, UnitKind
from lumtracker.providers import (
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    SearchResult,
    UnitInfo,
)

CATALOGUE = {"1": "Frieren", "2": "Frieren Side Story", "3": "Another Show"}


class FakeProvider(MetadataProvider):
    """Anime-only fake with units."""

    name: ClassVar[str] = "fake"
    display_name: ClassVar[str] = "Fake Source"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME}), has_units=True, options=("api_key",)
    )

    def __init__(self, options: Mapping[str, Any] | None = None) -> None:
        super().__init__(options)
        self.closed = 0

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        hits = [
            SearchResult(provider=self.name, external_id=i, media_type=media_type, title=t)
            for i, t in CATALOGUE.items()
            if query.lower() in t.lower()
        ]
        return hits[:limit]

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        if external_id not in CATALOGUE:
            raise NotFound(external_id, provider=self.name)
        return MediaDetails(
            provider=self.name,
            external_id=external_id,
            media_type=media_type,
            title=CATALOGUE[external_id],
            cross_references={"mal": "99"},
        )

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        self.require_support(media_type)
        return [UnitInfo(kind=UnitKind.EPISODE, number=n) for n in (1, 2, 3)]

    async def aclose(self) -> None:
        self.closed += 1


class KeyedProvider(FakeProvider):
    """A provider that cannot work without an API key."""

    name: ClassVar[str] = "keyed"
    display_name: ClassVar[str] = "Keyed Source"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MOVIE}),
        requires_api_key=True,
        options=("api_key",),
    )
