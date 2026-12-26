"""MyAnimeList official API v2 provider for anime and manga.

Public anime/manga reads need no OAuth, only a *Client ID* (``providers.mal.client_id`` /
``LUMTRACKER_PROVIDERS__MAL__CLIENT_ID``) sent as the ``X-MAL-CLIENT-ID`` header. The id is
wrapped in a :class:`~pydantic.SecretStr`, scrubbed from logs and error messages, and the
provider is reported as needing a key (like TMDB) until it is configured.

The MAL id is the ``external_id``. It lives in the same id namespace as Jikan's, so the two
unify in the aggregator. MAL's ``/suggestions`` endpoint is OAuth-only and not used; the
public ``recommendations`` detail field backs "similar works" instead.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any, ClassVar

import httpx
from pydantic import SecretStr, ValidationError

from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
)
from lumtracker.providers.base import MetadataProvider, ProviderCapabilities
from lumtracker.providers.client import ProviderHttpClient, RateLimiter, TTLCache
from lumtracker.providers.discovery import DiscoveryKind, Season, season_of
from lumtracker.providers.dto import (
    CreditDTO,
    ImageDTO,
    MediaDetails,
    RelationDTO,
    SearchResult,
    TitleDTO,
    alternate_titles,
)
from lumtracker.providers.errors import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    UnsupportedOperation,
)
from lumtracker.providers.registry import register_provider
from lumtracker.providers.sources.jikan import clean_synopsis

BASE_URL = "https://api.myanimelist.net/v2"
SITE_URL = "https://myanimelist.net"
#: MAL answers HTTP 400 to a ``q`` shorter than this.
MIN_QUERY_LENGTH = 3
#: Largest ``limit`` of a search (MAL allows 100; list endpoints allow more).
MAX_SEARCH_LIMIT = 100
MAX_LIST_LIMIT = 500
CACHE_TTL = 24 * 3600.0
#: Charts and rankings move daily; do not hold them as long as static details.
DISCOVERY_CACHE_TTL = 3600.0

_SEARCH_FIELDS = "id,title,main_picture,alternative_titles,start_date,media_type,synopsis"
_COMMON_FIELDS = (
    "id,title,main_picture,alternative_titles,start_date,end_date,synopsis,mean,status,genres,"
    "media_type,nsfw"
)
_DETAIL_FIELDS = {
    MediaType.ANIME: (
        f"{_COMMON_FIELDS},num_episodes,start_season,broadcast,rating,average_episode_duration,"
        "studios,related_anime,related_manga"
    ),
    MediaType.MANGA: (
        f"{_COMMON_FIELDS},num_volumes,num_chapters,authors{{first_name,last_name}},"
        "serialization,related_anime,related_manga"
    ),
}

#: ``ranking_type`` per list kind and media type (a missing pair: the list does not exist).
_RANKING_TYPE: dict[tuple[DiscoveryKind, MediaType], str] = {
    (DiscoveryKind.TRENDING, MediaType.ANIME): "airing",
    (DiscoveryKind.POPULAR, MediaType.ANIME): "bypopularity",
    (DiscoveryKind.POPULAR, MediaType.MANGA): "bypopularity",
}

_STATUS: dict[str, ReleaseStatus] = {
    "finished_airing": ReleaseStatus.FINISHED,
    "finished": ReleaseStatus.FINISHED,
    "currently_airing": ReleaseStatus.RELEASING,
    "currently_publishing": ReleaseStatus.RELEASING,
    "not_yet_aired": ReleaseStatus.NOT_YET_RELEASED,
    "not_yet_published": ReleaseStatus.NOT_YET_RELEASED,
    "on_hiatus": ReleaseStatus.HIATUS,
    "discontinued": ReleaseStatus.CANCELLED,
}

_ANIME_FORMAT: dict[str, MediaFormat] = {
    "tv": MediaFormat.TV,
    "movie": MediaFormat.MOVIE,
    "ova": MediaFormat.OVA,
    "ona": MediaFormat.ONA,
    "special": MediaFormat.SPECIAL,
    "tv_special": MediaFormat.SPECIAL,
    "music": MediaFormat.MUSIC,
}

_MANGA_FORMAT: dict[str, MediaFormat] = {
    "manga": MediaFormat.MANGA,
    "novel": MediaFormat.NOVEL,
    "light_novel": MediaFormat.NOVEL,
    "one_shot": MediaFormat.ONE_SHOT,
    "manhwa": MediaFormat.MANHWA,
    "manhua": MediaFormat.MANHUA,
}

_RELATION: dict[str, RelationType] = {
    "sequel": RelationType.SEQUEL,
    "prequel": RelationType.PREQUEL,
    "side_story": RelationType.SIDE_STORY,
    "parent_story": RelationType.PARENT_STORY,
    "summary": RelationType.SUMMARY,
    "full_story": RelationType.PARENT_STORY,
    "alternative_version": RelationType.ALTERNATIVE,
    "alternative_setting": RelationType.ALTERNATIVE,
    "spin_off": RelationType.SPIN_OFF,
    "character": RelationType.CHARACTER,
}

_MAPPING_ERRORS = (ValidationError, KeyError, TypeError, ValueError, AttributeError)


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _parse_date(value: Any) -> date | None:
    """MAL dates are ``YYYY-MM-DD``, ``YYYY-MM`` or just ``YYYY`` (missing parts unknown)."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value) if len(value) == 10 else None
    except ValueError:
        return None


def _year(value: Any) -> int | None:
    if isinstance(value, str) and value[:4].isdigit():
        return int(value[:4])
    return None


def _slug(media_type: MediaType) -> str:
    return "anime" if media_type is MediaType.ANIME else "manga"


def _map_format(media_type: MediaType, value: Any) -> MediaFormat | None:
    if not isinstance(value, str) or not value or value == "unknown":
        return None
    table = _ANIME_FORMAT if media_type is MediaType.ANIME else _MANGA_FORMAT
    return table.get(value.strip().lower(), MediaFormat.OTHER)


def _cover(node: Mapping[str, Any]) -> str | None:
    picture = _as_mapping(node.get("main_picture"))
    return picture.get("large") or picture.get("medium") or None


def _number(value: Any, default: float, low: float, high: float) -> float:
    """``value`` as a number clamped to ``[low, high]``; ``default`` if unset or not numeric."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return default
    try:
        return min(max(float(value), low), high)
    except ValueError:
        return default


def _count(value: Any) -> int | None:
    """A unit count; MAL sends ``0`` for "unknown / still running"."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _unique(results: list[SearchResult]) -> list[SearchResult]:
    seen: set[str] = set()
    out = []
    for r in results:
        if r.external_id not in seen:
            seen.add(r.external_id)
            out.append(r)
    return out


@register_provider
class MALProvider(MetadataProvider):
    """MyAnimeList data through the official API v2 (Client ID required)."""

    name: ClassVar[str] = "mal"
    display_name: ClassVar[str] = "MyAnimeList"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MANGA}),
        has_units=False,
        has_schedule=True,
        requires_api_key=True,
        credential_option="client_id",
        # Same data as Jikan, so rank below the built-in defaults of 100 (AniList, Jikan).
        default_priority=120,
        options=(
            "client_id",
            "nsfw",
            "timeout_seconds",
            "retries",
            "deadline_seconds",
            "force_ipv4",
        ),
        discovery=frozenset(DiscoveryKind),
        has_recommendations=True,
    )

    def __init__(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(options)
        raw = self.options.get("client_id")
        key = raw if isinstance(raw, SecretStr) else SecretStr(str(raw or ""))
        secret = key.get_secret_value().strip()
        if not secret:
            raise ProviderConfigError(
                "MyAnimeList requires a client_id (providers.mal.client_id)", provider=self.name
            )
        # Keep the secret masked even if the options mapping is ever logged.
        self.options = {**self.options, "client_id": key}
        self._http = ProviderHttpClient(
            self.name,
            base_url=BASE_URL,
            # MAL publishes no limit; stay well below what the web UI sustains.
            rate_limiter=RateLimiter(3, 1.0),
            cache=TTLCache(ttl=CACHE_TTL),
            headers={"X-MAL-CLIENT-ID": secret},
            secrets=(secret,),
            auth_error="MyAnimeList rejected the Client ID; check providers.mal.client_id",
            transport=transport,
            timeout=_number(self.options.get("timeout_seconds"), 15.0, 1.0, 120.0),
            retries=int(_number(self.options.get("retries"), 2, 0, 6)),
            deadline=_number(self.options.get("deadline_seconds"), 25.0, 5.0, 300.0),
            force_ipv4=bool(self.options.get("force_ipv4", False)),
        )

    @property
    def _nsfw(self) -> bool:
        return bool(self.options.get("nsfw", False))

    # -- helpers ---------------------------------------------------------------------

    @staticmethod
    def _check_id(external_id: str) -> str:
        if not external_id.isascii() or not external_id.isdigit():
            raise NotFound(f"invalid MAL id {external_id!r}", provider="mal")
        return external_id

    def _list(self, payload: Any) -> list[Any]:
        if not isinstance(payload, Mapping) or not isinstance(payload.get("data"), list):
            raise ProviderError("MyAnimeList response has no usable 'data'", provider=self.name)
        data: list[Any] = payload["data"]
        return data

    def _nodes(self, payload: Any, what: str) -> list[Mapping[str, Any]]:
        try:
            return [_as_mapping(item)["node"] for item in self._list(payload)]
        except KeyError as exc:
            raise ProviderError(
                f"unexpected MyAnimeList {what} response: {exc}", provider=self.name
            ) from exc

    # -- search ----------------------------------------------------------------------

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        text = query.strip()
        if len(text) < MIN_QUERY_LENGTH:
            return []  # MAL answers 400 to shorter queries; nothing sensible to match anyway
        params: dict[str, Any] = {
            "q": text,
            "limit": max(1, min(limit, MAX_SEARCH_LIMIT)),
            "fields": _SEARCH_FIELDS,
        }
        if self._nsfw:
            params["nsfw"] = "true"
        payload = await self._http.get_json(f"/{_slug(media_type)}", params=params)
        return self._results(self._nodes(payload, "search"), media_type, limit)

    def _results(
        self, nodes: list[Mapping[str, Any]], media_type: MediaType, limit: int
    ) -> list[SearchResult]:
        try:
            return _unique([self._search_result(n, media_type) for n in nodes])[:limit]
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                f"unexpected MyAnimeList response: {exc}", provider=self.name
            ) from exc

    def _search_result(self, node: Mapping[str, Any], media_type: MediaType) -> SearchResult:
        alt = _as_mapping(node.get("alternative_titles"))
        mal_id = str(node["id"])
        return SearchResult(
            provider=self.name,
            external_id=mal_id,
            media_type=media_type,
            title=node["title"],
            titles=alternate_titles(
                romaji=node["title"], english=alt.get("en"), native=alt.get("ja")
            ),
            format=_map_format(media_type, node.get("media_type")),
            year=_year(node.get("start_date")),
            cover_url=_cover(node),
            description=clean_synopsis(node.get("synopsis")),
            url=f"{SITE_URL}/{_slug(media_type)}/{mal_id}",
            cross_references={"mal": mal_id},
        )

    # -- discovery -------------------------------------------------------------------

    def can_discover(self, kind: DiscoveryKind, media_type: MediaType) -> bool:
        # Only anime has seasons; MAL ranks manga by popularity only (no "publishing" chart).
        if kind is DiscoveryKind.SEASONAL:
            return media_type is MediaType.ANIME and self.supports(media_type)
        return (kind, media_type) in _RANKING_TYPE and self.supports(media_type)

    async def discover(
        self,
        kind: DiscoveryKind,
        media_type: MediaType,
        *,
        season: Season | None = None,
        year: int | None = None,
        limit: int = 20,
    ) -> list[SearchResult]:
        if not self.can_discover(kind, media_type):
            self.require_support(media_type)
            raise UnsupportedOperation(
                f"MyAnimeList has no {kind.value} list for {media_type.value}",
                provider=self.name,
            )
        params: dict[str, Any] = {
            "limit": max(1, min(limit, MAX_LIST_LIMIT)),
            "fields": _SEARCH_FIELDS,
        }
        if self._nsfw:
            params["nsfw"] = "true"
        if kind is DiscoveryKind.SEASONAL:
            # Like Jikan's "now": without an explicit season and year, the running season.
            if season is None or year is None:
                today = datetime.now(UTC).date()
                season, year = season_of(today), today.year
            url = f"/anime/season/{year}/{season.value}"
            params["sort"] = "anime_num_list_users"
        else:
            url = f"/{_slug(media_type)}/ranking"
            params["ranking_type"] = _RANKING_TYPE[(kind, media_type)]
        payload = await self._http.request_json(
            "GET", url, params=params, cache_ttl=DISCOVERY_CACHE_TTL
        )
        return self._results(self._nodes(payload, "discovery"), media_type, limit)

    async def recommendations(
        self, external_id: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        mal_id = self._check_id(external_id)
        payload = await self._http.request_json(
            "GET",
            f"/{_slug(media_type)}/{mal_id}",
            params={"fields": "recommendations"},
            cache_ttl=DISCOVERY_CACHE_TTL,
        )
        items = _as_mapping(payload).get("recommendations")
        ranked = sorted(
            (i for i in items or [] if _as_mapping(i).get("node")),
            key=lambda i: (
                -(i["num_recommendations"] if isinstance(i.get("num_recommendations"), int) else 0)
            ),
        )
        return self._results([i["node"] for i in ranked], media_type, limit)

    # -- details ---------------------------------------------------------------------

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        mal_id = self._check_id(external_id)
        payload = await self._http.get_json(
            f"/{_slug(media_type)}/{mal_id}", params={"fields": _DETAIL_FIELDS[media_type]}
        )
        if not isinstance(payload, Mapping) or "id" not in payload:
            raise ProviderError("MyAnimeList response has no usable details", provider=self.name)
        try:
            return self._details(payload, mal_id, media_type)
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                f"unexpected MyAnimeList response: {exc}", provider=self.name
            ) from exc

    @staticmethod
    def _titles(item: Mapping[str, Any]) -> tuple[TitleDTO, ...]:
        main = str(item.get("title") or "").strip()
        alt = _as_mapping(item.get("alternative_titles"))
        titles: list[TitleDTO] = []
        seen: set[tuple[TitleKind, str]] = set()

        def add(kind: TitleKind, value: Any) -> None:
            text = value.strip() if isinstance(value, str) else ""
            if text and (kind, text) not in seen:
                seen.add((kind, text))
                titles.append(TitleDTO(kind=kind, title=text))

        add(TitleKind.ROMAJI, main)
        add(TitleKind.ENGLISH, alt.get("en"))
        add(TitleKind.NATIVE, alt.get("ja"))
        for synonym in alt.get("synonyms") or []:
            add(TitleKind.SYNONYM, synonym)
        return tuple(titles)

    @staticmethod
    def _credits(item: Mapping[str, Any], media_type: MediaType) -> tuple[CreditDTO, ...]:
        credits: list[CreditDTO] = []
        if media_type is MediaType.ANIME:
            for studio in item.get("studios") or []:
                if name := _as_mapping(studio).get("name"):
                    credits.append(
                        CreditDTO(
                            name=name,
                            kind=CreatorKind.COMPANY,
                            role=CreditRole.STUDIO,
                            is_main=True,
                        )
                    )
            return tuple(credits)
        for entry in item.get("authors") or []:
            node = _as_mapping(_as_mapping(entry).get("node"))
            name = " ".join(
                str(p).strip() for p in (node.get("first_name"), node.get("last_name")) if p
            ).strip()
            if name:
                credits.append(
                    CreditDTO(
                        name=name, kind=CreatorKind.PERSON, role=CreditRole.AUTHOR, is_main=True
                    )
                )
        for entry in item.get("serialization") or []:
            if name := _as_mapping(_as_mapping(entry).get("node")).get("name"):
                credits.append(
                    CreditDTO(
                        name=name,
                        kind=CreatorKind.COMPANY,
                        role=CreditRole.PUBLISHER,
                        is_main=True,
                    )
                )
        return tuple(credits)

    @staticmethod
    def _relations(item: Mapping[str, Any], media_type: MediaType) -> tuple[RelationDTO, ...]:
        relations: list[RelationDTO] = []
        for field, target_type in (
            ("related_anime", MediaType.ANIME),
            ("related_manga", MediaType.MANGA),
        ):
            for entry in item.get(field) or []:
                mapping = _as_mapping(entry)
                node = _as_mapping(mapping.get("node"))
                if node.get("id") is None:
                    continue
                key = str(mapping.get("relation_type") or "").strip().lower()
                if key == "adaptation":
                    is_anime = media_type is MediaType.ANIME
                    kind = RelationType.ADAPTATION if is_anime else RelationType.SOURCE
                else:
                    kind = _RELATION.get(key, RelationType.OTHER)
                relations.append(
                    RelationDTO(
                        external_id=str(node["id"]),
                        relation_type=kind,
                        media_type=target_type,
                        title=node.get("title"),
                    )
                )
        return tuple(relations)

    def _details(self, item: Mapping[str, Any], mal_id: str, media_type: MediaType) -> MediaDetails:
        is_anime = media_type is MediaType.ANIME
        titles = self._titles(item)
        genres = [str(g["name"]) for g in item.get("genres") or [] if _as_mapping(g).get("name")]
        is_adult = (
            str(item.get("rating") or "").lower() == "rx"
            or item.get("nsfw") == "black"
            or any(g.lower() == "hentai" for g in genres)
        )
        mean = item.get("mean")
        average = (
            round(float(mean) * 10, 1)
            if isinstance(mean, int | float) and not isinstance(mean, bool)
            else None
        )
        seconds = item.get("average_episode_duration") if is_anime else None
        minutes = round(seconds / 60) if isinstance(seconds, int) and seconds > 0 else None
        start_season = _as_mapping(item.get("start_season"))
        season = start_season.get("season")
        season_year = start_season.get("year")
        cover = _cover(item)
        return MediaDetails(
            provider=self.name,
            external_id=mal_id,
            media_type=media_type,
            title=titles[0].title if titles else "",
            format=_map_format(media_type, item.get("media_type")),
            release_status=_STATUS.get(str(item.get("status") or "").lower()),
            titles=titles,
            description=clean_synopsis(item.get("synopsis")),
            start_date=_parse_date(item.get("start_date")),
            end_date=_parse_date(item.get("end_date")),
            season=season.lower() if isinstance(season, str) and season else None,
            season_year=season_year if isinstance(season_year, int) else None,
            unit_count=_count(item.get("num_episodes" if is_anime else "num_chapters")),
            volume_count=None if is_anime else _count(item.get("num_volumes")),
            unit_duration_minutes=minutes,
            is_adult=is_adult,
            average_score=average,
            genres=tuple(dict.fromkeys(genres)),
            credits=self._credits(item, media_type),
            images=(ImageDTO(kind=ImageKind.COVER, url=cover),) if cover else (),
            relations=self._relations(item, media_type),
            url=f"{SITE_URL}/{_slug(media_type)}/{mal_id}",
        )

    async def aclose(self) -> None:
        await self._http.aclose()
