"""The Movie Database (TMDB) provider for movies and series.

TMDB needs an API key (``providers.tmdb.api_key`` / ``LUMTRACKER_PROVIDERS__TMDB__API_KEY``).
Both credential styles are accepted: the classic v3 *API key* (32 hex characters, sent as the
``api_key`` query parameter) and the v4 *read access token* (a JWT, sent as a bearer header).
The key is wrapped in a :class:`~pydantic.SecretStr`, kept out of cache keys and scrubbed from
every log line and error message by the shared HTTP client.

Mapping onto the media-type-agnostic model:

* A **movie** is one :class:`~lumtracker.providers.dto.UnitInfo` of kind ``movie`` (number 1)
  carrying the release date and runtime; its ``unit_count`` is 1.
* A **series** has one ``episode`` unit per regular episode with ``season_number`` set to the
  TMDB season (>= 1) and ``number`` the episode number within it. Specials (TMDB season 0) are
  not tracked. ``unit_count`` is only reported once the run is over (``Ended``/``Canceled``),
  because for a running series the total is not known yet.
* TMDB ids are unique per type (movie 603 and tv 603 are different works); LumTracker's
  ``ExternalId`` already includes the media type. ``imdb`` and ``tvdb`` ids are returned as
  ``cross_references`` and so are stored as external ids for later Sonarr/Radarr/Jellyfin/Plex
  matching.
* A movie that ``belongs_to_collection`` gets ``sequel``/``prequel`` relations to its
  neighbours in ``GET /collection/{id}`` (ordered by release date, undated parts last), which
  is what groups movie sequels into a franchise. Series carry no relations.
"""

from __future__ import annotations

import logging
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
    TitleDTO,
    UnitInfo,
    alternate_titles,
)
from lumtracker.providers.errors import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    UnsupportedOperation,
)
from lumtracker.providers.registry import register_provider
from lumtracker.providers.watch import WatchAvailability, WatchProvider

logger = logging.getLogger(__name__)

BASE_URL = "https://api.themoviedb.org/3"
WEB_URL = "https://www.themoviedb.org"
DEFAULT_IMAGE_BASE = "https://image.tmdb.org/t/p/"
#: TMDB returns 20 hits per page; never page further than this for one search.
SEARCH_PAGE_SIZE = 20
MAX_SEARCH_PAGES = 5
#: TMDB allows at most 20 ``append_to_response`` entries per request.
MAX_APPEND = 20
MAX_CAST = 10
MAX_STUDIOS = 3
CACHE_TTL = 30 * 60.0
CONFIG_TTL = 24 * 3600.0
#: Collections change rarely (a new sequel is announced); cached through the shared client.
COLLECTION_TTL = 6 * 3600.0
#: Watch providers change slowly; one cached document serves every region.
WATCH_TTL = 12 * 3600.0
LOGO_SIZE = "w92"
WATCH_ATTRIBUTION = "Streaming data provided by JustWatch"
_WATCH_KINDS = ("flatrate", "rent", "buy", "free", "ads")

#: Heuristic: a v4 read access token is a JWT (three dot separated parts), a v3 key is hex.
_V4_PARTS = 3

_STATUS: dict[str, ReleaseStatus] = {
    "returning series": ReleaseStatus.RELEASING,
    "ended": ReleaseStatus.FINISHED,
    "canceled": ReleaseStatus.CANCELLED,
    "cancelled": ReleaseStatus.CANCELLED,
    "planned": ReleaseStatus.NOT_YET_RELEASED,
    "in production": ReleaseStatus.NOT_YET_RELEASED,
    "pilot": ReleaseStatus.NOT_YET_RELEASED,
    "rumored": ReleaseStatus.NOT_YET_RELEASED,
    "post production": ReleaseStatus.NOT_YET_RELEASED,
    "released": ReleaseStatus.FINISHED,
}

_MAPPING_ERRORS = (ValidationError, KeyError, TypeError, ValueError, AttributeError)


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _parse_date(value: Any) -> date | None:
    text = _text(value)
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _at_midnight(value: date | None) -> datetime | None:
    return datetime(value.year, value.month, value.day, tzinfo=UTC) if value else None


def _positive(value: Any) -> int | None:
    return (
        int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None
    )


def _map_status(value: Any) -> ReleaseStatus | None:
    return _STATUS.get(value.strip().lower()) if isinstance(value, str) else None


def _slug(media_type: MediaType) -> str:
    """TMDB's path segment: ``movie`` or ``tv``."""
    return "movie" if media_type is MediaType.MOVIE else "tv"


def looks_like_bearer_token(key: str) -> bool:
    """Whether ``key`` is a v4 read access token (JWT) rather than a v3 API key."""
    return key.count(".") == _V4_PARTS - 1


def _countries(item: Mapping[str, Any]) -> str | None:
    candidates: list[Any] = [
        *_as_list(item.get("origin_country")),
        *(_as_mapping(c).get("iso_3166_1") for c in _as_list(item.get("production_countries"))),
    ]
    for code in candidates:
        if isinstance(code, str) and len(code) == 2 and code.isalpha():
            return code.upper()
    return None


def collection_relations(collection: Mapping[str, Any], movie_id: int) -> tuple[RelationDTO, ...]:
    """Relations of ``movie_id`` to its neighbours in a ``/collection/{id}`` document.

    Parts are ordered by release date; parts without a (valid) date come last, ties and
    undated parts by TMDB id. The previous part is a ``prequel``, the next a ``sequel``.
    Relations name the TMDB *movie* id and carry ``media_type=movie`` so the aggregation looks
    them up in the movie namespace.
    """
    parts: dict[int, tuple[date | None, str | None]] = {}
    for raw in _as_list(collection.get("parts")):
        part = _as_mapping(raw)
        part_id = _positive(part.get("id"))
        if part_id is not None:
            parts.setdefault(
                part_id,
                (
                    _parse_date(part.get("release_date")),
                    _text(part.get("title")) or _text(part.get("original_title")),
                ),
            )
    ordered = sorted(parts, key=lambda i: (parts[i][0] is None, parts[i][0] or date.min, i))
    if movie_id not in parts:
        return ()
    index = ordered.index(movie_id)
    relations: list[RelationDTO] = []
    if index > 0:
        other = ordered[index - 1]
        relations.append(_part_relation(other, parts[other][1], RelationType.PREQUEL))
    if index + 1 < len(ordered):
        other = ordered[index + 1]
        relations.append(_part_relation(other, parts[other][1], RelationType.SEQUEL))
    return tuple(relations)


def _part_relation(part_id: int, title: str | None, kind: RelationType) -> RelationDTO:
    return RelationDTO(
        external_id=str(part_id), relation_type=kind, media_type=MediaType.MOVIE, title=title
    )


@register_provider
class TMDBProvider(MetadataProvider):
    """Movies and series from TheMovieDB (API v3)."""

    name: ClassVar[str] = "tmdb"
    display_name: ClassVar[str] = "TMDB"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MOVIE, MediaType.SERIES}),
        has_units=True,
        has_schedule=True,
        requires_api_key=True,
        options=("api_key", "language", "include_adult"),
        # No seasonal chart: TMDB has trending and popular lists only.
        discovery=frozenset({DiscoveryKind.TRENDING, DiscoveryKind.POPULAR}),
        has_recommendations=True,
        has_watch_providers=True,
    )

    def __init__(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(options)
        raw = self.options.get("api_key")
        key = raw if isinstance(raw, SecretStr) else SecretStr(str(raw or ""))
        secret = key.get_secret_value().strip()
        if not secret:
            raise ProviderConfigError(
                "TMDB requires an api_key (providers.tmdb.api_key)", provider=self.name
            )
        # Keep the secret masked even if the options mapping is ever logged.
        self.options = {**self.options, "api_key": key}
        headers: dict[str, str] = {}
        params: dict[str, str] = {}
        if looks_like_bearer_token(secret):
            headers["Authorization"] = f"Bearer {secret}"
        else:
            params["api_key"] = secret
        self._http = ProviderHttpClient(
            self.name,
            base_url=BASE_URL,
            rate_limiter=RateLimiter(30, 1.0),
            cache=TTLCache(ttl=CACHE_TTL),
            headers=headers,
            default_params=params,
            secrets=(secret,),
            auth_error="TMDB rejected the API key; check providers.tmdb.api_key",
            transport=transport,
        )

    @property
    def _language(self) -> str:
        return str(self.options.get("language") or "en-US")

    @property
    def _include_adult(self) -> bool:
        return bool(self.options.get("include_adult", False))

    # -- helpers ---------------------------------------------------------------------

    @staticmethod
    def _check_id(external_id: str) -> str:
        if not external_id.isascii() or not external_id.isdigit():
            raise NotFound(f"invalid TMDB id {external_id!r}", provider="tmdb")
        return external_id

    @staticmethod
    def _payload(payload: Any) -> Mapping[str, Any]:
        if not isinstance(payload, Mapping):
            raise ProviderError("TMDB response is not an object", provider="tmdb")
        return payload

    async def _image_config(self) -> tuple[str, Mapping[str, Any]]:
        """``(secure base url, images configuration)``; defaults if TMDB cannot be asked."""
        try:
            payload = await self._http.request_json("GET", "/configuration", cache_ttl=CONFIG_TTL)
        except ProviderError:
            return DEFAULT_IMAGE_BASE, {}
        images = _as_mapping(_as_mapping(payload).get("images"))
        base = _text(images.get("secure_base_url")) or DEFAULT_IMAGE_BASE
        return base if base.endswith("/") else base + "/", images

    @staticmethod
    def _size(images: Mapping[str, Any], key: str, wanted: str) -> str:
        sizes = [s for s in _as_list(images.get(key)) if isinstance(s, str)]
        if not sizes or wanted in sizes:
            return wanted
        widths = sorted((int(s[1:]), s) for s in sizes if s[0] == "w" and s[1:].isdigit())
        return widths[-1][1] if widths else "original"

    @staticmethod
    def _image(base: str, size: str, path: Any, kind: ImageKind) -> ImageDTO | None:
        text = _text(path)
        if text is None:
            return None
        width = int(size[1:]) if size[0] == "w" and size[1:].isdigit() else None
        return ImageDTO(kind=kind, url=f"{base}{size}{text}", width=width)

    # -- search ----------------------------------------------------------------------

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        base, images = await self._image_config()
        poster = self._size(images, "poster_sizes", "w342")
        items: list[Mapping[str, Any]] = []
        page, total_pages = 1, 1
        while len(items) < limit and page <= min(total_pages, MAX_SEARCH_PAGES):
            payload = self._payload(
                await self._http.get_json(
                    f"/search/{_slug(media_type)}",
                    params={
                        "query": query,
                        "page": page,
                        "language": self._language,
                        "include_adult": str(self._include_adult).lower(),
                    },
                )
            )
            found = [_as_mapping(i) for i in _as_list(payload.get("results"))]
            items.extend(found)
            total = payload.get("total_pages")
            total_pages = total if isinstance(total, int) else page
            if not found:
                break
            page += 1
        results: list[SearchResult] = []
        for item in items:
            hit = self._search_result(item, media_type, base, poster)
            if hit is not None:
                results.append(hit)
            if len(results) >= limit:
                break
        return results

    def _search_result(
        self, item: Mapping[str, Any], media_type: MediaType, base: str, poster: str
    ) -> SearchResult | None:
        is_movie = media_type is MediaType.MOVIE
        title = _text(item.get("title" if is_movie else "name")) or _text(
            item.get("original_title" if is_movie else "original_name")
        )
        raw_id = item.get("id")
        if title is None or not isinstance(raw_id, int):
            return None  # an unusable hit is skipped rather than failing the whole search
        released = _parse_date(item.get("release_date" if is_movie else "first_air_date"))
        cover = _text(item.get("poster_path"))
        return SearchResult(
            provider=self.name,
            external_id=str(raw_id),
            media_type=media_type,
            title=title,
            titles=self._alternate_titles(item, is_movie),
            format=MediaFormat.MOVIE if is_movie else MediaFormat.TV,
            year=released.year if released else None,
            cover_url=f"{base}{poster}{cover}" if cover else None,
            description=_text(item.get("overview")),
            url=f"{WEB_URL}/{_slug(media_type)}/{raw_id}",
        )

    @staticmethod
    def _alternate_titles(item: Mapping[str, Any], is_movie: bool) -> tuple[TitleDTO, ...]:
        """The translated title (in the configured ``language``) and the original one.

        Like the details mapping: the translated ``title``/``name`` is the english title and a
        differing ``original_title``/``original_name`` is the native one.
        """
        translated = _text(item.get("title" if is_movie else "name"))
        original = _text(item.get("original_title" if is_movie else "original_name"))
        return alternate_titles(
            english=translated, native=original if original != translated else None
        )

    # -- discovery -------------------------------------------------------------------

    async def _listing(self, url: str, media_type: MediaType, limit: int) -> list[SearchResult]:
        """One page of a TMDB list endpoint (20 hits) mapped like search hits."""
        base, images = await self._image_config()
        poster = self._size(images, "poster_sizes", "w342")
        payload = self._payload(
            await self._http.get_json(url, params={"language": self._language, "page": 1})
        )
        results: list[SearchResult] = []
        for item in _as_list(payload.get("results")):
            hit = self._search_result(_as_mapping(item), media_type, base, poster)
            if hit is not None and not any(r.external_id == hit.external_id for r in results):
                results.append(hit)
            if len(results) >= limit:
                break
        return results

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
                f"TMDB has no {kind.value} list for {media_type.value}", provider=self.name
            )
        slug = _slug(media_type)
        url = f"/trending/{slug}/week" if kind is DiscoveryKind.TRENDING else f"/{slug}/popular"
        return await self._listing(url, media_type, limit)

    async def recommendations(
        self, external_id: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        tmdb_id = self._check_id(external_id)
        return await self._listing(
            f"/{_slug(media_type)}/{tmdb_id}/recommendations", media_type, limit
        )

    # -- watch providers -------------------------------------------------------------

    @staticmethod
    def _watch_entries(value: Any) -> tuple[WatchProvider, ...]:
        found: list[WatchProvider] = []
        for raw in _as_list(value):
            entry = _as_mapping(raw)
            provider_id, name = entry.get("provider_id"), _text(entry.get("provider_name"))
            if not isinstance(provider_id, int) or isinstance(provider_id, bool) or name is None:
                continue  # an unusable entry is skipped, not fatal
            if any(f.id == provider_id for f in found):
                continue
            logo = _text(entry.get("logo_path"))
            found.append(
                WatchProvider(
                    id=provider_id,
                    name=name,
                    logo_url=f"{DEFAULT_IMAGE_BASE}{LOGO_SIZE}{logo}" if logo else None,
                )
            )
        return tuple(found)

    async def watch_providers(
        self, external_id: str, media_type: MediaType, region: str
    ) -> WatchAvailability:
        """Streaming availability from ``/{movie,tv}/{id}/watch/providers`` (JustWatch data).

        The response lists every country; it is cached whole for 12 hours so asking for
        another region costs no request.
        """
        self.require_support(media_type)
        tmdb_id = self._check_id(external_id)
        code = region.strip().upper()
        payload = self._payload(
            await self._http.request_json(
                "GET", f"/{_slug(media_type)}/{tmdb_id}/watch/providers", cache_ttl=WATCH_TTL
            )
        )
        country = _as_mapping(_as_mapping(payload.get("results")).get(code))
        link = _text(country.get("link"))
        return WatchAvailability(
            region=code,
            link=link if link and link.startswith("https://") else None,
            attribution=WATCH_ATTRIBUTION,
            **{kind: self._watch_entries(country.get(kind)) for kind in _WATCH_KINDS},
        )

    # -- details ---------------------------------------------------------------------

    async def _fetch(self, tmdb_id: str, media_type: MediaType) -> Mapping[str, Any]:
        """The details document. ``get`` and ``get_units`` share it through the cache."""
        extra = "credits,external_ids,alternative_titles"
        return self._payload(
            await self._http.get_json(
                f"/{_slug(media_type)}/{tmdb_id}",
                params={"language": self._language, "append_to_response": extra},
            )
        )

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        tmdb_id = self._check_id(external_id)
        item = await self._fetch(tmdb_id, media_type)
        base, images = await self._image_config()
        try:
            if media_type is MediaType.MOVIE:
                relations = await self._collection_relations(item, tmdb_id)
                return self._movie(item, tmdb_id, base, images, relations)
            return self._series(item, tmdb_id, base, images)
        except _MAPPING_ERRORS as exc:
            raise ProviderError(f"unexpected TMDB response: {exc}", provider=self.name) from exc

    def _titles(
        self, item: Mapping[str, Any], main: str, media_type: MediaType
    ) -> tuple[TitleDTO, ...]:
        is_movie = media_type is MediaType.MOVIE
        language = _text(item.get("original_language"))
        titles: list[TitleDTO] = [
            TitleDTO(kind=TitleKind.ENGLISH, title=main, language=self._language.split("-")[0])
        ]
        original = _text(item.get("original_title" if is_movie else "original_name"))
        if original and original != main:
            titles.append(TitleDTO(kind=TitleKind.NATIVE, title=original, language=language))
        alternatives = _as_mapping(item.get("alternative_titles"))
        for entry in _as_list(alternatives.get("titles" if is_movie else "results")):
            alias = _text(_as_mapping(entry).get("title"))
            if alias and all(alias != t.title for t in titles):
                titles.append(TitleDTO(kind=TitleKind.SYNONYM, title=alias))
        return tuple(titles)

    @staticmethod
    def _credits(item: Mapping[str, Any]) -> tuple[CreditDTO, ...]:
        credits: list[CreditDTO] = []
        seen: set[tuple[str, CreditRole]] = set()

        def add(
            name: Any, role: CreditRole, *, kind: CreatorKind = CreatorKind.PERSON, main: bool
        ) -> None:
            text = _text(name)
            if text and (text, role) not in seen:
                seen.add((text, role))
                credits.append(CreditDTO(name=text, kind=kind, role=role, is_main=main))

        for person in _as_list(item.get("created_by")):
            add(_as_mapping(person).get("name"), CreditRole.CREATOR, main=True)
        crew = [_as_mapping(c) for c in _as_list(_as_mapping(item.get("credits")).get("crew"))]
        for member in crew:
            if member.get("job") == "Director":
                add(member.get("name"), CreditRole.DIRECTOR, main=True)
        for member in crew:
            if member.get("job") in ("Screenplay", "Writer", "Story"):
                add(member.get("name"), CreditRole.WRITER, main=False)
        cast = [_as_mapping(c) for c in _as_list(_as_mapping(item.get("credits")).get("cast"))]
        for index, member in enumerate(cast[:MAX_CAST]):
            add(member.get("name"), CreditRole.ACTOR, main=index < MAX_CAST // 2)
        for company in _as_list(item.get("production_companies"))[:MAX_STUDIOS]:
            add(
                _as_mapping(company).get("name"),
                CreditRole.STUDIO,
                kind=CreatorKind.COMPANY,
                main=False,
            )
        return tuple(credits)

    def _artwork(
        self, item: Mapping[str, Any], base: str, images: Mapping[str, Any]
    ) -> tuple[ImageDTO, ...]:
        poster = self._image(
            base,
            self._size(images, "poster_sizes", "w500"),
            item.get("poster_path"),
            ImageKind.POSTER,
        )
        backdrop = self._image(
            base,
            self._size(images, "backdrop_sizes", "w1280"),
            item.get("backdrop_path"),
            ImageKind.BACKDROP,
        )
        return tuple(i for i in (poster, backdrop) if i is not None)

    @staticmethod
    def _cross_references(item: Mapping[str, Any]) -> dict[str, str]:
        external = _as_mapping(item.get("external_ids"))
        refs: dict[str, str] = {}
        imdb = _text(item.get("imdb_id")) or _text(external.get("imdb_id"))
        if imdb:
            refs["imdb"] = imdb
        tvdb = _positive(external.get("tvdb_id"))
        if tvdb:
            refs["tvdb"] = str(tvdb)
        return refs

    @staticmethod
    def _score(item: Mapping[str, Any]) -> float | None:
        score = item.get("vote_average")
        votes = item.get("vote_count")
        if not isinstance(score, int | float) or isinstance(score, bool) or not score:
            return None
        if isinstance(votes, int) and votes <= 0:
            return None  # TMDB reports 0.0 for works nobody has rated yet
        return round(min(max(float(score) * 10, 0.0), 100.0), 1)

    async def _collection_relations(
        self, item: Mapping[str, Any], tmdb_id: str
    ) -> tuple[RelationDTO, ...]:
        """``sequel``/``prequel`` to the neighbours of this movie in its TMDB collection.

        Best effort: a collection that cannot be fetched costs the relations of this run (they
        are only ever added, never removed), not the whole movie.
        """
        collection_id = _positive(_as_mapping(item.get("belongs_to_collection")).get("id"))
        if collection_id is None:
            return ()
        try:
            payload = self._payload(
                await self._http.request_json(
                    "GET",
                    f"/collection/{collection_id}",
                    params={"language": self._language},
                    cache_ttl=COLLECTION_TTL,
                )
            )
        except ProviderConfigError:
            raise
        except ProviderError as exc:
            logger.warning("TMDB collection %s unavailable: %s", collection_id, exc)
            return ()
        return collection_relations(payload, int(tmdb_id))

    def _movie(
        self,
        item: Mapping[str, Any],
        tmdb_id: str,
        base: str,
        images: Mapping[str, Any],
        relations: tuple[RelationDTO, ...] = (),
    ) -> MediaDetails:
        title = _text(item.get("title")) or _text(item.get("original_title"))
        if title is None:
            raise ValueError("movie has no title")
        released = _parse_date(item.get("release_date"))
        return MediaDetails(
            provider=self.name,
            external_id=tmdb_id,
            media_type=MediaType.MOVIE,
            title=title,
            format=MediaFormat.MOVIE,
            release_status=_map_status(item.get("status")),
            titles=self._titles(item, title, MediaType.MOVIE),
            description=_text(item.get("overview")),
            start_date=released,
            unit_count=1,
            unit_duration_minutes=_positive(item.get("runtime")),
            country_of_origin=_countries(item),
            is_adult=bool(item.get("adult")),
            average_score=self._score(item),
            genres=self._genres(item),
            credits=self._credits(item),
            images=self._artwork(item, base, images),
            relations=relations,
            cross_references=self._cross_references(item),
            url=f"{WEB_URL}/movie/{tmdb_id}",
        )

    @staticmethod
    def _genres(item: Mapping[str, Any]) -> tuple[str, ...]:
        names = (_text(_as_mapping(g).get("name")) for g in _as_list(item.get("genres")))
        return tuple(dict.fromkeys(n for n in names if n))

    @staticmethod
    def _regular_seasons(item: Mapping[str, Any]) -> list[Mapping[str, Any]]:
        seasons = [_as_mapping(s) for s in _as_list(item.get("seasons"))]
        return [s for s in seasons if _positive(s.get("season_number"))]

    @staticmethod
    def _episode_runtime(item: Mapping[str, Any]) -> int | None:
        runs = [r for r in _as_list(item.get("episode_run_time")) if _positive(r)]
        if runs:
            return int(round(sum(runs) / len(runs)))
        return _positive(_as_mapping(item.get("last_episode_to_air")).get("runtime"))

    def _series(
        self, item: Mapping[str, Any], tmdb_id: str, base: str, images: Mapping[str, Any]
    ) -> MediaDetails:
        title = _text(item.get("name")) or _text(item.get("original_name"))
        if title is None:
            raise ValueError("series has no title")
        status = _map_status(item.get("status"))
        over = status in (ReleaseStatus.FINISHED, ReleaseStatus.CANCELLED)
        counted = sum(_positive(s.get("episode_count")) or 0 for s in self._regular_seasons(item))
        total = counted or _positive(item.get("number_of_episodes"))
        return MediaDetails(
            provider=self.name,
            external_id=tmdb_id,
            media_type=MediaType.SERIES,
            title=title,
            format=MediaFormat.TV,
            release_status=status,
            titles=self._titles(item, title, MediaType.SERIES),
            description=_text(item.get("overview")),
            start_date=_parse_date(item.get("first_air_date")),
            end_date=_parse_date(item.get("last_air_date")) if over else None,
            unit_count=total if over else None,
            unit_duration_minutes=self._episode_runtime(item),
            country_of_origin=_countries(item),
            is_adult=bool(item.get("adult")),
            average_score=self._score(item),
            genres=self._genres(item),
            credits=self._credits(item),
            images=self._artwork(item, base, images),
            cross_references=self._cross_references(item),
            url=f"{WEB_URL}/tv/{tmdb_id}",
        )

    # -- units -----------------------------------------------------------------------

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        self.require_support(media_type)
        tmdb_id = self._check_id(external_id)
        item = await self._fetch(tmdb_id, media_type)
        if media_type is MediaType.MOVIE:
            title = _text(item.get("title")) or _text(item.get("original_title"))
            return [
                UnitInfo(
                    kind=UnitKind.MOVIE,
                    number=1,
                    title=title,
                    released_at=_at_midnight(_parse_date(item.get("release_date"))),
                    duration_minutes=_positive(item.get("runtime")),
                )
            ]
        numbers = sorted(
            {_positive(s.get("season_number")) or 0 for s in self._regular_seasons(item)}
        )
        units: dict[tuple[int, int], UnitInfo] = {}
        for start in range(0, len(numbers), MAX_APPEND):
            chunk = numbers[start : start + MAX_APPEND]
            payload = self._payload(
                await self._http.get_json(
                    f"/tv/{tmdb_id}",
                    params={
                        "language": self._language,
                        "append_to_response": ",".join(f"season/{n}" for n in chunk),
                    },
                )
            )
            for season in chunk:
                season_doc = _as_mapping(payload.get(f"season/{season}"))
                for ep in _as_list(season_doc.get("episodes")):
                    episode = _as_mapping(ep)
                    number = _positive(episode.get("episode_number"))
                    if number is None:
                        continue
                    units.setdefault(
                        (season, number),
                        UnitInfo(
                            kind=UnitKind.EPISODE,
                            season_number=season,
                            number=number,
                            title=_text(episode.get("name")),
                            released_at=_at_midnight(_parse_date(episode.get("air_date"))),
                            duration_minutes=_positive(episode.get("runtime")),
                        ),
                    )
        return [units[key] for key in sorted(units)]

    async def aclose(self) -> None:
        await self._http.aclose()
