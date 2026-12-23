"""AniList provider (anime + manga) over the public GraphQL API.

AniList documents a limit of 90 requests per minute; the shared rate limiter enforces it
(override with the ``rate_limit_per_minute`` option). No API key is needed for reads.
See ``docs/providers/anilist.md`` for the field mapping.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any, ClassVar

import httpx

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
from lumtracker.providers.discovery import DiscoveryKind, Season, season_of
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
from lumtracker.providers.errors import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    UnsupportedOperation,
)
from lumtracker.providers.registry import register_provider

ENDPOINT = "https://graphql.anilist.co"
DEFAULT_RATE_LIMIT_PER_MINUTE = 90
_MAX_SCHEDULE_PAGES = 20

_SEARCH_QUERY = """
query ($q: String, $type: MediaType, $limit: Int) {
  Page(perPage: $limit) {
    media(search: $q, type: $type, sort: SEARCH_MATCH) {
      id
      type
      format
      countryOfOrigin
      title { romaji english native }
      startDate { year }
      coverImage { large }
      siteUrl
    }
  }
}
"""

_CARD_FIELDS = """
      id
      idMal
      type
      format
      countryOfOrigin
      title { romaji english native }
      startDate { year }
      coverImage { large }
      siteUrl
"""

_DISCOVER_QUERY = (
    """
query ($type: MediaType, $season: MediaSeason, $year: Int, $sort: [MediaSort], $limit: Int) {
  Page(perPage: $limit) {
    media(type: $type, season: $season, seasonYear: $year, sort: $sort, isAdult: false) {"""
    + _CARD_FIELDS
    + """    }
  }
}
"""
)

_RECOMMENDATIONS_QUERY = (
    """
query ($id: Int, $type: MediaType, $limit: Int) {
  Media(id: $id, type: $type) {
    recommendations(sort: RATING_DESC, perPage: $limit) {
      nodes {
        rating
        mediaRecommendation {"""
    + _CARD_FIELDS
    + """        }
      }
    }
  }
}
"""
)

#: ``discover`` kind -> AniList ``MediaSort``.
_DISCOVERY_SORT = {
    DiscoveryKind.SEASONAL: "POPULARITY_DESC",
    DiscoveryKind.TRENDING: "TRENDING_DESC",
    DiscoveryKind.POPULAR: "POPULARITY_DESC",
}

_DETAILS_QUERY = """
query ($id: Int, $type: MediaType) {
  Media(id: $id, type: $type) {
    id
    idMal
    type
    format
    status
    countryOfOrigin
    isAdult
    title { romaji english native }
    synonyms
    description(asHtml: true)
    startDate { year month day }
    endDate { year month day }
    season
    seasonYear
    episodes
    chapters
    volumes
    duration
    averageScore
    genres
    tags { name category rank isMediaSpoiler isGeneralSpoiler isAdult }
    coverImage { extraLarge large }
    bannerImage
    siteUrl
    externalLinks { site url }
    studios { edges { isMain node { name isAnimationStudio } } }
    staff(perPage: 25) { edges { role node { name { full } } } }
    relations {
      edges { relationType node { id type title { romaji english native } } }
    }
  }
}
"""

_UNITS_QUERY = """
query ($id: Int, $type: MediaType, $page: Int) {
  Media(id: $id, type: $type) {
    episodes
    duration
    airingSchedule(page: $page, perPage: 50) {
      pageInfo { hasNextPage }
      nodes { episode airingAt }
    }
  }
}
"""

_LIST_QUERY = """
query ($user: String, $type: MediaType, $chunk: Int, $perChunk: Int) {
  MediaListCollection(userName: $user, type: $type, chunk: $chunk, perChunk: $perChunk) {
    hasNextChunk
    lists {
      isCustomList
      entries {
        status
        score(format: POINT_100)
        progress
        progressVolumes
        repeat
        notes
        startedAt { year month day }
        completedAt { year month day }
        media { id idMal type format title { romaji english native } }
      }
    }
  }
}
"""

#: A chunk holds up to 500 entries, so this bounds one user's list at 25 000 entries.
_MAX_LIST_CHUNKS = 50
_LIST_CHUNK_SIZE = 500

_STATUS = {
    "FINISHED": ReleaseStatus.FINISHED,
    "RELEASING": ReleaseStatus.RELEASING,
    "NOT_YET_RELEASED": ReleaseStatus.NOT_YET_RELEASED,
    "CANCELLED": ReleaseStatus.CANCELLED,
    "HIATUS": ReleaseStatus.HIATUS,
}

_FORMAT = {
    "TV": MediaFormat.TV,
    "TV_SHORT": MediaFormat.TV_SHORT,
    "MOVIE": MediaFormat.MOVIE,
    "SPECIAL": MediaFormat.SPECIAL,
    "OVA": MediaFormat.OVA,
    "ONA": MediaFormat.ONA,
    "MUSIC": MediaFormat.MUSIC,
    "MANGA": MediaFormat.MANGA,
    "NOVEL": MediaFormat.NOVEL,
    "ONE_SHOT": MediaFormat.ONE_SHOT,
}

_RELATION = {
    "ADAPTATION": RelationType.ADAPTATION,
    "SOURCE": RelationType.SOURCE,
    "PREQUEL": RelationType.PREQUEL,
    "SEQUEL": RelationType.SEQUEL,
    "PARENT": RelationType.PARENT_STORY,
    "SIDE_STORY": RelationType.SIDE_STORY,
    "SPIN_OFF": RelationType.SPIN_OFF,
    "ALTERNATIVE": RelationType.ALTERNATIVE,
    "SUMMARY": RelationType.SUMMARY,
    "CHARACTER": RelationType.CHARACTER,
}

_NATIVE_LANGUAGE = {"JP": "ja", "KR": "ko", "CN": "zh", "TW": "zh"}

_MEDIA_TYPE = {MediaType.ANIME: "ANIME", MediaType.MANGA: "MANGA"}
_FROM_GQL_TYPE = {"ANIME": MediaType.ANIME, "MANGA": MediaType.MANGA}

_BR = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")
_BLANKS = re.compile(r"\n{3,}")
_ART = re.compile(r"\bart\b", re.IGNORECASE)
_STORY = re.compile(r"\bstory\b|original creator", re.IGNORECASE)

_EXTERNAL_LINKS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("mangadex", re.compile(r"mangadex\.org/title/([0-9a-f-]{36})", re.IGNORECASE)),
    ("anidb", re.compile(r"anidb\.net/(?:anime/|perl-bin/animedb\.pl\?show=anime&aid=)(\d+)")),
    ("ann", re.compile(r"animenewsnetwork\.com/encyclopedia/(?:anime|manga)\.php\?id=(\d+)")),
)


def clean_description(raw: str | None) -> str | None:
    """Turn AniList's HTML description into plain text (``<br>`` becomes a newline)."""
    if not raw:
        return None
    text = _TAG.sub("", _BR.sub("\n", raw))
    text = html.unescape(text).replace("\r", "")
    text = _BLANKS.sub("\n\n", text).strip()
    return text or None


def _full_date(value: Mapping[str, Any] | None) -> date | None:
    """A date only when year, month and day are all known (AniList dates can be partial)."""
    if not value:
        return None
    year, month, day = value.get("year"), value.get("month"), value.get("day")
    if not (year and month and day):
        return None
    try:
        return date(year, month, day)
    except (TypeError, ValueError):
        return None


def _map_format(raw: str | None, country: str | None) -> MediaFormat | None:
    if raw is None:
        return None
    fmt = _FORMAT.get(raw, MediaFormat.OTHER)
    if fmt is MediaFormat.MANGA:
        if country == "KR":
            return MediaFormat.MANHWA
        if country == "CN":
            return MediaFormat.MANHUA
    return fmt


def _text_or_none(value: Any) -> str | None:
    return str(value) if value and str(value).strip() else None


def _best_title(titles: Mapping[str, Any] | None) -> str | None:
    for key in ("romaji", "english", "native"):
        value = (titles or {}).get(key)
        if value and str(value).strip():
            return str(value)
    return None


@register_provider
class AniListProvider(MetadataProvider):
    """Anime and manga metadata from AniList."""

    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MANGA}),
        has_units=True,
        has_schedule=True,
        options=("rate_limit_per_minute",),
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
        raw = self.options.get("rate_limit_per_minute", DEFAULT_RATE_LIMIT_PER_MINUTE)
        try:
            per_minute = int(raw)
        except (TypeError, ValueError):
            per_minute = 0
        if per_minute < 1:
            raise ProviderConfigError(
                f"rate_limit_per_minute must be a positive integer, got {raw!r}",
                provider=self.name,
            )
        self.rate_limit_per_minute = per_minute
        self._http = ProviderHttpClient(
            self.name,
            base_url=ENDPOINT,
            rate_limiter=RateLimiter(per_minute, 60),
            cache=TTLCache(ttl=600),
            transport=transport,
        )

    # -- plumbing ---------------------------------------------------------------------

    async def _query(
        self, query: str, variables: Mapping[str, Any], *, cache: bool = True
    ) -> dict[str, Any]:
        """Run a GraphQL query and return its ``data`` object."""
        body = await self._http.post_json(
            "", {"query": query, "variables": dict(variables)}, cache=cache
        )
        if not isinstance(body, dict):
            raise ProviderError("unexpected AniList response", provider=self.name)
        errors = body.get("errors")
        data = body.get("data")
        if errors and not data:
            statuses = [e.get("status") for e in errors if isinstance(e, dict)]
            if 404 in statuses:
                raise NotFound("AniList item not found", provider=self.name)
            first = errors[0] if isinstance(errors, list) and errors else None
            message = first.get("message") if isinstance(first, dict) else None
            raise ProviderError(f"AniList error: {message or 'unknown'}", provider=self.name)
        if not isinstance(data, dict):
            raise ProviderError("AniList response has no data", provider=self.name)
        return data

    def _media_id(self, external_id: str) -> int:
        try:
            return int(external_id)
        except (TypeError, ValueError):
            raise NotFound(f"invalid AniList id {external_id!r}", provider=self.name) from None

    async def _media(
        self, query: str, external_id: str, media_type: MediaType, **extra: Any
    ) -> dict[str, Any]:
        variables = {"id": self._media_id(external_id), "type": _MEDIA_TYPE[media_type], **extra}
        media = (await self._query(query, variables)).get("Media")
        if not isinstance(media, dict):
            raise NotFound(f"AniList has no {media_type.value} {external_id}", provider=self.name)
        return media

    # -- search -----------------------------------------------------------------------

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        if limit < 1:
            return []
        data = await self._query(
            _SEARCH_QUERY, {"q": query, "type": _MEDIA_TYPE[media_type], "limit": limit}
        )
        page = data.get("Page") or {}
        try:
            return self._cards(page.get("media") or [], media_type, limit)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise ProviderError("malformed AniList search response", provider=self.name) from exc

    def _cards(self, items: Any, media_type: MediaType, limit: int) -> list[SearchResult]:
        """Map AniList media cards to results, skipping untitled ones, at most ``limit``."""
        results: list[SearchResult] = []
        for item in items:
            if item is None:
                continue
            names = item.get("title") or {}
            title = _best_title(names)
            if title is None:
                continue
            results.append(
                SearchResult(
                    provider=self.name,
                    external_id=str(item["id"]),
                    media_type=media_type,
                    title=title,
                    titles=alternate_titles(
                        romaji=_text_or_none(names.get("romaji")),
                        english=_text_or_none(names.get("english")),
                        native=_text_or_none(names.get("native")),
                    ),
                    format=_map_format(item.get("format"), item.get("countryOfOrigin")),
                    year=(item.get("startDate") or {}).get("year"),
                    cover_url=(item.get("coverImage") or {}).get("large"),
                    url=item.get("siteUrl"),
                    cross_references={"mal": str(item["idMal"])} if item.get("idMal") else {},
                )
            )
            if len(results) >= limit:
                break
        return results

    # -- discovery --------------------------------------------------------------------

    def can_discover(self, kind: DiscoveryKind, media_type: MediaType) -> bool:
        # AniList seasons only exist for anime.
        if kind is DiscoveryKind.SEASONAL and media_type is not MediaType.ANIME:
            return False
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
                f"AniList has no {kind.value} list for {media_type.value}", provider=self.name
            )
        if limit < 1:
            return []
        variables: dict[str, Any] = {
            "type": _MEDIA_TYPE[media_type],
            "sort": [_DISCOVERY_SORT[kind]],
            "limit": limit,
        }
        if kind is DiscoveryKind.SEASONAL:
            today = datetime.now(UTC).date()
            variables["season"] = (season or season_of(today)).name
            variables["year"] = year or today.year
        data = await self._query(_DISCOVER_QUERY, variables)
        page = data.get("Page") or {}
        try:
            return self._cards(page.get("media") or [], media_type, limit)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise ProviderError("malformed AniList discovery response", provider=self.name) from exc

    async def recommendations(
        self, external_id: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        if limit < 1:
            return []
        media = await self._media(_RECOMMENDATIONS_QUERY, external_id, media_type, limit=limit)
        try:
            nodes = (media.get("recommendations") or {}).get("nodes") or []
            # Net-negative votes are "not similar"; works AniList dropped are null.
            cards = [
                n["mediaRecommendation"]
                for n in nodes
                if isinstance(n, dict)
                and n.get("mediaRecommendation")
                and (n.get("rating") or 0) >= 0
            ]
            return self._cards(cards, media_type, limit)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise ProviderError(
                "malformed AniList recommendations response", provider=self.name
            ) from exc

    # -- details ----------------------------------------------------------------------

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        media = await self._media(_DETAILS_QUERY, external_id, media_type)
        try:
            return self._to_details(media, media_type)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise ProviderError("malformed AniList media response", provider=self.name) from exc

    def _to_details(self, m: Mapping[str, Any], media_type: MediaType) -> MediaDetails:
        names = m.get("title") or {}
        title = _best_title(names)
        if title is None:
            raise ValueError("media without a title")
        country = m.get("countryOfOrigin")

        titles: list[TitleDTO] = []
        if names.get("romaji"):
            titles.append(
                TitleDTO(kind=TitleKind.ROMAJI, title=names["romaji"], language="ja-Latn")
            )
        if names.get("english"):
            titles.append(TitleDTO(kind=TitleKind.ENGLISH, title=names["english"], language="en"))
        if names.get("native"):
            titles.append(
                TitleDTO(
                    kind=TitleKind.NATIVE,
                    title=names["native"],
                    language=_NATIVE_LANGUAGE.get(country or ""),
                )
            )
        titles.extend(
            TitleDTO(kind=TitleKind.SYNONYM, title=s) for s in m.get("synonyms") or [] if s
        )

        is_anime = media_type is MediaType.ANIME
        cover = m.get("coverImage") or {}
        cover_url = cover.get("extraLarge") or cover.get("large")
        images = []
        if cover_url:
            images.append(ImageDTO(kind=ImageKind.COVER, url=cover_url))
        if m.get("bannerImage"):
            images.append(ImageDTO(kind=ImageKind.BANNER, url=m["bannerImage"]))

        season = m.get("season")
        return MediaDetails(
            provider=self.name,
            external_id=str(m["id"]),
            media_type=media_type,
            title=title,
            format=_map_format(m.get("format"), country),
            release_status=_STATUS.get(m.get("status") or ""),
            titles=tuple(titles),
            description=clean_description(m.get("description")),
            start_date=_full_date(m.get("startDate")),
            end_date=_full_date(m.get("endDate")),
            season=season.lower() if season else None,
            season_year=m.get("seasonYear"),
            unit_count=m.get("episodes") if is_anime else m.get("chapters"),
            volume_count=m.get("volumes"),
            unit_duration_minutes=m.get("duration") if is_anime else None,
            country_of_origin=country,
            is_adult=bool(m.get("isAdult")),
            average_score=m.get("averageScore"),
            genres=tuple(m.get("genres") or ()),
            tags=self._tags(m.get("tags")),
            credits=self._credits(m),
            images=tuple(images),
            relations=self._relations(m),
            cross_references=self._cross_references(m),
            url=m.get("siteUrl"),
        )

    @staticmethod
    def _tags(raw: list[Mapping[str, Any]] | None) -> tuple[TagDTO, ...]:
        return tuple(
            TagDTO(
                name=t["name"],
                category=t.get("category"),
                rank=t.get("rank"),
                is_adult=bool(t.get("isAdult")),
            )
            for t in raw or []
            if not (t.get("isMediaSpoiler") or t.get("isGeneralSpoiler"))
        )

    @staticmethod
    def _credits(m: Mapping[str, Any]) -> tuple[CreditDTO, ...]:
        credits: list[CreditDTO] = []
        seen: set[tuple[str, CreditRole]] = set()

        def add(name: str, kind: CreatorKind, role: CreditRole, is_main: bool) -> None:
            if (name, role) not in seen:
                seen.add((name, role))
                credits.append(CreditDTO(name=name, kind=kind, role=role, is_main=is_main))

        for edge in ((m.get("studios") or {}).get("edges")) or []:
            node = edge.get("node") or {}
            if not node.get("name"):
                continue
            role = CreditRole.STUDIO if node.get("isAnimationStudio") else CreditRole.PRODUCER
            add(node["name"], CreatorKind.COMPANY, role, bool(edge.get("isMain")))
        for edge in ((m.get("staff") or {}).get("edges")) or []:
            name = ((edge.get("node") or {}).get("name") or {}).get("full")
            role_text = edge.get("role") or ""
            if not name:
                continue
            if _STORY.search(role_text):
                add(name, CreatorKind.PERSON, CreditRole.AUTHOR, False)
            if _ART.search(role_text):
                add(name, CreatorKind.PERSON, CreditRole.ARTIST, False)
        return tuple(credits)

    @staticmethod
    def _relations(m: Mapping[str, Any]) -> tuple[RelationDTO, ...]:
        relations = []
        for edge in ((m.get("relations") or {}).get("edges")) or []:
            node = edge.get("node") or {}
            if node.get("id") is None:
                continue
            relations.append(
                RelationDTO(
                    external_id=str(node["id"]),
                    relation_type=_RELATION.get(edge.get("relationType") or "", RelationType.OTHER),
                    media_type=_FROM_GQL_TYPE.get(node.get("type") or ""),
                    title=_best_title(node.get("title")),
                )
            )
        return tuple(relations)

    @staticmethod
    def _cross_references(m: Mapping[str, Any]) -> dict[str, str]:
        refs: dict[str, str] = {}
        if m.get("idMal"):
            refs["mal"] = str(m["idMal"])
        for link in m.get("externalLinks") or []:
            url = link.get("url") or ""
            for key, pattern in _EXTERNAL_LINKS:
                match = pattern.search(url)
                if match and key not in refs:
                    refs[key] = match.group(1)
        return refs

    # -- units ------------------------------------------------------------------------

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        """Episodes for anime (airing schedule + undated fillers); ``[]`` for manga."""
        self.require_support(media_type)
        if media_type is not MediaType.ANIME:
            return []  # AniList has no chapter list
        scheduled: dict[int, datetime] = {}
        episodes: int | None = None
        duration: int | None = None
        try:
            for page in range(1, _MAX_SCHEDULE_PAGES + 1):
                media = await self._media(_UNITS_QUERY, external_id, media_type, page=page)
                episodes, duration = media.get("episodes"), media.get("duration")
                schedule = media.get("airingSchedule") or {}
                for node in schedule.get("nodes") or []:
                    number = int(node["episode"])
                    if number >= 1 and number not in scheduled:
                        scheduled[number] = datetime.fromtimestamp(int(node["airingAt"]), UTC)
                if not (schedule.get("pageInfo") or {}).get("hasNextPage"):
                    break
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError, OSError) as exc:
            raise ProviderError("malformed AniList schedule response", provider=self.name) from exc
        numbers = set(scheduled) | set(range(1, (episodes or 0) + 1))
        return [
            UnitInfo(
                kind=UnitKind.EPISODE,
                number=n,
                released_at=scheduled.get(n),
                duration_minutes=duration,
            )
            for n in sorted(numbers)
        ]

    # -- user lists -------------------------------------------------------------------

    async def fetch_media_list(self, username: str, media_type: MediaType) -> list[dict[str, Any]]:
        """A user's public list entries (scores normalised to 0-100 by AniList itself).

        Goes through the shared client, so rate limiting and retries apply. Custom lists are
        skipped and entries are de-duplicated by media id. Raises :class:`NotFound` for an
        unknown user.
        """
        self.require_support(media_type)
        entries: dict[int, dict[str, Any]] = {}
        for chunk in range(1, _MAX_LIST_CHUNKS + 1):
            variables = {
                "user": username,
                "type": _MEDIA_TYPE[media_type],
                "chunk": chunk,
                "perChunk": _LIST_CHUNK_SIZE,
            }
            try:
                data = await self._query(_LIST_QUERY, variables, cache=False)
            except NotFound:
                raise NotFound(f"AniList user {username!r} not found", provider=self.name) from None
            collection = data.get("MediaListCollection")
            if not isinstance(collection, dict):
                raise ProviderError("malformed AniList list response", provider=self.name)
            for lst in collection.get("lists") or []:
                if not isinstance(lst, dict) or lst.get("isCustomList"):
                    continue
                for entry in lst.get("entries") or []:
                    media = entry.get("media") if isinstance(entry, dict) else None
                    if isinstance(media, dict) and media.get("id") is not None:
                        entries.setdefault(int(media["id"]), entry)
            if not collection.get("hasNextChunk"):
                break
        return list(entries.values())

    async def aclose(self) -> None:
        await self._http.aclose()
