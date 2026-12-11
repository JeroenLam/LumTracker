"""Radarr connector (Servarr API v3): import the library, add/monitor movies, show availability.

See ``docs/integrations/radarr.md``. Shared plumbing lives in :mod:`._arr`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Literal

from pydantic import Field

from lumtracker.integrations.base import (
    Capabilities,
    MediaInfo,
    MediaLink,
    MediaRef,
    UnitRef,
    UnitState,
)
from lumtracker.integrations.connectors._arr import ArrConfig, ArrError, ArrIntegration, _int
from lumtracker.integrations.registry import register_integration
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.models import MediaType

MinimumAvailability = Literal["announced", "inCinemas", "released"]


class RadarrConfig(ArrConfig):
    """Settings of a Radarr instance."""

    minimum_availability: MinimumAvailability = Field(
        default="released",
        title="Minimum availability",
        description="When an added movie counts as available to download",
    )


@register_integration
class RadarrIntegration(ArrIntegration[RadarrConfig]):
    """Movies in Radarr."""

    id: ClassVar[str] = "radarr"
    name: ClassVar[str] = "Radarr"
    description: ClassVar[str] = (
        "Import your Radarr library, add and monitor tracked movies in Radarr, and show "
        "file availability."
    )
    config_model: ClassVar[type[IntegrationConfig]] = RadarrConfig
    capabilities: ClassVar[Capabilities] = Capabilities(
        supports_in=True, supports_out=True, supports_media_info=True, supports_search=True
    )
    app_name: ClassVar[str] = "Radarr"
    list_path: ClassVar[str] = "/api/v3/movie"
    lookup_path: ClassVar[str] = "/api/v3/movie/lookup"
    local_types: ClassVar[tuple[MediaType, ...]] = (MediaType.MOVIE,)
    key_provider: ClassVar[str] = "tmdb"
    key_field: ClassVar[str] = "tmdbId"

    def _item_type(self, item: Mapping[str, Any]) -> MediaType:
        return MediaType.MOVIE

    def _item_ids(self, item: Mapping[str, Any]) -> dict[str, str]:
        ids: dict[str, str] = {}
        tmdb = _int(item.get("tmdbId"))
        if tmdb is not None:
            ids["tmdb"] = str(tmdb)
        imdb = item.get("imdbId")
        if isinstance(imdb, str) and imdb.strip():
            ids["imdb"] = imdb.strip()
        return ids

    def _add_payload(self, lookup: dict[str, Any], media_type: MediaType) -> dict[str, Any]:
        payload = {k: v for k, v in lookup.items() if k != "id"}
        payload.update(self._common_add_fields())
        payload.update(
            monitored=True,
            minimumAvailability=self.config.minimum_availability,
            addOptions={"monitor": "movieOnly", "searchForMovie": self.config.search_on_add},
        )
        return payload

    async def _find_remote(self, media: MediaRef) -> dict[str, Any] | None:
        if media.media_type != "movie":
            return None
        tmdb = _int(media.external_ids.get("tmdb"))
        if tmdb is not None:
            rows = await self.client.get_list(self.list_path, tmdbId=tmdb)
            return next((r for r in rows if _int(r.get("tmdbId")) == tmdb), None)
        imdb = media.external_ids.get("imdb")
        if imdb:
            rows = await self.client.get_list(self.list_path)
            return next((r for r in rows if r.get("imdbId") == imdb), None)
        return None

    async def search_movie(self, movie_ids: Sequence[int]) -> int:
        """Queue one Radarr ``MoviesSearch`` for ``movie_ids`` (a no-op for none)."""
        if not movie_ids:
            return 0
        await self.client.command("MoviesSearch", movieIds=list(movie_ids))
        return 1

    async def _search(self, item: dict[str, Any], units: Sequence[UnitRef]) -> int:
        movie_id = _int(item.get("id"))
        if movie_id is None:
            raise ArrError("Radarr returned a movie without an id")
        return await self.search_movie([movie_id])

    async def _describe(self, item: dict[str, Any], media: MediaRef) -> MediaInfo:
        movie_id = _int(item.get("id"))
        monitored = bool(item.get("monitored"))
        has_file = bool(item.get("hasFile"))
        queued = any(_int(q.get("movieId")) == movie_id for q in await self._safe_queue())
        if queued:
            status, state, summary = "downloading", "downloading", "Downloading"
        elif has_file:
            quality = _quality(item)
            status, state = "available", "available"
            summary = "Downloaded" + (f" ({quality})" if quality else "")
        elif monitored and not item.get("isAvailable"):
            status, state, summary = "monitored", "missing", "Monitored, waiting for release"
        else:
            status, state = "missing", "missing" if monitored else "unmonitored"
            summary = "Not downloaded" + ("" if monitored else " (not monitored)")
        links = []
        tmdb = _int(item.get("tmdbId"))
        if tmdb is not None:
            links.append(MediaLink("Open in Radarr", f"{self.config.base_url}/movie/{tmdb}"))
        return MediaInfo(
            status=status, summary=summary, links=links, units=[UnitState(0, 1.0, state)]
        )


def _quality(item: Mapping[str, Any]) -> str | None:
    movie_file = item.get("movieFile")
    if not isinstance(movie_file, dict):
        return None
    quality = movie_file.get("quality")
    inner = quality.get("quality") if isinstance(quality, dict) else None
    name = inner.get("name") if isinstance(inner, dict) else None
    return name if isinstance(name, str) else None
