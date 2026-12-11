"""TMDB provider tests.

The sandbox cannot reach TMDB, so the fixtures under ``tests/fixtures/tmdb`` are written by
hand to match TMDB's documented v3 response shapes; they are not recordings. Nothing here
touches the network: requests are answered by an ``httpx.MockTransport``.
"""

from __future__ import annotations

import copy
import json
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from lumtracker.config import ProviderConfig
from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.providers import (
    MetadataProvider,
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderRegistry,
    ProviderUnavailable,
    RateLimited,
    UnsupportedMediaType,
)
from lumtracker.providers.registry import registered_provider_classes
from lumtracker.providers.sources.tmdb import TMDBProvider, looks_like_bearer_token
from provider_contract import ProviderContract, Sample

FIXTURES = Path(__file__).parent / "fixtures" / "tmdb"
V3_KEY = "0123456789abcdef0123456789abcdef"
V4_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJhdWQiOiJzZWNyZXQifQ.c2lnbmF0dXJlLXNlY3JldA"
SEVERANCE = "95396"
MATRIX = "603"
SPARSE = "999001"

Handler = Callable[[httpx.Request], httpx.Response]


def fx(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Api:
    """Routes requests to fixtures and records them; tests tweak ``docs`` for edge cases."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.docs: dict[str, Any] = {
            "configuration": fx("configuration.json"),
            f"movie/{MATRIX}": fx("movie_603.json"),
            f"movie/{SPARSE}": fx("movie_999001.json"),
            f"tv/{SEVERANCE}": fx("tv_95396.json"),
        }
        self.seasons = fx("tv_95396_seasons.json")
        self.status_for: dict[str, int] = {}

    def paths(self) -> list[str]:
        return [r.url.path.removeprefix("/3/") for r in self.requests]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/3/")
        q = request.url.params
        if path in self.status_for:
            status = self.status_for[path]
            if status == 401:
                return httpx.Response(401, json=fx("invalid_key.json"))
            return httpx.Response(status, json={"success": False})
        if path in ("search/movie", "search/tv"):
            if "zzzz" in q.get("query", ""):
                return httpx.Response(200, json=fx("search_empty.json"))
            if path == "search/tv":
                return httpx.Response(200, json=fx("search_tv_p1.json"))
            return httpx.Response(200, json=fx(f"search_movie_p{q.get('page', '1')}.json"))
        if path in self.docs:
            doc = copy.deepcopy(self.docs[path])
            appended = [a for a in q.get("append_to_response", "").split(",") if "season/" in a]
            if appended:
                return httpx.Response(
                    200, json={"id": doc["id"], **{a: self.seasons[a] for a in appended}}
                )
            return httpx.Response(200, json=doc)
        return httpx.Response(404, json=fx("not_found.json"))


@pytest.fixture
def api() -> Api:
    return Api()


def make(api: Handler, key: str = V3_KEY, **options: Any) -> TMDBProvider:
    provider = TMDBProvider({"api_key": key, **options}, transport=httpx.MockTransport(api))

    async def instant(_: float) -> None:
        return None

    provider._http._sleep = instant  # no real backoff waits
    return provider


class TestTMDBContract(ProviderContract):
    samples = [
        Sample(MediaType.MOVIE, "matrix", known_id=MATRIX, unknown_id="1"),
        Sample(MediaType.SERIES, "severance", known_id=SEVERANCE, unknown_id="1"),
    ]

    @pytest.fixture
    def provider(self, api: Api) -> MetadataProvider:
        return make(api)

    async def test_unit_numbers_are_unique_per_season(self, provider: MetadataProvider) -> None:
        units = await provider.get_units(SEVERANCE, MediaType.SERIES)
        keys = {(u.kind, u.season_number, u.number) for u in units}
        assert len(keys) == len(units) > 0


# -- registration, configuration and keys --------------------------------------------------


def test_registered_and_capabilities() -> None:
    assert registered_provider_classes()["tmdb"] is TMDBProvider
    caps = TMDBProvider.capabilities
    assert caps.media_types == {MediaType.MOVIE, MediaType.SERIES}
    assert caps.has_units and caps.has_schedule and caps.requires_api_key


def test_registry_disables_tmdb_without_a_key_and_says_why() -> None:
    registry = ProviderRegistry({}, {"tmdb": TMDBProvider})
    assert not registry.is_enabled("tmdb")
    (status,) = registry.status()
    assert status["enabled"] is False
    assert "api_key" in status["error"]
    assert "LUMTRACKER_PROVIDERS__TMDB__API_KEY" in status["error"]
    assert registry.enabled(MediaType.MOVIE) == []


def test_registry_builds_tmdb_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from lumtracker.config import Settings

    monkeypatch.setenv("LUMTRACKER_PROVIDERS__TMDB__API_KEY", V3_KEY)
    registry = ProviderRegistry(Settings().providers, {"tmdb": TMDBProvider})
    assert registry.is_enabled("tmdb")
    assert registry.enabled(MediaType.SERIES)[0].name == "tmdb"
    assert V3_KEY not in json.dumps(registry.status())


@pytest.mark.parametrize("options", [None, {}, {"api_key": ""}, {"api_key": "   "}])
def test_constructor_without_a_key_raises_config_error(options: dict[str, Any] | None) -> None:
    with pytest.raises(ProviderConfigError, match="api_key"):
        TMDBProvider(options)


def test_registry_option_values_never_listed() -> None:
    registry = ProviderRegistry(
        {"tmdb": ProviderConfig.model_validate({"api_key": V3_KEY})}, {"tmdb": TMDBProvider}
    )
    assert V3_KEY not in json.dumps(registry.status())


def test_secret_str_key_is_accepted_and_options_stay_masked() -> None:
    provider = TMDBProvider({"api_key": SecretStr(V3_KEY)})
    assert V3_KEY not in repr(provider.options)
    assert V3_KEY not in str(provider.options)


@pytest.mark.parametrize(
    ("key", "bearer"), [(V3_KEY, False), (V4_TOKEN, True), ("not.a-token", False)]
)
def test_key_style_detection(key: str, bearer: bool) -> None:
    assert looks_like_bearer_token(key) is bearer


async def test_v3_key_goes_in_the_query_string_only(api: Api) -> None:
    provider = make(api)
    await provider.search("matrix", MediaType.MOVIE)
    assert api.requests
    for request in api.requests:
        assert request.url.params["api_key"] == V3_KEY
        assert "authorization" not in request.headers


async def test_v4_token_is_sent_as_bearer_header(api: Api) -> None:
    provider = make(api, key=V4_TOKEN)
    await provider.search("matrix", MediaType.MOVIE)
    assert api.requests
    for request in api.requests:
        assert request.headers["authorization"] == f"Bearer {V4_TOKEN}"
        assert "api_key" not in request.url.params


async def test_language_and_adult_options_are_forwarded(api: Api) -> None:
    provider = make(api, language="de-DE", include_adult=True)
    await provider.search("matrix", MediaType.MOVIE)
    search = next(r for r in api.requests if r.url.path.endswith("/search/movie"))
    assert search.url.params["language"] == "de-DE"
    assert search.url.params["include_adult"] == "true"
    details = await provider.get(MATRIX, MediaType.MOVIE)
    assert details.titles[0].language == "de"


# -- errors and secrecy --------------------------------------------------------------------


async def test_invalid_key_is_a_clear_config_error_without_the_key(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    api.status_for["search/movie"] = 401
    api.status_for["configuration"] = 401
    provider = make(api)
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderConfigError) as info:
        await provider.search("matrix", MediaType.MOVIE)
    assert "rejected the API key" in str(info.value)
    assert info.value.provider == "tmdb"
    assert V3_KEY not in str(info.value)
    assert V3_KEY not in caplog.text
    assert len([r for r in api.requests if r.url.path.endswith("/search/movie")]) == 1  # no retry


async def test_rate_limit_is_reported_after_retries(api: Api) -> None:
    api.status_for["search/tv"] = 429
    provider = make(api)
    with pytest.raises(RateLimited):
        await provider.search("severance", MediaType.SERIES)
    assert len([r for r in api.requests if r.url.path.endswith("/search/tv")]) == 4


async def test_server_errors_are_unavailable(api: Api) -> None:
    api.status_for[f"movie/{MATRIX}"] = 503
    with pytest.raises(ProviderUnavailable):
        await make(api).get(MATRIX, MediaType.MOVIE)


async def test_network_failures_never_leak_the_key(caplog: pytest.LogCaptureFixture) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        # Some transports echo the full URL (and so the key) into their exception text.
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(f"timed out for {request.url}", request=request)

    for handler in (broken, slow):
        provider = make(handler)
        with caplog.at_level(logging.DEBUG), pytest.raises(ProviderUnavailable) as info:
            await provider.get(MATRIX, MediaType.MOVIE)
        assert V3_KEY not in str(info.value)
    assert caplog.records
    assert V3_KEY not in caplog.text


async def test_bad_json_and_non_object_payloads(api: Api) -> None:
    def text(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>nope</html>")

    with pytest.raises(ProviderError, match="invalid JSON"):
        await make(text).search("matrix", MediaType.MOVIE)

    def array(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[1, 2, 3])

    with pytest.raises(ProviderError, match="not an object"):
        await make(array).get(MATRIX, MediaType.MOVIE)
    with pytest.raises(ProviderError, match="not an object"):
        await make(array).search("matrix", MediaType.MOVIE)


@pytest.mark.parametrize("bad", ["abc", "12x", "", "-1", "١٢"])
async def test_non_numeric_ids_are_not_found(api: Api, bad: str) -> None:
    provider = make(api)
    with pytest.raises(NotFound):
        await provider.get(bad, MediaType.MOVIE)
    with pytest.raises(NotFound):
        await provider.get_units(bad, MediaType.SERIES)
    assert api.requests == []


async def test_unsupported_types_are_rejected(api: Api) -> None:
    provider = make(api)
    for media_type in (MediaType.ANIME, MediaType.MANGA):
        with pytest.raises(UnsupportedMediaType):
            await provider.get_units("1", media_type)


# -- search ---------------------------------------------------------------------------------


async def test_search_maps_movie_hits(api: Api) -> None:
    hits = await make(api).search("matrix", MediaType.MOVIE, limit=3)
    assert [h.external_id for h in hits] == ["603", "604", "605"]
    first = hits[0]
    assert (first.title, first.year, first.format) == ("The Matrix", 1999, MediaFormat.MOVIE)
    assert first.cover_url == "https://image.tmdb.org/t/p/w342/f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg"
    assert first.url == "https://www.themoviedb.org/movie/603"
    assert first.description and first.description.startswith("Set in the 22nd century")
    # missing/blank fields degrade to None
    sparse = hits[2]
    assert (sparse.year, sparse.cover_url, sparse.description) == (None, None, None)


async def test_search_maps_series_hits(api: Api) -> None:
    hits = await make(api).search("severance", MediaType.SERIES)
    assert [h.title for h in hits] == ["Breaking Bad", "Severance"]
    assert hits[1].year == 2022 and hits[1].format is MediaFormat.TV
    assert hits[1].url == "https://www.themoviedb.org/tv/95396"
    assert all(h.media_type is MediaType.SERIES for h in hits)


async def test_search_follows_pagination_until_the_limit(api: Api) -> None:
    hits = await make(api).search("matrix", MediaType.MOVIE, limit=10)
    pages = [r.url.params["page"] for r in api.requests if r.url.path.endswith("/search/movie")]
    assert pages == ["1", "2"]
    # the id-less hit on page two is skipped instead of failing the search
    assert [h.external_id for h in hits] == ["603", "604", "605", "624860"]


async def test_search_stops_paging_once_the_limit_is_reached(api: Api) -> None:
    hits = await make(api).search("matrix", MediaType.MOVIE, limit=2)
    assert [h.external_id for h in hits] == ["603", "604"]
    assert len([r for r in api.requests if r.url.path.endswith("/search/movie")]) == 1


async def test_search_ignores_a_runaway_page_count(api: Api) -> None:
    def endless(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/configuration"):
            return httpx.Response(404, json=fx("not_found.json"))
        page = int(request.url.params["page"])
        item = {"id": page, "title": f"Movie {page}"}
        return httpx.Response(200, json={"page": page, "total_pages": 9999, "results": [item]})

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return endless(request)

    hits = await make(handler).search("movie", MediaType.MOVIE, limit=50)
    assert len(hits) == 5  # MAX_SEARCH_PAGES


async def test_search_tolerates_garbage_results(api: Api) -> None:
    def garbage(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/configuration"):
            return httpx.Response(200, json=[])
        return httpx.Response(
            200,
            json={"results": ["x", {"id": 1}, {"id": 2, "original_title": "Fallback"}], "page": 1},
        )

    hits = await make(garbage).search("q", MediaType.MOVIE)
    assert [(h.external_id, h.title) for h in hits] == [("2", "Fallback")]
    assert hits[0].cover_url is None


async def test_search_with_stopped_pagination_on_empty_page(api: Api) -> None:
    def empty_after_first(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/configuration"):
            return httpx.Response(200, json=fx("configuration.json"))
        page = request.url.params["page"]
        results = [{"id": 1, "title": "One"}] if page == "1" else []
        return httpx.Response(200, json={"page": page, "total_pages": "many", "results": results})

    assert len(await make(empty_after_first).search("q", MediaType.MOVIE, limit=30)) == 1


async def test_image_config_is_cached_and_falls_back(api: Api) -> None:
    provider = make(api)
    await provider.search("matrix", MediaType.MOVIE, limit=1)
    await provider.search("severance", MediaType.SERIES)
    assert api.paths().count("configuration") == 1

    api.status_for["configuration"] = 404
    fallback = make(api)
    hits = await fallback.search("matrix", MediaType.MOVIE, limit=1)
    assert hits[0].cover_url == "https://image.tmdb.org/t/p/w342/f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg"


@pytest.mark.parametrize(
    ("config", "poster_size", "width"),
    [
        (
            {"secure_base_url": "https://img.example/p", "poster_sizes": ["w92", "w154"]},
            "w154",
            154,
        ),
        ({"poster_sizes": ["original"]}, "original", None),
        ({"poster_sizes": []}, "w500", 500),
        ({}, "w500", 500),
    ],
)
async def test_image_sizes_follow_the_configuration(
    api: Api, config: dict[str, Any], poster_size: str, width: int | None
) -> None:
    api.docs["configuration"] = {"images": config}
    details = await make(api).get(MATRIX, MediaType.MOVIE)
    poster = next(i for i in details.images if i.kind is ImageKind.POSTER)
    base = config.get("secure_base_url", "https://image.tmdb.org/t/p").rstrip("/")
    assert poster.url == f"{base}/{poster_size}/f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg"
    assert poster.width == width


# -- movie details --------------------------------------------------------------------------


async def test_movie_details(api: Api) -> None:
    d = await make(api).get(MATRIX, MediaType.MOVIE)
    assert (d.provider, d.external_id, d.media_type) == ("tmdb", "603", MediaType.MOVIE)
    assert d.title == "The Matrix"
    assert d.format is MediaFormat.MOVIE
    assert d.release_status is ReleaseStatus.FINISHED
    assert d.start_date == date(1999, 3, 30) and d.end_date is None
    assert d.unit_count == 1 and d.unit_duration_minutes == 136
    assert d.country_of_origin == "US" and d.is_adult is False
    assert d.average_score == 82.0
    assert d.genres == ("Action", "Science Fiction")
    assert d.cross_references == {"imdb": "tt0133093"}
    assert d.url == "https://www.themoviedb.org/movie/603"
    assert d.description and d.description.startswith("Set in the 22nd century")
    kinds = {i.kind: i for i in d.images}
    assert kinds[ImageKind.POSTER].url == (
        "https://image.tmdb.org/t/p/w500/f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg"
    )
    assert kinds[ImageKind.POSTER].width == 500
    assert kinds[ImageKind.BACKDROP].url.startswith("https://image.tmdb.org/t/p/w1280/")


async def test_movie_titles_and_credits(api: Api) -> None:
    d = await make(api).get(MATRIX, MediaType.MOVIE)
    assert [(t.kind, t.title) for t in d.titles] == [
        (TitleKind.ENGLISH, "The Matrix"),
        (TitleKind.SYNONYM, "Matrix"),
        (TitleKind.SYNONYM, "マトリックス"),
    ]
    by_role: dict[CreditRole, list[str]] = {}
    for c in d.credits:
        by_role.setdefault(c.role, []).append(c.name)
    assert by_role[CreditRole.DIRECTOR] == ["Lana Wachowski", "Lilly Wachowski"]
    assert by_role[CreditRole.WRITER] == ["Lana Wachowski", "Lilly Wachowski"]
    assert len(by_role[CreditRole.ACTOR]) == 10 and by_role[CreditRole.ACTOR][0] == "Keanu Reeves"
    assert by_role[CreditRole.STUDIO] == [
        "Village Roadshow Pictures",
        "Groucho II Film Partnership",
        "Silver Pictures",
    ]
    studios = [c for c in d.credits if c.role is CreditRole.STUDIO]
    assert all(c.kind is CreatorKind.COMPANY and not c.is_main for c in studios)
    actors = [c for c in d.credits if c.role is CreditRole.ACTOR]
    assert [c.is_main for c in actors] == [True] * 5 + [False] * 5


async def test_movie_with_a_different_original_title(api: Api) -> None:
    api.docs[f"movie/{MATRIX}"].update(original_title="Matrix (original)", original_language="fr")
    d = await make(api).get(MATRIX, MediaType.MOVIE)
    native = next(t for t in d.titles if t.kind is TitleKind.NATIVE)
    assert (native.title, native.language) == ("Matrix (original)", "fr")


async def test_sparse_movie_degrades_gracefully(api: Api) -> None:
    d = await make(api).get(SPARSE, MediaType.MOVIE)
    assert d.title == "Untitled Project"  # falls back to the original title
    assert d.release_status is None  # unknown status is not guessed
    assert d.start_date is None and d.unit_duration_minutes is None
    assert d.average_score is None  # 0.0 with zero votes means "unrated"
    assert d.description is None and d.country_of_origin is None
    assert d.images == () and d.genres == () and d.credits == () and d.cross_references == {}
    assert d.is_adult is True and d.unit_count == 1
    units = await make(api).get_units(SPARSE, MediaType.MOVIE)
    assert units[0].released_at is None and units[0].duration_minutes is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Released", ReleaseStatus.FINISHED),
        ("Post Production", ReleaseStatus.NOT_YET_RELEASED),
        ("In Production", ReleaseStatus.NOT_YET_RELEASED),
        ("Planned", ReleaseStatus.NOT_YET_RELEASED),
        ("Rumored", ReleaseStatus.NOT_YET_RELEASED),
        ("Canceled", ReleaseStatus.CANCELLED),
        ("", None),
        (None, None),
    ],
)
async def test_movie_status_mapping(
    api: Api, raw: str | None, expected: ReleaseStatus | None
) -> None:
    api.docs[f"movie/{MATRIX}"]["status"] = raw
    assert (await make(api).get(MATRIX, MediaType.MOVIE)).release_status is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Returning Series", ReleaseStatus.RELEASING),
        ("Ended", ReleaseStatus.FINISHED),
        ("Canceled", ReleaseStatus.CANCELLED),
        ("Planned", ReleaseStatus.NOT_YET_RELEASED),
        ("In Production", ReleaseStatus.NOT_YET_RELEASED),
        ("Pilot", ReleaseStatus.NOT_YET_RELEASED),
    ],
)
async def test_series_status_mapping(api: Api, raw: str, expected: ReleaseStatus) -> None:
    api.docs[f"tv/{SEVERANCE}"]["status"] = raw
    assert (await make(api).get(SEVERANCE, MediaType.SERIES)).release_status is expected


async def test_movie_with_unusable_payload_is_a_provider_error(api: Api) -> None:
    api.docs[f"movie/{MATRIX}"].update(title="", original_title=None)
    with pytest.raises(ProviderError, match="unexpected TMDB response"):
        await make(api).get(MATRIX, MediaType.MOVIE)
    api.docs[f"tv/{SEVERANCE}"].update(name=None, original_name=None)
    with pytest.raises(ProviderError, match="unexpected TMDB response"):
        await make(api).get(SEVERANCE, MediaType.SERIES)


# -- series details -------------------------------------------------------------------------


async def test_running_series_has_no_total_yet(api: Api) -> None:
    d = await make(api).get(SEVERANCE, MediaType.SERIES)
    assert (d.media_type, d.format) == (MediaType.SERIES, MediaFormat.TV)
    assert d.release_status is ReleaseStatus.RELEASING
    assert d.start_date == date(2022, 2, 17)
    assert d.end_date is None and d.unit_count is None  # still running
    assert d.unit_duration_minutes == 58  # from the last aired episode
    assert d.country_of_origin == "US" and d.average_score == 84.0
    assert d.cross_references == {"imdb": "tt11280740", "tvdb": "371980"}
    assert d.genres == ("Drama", "Mystery", "Sci-Fi & Fantasy")
    assert d.url == "https://www.themoviedb.org/tv/95396"
    creator = [c for c in d.credits if c.role is CreditRole.CREATOR]
    assert [(c.name, c.is_main) for c in creator] == [("Dan Erickson", True)]
    assert [t.title for t in d.titles] == ["Severance", "Severance - Die Trennung"]
    assert d.season is None and d.season_year is None


async def test_finished_series_reports_its_total_and_end(api: Api) -> None:
    api.docs[f"tv/{SEVERANCE}"].update(status="Ended", episode_run_time=[45, 55])
    d = await make(api).get(SEVERANCE, MediaType.SERIES)
    assert d.release_status is ReleaseStatus.FINISHED
    assert d.unit_count == 21  # regular seasons only, specials excluded
    assert d.end_date == date(2025, 3, 21)
    assert d.unit_duration_minutes == 50


async def test_series_total_falls_back_to_the_episode_counter(api: Api) -> None:
    doc = api.docs[f"tv/{SEVERANCE}"]
    doc.update(status="Canceled", seasons=[], number_of_episodes=7, last_episode_to_air=None)
    d = await make(api).get(SEVERANCE, MediaType.SERIES)
    assert d.unit_count == 7 and d.release_status is ReleaseStatus.CANCELLED
    assert d.unit_duration_minutes is None


async def test_series_without_tvdb_or_dates(api: Api) -> None:
    doc = api.docs[f"tv/{SEVERANCE}"]
    doc.update(first_air_date="", external_ids={"imdb_id": None, "tvdb_id": 0}, credits=None)
    doc.update(created_by=None, vote_count=0, genres=None, production_companies=None)
    d = await make(api).get(SEVERANCE, MediaType.SERIES)
    assert d.start_date is None and d.cross_references == {}
    assert d.credits == () and d.genres == () and d.average_score is None


# -- units ----------------------------------------------------------------------------------


async def test_movie_is_a_single_unit(api: Api) -> None:
    (unit,) = await make(api).get_units(MATRIX, MediaType.MOVIE)
    assert (unit.kind, unit.number, unit.season_number) == (UnitKind.MOVIE, 1, 0)
    assert unit.title == "The Matrix" and unit.duration_minutes == 136
    assert unit.released_at == datetime(1999, 3, 30, tzinfo=UTC)


async def test_series_units_are_episodes_grouped_by_season(api: Api) -> None:
    provider = make(api)
    await provider.get(SEVERANCE, MediaType.SERIES)
    units = await provider.get_units(SEVERANCE, MediaType.SERIES)
    assert len(units) == 21
    assert {u.kind for u in units} == {UnitKind.EPISODE}
    assert sorted({u.season_number for u in units}) == [1, 2, 3]  # specials (season 0) skipped
    assert [(u.season_number, u.number) for u in units][:3] == [(1, 1), (1, 2), (1, 3)]
    first = units[0]
    assert first.title == "Good News About Hell"
    assert first.released_at == datetime(2022, 2, 18, tzinfo=UTC)
    assert first.duration_minutes == 55
    season3 = [u for u in units if u.season_number == 3]
    assert season3[0].released_at == datetime(2027, 1, 15, tzinfo=UTC)  # announced, upcoming
    assert season3[1].released_at is None and season3[1].duration_minutes is None
    # get() and get_units() share one details request thanks to the cache
    assert api.paths().count(f"tv/{SEVERANCE}") == 2  # details + one appended-seasons call


async def test_many_seasons_are_fetched_in_chunks(api: Api) -> None:
    doc = api.docs[f"tv/{SEVERANCE}"]
    doc["seasons"] = [{"season_number": n, "episode_count": 1} for n in range(1, 26)]
    api.seasons = {
        f"season/{n}": {"episodes": [{"episode_number": 1, "name": f"S{n}E1"}]}
        for n in range(1, 26)
    }
    units = await make(api).get_units(SEVERANCE, MediaType.SERIES)
    appended = [
        r.url.params["append_to_response"]
        for r in api.requests
        if "season/" in r.url.params.get("append_to_response", "")
    ]
    assert [len(a.split(",")) for a in appended] == [20, 5]
    assert len(units) == 25 and units[-1].season_number == 25


async def test_series_units_skip_malformed_episodes(api: Api) -> None:
    api.seasons = {
        "season/1": {
            "episodes": [{"name": "no number"}, "junk", {"episode_number": 2, "air_date": "x"}]
        },
        "season/2": None,
        "season/3": {"episodes": [{"episode_number": 1}, {"episode_number": 1, "name": "dup"}]},
    }
    units = await make(api).get_units(SEVERANCE, MediaType.SERIES)
    assert [(u.season_number, u.number, u.title) for u in units] == [(1, 2, None), (3, 1, None)]
    assert units[0].released_at is None  # unparseable date


async def test_series_with_no_regular_seasons_has_no_units(api: Api) -> None:
    api.docs[f"tv/{SEVERANCE}"]["seasons"] = [{"season_number": 0, "episode_count": 2}, "junk"]
    assert await make(api).get_units(SEVERANCE, MediaType.SERIES) == []
    assert not [r for r in api.requests if "season/" in r.url.params.get("append_to_response", "")]


async def test_non_numeric_season_numbers_are_ignored(api: Api) -> None:
    api.docs[f"tv/{SEVERANCE}"]["seasons"] = [{"season_number": "one"}]
    assert await make(api).get_units(SEVERANCE, MediaType.SERIES) == []


async def test_unit_failure_modes(api: Api) -> None:
    api.seasons = {"season/1": {"episodes": [{"episode_number": 1, "runtime": "long"}]}}
    api.docs[f"tv/{SEVERANCE}"]["seasons"] = [{"season_number": 1}]
    units = await make(api).get_units(SEVERANCE, MediaType.SERIES)
    assert units[0].duration_minutes is None  # a non-numeric runtime is ignored
    api.status_for[f"tv/{SEVERANCE}"] = 500
    with pytest.raises(ProviderUnavailable):
        await make(api).get_units(SEVERANCE, MediaType.SERIES)


async def test_season_payload_that_is_not_an_object(api: Api) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if "season/" in request.url.params.get("append_to_response", ""):
            return httpx.Response(200, json=["not", "an", "object"])
        return httpx.Response(200, json=fx("tv_95396.json"))

    with pytest.raises(ProviderError, match="not an object"):
        await make(handler).get_units(SEVERANCE, MediaType.SERIES)
