"""Discovery capability of the providers (seasonal/trending/popular lists, recommendations).

The sandbox cannot reach AniList, Jikan or TMDB, so every fixture under ``tests/fixtures`` used
here is written by hand to match the documented response shapes; none is a recording. Nothing
touches the network: requests are answered by an ``httpx.MockTransport``.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from lumtracker.models.enums import MediaFormat, MediaType
from lumtracker.providers import (
    DiscoveryKind,
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderError,
    ProviderUnavailable,
    SearchResult,
    Season,
    UnsupportedMediaType,
    UnsupportedOperation,
    season_of,
)
from lumtracker.providers.registry import check_discovery_support
from lumtracker.providers.sources.anilist import AniListProvider
from lumtracker.providers.sources.jikan import JikanProvider
from lumtracker.providers.sources.tmdb import TMDBProvider

FIXTURES = Path(__file__).parent / "fixtures"
V3_KEY = "0123456789abcdef0123456789abcdef"


def fx(provider: str, name: str) -> Any:
    return json.loads((FIXTURES / provider / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_: float) -> None:
        return None

    monkeypatch.setattr("lumtracker.providers.client.asyncio.sleep", instant)


# -- vocabulary and contract -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "season"),
    [
        (date(2026, 1, 1), Season.WINTER),
        (date(2026, 3, 31), Season.WINTER),
        (date(2026, 4, 1), Season.SPRING),
        (date(2026, 7, 15), Season.SUMMER),
        (date(2026, 12, 31), Season.FALL),
    ],
)
def test_season_of(day: date, season: Season) -> None:
    assert season_of(day) is season


class _Plain(MetadataProvider):
    name: ClassVar[str] = "plain"
    display_name: ClassVar[str] = "Plain"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME})
    )

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        return []

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        raise NotFound(external_id)


async def test_provider_without_discovery_raises_unsupported_operation() -> None:
    plain = _Plain()
    assert not plain.can_discover(DiscoveryKind.TRENDING, MediaType.ANIME)
    with pytest.raises(UnsupportedOperation, match="trending"):
        await plain.discover(DiscoveryKind.TRENDING, MediaType.ANIME)
    with pytest.raises(UnsupportedOperation, match="recommendations"):
        await plain.recommendations("1", MediaType.ANIME)


def test_consistency_check_accepts_plain_and_builtin_providers() -> None:
    for cls in (_Plain, AniListProvider, JikanProvider, TMDBProvider):
        check_discovery_support(cls)


def test_consistency_check_rejects_flag_without_implementation() -> None:
    class Liar(_Plain):
        name: ClassVar[str] = "liar"
        capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
            media_types=frozenset({MediaType.ANIME}), discovery=frozenset({DiscoveryKind.POPULAR})
        )

    class LiarRecs(_Plain):
        name: ClassVar[str] = "liarrecs"
        capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
            media_types=frozenset({MediaType.ANIME}), has_recommendations=True
        )

    with pytest.raises(ValueError, match="declares discover support"):
        check_discovery_support(Liar)
    with pytest.raises(ValueError, match="declares recommendations support"):
        check_discovery_support(LiarRecs)


def test_consistency_check_rejects_implementation_without_flag() -> None:
    class Silent(_Plain):
        name: ClassVar[str] = "silent"

        async def discover(self, *a: Any, **k: Any) -> list[SearchResult]:
            return []

        async def recommendations(self, *a: Any, **k: Any) -> list[SearchResult]:
            return []

    with pytest.raises(ValueError, match="implements discover but does not declare"):
        check_discovery_support(Silent)

    class SilentRecs(_Plain):
        name: ClassVar[str] = "silentrecs"

        async def recommendations(self, *a: Any, **k: Any) -> list[SearchResult]:
            return []

    with pytest.raises(ValueError, match="implements recommendations but does not declare"):
        check_discovery_support(SilentRecs)


# -- AniList ---------------------------------------------------------------------------------


def anilist(
    responder: Any = None,
) -> tuple[AniListProvider, list[dict[str, Any]]]:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if responder is not None:
            return responder(body)  # type: ignore[no-any-return]
        if "recommendations" in body["query"]:
            name = {154587: "recommendations_154587", 1: "recommendations_empty"}.get(
                body["variables"]["id"]
            )
            if name is None:
                return httpx.Response(404, json=fx("anilist", "not_found.json"))
            return httpx.Response(200, json=fx("anilist", f"{name}.json"))
        name = "discover_anime" if body["variables"]["type"] == "ANIME" else "discover_manga"
        return httpx.Response(200, json=fx("anilist", f"{name}.json"))

    return AniListProvider(transport=httpx.MockTransport(handler)), bodies


async def test_anilist_trending_maps_cards_and_skips_unusable() -> None:
    provider, bodies = anilist()
    hits = await provider.discover(DiscoveryKind.TRENDING, MediaType.ANIME)
    # the null entry and the untitled one are skipped
    assert [h.external_id for h in hits] == ["170068", "101922", "120000"]
    first = hits[0]
    assert first.provider == "anilist"
    assert first.title == "Sousou no Frieren 2nd Season"
    assert first.format is MediaFormat.TV
    assert first.year == 2026
    assert first.url == "https://anilist.co/anime/170068"
    assert first.cover_url and first.cover_url.endswith("bx170068.jpg")
    assert hits[2].format is MediaFormat.MOVIE and hits[2].cover_url is None
    variables = bodies[0]["variables"]
    assert variables["sort"] == ["TRENDING_DESC"]
    assert variables["type"] == "ANIME"
    assert "season" not in variables
    assert "isAdult: false" in bodies[0]["query"]


async def test_anilist_popular_sort_and_limit() -> None:
    provider, bodies = anilist()
    hits = await provider.discover(DiscoveryKind.POPULAR, MediaType.ANIME, limit=2)
    assert len(hits) == 2
    assert bodies[0]["variables"]["sort"] == ["POPULARITY_DESC"]
    assert bodies[0]["variables"]["limit"] == 2
    assert await provider.discover(DiscoveryKind.POPULAR, MediaType.ANIME, limit=0) == []


async def test_anilist_manga_trending_uses_manga_format_for_korean_origin() -> None:
    provider, bodies = anilist()
    hits = await provider.discover(DiscoveryKind.TRENDING, MediaType.MANGA)
    assert [h.media_type for h in hits] == [MediaType.MANGA]
    assert hits[0].format is MediaFormat.MANHWA
    assert bodies[0]["variables"]["type"] == "MANGA"


async def test_anilist_seasonal_explicit_and_default_season() -> None:
    provider, bodies = anilist()
    await provider.discover(DiscoveryKind.SEASONAL, MediaType.ANIME, season=Season.FALL, year=2025)
    assert bodies[0]["variables"]["season"] == "FALL"
    assert bodies[0]["variables"]["year"] == 2025
    assert bodies[0]["variables"]["sort"] == ["POPULARITY_DESC"]
    await provider.discover(DiscoveryKind.SEASONAL, MediaType.ANIME)
    now = datetime.now(UTC).date()
    assert bodies[1]["variables"]["season"] == season_of(now).name
    assert bodies[1]["variables"]["year"] == now.year


async def test_anilist_seasonal_manga_is_unsupported() -> None:
    provider, bodies = anilist()
    assert not provider.can_discover(DiscoveryKind.SEASONAL, MediaType.MANGA)
    with pytest.raises(UnsupportedOperation):
        await provider.discover(DiscoveryKind.SEASONAL, MediaType.MANGA)
    with pytest.raises(UnsupportedMediaType):
        await provider.discover(DiscoveryKind.TRENDING, MediaType.MOVIE)
    assert bodies == []


async def test_anilist_recommendations_drop_negative_and_null() -> None:
    provider, bodies = anilist()
    hits = await provider.recommendations("154587", MediaType.ANIME)
    assert [h.external_id for h in hits] == ["101922", "120000"]
    assert hits[0].title == "Kimetsu no Yaiba"
    assert bodies[0]["variables"] == {"id": 154587, "type": "ANIME", "limit": 20}
    assert len(await provider.recommendations("154587", MediaType.ANIME, limit=1)) == 1
    assert await provider.recommendations("154587", MediaType.ANIME, limit=0) == []


async def test_anilist_recommendations_empty_unknown_and_invalid() -> None:
    provider, _ = anilist()
    assert await provider.recommendations("1", MediaType.ANIME) == []
    with pytest.raises(NotFound):
        await provider.recommendations("999", MediaType.ANIME)
    with pytest.raises(NotFound):
        await provider.recommendations("abc", MediaType.ANIME)
    with pytest.raises(UnsupportedMediaType):
        await provider.recommendations("1", MediaType.SERIES)


async def test_anilist_malformed_discovery_and_server_error() -> None:
    provider, _ = anilist(
        lambda body: httpx.Response(
            200, json={"data": {"Page": {"media": [{"x": 1, "title": {"romaji": "A"}}]}}}
        )
    )
    with pytest.raises(ProviderError, match="malformed AniList discovery"):
        await provider.discover(DiscoveryKind.POPULAR, MediaType.ANIME)
    provider, _ = anilist(
        lambda body: httpx.Response(
            200,
            json={
                "data": {
                    "Media": {
                        "recommendations": {
                            "nodes": [
                                {"rating": 1, "mediaRecommendation": {"title": {"romaji": "A"}}}
                            ]
                        }
                    }
                }
            },
        )
    )
    with pytest.raises(ProviderError, match="malformed AniList recommendations"):
        await provider.recommendations("1", MediaType.ANIME)
    provider, _ = anilist(lambda body: httpx.Response(200, json={"data": {"Page": None}}))
    assert await provider.discover(DiscoveryKind.POPULAR, MediaType.ANIME) == []
    provider, _ = anilist(lambda body: httpx.Response(503))
    provider._http._retries = 0
    with pytest.raises(ProviderUnavailable):
        await provider.discover(DiscoveryKind.POPULAR, MediaType.ANIME)


# -- Jikan -----------------------------------------------------------------------------------


def jikan(**options: Any) -> tuple[JikanProvider, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path.removeprefix("/v4")
        if path in ("/seasons/now", "/seasons/2025/fall"):
            return httpx.Response(200, json=fx("jikan", "seasons_now.json"))
        if path == "/top/manga":
            return httpx.Response(200, json=fx("jikan", "top_manga.json"))
        if path == "/top/anime":
            return httpx.Response(200, json=fx("jikan", "seasons_now.json"))
        if path == "/anime/52991/recommendations":
            return httpx.Response(200, json=fx("jikan", "recommendations_52991.json"))
        if path == "/anime/1/recommendations":
            return httpx.Response(200, json=fx("jikan", "empty_data.json"))
        if path == "/anime/2/recommendations":
            return httpx.Response(200, json={"data": {"not": "a list"}})
        return httpx.Response(404, json=fx("jikan", "not_found.json"))

    return JikanProvider(options, transport=httpx.MockTransport(handler)), seen


async def test_jikan_seasonal_now_maps_and_deduplicates() -> None:
    provider, seen = jikan()
    hits = await provider.discover(DiscoveryKind.SEASONAL, MediaType.ANIME)
    assert [h.external_id for h in hits] == ["52991", "38000", "40001"]
    first = hits[0]
    assert first.title == "Sousou no Frieren"
    assert first.format is MediaFormat.TV
    assert first.year == 2023
    assert first.description == "The adventure is over."
    assert first.cover_url and first.cover_url.endswith("138006l.jpg")
    assert hits[2].format is MediaFormat.MOVIE and hits[2].year == 2025
    assert seen[0].url.path == "/v4/seasons/now"
    assert seen[0].url.params["sfw"] == "true"
    assert seen[0].url.params["limit"] == "20"


async def test_jikan_seasonal_explicit_season_and_sfw_off() -> None:
    provider, seen = jikan(sfw=False)
    await provider.discover(
        DiscoveryKind.SEASONAL, MediaType.ANIME, season=Season.FALL, year=2025, limit=99
    )
    assert seen[0].url.path == "/v4/seasons/2025/fall"
    assert "sfw" not in seen[0].url.params
    assert seen[0].url.params["limit"] == "25"  # Jikan's maximum


async def test_jikan_top_lists_use_filters() -> None:
    provider, seen = jikan()
    await provider.discover(DiscoveryKind.TRENDING, MediaType.ANIME)
    await provider.discover(DiscoveryKind.POPULAR, MediaType.ANIME)
    manga = await provider.discover(DiscoveryKind.TRENDING, MediaType.MANGA)
    await provider.discover(DiscoveryKind.POPULAR, MediaType.MANGA)
    assert [(r.url.path, r.url.params["filter"]) for r in seen] == [
        ("/v4/top/anime", "airing"),
        ("/v4/top/anime", "bypopularity"),
        ("/v4/top/manga", "publishing"),
        ("/v4/top/manga", "bypopularity"),
    ]
    assert [h.title for h in manga] == ["Berserk", "One Piece"]
    assert manga[0].format is MediaFormat.MANGA and manga[0].year == 1989


async def test_jikan_seasonal_manga_unsupported() -> None:
    provider, seen = jikan()
    assert not provider.can_discover(DiscoveryKind.SEASONAL, MediaType.MANGA)
    assert provider.can_discover(DiscoveryKind.POPULAR, MediaType.MANGA)
    with pytest.raises(UnsupportedOperation):
        await provider.discover(DiscoveryKind.SEASONAL, MediaType.MANGA)
    with pytest.raises(UnsupportedMediaType):
        await provider.discover(DiscoveryKind.POPULAR, MediaType.SERIES)
    assert seen == []


async def test_jikan_recommendations_sorted_by_votes() -> None:
    provider, seen = jikan()
    hits = await provider.recommendations("52991", MediaType.ANIME)
    # most votes first; the null entry is dropped and the repeated id kept once
    assert [(h.external_id, h.title) for h in hits] == [
        ("40001", "Example Movie"),
        ("38000", "Kimetsu no Yaiba"),
    ]
    assert hits[0].format is None and hits[0].year is None
    assert seen[0].url.path == "/v4/anime/52991/recommendations"
    assert len(await provider.recommendations("52991", MediaType.ANIME, limit=1)) == 1


async def test_jikan_recommendations_errors() -> None:
    provider, _ = jikan()
    assert await provider.recommendations("1", MediaType.ANIME) == []
    with pytest.raises(NotFound):
        await provider.recommendations("77", MediaType.ANIME)
    with pytest.raises(NotFound):
        await provider.recommendations("x", MediaType.ANIME)
    with pytest.raises(ProviderError, match="no usable 'data'"):
        await provider.recommendations("2", MediaType.ANIME)
    with pytest.raises(UnsupportedMediaType):
        await provider.recommendations("1", MediaType.MOVIE)


async def test_jikan_malformed_entries_become_provider_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "recommendations" in request.url.path:
            return httpx.Response(200, json={"data": [{"entry": {"mal_id": 1}, "votes": 1}]})
        return httpx.Response(200, json={"data": [{"mal_id": 1}]})

    provider = JikanProvider(transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError, match="discovery response"):
        await provider.discover(DiscoveryKind.POPULAR, MediaType.ANIME)
    with pytest.raises(ProviderError, match="recommendations response"):
        await provider.recommendations("5", MediaType.ANIME)


async def test_jikan_discovery_is_cached_for_an_hour() -> None:
    provider, seen = jikan()
    await provider.discover(DiscoveryKind.POPULAR, MediaType.MANGA)
    await provider.discover(DiscoveryKind.POPULAR, MediaType.MANGA)
    assert len(seen) == 1


# -- TMDB ------------------------------------------------------------------------------------


def tmdb() -> tuple[TMDBProvider, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path.removeprefix("/3/")
        docs = {
            "configuration": "configuration.json",
            "trending/movie/week": "trending_movie.json",
            "tv/popular": "popular_tv.json",
            "movie/603/recommendations": "recommendations_movie_603.json",
            "tv/95396/recommendations": "recommendations_tv_95396.json",
        }
        if path in docs:
            return httpx.Response(200, json=fx("tmdb", docs[path]))
        if path == "trending/tv/week":
            return httpx.Response(200, json={"results": "nope"})
        return httpx.Response(404, json=fx("tmdb", "not_found.json"))

    return TMDBProvider({"api_key": V3_KEY}, transport=httpx.MockTransport(handler)), seen


async def test_tmdb_trending_movies_mapping() -> None:
    provider, seen = tmdb()
    hits = await provider.discover(DiscoveryKind.TRENDING, MediaType.MOVIE)
    # the repeated id and the untitled result are dropped
    assert [h.external_id for h in hits] == ["603", "604"]
    first = hits[0]
    assert first.provider == "tmdb"
    assert first.media_type is MediaType.MOVIE
    assert first.format is MediaFormat.MOVIE
    assert first.year == 1999
    assert first.url == "https://www.themoviedb.org/movie/603"
    assert first.cover_url and first.cover_url.endswith("/f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg")
    assert first.description and hits[1].cover_url is None and hits[1].description is None
    assert "trending/movie/week" in [r.url.path.removeprefix("/3/") for r in seen]
    assert seen[-1].url.params["api_key"] == V3_KEY


async def test_tmdb_popular_series_and_limit() -> None:
    provider, _ = tmdb()
    hits = await provider.discover(DiscoveryKind.POPULAR, MediaType.SERIES, limit=1)
    assert [(h.external_id, h.title, h.format) for h in hits] == [
        ("95396", "Severance", MediaFormat.TV)
    ]
    assert hits[0].media_type is MediaType.SERIES


async def test_tmdb_recommendations_for_movie_and_series() -> None:
    provider, _ = tmdb()
    movies = await provider.recommendations("603", MediaType.MOVIE)
    assert [h.title for h in movies] == ["Return of the Jedi", "Star Wars: Episode I"]
    series = await provider.recommendations("95396", MediaType.SERIES)
    assert [(h.external_id, h.year) for h in series] == [("66732", 2016)]
    assert series[0].url == "https://www.themoviedb.org/tv/66732"


async def test_tmdb_errors_and_unsupported() -> None:
    provider, _ = tmdb()
    assert not provider.can_discover(DiscoveryKind.SEASONAL, MediaType.MOVIE)
    with pytest.raises(UnsupportedOperation, match="seasonal"):
        await provider.discover(DiscoveryKind.SEASONAL, MediaType.MOVIE)
    with pytest.raises(UnsupportedMediaType):
        await provider.discover(DiscoveryKind.TRENDING, MediaType.ANIME)
    with pytest.raises(UnsupportedMediaType):
        await provider.recommendations("603", MediaType.ANIME)
    with pytest.raises(NotFound):
        await provider.recommendations("999", MediaType.MOVIE)
    with pytest.raises(NotFound):
        await provider.recommendations("abc", MediaType.MOVIE)
    # a body whose ``results`` is not a list yields nothing rather than a crash
    assert await provider.discover(DiscoveryKind.TRENDING, MediaType.SERIES) == []
