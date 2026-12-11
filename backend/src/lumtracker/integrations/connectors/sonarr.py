"""Sonarr connector (Servarr API v3): import the library, add/monitor series, show availability.

See ``docs/integrations/sonarr.md``. Shared plumbing lives in :mod:`._arr`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Literal
from urllib.parse import quote

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.matching import normalize_title
from lumtracker.integrations.base import (
    Capabilities,
    MediaInfo,
    MediaLink,
    MediaRef,
    SyncContext,
    UnitRef,
    UnitState,
)
from lumtracker.integrations.connectors._arr import (
    ArrConfig,
    ArrError,
    ArrIntegration,
    _alt_titles,
    _int,
    find_media,
    title_index,
)
from lumtracker.integrations.registry import register_integration
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.models import Media, MediaType

SeriesType = Literal["standard", "daily", "anime"]
Monitor = Literal[
    "all", "future", "missing", "existing", "firstSeason", "lastSeason", "pilot", "none"
]


class SonarrConfig(ArrConfig):
    """Settings of a Sonarr instance."""

    language_profile_id: int | None = Field(
        default=None,
        ge=1,
        title="Language profile ID",
        description="Sonarr v3 only (v4 has none); numeric id as listed by 'Test connection'",
    )
    series_type: SeriesType = Field(
        default="standard",
        title="Series type",
        description="For series added from LumTracker; anime entries are always added as anime",
    )
    monitor: Monitor = Field(
        default="all", title="Monitor", description="Which episodes to monitor on added series"
    )


@register_integration
class SonarrIntegration(ArrIntegration[SonarrConfig]):
    """Series and anime in Sonarr."""

    id: ClassVar[str] = "sonarr"
    name: ClassVar[str] = "Sonarr"
    description: ClassVar[str] = (
        "Import your Sonarr library, add and monitor tracked series in Sonarr, and show "
        "download state per episode."
    )
    config_model: ClassVar[type[IntegrationConfig]] = SonarrConfig
    capabilities: ClassVar[Capabilities] = Capabilities(
        supports_in=True, supports_out=True, supports_media_info=True, supports_search=True
    )
    app_name: ClassVar[str] = "Sonarr"
    list_path: ClassVar[str] = "/api/v3/series"
    lookup_path: ClassVar[str] = "/api/v3/series/lookup"
    local_types: ClassVar[tuple[MediaType, ...]] = (MediaType.SERIES, MediaType.ANIME)
    key_provider: ClassVar[str] = "tvdb"
    key_field: ClassVar[str] = "tvdbId"
    has_language_profiles: ClassVar[bool] = True

    #: Normalised title -> local anime ids, built once per import.
    _anime_titles: dict[str, set[int]]

    def _language_profile_id(self) -> int | None:
        return self.config.language_profile_id

    # -- ID mapping -------------------------------------------------------------------

    def _item_type(self, item: Mapping[str, Any]) -> MediaType:
        return MediaType.ANIME if item.get("seriesType") == "anime" else MediaType.SERIES

    def _item_ids(self, item: Mapping[str, Any]) -> dict[str, str]:
        ids: dict[str, str] = {}
        for provider, name in (("tvdb", "tvdbId"), ("tmdb", "tmdbId")):
            value = _int(item.get(name))
            if value is not None:
                ids[provider] = str(value)
        imdb = item.get("imdbId")
        if isinstance(imdb, str) and imdb.strip():
            ids["imdb"] = imdb.strip()
        return ids

    async def _prepare_import(self, ctx: SyncContext) -> None:
        async with ctx.session() as session:
            self._anime_titles = await title_index(session, MediaType.ANIME)

    async def _resolve_local(
        self, ctx: SyncContext, session: AsyncSession, item: Mapping[str, Any]
    ) -> Media | None:
        if self._item_type(item) is not MediaType.ANIME:
            return await super()._resolve_local(ctx, session, item)
        # AniList/MAL ids are unknown to Sonarr. Try the ids we share (the item may be in
        # LumTracker as a TMDB series), then an *exact* title match that must be unique.
        ids = self._item_ids(item)
        for media_type in (MediaType.ANIME, MediaType.SERIES):
            media = await find_media(session, media_type, ids)
            if media is not None:
                return media
        titles = [str(item.get("title") or ""), *_alt_titles(item)]
        candidates: set[int] = set()
        for title in titles:
            candidates |= self._anime_titles.get(normalize_title(title), set())
        if len(candidates) == 1:
            ctx.log.info("Sonarr: matched anime %r to a LumTracker item by title", titles[0])
            return await session.get(Media, next(iter(candidates)))
        return None

    def _unmatched_text(self, item: Mapping[str, Any]) -> str:
        if self._item_type(item) is MediaType.ANIME:
            return (
                "unmatched anime: Sonarr does not know AniList/MAL ids, so only an exact, unique "
                "title match is used. Add the anime in LumTracker first (a title that differs "
                "between the two cannot be matched)"
            )
        return super()._unmatched_text(item)

    # -- adding -----------------------------------------------------------------------

    def _add_payload(self, lookup: dict[str, Any], media_type: MediaType) -> dict[str, Any]:
        cfg = self.config
        payload = {k: v for k, v in lookup.items() if k != "id"}
        payload.update(self._common_add_fields())
        payload.update(
            seriesType="anime" if media_type is MediaType.ANIME else cfg.series_type,
            monitored=True,
            seasonFolder=True,
            addOptions={
                "monitor": cfg.monitor,
                "searchForMissingEpisodes": cfg.search_on_add,
                "searchForCutoffUnmetEpisodes": False,
            },
        )
        if cfg.language_profile_id:
            payload["languageProfileId"] = cfg.language_profile_id
        return payload

    # -- search -----------------------------------------------------------------------

    async def search_episode(self, episode_ids: Sequence[int]) -> int:
        """Queue one Sonarr ``EpisodeSearch`` for ``episode_ids`` (a no-op for none)."""
        if not episode_ids:
            return 0
        await self.client.command("EpisodeSearch", episodeIds=list(episode_ids))
        return 1

    async def _search(self, item: dict[str, Any], units: Sequence[UnitRef]) -> int:
        series_id = _int(item.get("id"))
        if series_id is None:
            raise ArrError("Sonarr returned a series without an id")
        wanted = {(u.season_number, float(u.number)) for u in units}
        ids: list[int] = []
        for ep in await self.client.get_list("/api/v3/episode", seriesId=series_id):
            season, number = ep.get("seasonNumber"), ep.get("episodeNumber")
            ep_id = _int(ep.get("id"))
            if (
                ep_id is not None
                and isinstance(season, int)
                and isinstance(number, int)
                and (season, float(number)) in wanted
            ):
                ids.append(ep_id)
        if not ids:
            raise ArrError("Sonarr does not list the new episode(s) yet; nothing to search")
        return await self.search_episode(ids)

    # -- media page -------------------------------------------------------------------

    async def _find_remote(self, media: MediaRef) -> dict[str, Any] | None:
        if media.media_type not in ("series", "anime"):
            return None
        for provider, field_name in (("tvdb", "tvdbId"), ("tmdb", "tmdbId")):
            wanted = _int(media.external_ids.get(provider))
            if wanted is None:
                continue
            rows = await self.client.get_list(self.list_path, **{field_name: wanted})
            # Older versions ignore the filter and return everything: always check.
            for row in rows:
                if _int(row.get(field_name)) == wanted:
                    return row
        if media.media_type == "anime":  # no shared id: unique exact title only
            return self._title_match(await self.client.get_list(self.list_path), media.title)
        return None

    async def _describe(self, item: dict[str, Any], media: MediaRef) -> MediaInfo:
        series_id = _int(item.get("id"))
        raw_stats = item.get("statistics")
        stats: dict[str, Any] = raw_stats if isinstance(raw_stats, dict) else {}
        have = _int(stats.get("episodeFileCount")) or 0
        total = _int(stats.get("episodeCount")) or 0
        monitored = bool(item.get("monitored"))
        queue = [q for q in await self._safe_queue() if _int(q.get("seriesId")) == series_id]
        queued_episodes = {_int(q.get("episodeId")) for q in queue}

        parts = [f"{have} of {total} episodes downloaded"]
        if queue:
            parts.append(f"{len(queue)} downloading")
        if not monitored:
            parts.append("not monitored")
        if queue:
            status = "downloading"
        elif total and have >= total:
            status = "available"
        elif have:
            status = "partial"
        elif monitored and not total:
            status = "monitored"  # nothing has aired yet
        else:
            status = "missing"

        links = []
        slug = item.get("titleSlug")
        if isinstance(slug, str) and slug:
            links.append(
                MediaLink("Open in Sonarr", f"{self.config.base_url}/series/{quote(slug, safe='')}")
            )

        units: list[UnitState] = []
        if series_id is not None:
            try:
                episodes = await self.client.get_list("/api/v3/episode", seriesId=series_id)
            except ArrError:
                episodes = []
            for ep in episodes:
                season, number = ep.get("seasonNumber"), ep.get("episodeNumber")
                if not isinstance(season, int) or not isinstance(number, int) or season < 1:
                    continue  # specials are not tracked by LumTracker
                if _int(ep.get("id")) in queued_episodes:
                    state = "downloading"
                elif ep.get("hasFile"):
                    state = "available"
                elif not ep.get("monitored"):
                    state = "unmonitored"
                else:
                    state = "missing"
                units.append(UnitState(season, float(number), state))
        return MediaInfo(status=status, summary=", ".join(parts), links=links, units=units)
