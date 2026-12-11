"""Jikan provider tests. Fixtures under tests/fixtures/jikan are hand-written, not recorded."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from lumtracker.models.enums import (
    CreditRole,
    MediaFormat,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.providers import (
    MetadataProvider,
    NotFound,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
    RateLimiter,
    UnsupportedMediaType,
)
from lumtracker.providers.registry import registered_provider_classes
from lumtracker.providers.sources.jikan import (
    CompositeRateLimiter,
    JikanProvider,
    clean_synopsis,
    normalise_person_name,
    parse_duration_minutes,
)
from provider_contract import ProviderContract, Sample

FIXTURES = Path(__file__).parent / "fixtures" / "jikan"


def fx(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


Handler = Callable[[httpx.Request], httpx.Response]
seen: list[httpx.Request] = []


def fixture_handler(request: httpx.Request) -> httpx.Response:
    seen.append(request)
    path = request.url.path
    q = request.url.params.get("q", "")
    if path == "/v4/anime":
        return httpx.Response(
            200, json=fx("empty_search.json" if "zzzz" in q else "anime_search.json")
        )
    if path == "/v4/manga":
        return httpx.Response(
            200, json=fx("empty_search.json" if "zzzz" in q else "manga_search.json")
        )
    if path == "/v4/anime/52991/full":
        return httpx.Response(200, json=fx("anime_full.json"))
    if path == "/v4/manga/2/full":
        return httpx.Response(200, json=fx("manga_full.json"))
    if path == "/v4/anime/52991/episodes":
        page = request.url.params.get("page", "1")
        return httpx.Response(200, json=fx(f"episodes_p{page}.json"))
    return httpx.Response(404, json=fx("not_found.json"))


def make(handler: Handler = fixture_handler, **options: Any) -> JikanProvider:
    return JikanProvider(options, transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_: float) -> None:
        return None

    monkeypatch.setattr("lumtracker.providers.client.asyncio.sleep", instant)
    seen.clear()


class TestJikanContract(ProviderContract):
    samples = [
        Sample(MediaType.ANIME, "frieren", known_id="52991", unknown_id="1"),
        Sample(MediaType.MANGA, "berserk", known_id="2", unknown_id="1"),
    ]

    @pytest.fixture
    def provider(self) -> MetadataProvider:
        return make()


def test_registered() -> None:
    assert registered_provider_classes()["jikan"] is JikanProvider
    assert JikanProvider.capabilities.has_units and JikanProvider.capabilities.has_schedule
    assert not JikanProvider.capabilities.requires_api_key


# -- pure helpers ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("24 min per ep", 24),
        ("1 hr 55 min", 115),
        ("2 hr", 120),
        ("Unknown", None),
        ("45 sec per ep", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_duration(text: str | None, minutes: int | None) -> None:
    assert parse_duration_minutes(text) == minutes


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Miura, Kentarou", "Kentarou Miura"),
        ("Studio Gaga", "Studio Gaga"),
        ("Oda,", "Oda"),
    ],
)
def test_name_normalisation(raw: str, expected: str) -> None:
    assert normalise_person_name(raw) == expected


def test_synopsis_cleanup() -> None:
    assert clean_synopsis("Hello.\n\n[Written by MAL Rewrite]") == "Hello."
    assert clean_synopsis("[Written by MAL Rewrite]") is None
    assert clean_synopsis(None) is None
    assert clean_synopsis("Plain") == "Plain"


# -- search ----------------------------------------------------------------------------


async def test_search_maps_fields_and_params() -> None:
    p = make()
    results = await p.search("frieren", MediaType.ANIME, limit=50)
    first, second = results
    assert first.external_id == "52991" and first.title == "Sousou no Frieren"
    assert first.format is MediaFormat.TV and first.year == 2023
    assert first.cover_url and first.cover_url.endswith("l.jpg")
    assert first.url and "myanimelist.net" in first.url
    assert first.description and "[Written" not in first.description
    assert second.year == 2026 and second.description is None
    params = seen[0].url.params
    assert params["q"] == "frieren" and params["limit"] == "25" and params["sfw"] == "true"
    await p.aclose()


async def test_search_sfw_option_disables_flag() -> None:
    p = make(sfw=False)
    await p.search("x", MediaType.MANGA)
    assert "sfw" not in seen[0].url.params
    assert seen[0].url.path == "/v4/manga"
    await p.aclose()


async def test_search_missing_data_is_provider_error() -> None:
    p = make(lambda r: httpx.Response(200, json={"pagination": {}}))
    with pytest.raises(ProviderError):
        await p.search("x", MediaType.ANIME)
    await p.aclose()


async def test_search_malformed_item_is_provider_error() -> None:
    p = make(lambda r: httpx.Response(200, json={"data": [{"title": "no id"}]}))
    with pytest.raises(ProviderError):
        await p.search("x", MediaType.ANIME)
    await p.aclose()


# -- details ---------------------------------------------------------------------------


async def test_anime_details() -> None:
    p = make()
    d = await p.get("52991", MediaType.ANIME)
    assert d.title == "Sousou no Frieren"
    assert d.format is MediaFormat.TV and d.release_status is ReleaseStatus.FINISHED
    kinds = {(t.kind, t.title) for t in d.titles}
    assert (TitleKind.ROMAJI, "Sousou no Frieren") in kinds
    assert (TitleKind.NATIVE, "葬送のフリーレン") in kinds
    assert (TitleKind.ENGLISH, "Frieren: Beyond Journey's End") in kinds
    assert (TitleKind.SYNONYM, "Frieren at the Funeral") in kinds
    assert d.description and not d.description.endswith("]")
    assert (d.start_date.isoformat(), d.end_date.isoformat()) == ("2023-09-29", "2024-03-22")  # type: ignore[union-attr]
    assert d.season == "fall" and d.season_year == 2023
    assert d.unit_count == 28 and d.volume_count is None and d.unit_duration_minutes == 24
    assert d.average_score == 93.0
    assert not d.is_adult
    assert d.genres == ("Adventure", "Drama", "Fantasy")
    assert {(t.name, t.category) for t in d.tags} == {
        ("Mythology", "theme"),
        ("Shounen", "demographic"),
    }
    credits = {(c.name, c.role) for c in d.credits}
    assert ("Madhouse", CreditRole.STUDIO) in credits and (
        "Aniplex",
        CreditRole.PRODUCER,
    ) in credits
    assert d.images and d.images[0].url.endswith("l.jpg")
    assert d.cross_references == {"mal": "52991"}
    rel = {(r.external_id, r.relation_type, r.media_type) for r in d.relations}
    assert ("118586", RelationType.ADAPTATION, MediaType.MANGA) in rel
    assert ("59978", RelationType.SEQUEL, MediaType.ANIME) in rel
    assert ("99", RelationType.OTHER, MediaType.ANIME) in rel
    await p.aclose()


async def test_manga_details() -> None:
    p = make()
    d = await p.get("2", MediaType.MANGA)
    assert d.format is MediaFormat.MANGA and d.release_status is ReleaseStatus.RELEASING
    assert d.volume_count == 42 and d.unit_count is None and d.unit_duration_minutes is None
    assert d.average_score == 94.7
    assert d.is_adult  # explicit genre "Hentai"
    names = {(c.name, c.role) for c in d.credits}
    assert ("Kentarou Miura", CreditRole.AUTHOR) in names
    assert ("Studio Gaga", CreditRole.AUTHOR) in names
    assert ("Young Animal", CreditRole.PUBLISHER) in names
    rel = {(r.external_id, r.relation_type, r.media_type) for r in d.relations}
    assert ("33", RelationType.SOURCE, MediaType.ANIME) in rel
    assert ("7", RelationType.SPIN_OFF, MediaType.MANGA) in rel
    assert d.cross_references == {"mal": "2"}
    await p.aclose()


def details_handler(**changes: Any) -> Handler:
    data = fx("anime_full.json")["data"] | changes
    return lambda r: httpx.Response(200, json={"data": data})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Finished Airing", ReleaseStatus.FINISHED),
        ("Finished", ReleaseStatus.FINISHED),
        ("Currently Airing", ReleaseStatus.RELEASING),
        ("Publishing", ReleaseStatus.RELEASING),
        ("Not yet aired", ReleaseStatus.NOT_YET_RELEASED),
        ("Not yet published", ReleaseStatus.NOT_YET_RELEASED),
        ("On Hiatus", ReleaseStatus.HIATUS),
        ("Discontinued", ReleaseStatus.CANCELLED),
        ("Something new", None),
        (None, None),
    ],
)
async def test_status_mapping(raw: str | None, expected: ReleaseStatus | None) -> None:
    p = make(details_handler(status=raw))
    assert (await p.get("52991", MediaType.ANIME)).release_status is expected
    await p.aclose()


@pytest.mark.parametrize(
    ("media", "raw", "expected"),
    [
        (MediaType.ANIME, "TV", MediaFormat.TV),
        (MediaType.ANIME, "Movie", MediaFormat.MOVIE),
        (MediaType.ANIME, "OVA", MediaFormat.OVA),
        (MediaType.ANIME, "ONA", MediaFormat.ONA),
        (MediaType.ANIME, "Special", MediaFormat.SPECIAL),
        (MediaType.ANIME, "TV Special", MediaFormat.SPECIAL),
        (MediaType.ANIME, "Music", MediaFormat.MUSIC),
        (MediaType.ANIME, "CM", MediaFormat.OTHER),
        (MediaType.ANIME, "PV", MediaFormat.OTHER),
        (MediaType.ANIME, None, None),
        (MediaType.MANGA, "Manga", MediaFormat.MANGA),
        (MediaType.MANGA, "Novel", MediaFormat.NOVEL),
        (MediaType.MANGA, "Light Novel", MediaFormat.NOVEL),
        (MediaType.MANGA, "One-shot", MediaFormat.ONE_SHOT),
        (MediaType.MANGA, "Manhwa", MediaFormat.MANHWA),
        (MediaType.MANGA, "Manhua", MediaFormat.MANHUA),
        (MediaType.MANGA, "Doujinshi", MediaFormat.OTHER),
    ],
)
async def test_format_mapping(
    media: MediaType, raw: str | None, expected: MediaFormat | None
) -> None:
    base = fx("anime_full.json" if media is MediaType.ANIME else "manga_full.json")["data"]
    mal_id = "52991" if media is MediaType.ANIME else "2"
    p = make(lambda r: httpx.Response(200, json={"data": base | {"type": raw}}))
    assert (await p.get(mal_id, media)).format is expected
    await p.aclose()


async def test_adult_rating_and_score_edge_cases() -> None:
    p = make(details_handler(rating="Rx - Hentai", score=None, season=None, year=None))
    d = await p.get("52991", MediaType.ANIME)
    assert d.is_adult and d.average_score is None and d.season is None and d.season_year is None
    p2 = make(details_handler(rating="R+ - Mild Nudity", score=7.25))
    d2 = await p2.get("52991", MediaType.ANIME)
    assert not d2.is_adult and d2.average_score == 72.5
    p3 = make(details_handler(genres=[{"name": "Hentai"}]))
    assert (await p3.get("52991", MediaType.ANIME)).is_adult
    for prov in (p, p2, p3):
        await prov.aclose()


async def test_titles_fallbacks() -> None:
    p = make(details_handler(title=None, titles=[{"type": "Default", "title": "Only Default"}]))
    d = await p.get("52991", MediaType.ANIME)
    assert d.title == "Only Default"
    await p.aclose()


async def test_missing_data_and_bad_payloads() -> None:
    bodies: list[Any] = [{"status": 200}, {"data": None}, [], {"data": {"title": None}}]
    for body in bodies:
        p = make(lambda r, b=body: httpx.Response(200, json=b))  # type: ignore[misc]
        with pytest.raises(ProviderError):
            await p.get("52991", MediaType.ANIME)
        await p.aclose()


async def test_invalid_id_is_not_found_without_request() -> None:
    p = make()
    with pytest.raises(NotFound):
        await p.get("../etc", MediaType.ANIME)
    with pytest.raises(NotFound):
        await p.get_units("abc", MediaType.ANIME)
    assert not seen
    await p.aclose()


async def test_unsupported_media_type() -> None:
    p = make()
    with pytest.raises(UnsupportedMediaType):
        await p.get_units("1", MediaType.MOVIE)
    await p.aclose()


# -- units -----------------------------------------------------------------------------


async def test_episodes_paginate_across_pages() -> None:
    p = make()
    units = await p.get_units("52991", MediaType.ANIME)
    assert [u.number for u in units] == [1, 2, 3, 4]  # duplicate #3 on page 2 dropped
    assert all(u.kind is UnitKind.EPISODE for u in units)
    assert units[0].title == "Episode 1"
    assert units[0].released_at == datetime(2023, 9, 29, tzinfo=UTC)
    assert units[2].released_at is None
    pages = [r.url.params["page"] for r in seen]
    assert pages == ["1", "2"]
    await p.aclose()


async def test_episode_pagination_is_bounded() -> None:
    def endless(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        return httpx.Response(
            200,
            json={"pagination": {"has_next_page": True}, "data": [{"mal_id": page, "title": "t"}]},
        )

    p = make(endless)
    units = await p.get_units("1", MediaType.ANIME)
    assert len(units) == 50
    await p.aclose()


async def test_manga_has_no_units() -> None:
    p = make()
    assert await p.get_units("2", MediaType.MANGA) == []
    assert not seen
    await p.aclose()


async def test_episodes_bad_payloads() -> None:
    p = make(lambda r: httpx.Response(200, json={"pagination": {}}))
    with pytest.raises(ProviderError):
        await p.get_units("1", MediaType.ANIME)
    await p.aclose()
    p = make(lambda r: httpx.Response(200, json={"data": [{"title": "no number"}]}))
    with pytest.raises(ProviderError):
        await p.get_units("1", MediaType.ANIME)
    await p.aclose()


# -- errors ----------------------------------------------------------------------------


async def test_http_failures_map_to_provider_errors() -> None:
    p = make(lambda r: httpx.Response(429, headers={"Retry-After": "1"}, json={}))
    with pytest.raises(RateLimited):
        await p.search("x", MediaType.ANIME)
    await p.aclose()
    p = make(lambda r: httpx.Response(503, json={"message": "upstream down"}))
    with pytest.raises(ProviderUnavailable):
        await p.get("1", MediaType.ANIME)
    await p.aclose()

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("nope")

    p = make(boom)
    with pytest.raises(ProviderUnavailable):
        await p.get("1", MediaType.ANIME)
    await p.aclose()


async def test_results_are_cached() -> None:
    p = make()
    await p.get("52991", MediaType.ANIME)
    await p.get("52991", MediaType.ANIME)
    assert len(seen) == 1
    await p.aclose()


# -- composite limiter -----------------------------------------------------------------


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


async def test_composite_limiter_enforces_both_windows() -> None:
    t = FakeTime()
    per_sec = RateLimiter(3, 1.0, clock=t.clock, sleep=t.sleep)
    per_min = RateLimiter(5, 60.0, clock=t.clock, sleep=t.sleep)
    limiter = CompositeRateLimiter([per_sec, per_min])
    for _ in range(3):
        await limiter.acquire()
    assert t.sleeps == []  # burst of 3 allowed
    await limiter.acquire()  # 4th call waits for the 1s window
    assert t.sleeps == [1.0]
    await limiter.acquire()
    await limiter.acquire()  # 6th overall: minute window (5/60s) must delay it
    assert t.now >= 60.0
    assert sum(t.sleeps) >= 60.0


def test_composite_limiter_requires_limiters() -> None:
    with pytest.raises(ValueError):
        CompositeRateLimiter([])


# -- slow / flaky upstream ----------------------------------------------------------------------


def test_timeout_options_default_and_are_clamped() -> None:
    default = JikanProvider(transport=httpx.MockTransport(fixture_handler))
    assert (default._http._timeout, default._http._retries, default._http._deadline) == (
        20.0, 2, 28.0,
    )  # fmt: skip
    odd = JikanProvider(
        {"timeout_seconds": 9999, "retries": -4, "deadline_seconds": "x"},
        transport=httpx.MockTransport(fixture_handler),
    )
    assert (odd._http._timeout, odd._http._retries, odd._http._deadline) == (120.0, 0, 28.0)


async def test_search_survives_an_upstream_504_and_a_slow_first_answer() -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(504, json={"status": 504})  # Jikan: MyAnimeList did not answer
        if calls["n"] == 2:
            raise httpx.ReadTimeout("slow", request=request)
        return fixture_handler(request)

    provider = JikanProvider(transport=httpx.MockTransport(flaky))
    hits = await provider.search("frieren", MediaType.ANIME)
    assert hits and calls["n"] == 3
    await provider.aclose()
