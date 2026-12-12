"""MyAnimeList (official API v2) provider tests.

Fixtures under ``tests/fixtures/mal`` are hand-written from the documented v2 response shapes,
not recorded: the development sandbox cannot reach MyAnimeList. No test touches the network.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import date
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
    RelationType,
    ReleaseStatus,
    TitleKind,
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
from lumtracker.providers.discovery import DiscoveryKind, Season
from lumtracker.providers.errors import UnsupportedOperation
from lumtracker.providers.registry import registered_provider_classes
from lumtracker.providers.sources.mal import MALProvider
from provider_contract import ProviderContract, Sample

FIXTURES = Path(__file__).parent / "fixtures" / "mal"
CLIENT_ID = "0123456789abcdef0123456789abcdef"

Handler = Callable[[httpx.Request], httpx.Response]
seen: list[httpx.Request] = []


def fx(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fixture_handler(request: httpx.Request) -> httpx.Response:
    seen.append(request)
    path = request.url.path
    q = request.url.params.get("q", "")
    if path in ("/v2/anime", "/v2/manga") and q:
        if "zzzz" in q:
            return httpx.Response(200, json=fx("empty_search.json"))
        return httpx.Response(200, json=fx(f"{path.rsplit('/', 1)[1]}_search.json"))
    routes = {
        "/v2/anime/52991": "anime_52991.json",
        "/v2/manga/2": "manga_2.json",
        "/v2/manga/13": "manga_finished.json",
        "/v2/anime/77": "bare.json",
        "/v2/anime/ranking": "ranking_anime.json",
        "/v2/manga/ranking": "ranking_anime.json",
        "/v2/anime/season/2023/fall": "season.json",
    }
    if path in routes:
        if request.url.params.get("fields") == "recommendations":
            return httpx.Response(200, json=fx("recommendations.json"))
        return httpx.Response(200, json=fx(routes[path]))
    return httpx.Response(404, json=fx("not_found.json"))


def make(handler: Handler = fixture_handler, **options: Any) -> MALProvider:
    provider = MALProvider(
        {"client_id": CLIENT_ID, **options}, transport=httpx.MockTransport(handler)
    )

    async def instant(_: float) -> None:
        return None

    provider._http._sleep = instant  # no real backoff waits
    return provider


@pytest.fixture(autouse=True)
def _clear() -> None:
    seen.clear()


class TestMALContract(ProviderContract):
    samples = [
        Sample(MediaType.ANIME, "frieren", known_id="52991", unknown_id="1"),
        Sample(MediaType.MANGA, "berserk", known_id="2", unknown_id="1"),
    ]

    @pytest.fixture
    def provider(self) -> MetadataProvider:
        return make()


# -- registration, configuration and the Client ID ----------------------------------------


def test_registered_and_capabilities() -> None:
    assert registered_provider_classes()["mal"] is MALProvider
    caps = MALProvider.capabilities
    assert caps.media_types == {MediaType.ANIME, MediaType.MANGA}
    assert caps.requires_api_key and caps.credential_option == "client_id"
    assert caps.default_priority > 100


def test_registry_disables_mal_without_a_client_id_and_says_why() -> None:
    registry = ProviderRegistry({}, {"mal": MALProvider})
    assert not registry.is_enabled("mal")
    (status,) = registry.status()
    assert status["enabled"] is False and status["requires_api_key"] is True
    assert "a client_id" in status["error"]
    assert "LUMTRACKER_PROVIDERS__MAL__CLIENT_ID" in status["error"]
    assert registry.enabled(MediaType.ANIME) == []


def test_registry_builds_mal_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from lumtracker.config import Settings

    monkeypatch.setenv("LUMTRACKER_PROVIDERS__MAL__CLIENT_ID", CLIENT_ID)
    registry = ProviderRegistry(Settings().providers, {"mal": MALProvider})
    assert registry.is_enabled("mal")
    assert registry.enabled(MediaType.MANGA)[0].name == "mal"
    assert CLIENT_ID not in json.dumps(registry.status())


def test_default_priority_applies_unless_configured() -> None:
    assert ProviderRegistry({}, {"mal": MALProvider}).priority("mal") == 120
    configured = {"mal": ProviderConfig.model_validate({"priority": 5, "client_id": CLIENT_ID})}
    assert ProviderRegistry(configured, {"mal": MALProvider}).priority("mal") == 5


@pytest.mark.parametrize("options", [None, {}, {"client_id": ""}, {"client_id": "   "}])
def test_constructor_without_a_client_id_raises_config_error(
    options: dict[str, Any] | None,
) -> None:
    with pytest.raises(ProviderConfigError, match="client_id"):
        MALProvider(options)


def test_secret_str_is_accepted_and_options_stay_masked() -> None:
    provider = MALProvider({"client_id": SecretStr(CLIENT_ID)})
    assert CLIENT_ID not in repr(provider.options)


async def test_client_id_is_sent_as_header_only() -> None:
    provider = make()
    await provider.search("frieren", MediaType.ANIME)
    request = seen[0]
    assert request.headers["X-MAL-CLIENT-ID"] == CLIENT_ID
    assert CLIENT_ID not in str(request.url)
    await provider.aclose()


async def test_rejected_client_id_is_a_config_error_without_the_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = make(lambda r: httpx.Response(401, json={"error": "invalid_token"}))
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderConfigError) as info:
        await provider.search("frieren", MediaType.ANIME)
    assert "rejected the Client ID" in str(info.value) and info.value.provider == "mal"
    assert CLIENT_ID not in str(info.value) and CLIENT_ID not in caplog.text
    await provider.aclose()


async def test_network_failures_never_leak_the_client_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.headers['X-MAL-CLIENT-ID']}")

    provider = make(broken)
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderUnavailable) as info:
        await provider.get("52991", MediaType.ANIME)
    assert CLIENT_ID not in str(info.value) and CLIENT_ID not in caplog.text
    await provider.aclose()


def test_options_are_clamped() -> None:
    provider = MALProvider(
        {"client_id": CLIENT_ID, "timeout_seconds": 9999, "retries": "x", "deadline_seconds": 1}
    )
    assert provider._http._timeout == 120.0
    assert provider._http._retries == 2
    assert provider._http._deadline == 5.0


# -- search ----------------------------------------------------------------------------


async def test_search_maps_fields_and_params() -> None:
    provider = make()
    results = await provider.search("  frieren ", MediaType.ANIME, limit=500)
    first, second = results  # the repeated id is collapsed
    assert first.external_id == "52991" and first.title == "Sousou no Frieren"
    assert first.format is MediaFormat.TV and first.year == 2023
    assert first.cover_url and first.cover_url.endswith("l.jpg")
    assert first.url == "https://myanimelist.net/anime/52991"
    assert first.description == "The demon king has been defeated."
    titles = {t.kind: t.title for t in first.titles}
    assert titles[TitleKind.ENGLISH] == "Frieren: Beyond Journey's End"
    assert titles[TitleKind.ROMAJI] == "Sousou no Frieren"
    assert titles[TitleKind.NATIVE] == "葬送のフリーレン"
    assert (
        second.year == 2026 and second.format is None and (second.cover_url or "").endswith("2.jpg")
    )
    params = seen[0].url.params
    assert params["q"] == "frieren" and params["limit"] == "100"
    assert "id,title" in params["fields"] and "nsfw" not in params
    await provider.aclose()


async def test_manga_search_hits_manga_endpoint() -> None:
    (hit,) = await make().search("berserk", MediaType.MANGA)
    assert hit.format is MediaFormat.MANGA and (hit.url or "").endswith("/manga/2")
    assert seen[0].url.path == "/v2/manga"


async def test_nsfw_option_is_forwarded() -> None:
    await make(nsfw=True).search("frieren", MediaType.ANIME)
    assert seen[0].url.params["nsfw"] == "true"


async def test_short_queries_skip_the_request() -> None:
    assert await make().search(" a ", MediaType.ANIME) == []
    assert seen == []


@pytest.mark.parametrize("payload", [[], {"data": "x"}, {"nodata": 1}])
async def test_search_without_data_is_provider_error(payload: Any) -> None:
    provider = make(lambda r: httpx.Response(200, json=payload))
    with pytest.raises(ProviderError):
        await provider.search("frieren", MediaType.ANIME)


@pytest.mark.parametrize(
    "payload",
    [
        {"data": [{"x": 1}]},  # no node
        {"data": [{"node": {"id": 1}}]},  # no title
        {"data": [{"node": {"id": 1, "title": ""}}]},  # blank title
    ],
)
async def test_search_malformed_item_is_provider_error(payload: Any) -> None:
    provider = make(lambda r: httpx.Response(200, json=payload))
    with pytest.raises(ProviderError):
        await provider.search("frieren", MediaType.ANIME)


# -- details ---------------------------------------------------------------------------


async def test_anime_details() -> None:
    provider = make()
    d = await provider.get("52991", MediaType.ANIME)
    assert d.provider == "mal" and d.external_id == "52991" and d.title == "Sousou no Frieren"
    assert d.format is MediaFormat.TV and d.release_status is ReleaseStatus.FINISHED
    assert d.start_date == date(2023, 9, 29) and d.end_date == date(2024, 3, 22)
    assert d.season == "fall" and d.season_year == 2023
    assert d.unit_count == 28 and d.volume_count is None and d.unit_duration_minutes == 26
    assert d.average_score == 93.1 and not d.is_adult
    assert d.genres == ("Adventure", "Drama", "Fantasy")
    assert d.description == "The demon king has been defeated."
    assert d.cross_references == {}
    assert d.url == "https://myanimelist.net/anime/52991"
    assert [(t.kind, t.title) for t in d.titles] == [
        (TitleKind.ROMAJI, "Sousou no Frieren"),
        (TitleKind.ENGLISH, "Frieren: Beyond Journey's End"),
        (TitleKind.NATIVE, "葬送のフリーレン"),
        (TitleKind.SYNONYM, "Frieren at the Funeral"),
    ]
    assert [(c.name, c.kind, c.role) for c in d.credits] == [
        ("Madhouse", CreatorKind.COMPANY, CreditRole.STUDIO)
    ]
    assert d.images[0].kind is ImageKind.COVER and d.images[0].url.endswith("l.jpg")
    rel = {(r.external_id, r.relation_type, r.media_type) for r in d.relations}
    assert rel == {
        ("59978", RelationType.SEQUEL, MediaType.ANIME),
        ("60000", RelationType.ALTERNATIVE, MediaType.ANIME),
        ("60001", RelationType.OTHER, MediaType.ANIME),
        ("126287", RelationType.ADAPTATION, MediaType.MANGA),
    }
    fields = seen[0].url.params["fields"]
    for needed in ("alternative_titles", "num_episodes", "related_anime", "broadcast", "mean"):
        assert needed in fields
    await provider.aclose()


async def test_manga_details() -> None:
    d = await make().get("2", MediaType.MANGA)
    assert d.format is MediaFormat.MANGA and d.release_status is ReleaseStatus.RELEASING
    assert d.unit_count is None and d.volume_count is None  # MAL sends 0 while running
    assert d.is_adult  # nsfw=black, Hentai genre
    assert d.average_score == 94.7 and d.season is None
    assert [(c.name, c.kind, c.role) for c in d.credits] == [
        ("Kentarou Miura", CreatorKind.PERSON, CreditRole.AUTHOR),
        ("Studio Gaga", CreatorKind.PERSON, CreditRole.AUTHOR),
        ("Young Animal", CreatorKind.COMPANY, CreditRole.PUBLISHER),
    ]
    rel = {(r.external_id, r.relation_type, r.media_type) for r in d.relations}
    assert rel == {
        ("33", RelationType.SOURCE, MediaType.ANIME),
        ("3", RelationType.SIDE_STORY, MediaType.MANGA),
    }
    assert "num_chapters" in seen[0].url.params["fields"]


async def test_manga_counts_and_one_shot() -> None:
    d = await make().get("13", MediaType.MANGA)
    assert d.format is MediaFormat.ONE_SHOT and d.unit_count == 21 and d.volume_count == 3
    assert d.average_score == 0.0 and d.images == () and d.description is None


async def test_sparse_details_survive() -> None:
    d = await make().get("77", MediaType.ANIME)
    assert d.title == "Bare" and d.format is MediaFormat.OTHER
    assert d.release_status is None and d.start_date is None and d.average_score is None
    assert [t.kind for t in d.titles] == [TitleKind.ROMAJI]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("finished_airing", ReleaseStatus.FINISHED),
        ("currently_airing", ReleaseStatus.RELEASING),
        ("not_yet_aired", ReleaseStatus.NOT_YET_RELEASED),
        ("on_hiatus", ReleaseStatus.HIATUS),
        ("discontinued", ReleaseStatus.CANCELLED),
        ("not_yet_published", ReleaseStatus.NOT_YET_RELEASED),
        ("???", None),
    ],
)
async def test_status_mapping(raw: str, expected: ReleaseStatus | None) -> None:
    body = {"id": 5, "title": "X", "status": raw}
    d = await make(lambda r: httpx.Response(200, json=body)).get("5", MediaType.MANGA)
    assert d.release_status is expected


@pytest.mark.parametrize(
    ("media_type", "raw", "expected"),
    [
        (MediaType.ANIME, "movie", MediaFormat.MOVIE),
        (MediaType.ANIME, "ova", MediaFormat.OVA),
        (MediaType.ANIME, "ona", MediaFormat.ONA),
        (MediaType.ANIME, "special", MediaFormat.SPECIAL),
        (MediaType.ANIME, "tv_special", MediaFormat.SPECIAL),
        (MediaType.ANIME, "music", MediaFormat.MUSIC),
        (MediaType.ANIME, "cm", MediaFormat.OTHER),
        (MediaType.ANIME, "unknown", None),
        (MediaType.MANGA, "novel", MediaFormat.NOVEL),
        (MediaType.MANGA, "manhwa", MediaFormat.MANHWA),
        (MediaType.MANGA, "manhua", MediaFormat.MANHUA),
        (MediaType.MANGA, "doujinshi", MediaFormat.OTHER),
        (MediaType.MANGA, None, None),
    ],
)
async def test_format_mapping(media_type: MediaType, raw: str | None, expected: Any) -> None:
    body = {"id": 5, "title": "X", "media_type": raw}
    d = await make(lambda r: httpx.Response(200, json=body)).get("5", media_type)
    assert d.format is expected


async def test_impossible_dates_are_ignored() -> None:
    body = {"id": 5, "title": "X", "start_date": "2024-13-45", "end_date": "2024-05"}
    d = await make(lambda r: httpx.Response(200, json=body)).get("5", MediaType.ANIME)
    assert d.start_date is None and d.end_date is None


async def test_rx_rating_is_adult() -> None:
    body = {"id": 5, "title": "X", "rating": "rx"}
    d = await make(lambda r: httpx.Response(200, json=body)).get("5", MediaType.ANIME)
    assert d.is_adult


@pytest.mark.parametrize("body", [[], {"title": "no id"}, {"id": 5, "title": ""}, {"id": 5}])
async def test_bad_details_payloads(body: Any) -> None:
    with pytest.raises(ProviderError):
        await make(lambda r: httpx.Response(200, json=body)).get("5", MediaType.ANIME)


async def test_invalid_id_is_not_found_without_request() -> None:
    provider = make()
    for bad in ("abc", "1/2", "", "٣"):
        with pytest.raises(NotFound):
            await provider.get(bad, MediaType.ANIME)
        with pytest.raises(NotFound):
            await provider.recommendations(bad, MediaType.ANIME)
    assert seen == []


async def test_unsupported_media_type() -> None:
    provider = make()
    with pytest.raises(UnsupportedMediaType):
        await provider.search("matrix", MediaType.MOVIE)
    with pytest.raises(UnsupportedMediaType):
        await provider.get("1", MediaType.SERIES)


async def test_no_units() -> None:
    assert await make().get_units("52991", MediaType.ANIME) == []


# -- discovery -------------------------------------------------------------------------


def test_discovery_capabilities() -> None:
    provider = make()
    assert provider.can_discover(DiscoveryKind.SEASONAL, MediaType.ANIME)
    assert not provider.can_discover(DiscoveryKind.SEASONAL, MediaType.MANGA)
    assert provider.can_discover(DiscoveryKind.TRENDING, MediaType.ANIME)
    assert not provider.can_discover(DiscoveryKind.TRENDING, MediaType.MANGA)
    assert provider.can_discover(DiscoveryKind.POPULAR, MediaType.MANGA)
    assert not provider.can_discover(DiscoveryKind.POPULAR, MediaType.MOVIE)


async def test_seasonal_with_explicit_season() -> None:
    results = await make().discover(
        DiscoveryKind.SEASONAL, MediaType.ANIME, season=Season.FALL, year=2023, limit=1
    )
    assert [r.external_id for r in results] == ["52991"]
    request = seen[0]
    assert request.url.path == "/v2/anime/season/2023/fall"
    assert request.url.params["sort"] == "anime_num_list_users"


async def test_seasonal_defaults_to_the_running_season() -> None:
    with pytest.raises(NotFound):  # the fixture has no chart for "now"; the URL is what matters
        await make().discover(DiscoveryKind.SEASONAL, MediaType.ANIME)
    parts = seen[0].url.path.split("/")
    assert parts[:4] == ["", "v2", "anime", "season"] and parts[-1] in {s.value for s in Season}


@pytest.mark.parametrize(
    ("kind", "media_type", "ranking_type"),
    [
        (DiscoveryKind.TRENDING, MediaType.ANIME, "airing"),
        (DiscoveryKind.POPULAR, MediaType.ANIME, "bypopularity"),
        (DiscoveryKind.POPULAR, MediaType.MANGA, "bypopularity"),
    ],
)
async def test_ranking_lists(kind: DiscoveryKind, media_type: MediaType, ranking_type: str) -> None:
    results = await make(nsfw=True).discover(kind, media_type)
    assert [r.external_id for r in results] == ["52991", "5114"]
    params = seen[0].url.params
    assert seen[0].url.path == f"/v2/{media_type.value}/ranking"
    assert params["ranking_type"] == ranking_type and params["nsfw"] == "true"


async def test_unsupported_discovery_kinds() -> None:
    provider = make()
    with pytest.raises(UnsupportedOperation):
        await provider.discover(DiscoveryKind.TRENDING, MediaType.MANGA)
    with pytest.raises(UnsupportedMediaType):
        await provider.discover(DiscoveryKind.POPULAR, MediaType.MOVIE)


async def test_recommendations_most_voted_first() -> None:
    results = await make().recommendations("52991", MediaType.ANIME, limit=2)
    assert [r.external_id for r in results] == ["22", "11"]
    assert results[0].cover_url and seen[0].url.params["fields"] == "recommendations"


async def test_recommendations_without_any_are_empty() -> None:
    provider = make(lambda r: httpx.Response(200, json={"id": 1, "title": "x"}))
    assert await provider.recommendations("1", MediaType.ANIME) == []


async def test_recommendations_malformed_is_provider_error() -> None:
    body = {"recommendations": [{"node": {"id": 1}, "num_recommendations": 3}]}
    with pytest.raises(ProviderError):
        await make(lambda r: httpx.Response(200, json=body)).recommendations("1", MediaType.ANIME)


# -- failures and caching --------------------------------------------------------------


async def test_http_failures_map_to_provider_errors() -> None:
    provider = make(lambda r: httpx.Response(429, headers={"Retry-After": "1"}, json={}))
    with pytest.raises(RateLimited):
        await provider.search("frieren", MediaType.ANIME)
    provider = make(lambda r: httpx.Response(503, json={}))
    with pytest.raises(ProviderUnavailable):
        await provider.get("1", MediaType.ANIME)
    provider = make(lambda r: httpx.Response(400, json={"error": "invalid_fields"}))
    with pytest.raises(ProviderError):
        await provider.get("1", MediaType.ANIME)


async def test_results_are_cached() -> None:
    provider = make()
    await provider.get("52991", MediaType.ANIME)
    await provider.get("52991", MediaType.ANIME)
    assert len(seen) == 1
    await provider.aclose()
