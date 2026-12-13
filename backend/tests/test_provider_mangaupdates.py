"""MangaUpdates provider tests. No network: hand-written fixtures replayed via MockTransport."""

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
)
from lumtracker.providers import MetadataProvider, NotFound, ProviderError, UnsupportedOperation
from lumtracker.providers.sources import mangaupdates
from lumtracker.providers.sources.mangaupdates import (
    MangaUpdatesProvider,
    parse_chapter_numbers,
    series_id_from_short,
)
from provider_contract import ProviderContract, Sample

FIX = Path(__file__).parent / "fixtures" / "mangaupdates"
OP = "15180124327"
RESTART = "2002"
NEW = "3003"
COMPLETE = "4004"
WEIRD = "5005"
UNKNOWN = "999"
SERIES = {
    OP: "series_one_piece.json",
    RESTART: "series_restart.json",
    NEW: "series_no_latest.json",
    COMPLETE: "series_complete.json",
    WEIRD: "series_weird.json",
}
RELEASES = {
    OP: "releases_one_piece.json",
    RESTART: "releases_restart.json",
    NEW: "releases_only.json",
}


def load(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class Api:
    """Routes requests to fixtures and records them."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.fail_releases = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/series/search":
            body = json.loads(request.content)
            if "zzzz" in body["search"]:
                return httpx.Response(200, json=load("search_empty.json"))
            data = load("search_one_piece.json")
            data["results"] = data["results"][: body["perpage"]]
            return httpx.Response(200, json=data)
        if path == "/v1/releases/search":
            if self.fail_releases:
                return httpx.Response(500, json={"reason": "boom"})
            body = json.loads(request.content)
            for sid, name in RELEASES.items():
                if load(SERIES[sid])["title"] == body["search"]:
                    return httpx.Response(200, json=load(name))
            return httpx.Response(200, json=load("releases_empty.json"))
        series_id = path.rsplit("/", 1)[-1]
        if series_id in SERIES:
            return httpx.Response(200, json=load(SERIES[series_id]))
        return httpx.Response(404, json=load("series_not_found.json"))


@pytest.fixture
def api() -> Api:
    return Api()


def make(
    handler: Callable[[httpx.Request], httpx.Response], **options: Any
) -> MangaUpdatesProvider:
    return MangaUpdatesProvider(options or None, transport=httpx.MockTransport(handler))


@pytest.fixture
def mu(api: Api) -> MangaUpdatesProvider:
    return make(api)


class TestMangaUpdatesContract(ProviderContract):
    samples = [Sample(MediaType.MANGA, "one piece", known_id=OP, unknown_id=UNKNOWN)]

    @pytest.fixture
    def provider(self, api: Api) -> MetadataProvider:
        return make(api)


# -- identity and options ---------------------------------------------------------------


def test_capabilities_and_options(mu: MangaUpdatesProvider) -> None:
    caps = mu.capabilities
    assert mu.name == "mangaupdates"
    assert caps.media_types == {MediaType.MANGA}
    assert caps.has_latest_chapter and not caps.has_units and not caps.requires_api_key
    assert caps.options == ("timeout_seconds", "retries", "deadline_seconds")


def test_option_values_are_clamped(api: Api) -> None:
    provider = make(api, timeout_seconds=9999, retries="x", deadline_seconds=True)
    assert provider._http._timeout == 120.0
    assert provider._http._retries == 2
    assert provider._http._deadline == 25.0
    low = make(api, timeout_seconds=0.1, retries=-3, deadline_seconds=1)
    assert (low._http._timeout, low._http._retries, low._http._deadline) == (1.0, 0, 5.0)
    assert mangaupdates._number(None, 3.0, 0, 5) == 3.0


async def test_requests_identify_the_client(mu: MangaUpdatesProvider, api: Api) -> None:
    await mu.search("one piece", MediaType.MANGA)
    agent = api.requests[0].headers["user-agent"]
    assert agent.startswith("LumTracker") and "github.com/JeroenLam/LumTracker" in agent


# -- ids --------------------------------------------------------------------------------


def test_short_ids_are_base36() -> None:
    assert series_id_from_short("pb3dh4i") == str(int("pb3dh4i", 36))
    assert series_id_from_short(" PB3DH4I ") == str(int("pb3dh4i", 36))
    assert series_id_from_short("12345") == "12345"
    assert series_id_from_short("not an id") is None
    assert series_id_from_short("") is None


async def test_invalid_ids_are_not_found(mu: MangaUpdatesProvider) -> None:
    for bad in ("abc", "", "1.5", "-3"):
        with pytest.raises(NotFound):
            await mu.get(bad, MediaType.MANGA)
        with pytest.raises(NotFound):
            await mu.latest_chapter(bad, MediaType.MANGA)


# -- search -----------------------------------------------------------------------------


async def test_search_maps_results(mu: MangaUpdatesProvider, api: Api) -> None:
    results = await mu.search("  one piece ", MediaType.MANGA, limit=5)
    assert [r.external_id for r in results] == [OP, "777"]
    first, novel = results
    assert first.title == "One Piece" and first.format is MediaFormat.MANGA
    assert first.year == 1997
    assert first.cover_url == f"https://cdn.mangaupdates.com/image/i{OP}.jpg"
    assert first.url == "https://www.mangaupdates.com/series/pb3dh4i/one-piece"
    assert first.description == "A pirate adventure.\nSecond line."
    assert [t.title for t in first.titles] == ["One Piece"]
    assert novel.format is MediaFormat.NOVEL
    body = json.loads(api.requests[0].content)
    assert body == {"search": "one piece", "page": 1, "perpage": 5}


async def test_search_limit_is_clamped_and_results_trimmed(
    mu: MangaUpdatesProvider, api: Api
) -> None:
    await mu.search("one piece", MediaType.MANGA, limit=1000)
    assert json.loads(api.requests[-1].content)["perpage"] == 50
    assert len(await mu.search("one piece", MediaType.MANGA, limit=1)) == 1


async def test_blank_query_makes_no_request(mu: MangaUpdatesProvider, api: Api) -> None:
    assert await mu.search("   ", MediaType.MANGA) == []
    assert api.requests == []


async def test_search_is_cached(mu: MangaUpdatesProvider, api: Api) -> None:
    await mu.search("one piece", MediaType.MANGA)
    await mu.search("one piece", MediaType.MANGA)
    assert len(api.requests) == 1


async def test_search_tolerates_sparse_records() -> None:
    body = {
        "results": [
            {"record": {"series_id": 5, "title": "Bare", "type": "Mystery", "year": "19x"}},
            {"record": {"series_id": "6", "title": "No type"}},
        ]
    }
    provider = make(lambda r: httpx.Response(200, json=body))
    bare, plain = await provider.search("x", MediaType.MANGA)
    assert bare.format is MediaFormat.OTHER and bare.year is None and bare.cover_url is None
    assert bare.url == "https://www.mangaupdates.com/series/5"
    assert plain.format is None and plain.external_id == "6"


@pytest.mark.parametrize(
    "body",
    [
        {"results": [{"nope": 1}]},
        {"results": [{"record": {"series_id": "x1", "title": "T"}}]},
        {"results": [{"record": {"series_id": 1.5, "title": "T"}}]},
        {"results": [{"record": {"series_id": 1, "title": ""}}]},
    ],
)
async def test_search_malformed_payload_is_provider_error(body: Any) -> None:
    provider = make(lambda r: httpx.Response(200, json=body))
    with pytest.raises(ProviderError):
        await provider.search("x", MediaType.MANGA)


# -- details ----------------------------------------------------------------------------


async def test_details_one_piece(mu: MangaUpdatesProvider) -> None:
    d = await mu.get(OP, MediaType.MANGA)
    assert d.external_id == OP and d.title == "One Piece"
    assert d.format is MediaFormat.MANGA and d.country_of_origin == "JP"
    assert d.release_status is ReleaseStatus.RELEASING
    assert d.unit_count is None  # not complete: the total is unknown
    assert d.genres == ("Action", "Adventure")
    assert d.is_adult is False
    assert d.relations == () and d.cross_references == {}
    assert [(i.kind, i.url) for i in d.images] == [
        (ImageKind.COVER, f"https://cdn.mangaupdates.com/image/i{OP}.jpg")
    ]
    kinds = {(t.title, t.kind) for t in d.titles}
    assert ("One Piece", TitleKind.ENGLISH) in kinds
    assert ("ワンピース", TitleKind.SYNONYM) in kinds
    assert len([t for t in d.titles if t.title == "One Piece"]) == 2  # english + synonym
    assert not any(not t.title.strip() for t in d.titles)
    assert {(c.name, c.role, c.is_main) for c in d.credits} == {
        ("ODA Eiichiro", CreditRole.AUTHOR, True),
        ("ODA Eiichiro", CreditRole.ARTIST, False),
    }


async def test_details_status_variants(mu: MangaUpdatesProvider) -> None:
    complete = await mu.get(COMPLETE, MediaType.MANGA)
    assert complete.release_status is ReleaseStatus.FINISHED and complete.unit_count == 12
    hiatus = await mu.get(NEW, MediaType.MANGA)
    assert hiatus.release_status is ReleaseStatus.HIATUS
    assert hiatus.is_adult is True and hiatus.format is MediaFormat.MANHUA
    assert hiatus.country_of_origin == "CN" and hiatus.images == ()
    manhwa = await mu.get(RESTART, MediaType.MANGA)
    assert manhwa.format is MediaFormat.MANHWA and manhwa.country_of_origin == "KR"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("110 Volumes (Ongoing)", ReleaseStatus.RELEASING),
        ("5 Chapters (Complete)", ReleaseStatus.FINISHED),
        ("Cancelled", ReleaseStatus.CANCELLED),
        ("Discontinued", ReleaseStatus.CANCELLED),
        ("Hiatus", ReleaseStatus.HIATUS),
        ("who knows", None),
        (None, None),
    ],
)
def test_status_mapping(text: Any, expected: ReleaseStatus | None) -> None:
    assert mangaupdates._release_status(text) == expected


async def test_details_survive_missing_fields(mu: MangaUpdatesProvider) -> None:
    d = await mu.get(WEIRD, MediaType.MANGA)
    assert d.title == "Odd One" and d.format is MediaFormat.OTHER
    assert d.release_status is None and d.genres == () and d.images == ()
    assert d.url == "https://www.mangaupdates.com/series/5005"


async def test_details_malformed_payloads_are_provider_errors() -> None:
    for body in ([1, 2], {"nothing": True}, {"series_id": "oops", "title": "T"}):
        provider = make(lambda r, b=body: httpx.Response(200, json=b))  # type: ignore[misc]
        with pytest.raises(ProviderError):
            await provider.get("5", MediaType.MANGA)
        with pytest.raises(ProviderError):
            await provider.latest_chapter("5", MediaType.MANGA)


async def test_details_with_blank_title_is_provider_error() -> None:
    provider = make(lambda r: httpx.Response(200, json={"series_id": 5, "title": " "}))
    with pytest.raises(ProviderError):
        await provider.get("5", MediaType.MANGA)


# -- chapter number parsing -------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1123", [1123.0]),
        ("12.5", [12.5]),
        ("c.12", [12.0]),
        ("Chapter 12", [12.0]),
        ("12 (end)", [12.0]),
        ("10-11", [10.0, 11.0]),
        ("10, 11", [10.0, 11.0]),
        (7, [7.0]),
        (7.5, [7.5]),
        ("0", []),
        ("0.5", []),
        ("Oneshot", []),
        ("One-Shot (Part 2)", []),
        ("Extra", []),
        ("", []),
        ("Vol.3", []),
        ("Vol 3 Ch 4", [4.0]),
        ("20241", []),
        (None, []),
        (True, []),
        ({"x": 1}, []),
    ],
)
def test_parse_chapter_numbers(raw: Any, expected: list[float]) -> None:
    assert parse_chapter_numbers(raw) == expected


# -- latest chapter ---------------------------------------------------------------------


async def test_latest_chapter_is_the_highest_number_not_a_row_count(
    mu: MangaUpdatesProvider, api: Api
) -> None:
    latest = await mu.latest_chapter(OP, MediaType.MANGA)
    assert latest is not None
    assert latest.provider == "mangaupdates"
    # series.latest_chapter says 1123; two groups released 1123 on different days
    assert latest.number == 1123
    assert latest.released_at == datetime(2026, 12, 10, tzinfo=UTC)  # the earlier of the two
    numbers = [r.number for r in latest.releases]
    assert numbers == [1123, 1122.5, 1122, 1121]  # distinct, newest first, no 0 / one-shot
    assert 77 not in numbers  # another series' release is filtered out by id
    assert [r.number for r in latest.releases if r.released_at is None] == []
    release_request = [r for r in api.requests if r.url.path.endswith("/releases/search")][0]
    body = json.loads(release_request.content)
    assert body["search"] == "One Piece" and body["perpage"] == 100


async def test_latest_chapter_keeps_decimals_from_the_release_list(
    mu: MangaUpdatesProvider,
) -> None:
    latest = await mu.latest_chapter(NEW, MediaType.MANGA)
    assert latest is not None
    assert latest.number == 12.5  # the series record has none, the release list does
    assert latest.released_at == datetime(2026, 12, 1, tzinfo=UTC)


async def test_series_number_beats_older_releases_and_dates_fall_back(
    mu: MangaUpdatesProvider,
) -> None:
    latest = await mu.latest_chapter(COMPLETE, MediaType.MANGA)  # no matching releases
    assert latest is not None and latest.number == 12 and latest.releases == ()
    assert latest.released_at == datetime(2026, 12, 6, 8, tzinfo=UTC)  # series last_updated


async def test_volume_restart_numbering_declines(mu: MangaUpdatesProvider) -> None:
    assert await mu.latest_chapter(RESTART, MediaType.MANGA) is None


async def test_no_chapter_anywhere_is_none(mu: MangaUpdatesProvider) -> None:
    assert await mu.latest_chapter(WEIRD, MediaType.MANGA) is None


async def test_release_list_failure_degrades_to_the_series_number(
    mu: MangaUpdatesProvider, api: Api
) -> None:
    api.fail_releases = True
    mu._http._retries = 0
    latest = await mu.latest_chapter(OP, MediaType.MANGA)
    assert latest is not None and latest.number == 1123 and latest.releases == ()
    assert latest.released_at == datetime(2026, 12, 6, 8, tzinfo=UTC)


async def test_malformed_release_list_degrades(api: Api) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/releases/search"):
            return httpx.Response(200, json={"results": ["bad"]})
        return api(request)

    latest = await make(handler).latest_chapter(OP, MediaType.MANGA)
    assert latest is not None and latest.number == 1123


async def test_latest_chapter_unknown_series_is_not_found(mu: MangaUpdatesProvider) -> None:
    with pytest.raises(NotFound):
        await mu.latest_chapter(UNKNOWN, MediaType.MANGA)


async def test_site_number_outside_the_chapter_range_is_ignored() -> None:
    body = {"series_id": 8, "title": "Years", "latest_chapter": 2025.0 * 10}
    provider = make(
        lambda r: httpx.Response(
            200, json={"results": []} if r.url.path.endswith("search") else body
        )
    )
    assert await provider.latest_chapter("8", MediaType.MANGA) is None


async def test_other_methods_are_unsupported_here(mu: MangaUpdatesProvider) -> None:
    assert await mu.get_units(OP, MediaType.MANGA) == []
    with pytest.raises(UnsupportedOperation):
        await mu.recommendations(OP, MediaType.MANGA)


async def test_anime_is_rejected(mu: MangaUpdatesProvider) -> None:
    from lumtracker.providers import UnsupportedMediaType

    with pytest.raises(UnsupportedMediaType):
        await mu.latest_chapter(OP, MediaType.ANIME)


def test_small_helpers_tolerate_odd_input() -> None:
    assert mangaupdates._volume(None) is None and mangaupdates._volume(True) is None
    assert mangaupdates._volume("Vol. 3") == "3" and mangaupdates._volume("none") is None
    assert mangaupdates._clean_description(None) is None
    assert mangaupdates._clean_description("   ") is None
    assert mangaupdates._parse_date(None) is None and mangaupdates._parse_date(" ") is None
    assert mangaupdates._parse_date("garbage") is None
    assert mangaupdates._parse_date("2026-12-10T08:00:00+02:00") == datetime(
        2026, 12, 10, 6, tzinfo=UTC
    )
    assert mangaupdates._parse_date("2026-12-10") == datetime(2026, 12, 10, tzinfo=UTC)
    assert mangaupdates._parse_date("2026-12-10 junk") == datetime(2026, 12, 10, tzinfo=UTC)
    assert mangaupdates._parse_date("2026-99-10 junk") is None


async def test_details_skip_unusable_author_entries() -> None:
    body = {
        "series_id": 9,
        "title": "Credits",
        "authors": ["bare", {"name": "  "}, {"name": "A Writer", "type": "Author"}],
    }
    provider = make(lambda r: httpx.Response(200, json=body))
    details = await provider.get("9", MediaType.MANGA)
    assert [c.name for c in details.credits] == ["A Writer"]
