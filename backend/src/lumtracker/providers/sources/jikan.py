"""Jikan (unofficial MyAnimeList REST API v4) provider for anime and manga.

Jikan needs no key but enforces 3 requests/second *and* 60 requests/minute, so the two
limits are combined in :class:`CompositeRateLimiter`. Its own cache lives ~24h, so ours is long
too. The MAL id doubles as ``external_id`` and as the ``mal`` cross reference.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any, ClassVar

import httpx
from pydantic import ValidationError

from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.providers.base import MetadataProvider, ProviderCapabilities
from lumtracker.providers.client import ProviderHttpClient, RateLimiter, TTLCache
from lumtracker.providers.discovery import DiscoveryKind, Season
from lumtracker.providers.dto import (
    CreditDTO,
    ImageDTO,
    MediaDetails,
    RelationDTO,
    SearchResult,
    TagDTO,
    TitleDTO,
    UnitInfo,
    alternate_titles,
)
from lumtracker.providers.errors import NotFound, ProviderError, UnsupportedOperation
from lumtracker.providers.registry import register_provider

BASE_URL = "https://api.jikan.moe/v4"
#: Jikan rejects ``limit`` above 25.
MAX_SEARCH_LIMIT = 25
#: Guard against a server that always says ``has_next_page`` (100 episodes per page).
MAX_EPISODE_PAGES = 50
CACHE_TTL = 24 * 3600.0
#: Charts and rankings move daily; do not hold them as long as static details.
DISCOVERY_CACHE_TTL = 3600.0

#: ``top`` endpoint filter per list kind, per media type (``None``: the list does not exist).
_TOP_FILTER: dict[tuple[DiscoveryKind, MediaType], str] = {
    (DiscoveryKind.TRENDING, MediaType.ANIME): "airing",
    (DiscoveryKind.TRENDING, MediaType.MANGA): "publishing",
    (DiscoveryKind.POPULAR, MediaType.ANIME): "bypopularity",
    (DiscoveryKind.POPULAR, MediaType.MANGA): "bypopularity",
}

_STATUS: dict[str, ReleaseStatus] = {
    "finished airing": ReleaseStatus.FINISHED,
    "finished": ReleaseStatus.FINISHED,
    "currently airing": ReleaseStatus.RELEASING,
    "publishing": ReleaseStatus.RELEASING,
    "not yet aired": ReleaseStatus.NOT_YET_RELEASED,
    "not yet published": ReleaseStatus.NOT_YET_RELEASED,
    "on hiatus": ReleaseStatus.HIATUS,
    "discontinued": ReleaseStatus.CANCELLED,
}

_ANIME_FORMAT: dict[str, MediaFormat] = {
    "tv": MediaFormat.TV,
    "movie": MediaFormat.MOVIE,
    "ova": MediaFormat.OVA,
    "ona": MediaFormat.ONA,
    "special": MediaFormat.SPECIAL,
    "tv special": MediaFormat.SPECIAL,
    "music": MediaFormat.MUSIC,
}

_MANGA_FORMAT: dict[str, MediaFormat] = {
    "manga": MediaFormat.MANGA,
    "novel": MediaFormat.NOVEL,
    "light novel": MediaFormat.NOVEL,
    "one-shot": MediaFormat.ONE_SHOT,
    "manhwa": MediaFormat.MANHWA,
    "manhua": MediaFormat.MANHUA,
}

_RELATION: dict[str, RelationType] = {
    "sequel": RelationType.SEQUEL,
    "prequel": RelationType.PREQUEL,
    "side story": RelationType.SIDE_STORY,
    "parent story": RelationType.PARENT_STORY,
    "summary": RelationType.SUMMARY,
    "full story": RelationType.PARENT_STORY,
    "alternative version": RelationType.ALTERNATIVE,
    "alternative setting": RelationType.ALTERNATIVE,
    "spin-off": RelationType.SPIN_OFF,
    "character": RelationType.CHARACTER,
}

_TITLE_KIND: dict[str, TitleKind] = {
    "default": TitleKind.ROMAJI,
    "english": TitleKind.ENGLISH,
    "japanese": TitleKind.NATIVE,
    "synonym": TitleKind.SYNONYM,
}


def _alternate_titles(item: Mapping[str, Any]) -> tuple[TitleDTO, ...]:
    """english / romaji / native titles of a hit: ``titles[]`` first, the flat fields as backup."""
    found: dict[TitleKind, str] = {}
    for entry in item.get("titles") or []:
        mapping = _as_mapping(entry)
        kind = _TITLE_KIND.get(str(mapping.get("type") or "").lower())
        text = str(mapping.get("title") or "").strip()
        if kind in (TitleKind.ENGLISH, TitleKind.ROMAJI, TitleKind.NATIVE) and text:
            found.setdefault(kind, text)
    return alternate_titles(
        romaji=found.get(TitleKind.ROMAJI) or item.get("title"),
        english=found.get(TitleKind.ENGLISH) or item.get("title_english"),
        native=found.get(TitleKind.NATIVE) or item.get("title_japanese"),
    )


_DURATION = re.compile(r"(?:(\d+)\s*hr)?\s*(?:(\d+)\s*min)?", re.IGNORECASE)
_MAL_REWRITE = re.compile(r"\s*\[Written by MAL Rewrite\]\s*$", re.IGNORECASE)

_MAPPING_ERRORS = (ValidationError, KeyError, TypeError, ValueError, AttributeError)


class CompositeRateLimiter(RateLimiter):
    """Enforces several sliding-window limits at once (e.g. 3/second and 60/minute)."""

    def __init__(self, limiters: list[RateLimiter]) -> None:
        if not limiters:
            raise ValueError("at least one limiter is required")
        first = limiters[0]
        super().__init__(first.max_calls, first.period)
        self._limiters = list(limiters)

    async def acquire(self) -> None:
        """Wait until every underlying limiter allows a call."""
        for limiter in self._limiters:
            await limiter.acquire()


def parse_duration_minutes(text: str | None) -> int | None:
    """``"24 min per ep"`` -> 24, ``"1 hr 55 min"`` -> 115, ``"Unknown"`` -> ``None``."""
    if not text:
        return None
    match = _DURATION.search(text.strip())
    if match is None or not (match.group(1) or match.group(2)):
        return None
    return int(match.group(1) or 0) * 60 + int(match.group(2) or 0)


def normalise_person_name(name: str) -> str:
    """Jikan lists people as ``"Last, First"``; return ``"First Last"``."""
    if "," in name:
        last, _, first = name.partition(",")
        if first.strip():
            return f"{first.strip()} {last.strip()}"
        return last.strip()
    return name.strip()


def clean_synopsis(text: str | None) -> str | None:
    """Drop the trailing ``[Written by MAL Rewrite]`` marker; empty becomes ``None``."""
    if not text:
        return None
    return _MAL_REWRITE.sub("", text).strip() or None


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parse_date(value: Any) -> date | None:
    parsed = _parse_datetime(value)
    return parsed.date() if parsed else None


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _names(items: Any) -> list[str]:
    return [str(i["name"]) for i in items or [] if _as_mapping(i).get("name")]


def _slug(media_type: MediaType) -> str:
    return "anime" if media_type is MediaType.ANIME else "manga"


def _map_format(media_type: MediaType, value: Any) -> MediaFormat | None:
    if not isinstance(value, str) or not value:
        return None
    table = _ANIME_FORMAT if media_type is MediaType.ANIME else _MANGA_FORMAT
    return table.get(value.strip().lower(), MediaFormat.OTHER)


def _map_status(value: Any) -> ReleaseStatus | None:
    return _STATUS.get(value.strip().lower()) if isinstance(value, str) else None


def _cover(item: Mapping[str, Any]) -> str | None:
    jpg = _as_mapping(_as_mapping(item.get("images")).get("jpg"))
    return jpg.get("large_image_url") or jpg.get("image_url") or None


def _start_year(item: Mapping[str, Any], media_type: MediaType) -> int | None:
    if isinstance(item.get("year"), int):
        return int(item["year"])
    span = _as_mapping(item.get("aired" if media_type is MediaType.ANIME else "published"))
    year = _as_mapping(_as_mapping(span.get("prop")).get("from")).get("year")
    if isinstance(year, int):
        return year
    started = _parse_date(span.get("from"))
    return started.year if started else None


def _unique(results: list[SearchResult]) -> list[SearchResult]:
    """``results`` without repeated ids (seasonal listings repeat long-running shows)."""
    seen: set[str] = set()
    out = []
    for r in results:
        if r.external_id not in seen:
            seen.add(r.external_id)
            out.append(r)
    return out


def _number(value: Any, default: float, low: float, high: float) -> float:
    """``value`` as a number clamped to ``[low, high]``; ``default`` if unset or not numeric."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return default
    try:
        return min(max(float(value), low), high)
    except ValueError:
        return default


@register_provider
class JikanProvider(MetadataProvider):
    """MyAnimeList data through the Jikan v4 API."""

    name: ClassVar[str] = "jikan"
    display_name: ClassVar[str] = "Jikan (MyAnimeList)"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MANGA}),
        has_units=True,
        has_schedule=True,
        options=("sfw", "timeout_seconds", "retries", "deadline_seconds", "force_ipv4"),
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
        self._http = ProviderHttpClient(
            self.name,
            base_url=BASE_URL,
            rate_limiter=CompositeRateLimiter([RateLimiter(3, 1.0), RateLimiter(60, 60.0)]),
            cache=TTLCache(ttl=CACHE_TTL),
            transport=transport,
            # Jikan is a free proxy in front of MyAnimeList and is often slow (several seconds)
            # or answers 5xx/429 under load, so allow a generous attempt and a few retries.
            timeout=_number(self.options.get("timeout_seconds"), 20.0, 1.0, 120.0),
            retries=int(_number(self.options.get("retries"), 2, 0, 6)),
            deadline=_number(self.options.get("deadline_seconds"), 28.0, 5.0, 300.0),
            force_ipv4=bool(self.options.get("force_ipv4", False)),
        )

    @property
    def _sfw(self) -> bool:
        return bool(self.options.get("sfw", True))

    # -- helpers ---------------------------------------------------------------------

    @staticmethod
    def _check_id(external_id: str) -> str:
        if not external_id.isascii() or not external_id.isdigit():
            raise NotFound(f"invalid MAL id {external_id!r}", provider="jikan")
        return external_id

    def _payload(self, payload: Any, expected: type) -> Any:
        if not isinstance(payload, Mapping) or not isinstance(payload.get("data"), expected):
            raise ProviderError("Jikan response has no usable 'data'", provider=self.name)
        return payload["data"]

    # -- search ----------------------------------------------------------------------

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        params: dict[str, Any] = {"q": query, "limit": max(1, min(limit, MAX_SEARCH_LIMIT))}
        if self._sfw:
            params["sfw"] = "true"
        payload = await self._http.get_json(f"/{_slug(media_type)}", params=params)
        items = self._payload(payload, list)
        try:
            return [self._search_result(i, media_type) for i in items[:limit]]
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                f"unexpected Jikan search response: {exc}", provider=self.name
            ) from exc

    def _search_result(self, item: Mapping[str, Any], media_type: MediaType) -> SearchResult:
        return SearchResult(
            provider=self.name,
            external_id=str(item["mal_id"]),
            media_type=media_type,
            title=item.get("title") or item["title_english"],
            titles=_alternate_titles(item),
            format=_map_format(media_type, item.get("type")),
            year=_start_year(item, media_type),
            cover_url=_cover(item),
            description=clean_synopsis(item.get("synopsis")),
            url=item.get("url"),
            cross_references={"mal": str(item["mal_id"])},
        )

    # -- discovery -------------------------------------------------------------------

    def can_discover(self, kind: DiscoveryKind, media_type: MediaType) -> bool:
        # Only anime has seasons; manga has trending/popular (publishing / by popularity).
        if kind is DiscoveryKind.SEASONAL:
            return media_type is MediaType.ANIME
        return super().can_discover(kind, media_type)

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
                f"Jikan has no {kind.value} list for {media_type.value}", provider=self.name
            )
        params: dict[str, Any] = {"limit": max(1, min(limit, MAX_SEARCH_LIMIT))}
        if self._sfw:
            params["sfw"] = "true"
        if kind is DiscoveryKind.SEASONAL:
            # ``/seasons/now`` is the running season; an explicit one needs both parts.
            url = (
                f"/seasons/{year}/{season.value}"
                if season is not None and year is not None
                else "/seasons/now"
            )
        else:
            url = f"/top/{_slug(media_type)}"
            params["filter"] = _TOP_FILTER[(kind, media_type)]
        payload = await self._http.request_json(
            "GET", url, params=params, cache_ttl=DISCOVERY_CACHE_TTL
        )
        items = self._payload(payload, list)
        try:
            return _unique([self._search_result(i, media_type) for i in items])[:limit]
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                f"unexpected Jikan discovery response: {exc}", provider=self.name
            ) from exc

    async def recommendations(
        self, external_id: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        mal_id = self._check_id(external_id)
        payload = await self._http.request_json(
            "GET",
            f"/{_slug(media_type)}/{mal_id}/recommendations",
            cache_ttl=DISCOVERY_CACHE_TTL,
        )
        items = self._payload(payload, list)
        try:
            # Most-voted first; the entry carries only id, title, url and images.
            ranked = sorted(
                (i for i in items if _as_mapping(i).get("entry")),
                key=lambda i: -(i.get("votes") if isinstance(i.get("votes"), int) else 0),
            )
            return _unique([self._search_result(i["entry"], media_type) for i in ranked])[:limit]
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                f"unexpected Jikan recommendations response: {exc}", provider=self.name
            ) from exc

    # -- details ---------------------------------------------------------------------

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        mal_id = self._check_id(external_id)
        payload = await self._http.get_json(f"/{_slug(media_type)}/{mal_id}/full")
        item = self._payload(payload, Mapping)
        try:
            return self._details(item, mal_id, media_type)
        except _MAPPING_ERRORS as exc:
            raise ProviderError(f"unexpected Jikan response: {exc}", provider=self.name) from exc

    def _titles(self, item: Mapping[str, Any]) -> tuple[str, tuple[TitleDTO, ...]]:
        titles: list[TitleDTO] = []
        seen: set[tuple[TitleKind, str]] = set()
        for entry in item.get("titles") or []:
            text = str(_as_mapping(entry).get("title") or "").strip()
            raw_kind = str(_as_mapping(entry).get("type") or "").lower()
            kind = _TITLE_KIND.get(raw_kind, TitleKind.SYNONYM)
            if text and (kind, text) not in seen:
                seen.add((kind, text))
                titles.append(TitleDTO(kind=kind, title=text))
        main = str(item.get("title") or "").strip()
        if not main:
            main = next((t.title for t in titles), "")
        if main and (TitleKind.ROMAJI, main) not in seen:
            titles.insert(0, TitleDTO(kind=TitleKind.ROMAJI, title=main))
        return main, tuple(titles)

    def _credits(self, item: Mapping[str, Any], media_type: MediaType) -> tuple[CreditDTO, ...]:
        credits: list[CreditDTO] = []

        def add(entries: Any, kind: CreatorKind, role: CreditRole, *, person: bool) -> None:
            for name in _names(entries):
                shown = normalise_person_name(name) if person else name
                main = role is not CreditRole.PRODUCER
                credits.append(CreditDTO(name=shown, kind=kind, role=role, is_main=main))

        if media_type is MediaType.ANIME:
            add(item.get("studios"), CreatorKind.COMPANY, CreditRole.STUDIO, person=False)
            add(item.get("producers"), CreatorKind.COMPANY, CreditRole.PRODUCER, person=False)
        else:
            add(item.get("authors"), CreatorKind.PERSON, CreditRole.AUTHOR, person=True)
            add(item.get("serializations"), CreatorKind.COMPANY, CreditRole.PUBLISHER, person=False)
        return tuple(credits)

    def _relations(self, item: Mapping[str, Any], media_type: MediaType) -> tuple[RelationDTO, ...]:
        relations: list[RelationDTO] = []
        for group in item.get("relations") or []:
            raw = str(_as_mapping(group).get("relation") or "")
            key = raw.strip().lower()
            if key == "adaptation":
                is_anime = media_type is MediaType.ANIME
                kind = RelationType.ADAPTATION if is_anime else RelationType.SOURCE
            else:
                kind = _RELATION.get(key, RelationType.OTHER)
            for entry in _as_mapping(group).get("entry") or []:
                entry_map = _as_mapping(entry)
                if entry_map.get("mal_id") is None:
                    continue
                entry_type = str(entry_map.get("type") or "").lower()
                relations.append(
                    RelationDTO(
                        external_id=str(entry_map["mal_id"]),
                        relation_type=kind,
                        media_type={"anime": MediaType.ANIME, "manga": MediaType.MANGA}.get(
                            entry_type
                        ),
                        title=entry_map.get("name"),
                    )
                )
        return tuple(relations)

    def _details(self, item: Mapping[str, Any], mal_id: str, media_type: MediaType) -> MediaDetails:
        is_anime = media_type is MediaType.ANIME
        main, titles = self._titles(item)
        span = _as_mapping(item.get("aired" if is_anime else "published"))

        genres = [*_names(item.get("genres")), *_names(item.get("explicit_genres"))]
        tags = [TagDTO(name=name, category="theme") for name in _names(item.get("themes"))] + [
            TagDTO(name=name, category="demographic") for name in _names(item.get("demographics"))
        ]
        rating = str(item.get("rating") or "")
        is_adult = rating.startswith("Rx") or any(g.lower() == "hentai" for g in genres)

        score = item.get("score")
        average = round(float(score) * 10, 1) if isinstance(score, int | float) else None

        minutes = parse_duration_minutes(item.get("duration")) if is_anime else None
        cover = _cover(item)
        season = item.get("season")
        year = item.get("year")
        return MediaDetails(
            provider=self.name,
            external_id=mal_id,
            media_type=media_type,
            title=main,
            format=_map_format(media_type, item.get("type")),
            release_status=_map_status(item.get("status")),
            titles=titles,
            description=clean_synopsis(item.get("synopsis")),
            start_date=_parse_date(span.get("from")),
            end_date=_parse_date(span.get("to")),
            season=season.lower() if isinstance(season, str) and season else None,
            season_year=year if isinstance(year, int) else None,
            unit_count=item.get("episodes" if is_anime else "chapters"),
            volume_count=None if is_anime else item.get("volumes"),
            unit_duration_minutes=minutes,
            is_adult=is_adult,
            average_score=average,
            genres=tuple(dict.fromkeys(genres)),
            tags=tuple(tags),
            credits=self._credits(item, media_type),
            images=(ImageDTO(kind=ImageKind.COVER, url=cover),) if cover else (),
            relations=self._relations(item, media_type),
            cross_references={"mal": mal_id},
            url=item.get("url"),
        )

    # -- units -----------------------------------------------------------------------

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        self.require_support(media_type)
        if media_type is not MediaType.ANIME:
            return []  # Jikan has no chapter list
        mal_id = self._check_id(external_id)
        units: dict[int, UnitInfo] = {}
        for page in range(1, MAX_EPISODE_PAGES + 1):
            payload = await self._http.get_json(f"/anime/{mal_id}/episodes", params={"page": page})
            items = self._payload(payload, list)
            try:
                for ep in items:
                    number = int(ep["mal_id"])
                    units.setdefault(
                        number,
                        UnitInfo(
                            kind=UnitKind.EPISODE,
                            number=number,
                            title=ep.get("title") or None,
                            released_at=_parse_datetime(ep.get("aired")),
                        ),
                    )
            except _MAPPING_ERRORS as exc:
                raise ProviderError(
                    f"unexpected Jikan episodes response: {exc}", provider=self.name
                ) from exc
            pagination = _as_mapping(_as_mapping(payload).get("pagination"))
            if not pagination.get("has_next_page"):
                break
        return [units[n] for n in sorted(units)]

    async def aclose(self) -> None:
        await self._http.aclose()
