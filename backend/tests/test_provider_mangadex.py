"""MangaDex provider tests. No network: hand-written fixtures replayed via MockTransport."""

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
    ImageKind,
    MediaFormat,
    MediaType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.providers import MetadataProvider, NotFound, ProviderError, ProviderUnavailable
from lumtracker.providers.sources import mangadex
from lumtracker.providers.sources.mangadex import MangaDexProvider
from provider_contract import ProviderContract, Sample

FIX = Path(__file__).parent / "fixtures" / "mangadex"
BERSERK = "801513ba-a712-498c-8f57-cae55b38cc92"
MANHWA = "32d76d19-8a05-4db0-9fc2-e0b0648fe9d0"
MANHUA = "11111111-1111-4111-8111-111111111111"
UNTITLED = "22222222-2222-4222-8222-222222222222"
UNKNOWN = "99999999-9999-4999-8999-999999999999"
DETAIL_FIXTURES = {
    BERSERK: "manga_berserk.json",
    MANHWA: "manga_manhwa.json",
    MANHUA: "manga_manhua.json",
    UNTITLED: "manga_untitled.json",
}


def load(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def respond(name: str, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=load(name))


class Api:
    """Routes requests to fixtures and records them."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, q = request.url.path, request.url.params
        if path == "/manga":
            title = q.get("title", "")
            if "zzzz" in title:
                return respond("search_empty.json")
            if title == "nocover":
                return respond("search_nocover.json")
            body = load("search_berserk.json")
            body["data"] = body["data"][: int(q.get("limit", "20"))]
            return httpx.Response(200, json=body)
        if path.endswith("/feed"):
            manga_id = path.split("/")[2]
            if q.get("order[chapter]") == "desc":
                return respond("feed_latest.json" if manga_id == BERSERK else "feed_empty.json")
            if manga_id != BERSERK:
                return respond("feed_empty.json")
            return respond("feed_page2.json" if q.get("offset") == "3" else "feed_page1.json")
        manga_id = path.rsplit("/", 1)[-1]
        if manga_id in DETAIL_FIXTURES:
            return respond(DETAIL_FIXTURES[manga_id])
        return respond("not_found.json", 404)


@pytest.fixture
def api() -> Api:
    return Api()


def make(handler: Callable[[httpx.Request], httpx.Response], **options: Any) -> MangaDexProvider:
    return MangaDexProvider(options or None, transport=httpx.MockTransport(handler))


@pytest.fixture
def md(api: Api) -> MangaDexProvider:
    return make(api)


class TestMangaDexContract(ProviderContract):
    samples = [Sample(MediaType.MANGA, "berserk", known_id=BERSERK, unknown_id=UNKNOWN)]

    @pytest.fixture
    def provider(self, api: Api) -> MetadataProvider:
        return make(api)


# -- search -----------------------------------------------------------------------


async def test_search_maps_results_and_params(md: MangaDexProvider, api: Api) -> None:
    results = await md.search("berserk", MediaType.MANGA, limit=5)
    assert [r.external_id for r in results] == [BERSERK, MANHWA]
    first = results[0]
    assert first.title == "Berserk"
    assert first.format is MediaFormat.MANGA
    assert first.year == 1989
    assert first.cover_url == (
        f"https://uploads.mangadex.org/covers/{BERSERK}/1f7e0e5d.jpg.256.jpg"
    )
    assert first.url == f"https://mangadex.org/title/{BERSERK}"
    assert first.description and first.description.startswith("Guts")
    assert results[1].format is MediaFormat.MANHWA
    assert results[1].title == "Na Honjaman Rebel-eop"  # no 'en' main title: first value
    assert results[1].cover_url is None

    q = api.requests[0].url.params
    assert q["title"] == "berserk" and q["limit"] == "5"
    assert q["order[relevance]"] == "desc"
    assert q.get_list("includes[]") == ["cover_art"]


async def test_search_no_cover_and_title_fallbacks(md: MangaDexProvider) -> None:
    results = await md.search("nocover", MediaType.MANGA)
    assert results[0].title == "斗破苍穹" and results[0].format is MediaFormat.MANHUA
    assert results[1].title == "Sin titulo"  # falls back to altTitles
    assert all(r.cover_url is None for r in results)


async def test_search_limit_is_clamped(md: MangaDexProvider, api: Api) -> None:
    await md.search("berserk", MediaType.MANGA, limit=1000)
    assert api.requests[-1].url.params["limit"] == "100"


async def test_search_default_content_ratings(md: MangaDexProvider, api: Api) -> None:
    await md.search("berserk", MediaType.MANGA)
    assert api.requests[0].url.params.get_list("contentRating[]") == ["safe", "suggestive"]


async def test_search_content_ratings_option(api: Api) -> None:
    provider = make(api, content_ratings="safe, erotica, bogus")
    await provider.search("berserk", MediaType.MANGA)
    assert api.requests[0].url.params.get_list("contentRating[]") == ["safe", "erotica"]


async def test_invalid_content_ratings_fall_back_to_default(api: Api) -> None:
    provider = make(api, content_ratings=["nope"])
    await provider.search("berserk", MediaType.MANGA)
    assert api.requests[0].url.params.get_list("contentRating[]") == ["safe", "suggestive"]


async def test_search_malformed_payload_is_provider_error() -> None:
    provider = make(lambda r: httpx.Response(200, json={"data": [{"nope": 1}]}))
    with pytest.raises(ProviderError):
        await provider.search("x", MediaType.MANGA)


# -- details ----------------------------------------------------------------------


async def test_details_berserk(md: MangaDexProvider, api: Api) -> None:
    d = await md.get(BERSERK.upper(), MediaType.MANGA)  # id is canonicalised
    assert d.external_id == BERSERK
    assert d.title == "Berserk"
    assert d.format is MediaFormat.MANGA
    assert d.release_status is ReleaseStatus.RELEASING
    assert d.start_date is None and d.season_year is None
    assert d.unit_count == 374 and d.volume_count == 42
    assert d.country_of_origin == "JP"
    assert d.is_adult is False
    assert d.url == f"https://mangadex.org/title/{BERSERK}"
    assert api.requests[0].url.params.get_list("includes[]") == [
        "cover_art",
        "author",
        "artist",
    ]
    # markdown noise and the trailing link section are stripped
    assert d.description is not None
    assert "**" not in d.description and "](" not in d.description
    assert "Official Links" not in d.description
    assert "the wiki" in d.description

    kinds = {(t.title, t.kind, t.language) for t in d.titles}
    assert ("Berserk", TitleKind.ENGLISH, "en") in kinds
    assert ("ベルセルク", TitleKind.NATIVE, "ja") in kinds
    assert ("Beruseruku", TitleKind.ROMAJI, "ja-ro") in kinds
    assert ("Berserk (FR)", TitleKind.SYNONYM, "fr") in kinds


async def test_genres_and_tags_are_split_by_group(md: MangaDexProvider) -> None:
    d = await md.get(BERSERK, MediaType.MANGA)
    assert d.genres == ("Action", "Fantasy")
    assert {(t.name, t.category) for t in d.tags} == {("Gore", "content"), ("Demons", "theme")}


async def test_cross_references_keep_only_plain_ids(md: MangaDexProvider) -> None:
    d = await md.get(BERSERK, MediaType.MANGA)
    assert d.cross_references == {
        "anilist": "30002",
        "mal": "2",
        "kitsu": "8",
        "animeplanet": "berserk",
        "mangaupdates": "88",
    }
    manhwa = await md.get(MANHWA, MediaType.MANGA)
    assert manhwa.cross_references == {"anilist": "105398"}  # MAL URL dropped
    manhua = await md.get(MANHUA, MediaType.MANGA)
    assert manhua.cross_references == {}  # links: null


async def test_credits_and_cover_image(md: MangaDexProvider) -> None:
    d = await md.get(BERSERK, MediaType.MANGA)
    got = {(c.name, c.role, c.is_main) for c in d.credits}
    assert got == {
        ("Miura Kentarou", CreditRole.AUTHOR, True),
        ("Miura Kentarou", CreditRole.ARTIST, False),
        ("Studio Gaga", CreditRole.ARTIST, False),
    }
    assert len(d.images) == 1 and d.images[0].kind is ImageKind.COVER
    assert d.images[0].url == f"https://uploads.mangadex.org/covers/{BERSERK}/1f7e0e5d.jpg"


@pytest.mark.parametrize(
    ("manga_id", "fmt", "status", "country", "adult"),
    [
        (BERSERK, MediaFormat.MANGA, ReleaseStatus.RELEASING, "JP", False),
        (MANHWA, MediaFormat.MANHWA, ReleaseStatus.FINISHED, "KR", True),
        (MANHUA, MediaFormat.MANHUA, ReleaseStatus.HIATUS, "CN", False),
        (UNTITLED, MediaFormat.MANGA, ReleaseStatus.CANCELLED, "JP", False),
    ],
)
async def test_format_status_country_adult_mapping(
    md: MangaDexProvider,
    manga_id: str,
    fmt: MediaFormat,
    status: ReleaseStatus,
    country: str,
    adult: bool,
) -> None:
    d = await md.get(manga_id, MediaType.MANGA)
    assert (d.format, d.release_status, d.country_of_origin, d.is_adult) == (
        fmt,
        status,
        country,
        adult,
    )


async def test_non_numeric_counts_and_missing_cover(md: MangaDexProvider) -> None:
    d = await md.get(MANHWA, MediaType.MANGA)
    assert d.unit_count is None  # "200.5" is not a plain integer
    assert d.volume_count is None  # ""
    assert d.images == ()
    assert d.title == "Na Honjaman Rebel-eop"
    assert any(t.title == "Solo Leveling" and t.kind is TitleKind.ENGLISH for t in d.titles)
    assert d.description == "설명"


async def test_untitled_uses_alt_title(md: MangaDexProvider) -> None:
    d = await md.get(UNTITLED, MediaType.MANGA)
    assert d.title == "Sin titulo"
    assert d.description is None


async def test_malformed_id_is_not_found_without_network(md: MangaDexProvider, api: Api) -> None:
    for bad in ("not-a-uuid", "", "123"):
        with pytest.raises(NotFound):
            await md.get(bad, MediaType.MANGA)
        with pytest.raises(NotFound):
            await md.get_units(bad, MediaType.MANGA)
    assert api.requests == []


async def test_details_malformed_payload_is_provider_error() -> None:
    provider = make(lambda r: httpx.Response(200, json={"data": {"attributes": {}}}))
    with pytest.raises(ProviderError):
        await provider.get(BERSERK, MediaType.MANGA)


async def test_http_failure_does_not_leak_httpx() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    provider = MangaDexProvider(transport=httpx.MockTransport(boom))
    provider._http._retries = 0
    with pytest.raises(ProviderUnavailable):
        await provider.search("x", MediaType.MANGA)


# -- chapter feed -------------------------------------------------------------------


async def test_units_paginate_dedupe_and_handle_oneshot(md: MangaDexProvider, api: Api) -> None:
    units = await md.get_units(BERSERK, MediaType.MANGA)
    assert [u.number for u in units] == [0, 1, 2, 2.5]  # null chapter -> 0, "bad" skipped
    assert all(u.kind is UnitKind.CHAPTER and u.season_number == 0 for u in units)
    by_number = {u.number: u for u in units}
    # two groups uploaded chapter 1: earliest publishAt and the non-empty title win
    assert by_number[1].released_at == datetime(2020, 1, 1, 10, tzinfo=UTC)
    assert by_number[1].title == "The Black Swordsman"
    assert by_number[2].title is None  # empty string title
    assert by_number[0].title == "Prologue"
    assert by_number[2.5].title == "Interlude"

    assert len(api.requests) == 2
    first, second = (r.url.params for r in api.requests)
    assert api.requests[0].url.path == f"/manga/{BERSERK}/feed"
    assert (first["limit"], first["offset"], second["offset"]) == ("500", "0", "3")
    assert first["order[chapter]"] == "asc"
    assert first["includeFutureUpdates"] == "0"
    assert first.get_list("translatedLanguage[]") == ["en"]
    assert first.get_list("contentRating[]") == [
        "safe",
        "suggestive",
        "erotica",
        "pornographic",
    ]


async def test_units_language_option(api: Api) -> None:
    for value in ("en,nl", ["en", "nl"]):
        api.requests.clear()
        provider = make(api, languages=value)
        await provider.get_units(BERSERK, MediaType.MANGA)
        assert api.requests[0].url.params.get_list("translatedLanguage[]") == ["en", "nl"]


async def test_units_empty_feed(md: MangaDexProvider) -> None:
    assert await md.get_units(MANHWA, MediaType.MANGA) == []


async def test_units_pagination_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mangadex, "MAX_FEED_PAGES", 3)
    calls = 0

    def endless(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        offset = int(request.url.params["offset"])
        row = {"attributes": {"chapter": str(offset + 1), "publishAt": None}}
        return httpx.Response(200, json={"data": [row], "total": 10**9})

    provider = make(endless)
    units = await provider.get_units(BERSERK, MediaType.MANGA)
    assert calls == 3 and len(units) == 3


async def test_units_stop_when_server_returns_no_rows() -> None:
    provider = make(lambda r: httpx.Response(200, json={"data": [], "total": 50}))
    assert await provider.get_units(BERSERK, MediaType.MANGA) == []


async def test_units_malformed_payload_is_provider_error() -> None:
    provider = make(lambda r: httpx.Response(200, json={"data": ["oops"], "total": 1}))
    with pytest.raises(ProviderError):
        await provider.get_units(BERSERK, MediaType.MANGA)


async def test_negative_and_naive_dates() -> None:
    page = {
        "data": [
            {"attributes": {"chapter": "-1"}},
            {"attributes": {"chapter": "3", "publishAt": "2021-05-05T00:00:00"}},
            {"attributes": {"chapter": "3", "publishAt": "garbage", "title": "T"}},
            {"attributes": {"chapter": "4", "publishAt": "garbage"}},
            {"attributes": {"chapter": "4", "publishAt": "2021-06-01T00:00:00+00:00"}},
        ],
        "total": 5,
    }
    provider = make(lambda r: httpx.Response(200, json=page))
    units = await provider.get_units(BERSERK, MediaType.MANGA)
    assert [u.number for u in units] == [3, 4]
    assert units[0].released_at == datetime(2021, 5, 5, tzinfo=UTC)
    assert units[0].title == "T"
    assert units[1].released_at == datetime(2021, 6, 1, tzinfo=UTC)


def test_capabilities() -> None:
    caps = MangaDexProvider.capabilities
    assert caps.media_types == frozenset({MediaType.MANGA})
    assert caps.has_units and caps.has_schedule and not caps.requires_api_key


# -- latest chapter -----------------------------------------------------------------


async def test_latest_chapter_is_the_highest_number_in_the_feed(
    md: MangaDexProvider, api: Api
) -> None:
    latest = await md.latest_chapter(BERSERK, MediaType.MANGA)
    assert latest is not None
    assert latest.provider == "mangadex"
    assert latest.number == 112.5  # decimals are kept
    assert latest.released_at == datetime(2026, 12, 9, 10, tzinfo=UTC)
    # one entry per number (112 was uploaded twice), earliest date; no 0, one-shot or junk
    assert [(r.number, r.released_at) for r in latest.releases] == [
        (112.5, datetime(2026, 12, 9, 10, tzinfo=UTC)),
        (112, datetime(2026, 12, 1, 10, tzinfo=UTC)),
        (111, datetime(2026, 11, 25, 10, tzinfo=UTC)),
        (110, None),
    ]
    q = api.requests[0].url.params
    assert api.requests[0].url.path == f"/manga/{BERSERK}/feed"
    assert q["order[chapter]"] == "desc" and q["limit"] == "100"
    assert q.get_list("translatedLanguage[]") == ["en"]


async def test_latest_chapter_follows_the_language_option(api: Api) -> None:
    await make(api, languages="nl,en").latest_chapter(BERSERK, MediaType.MANGA)
    assert api.requests[0].url.params.get_list("translatedLanguage[]") == ["nl", "en"]


async def test_latest_chapter_without_numbered_chapters_is_none(md: MangaDexProvider) -> None:
    assert await md.latest_chapter(MANHWA, MediaType.MANGA) is None


async def test_latest_chapter_invalid_id_and_malformed_feed() -> None:
    provider = make(lambda r: httpx.Response(200, json={"data": [1]}))
    with pytest.raises(NotFound):
        await provider.latest_chapter("nope", MediaType.MANGA)
    with pytest.raises(ProviderError):
        await provider.latest_chapter(BERSERK, MediaType.MANGA)


def test_mangaupdates_short_ids_become_numeric_cross_references() -> None:
    refs = MangaDexProvider._cross_references({"mu": "pb3dh4i", "al": "1"})
    assert refs == {"anilist": "1", "mangaupdates": str(int("pb3dh4i", 36))}
    assert MangaDexProvider._cross_references({"mu": "12345"}) == {"mangaupdates": "12345"}
