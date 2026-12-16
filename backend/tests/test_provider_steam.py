"""Steam store provider (issue #92). No network: hand-written responses replayed via MockTransport.

The JSON below is hand-written from what the public store endpoints are known to return, not
recorded; the development sandbox cannot reach the Steam store (see docs/providers/steam.md).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from lumtracker.models.enums import MediaType
from lumtracker.providers import (
    MetadataProvider,
    NotFound,
    ProviderError,
    ProviderRegistry,
    ProviderUnavailable,
    RateLimited,
    UnsupportedMediaType,
)
from lumtracker.providers.registry import registered_provider_classes
from lumtracker.providers.sources.steam import (
    SteamProvider,
    parse_app_details,
    parse_store_search,
    store_url,
)

SEARCH = {
    "total": 4,
    "items": [
        {"type": "app", "name": "Portal 2", "id": 620, "tiny_image": "https://x/620.jpg"},
        # Packages and bundles carry package ids, never app ids: they are not hits.
        {"type": "sub", "name": "Portal Bundle", "id": 9999},
        {"type": "app", "name": "Portal", "id": 400},
        {"type": "app", "name": "Portal 2", "id": 620},  # duplicate
    ],
}

PORTAL_2 = {
    "620": {
        "success": True,
        "data": {
            "type": "game",
            "name": "Portal 2",
            "steam_appid": 620,
            "is_free": False,
            "header_image": "https://cdn.akamai.steamstatic.com/steam/apps/620/header.jpg",
            "release_date": {"coming_soon": False, "date": "Apr 18, 2011"},
            "developers": ["Valve"],
            "categories": [
                {"id": 2, "description": "Single-player"},
                {"id": 1, "description": "Multi-player"},
                {"id": 1, "description": "Multi-player"},
            ],
        },
    }
}

FREE_GAME = {
    "570": {
        "success": True,
        "data": {
            "type": "game",
            "name": "Dota 2",
            "steam_appid": 570,
            "is_free": True,
            "release_date": {"coming_soon": False, "date": "Jul 9, 2013"},
        },
    }
}


def store(handler: Callable[[httpx.Request], httpx.Response]) -> tuple[SteamProvider, list[Any]]:
    seen: list[httpx.Request] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    provider = SteamProvider({"retries": 0}, transport=httpx.MockTransport(transport))
    return provider, seen


def json_response(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


# --- parsing -----------------------------------------------------------------------------


def test_search_keeps_apps_only_in_store_order_without_duplicates() -> None:
    hits = parse_store_search(SEARCH)
    assert [(h.app_id, h.name) for h in hits] == [(620, "Portal 2"), (400, "Portal")]


def test_search_empty_and_odd_items() -> None:
    assert parse_store_search({"total": 0, "items": []}) == []
    assert parse_store_search({"total": 0}) == []
    odd = {
        "items": [
            "x",
            {"id": "7", "name": "Text id"},
            {"id": 0, "name": "Zero"},
            {"id": 5, "name": "   "},
            {"id": 6, "name": "Ok", "type": "app"},
        ]
    }
    assert [(h.app_id, h.name) for h in parse_store_search(odd)] == [(6, "Ok")]


def test_search_rejects_a_non_object_response() -> None:
    with pytest.raises(ProviderError):
        parse_store_search(["not", "an", "object"])
    with pytest.raises(ProviderError):
        parse_store_search({"items": "nope"})


def test_app_details_of_a_game() -> None:
    d = parse_app_details(PORTAL_2, 620)
    assert (d.app_id, d.name, d.app_type, d.is_free) == (620, "Portal 2", "game", False)
    assert d.year == 2011
    assert d.image_url == "https://cdn.akamai.steamstatic.com/steam/apps/620/header.jpg"
    assert d.developers == ("Valve",)
    # Categories are de-duplicated, in the store's order; the store gives no player counts.
    assert d.categories == ("Single-player", "Multi-player")
    assert store_url(620) == "https://store.steampowered.com/app/620/"


def test_free_game_without_developers_or_categories() -> None:
    d = parse_app_details(FREE_GAME, 570)
    assert d.is_free is True and d.year == 2013
    assert d.developers == () and d.categories == ()
    assert d.image_url is None


@pytest.mark.parametrize(
    ("release", "year"),
    [
        ({"coming_soon": True, "date": "Coming soon"}, None),
        ({"coming_soon": False, "date": ""}, None),
        ({"coming_soon": True, "date": "Q3 2027"}, 2027),
        ({}, None),
        ("not a dict", None),
    ],
)
def test_release_year_is_taken_from_the_date_or_left_empty(release: Any, year: int | None) -> None:
    body = {"type": "game", "name": "Later", "release_date": release}
    assert parse_app_details({"1": {"success": True, "data": body}}, 1).year == year


def test_missing_optional_fields_become_none() -> None:
    d = parse_app_details({"3": {"success": True, "data": {"name": "Bare"}}}, 3)
    assert d.app_type is None and d.image_url is None and d.year is None
    assert d.developers == () and d.categories == ()


def test_only_https_header_images_are_kept() -> None:
    body = {"name": "X", "header_image": "http://insecure/x.jpg"}
    assert parse_app_details({"4": {"success": True, "data": body}}, 4).image_url is None


def test_unknown_app_is_not_found() -> None:
    with pytest.raises(NotFound):
        parse_app_details({"999999999": {"success": False}}, 999999999)


def test_null_entry_means_throttled_so_unavailable() -> None:
    with pytest.raises(ProviderUnavailable):
        parse_app_details({"620": None}, 620)
    with pytest.raises(ProviderUnavailable):
        parse_app_details({}, 620)


def test_malformed_details_are_provider_errors() -> None:
    with pytest.raises(ProviderError):
        parse_app_details(["x"], 620)
    with pytest.raises(ProviderError):
        parse_app_details({"620": "x"}, 620)
    with pytest.raises(ProviderError):
        parse_app_details({"620": {"success": True, "data": {"type": "game"}}}, 620)
    with pytest.raises(NotFound):
        parse_app_details({"620": {"success": True, "data": None}}, 620)


def test_dlc_keeps_its_type_so_the_games_api_can_refuse_it() -> None:
    dlc = {"5": {"success": True, "data": {"type": "dlc", "name": "Extra"}}}
    assert parse_app_details(dlc, 5).app_type == "dlc"


# --- HTTP client: requests, mapping, caching ----------------------------------------------


async def test_search_store_sends_term_and_language() -> None:
    provider, seen = store(lambda r: json_response(SEARCH))
    hits = await provider.search_store("  portal  ", limit=1)
    assert [h.app_id for h in hits] == [620]
    req = seen[0]
    assert req.url.host == "store.steampowered.com" and req.url.path == "/api/storesearch/"
    assert req.url.params["term"] == "portal" and req.url.params["l"] == "english"
    await provider.aclose()


async def test_blank_query_makes_no_request() -> None:
    provider, seen = store(lambda r: json_response(SEARCH))
    assert await provider.search_store("   ") == []
    assert seen == []
    await provider.aclose()


async def test_app_details_sends_the_app_id_and_caches_the_answer() -> None:
    provider, seen = store(lambda r: json_response(PORTAL_2))
    first = await provider.app_details(620)
    second = await provider.app_details(620)
    assert first == second and first.name == "Portal 2"
    assert len(seen) == 1  # the second call came from the cache
    assert seen[0].url.path == "/api/appdetails" and seen[0].url.params["appids"] == "620"
    await provider.aclose()


async def test_non_positive_app_id_is_not_found_without_a_request() -> None:
    provider, seen = store(lambda r: json_response(PORTAL_2))
    with pytest.raises(NotFound):
        await provider.app_details(0)
    with pytest.raises(NotFound):
        await provider.app_details(True)
    assert seen == []
    await provider.aclose()


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (429, RateLimited),
        (500, ProviderUnavailable),
        (503, ProviderUnavailable),
        (404, NotFound),
        (400, ProviderError),
    ],
)
async def test_http_errors_are_mapped(status: int, error: type[Exception]) -> None:
    provider, _ = store(lambda r: httpx.Response(status))
    with pytest.raises(error):
        await provider.app_details(620)
    await provider.aclose()


async def test_network_failure_is_unavailable() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    provider, _ = store(down)
    with pytest.raises(ProviderUnavailable):
        await provider.search_store("portal")
    await provider.aclose()


async def test_invalid_json_is_a_provider_error() -> None:
    provider, _ = store(lambda r: httpx.Response(200, content=b"<html>oops"))
    with pytest.raises(ProviderError):
        await provider.search_store("portal")
    await provider.aclose()


async def test_probe_searches_once_and_reports_failures() -> None:
    provider, seen = store(lambda r: json_response(SEARCH))
    await provider.probe()
    assert seen[0].url.params["term"] == "portal"
    await provider.aclose()

    broken, _ = store(lambda r: httpx.Response(503))
    with pytest.raises(ProviderUnavailable):
        await broken.probe()
    await broken.aclose()


# --- the metadata interface and the registry ---------------------------------------------


async def test_steam_serves_no_media_type() -> None:
    provider, seen = store(lambda r: json_response(SEARCH))
    assert provider.capabilities.media_types == frozenset()
    with pytest.raises(UnsupportedMediaType):
        await provider.search("portal", MediaType.MOVIE)
    with pytest.raises(UnsupportedMediaType):
        await provider.get("620", MediaType.BOOK)
    assert seen == []
    await provider.aclose()


def test_steam_is_registered_enabled_by_default_and_listed_without_media_types() -> None:
    assert registered_provider_classes()["steam"] is SteamProvider
    registry = ProviderRegistry({}, classes={"steam": SteamProvider})
    (entry,) = registry.status()
    assert entry["name"] == "steam" and entry["enabled"] is True
    assert entry["media_types"] == [] and entry["requires_api_key"] is False
    # Aggregation, search and discovery ask providers by media type: Steam is never asked.
    assert registry.enabled(MediaType.MOVIE) == [] and registry.enabled(MediaType.BOOK) == []


def test_steam_can_be_switched_off_by_configuration() -> None:
    from lumtracker.config import ProviderConfig

    registry = ProviderRegistry(
        {"steam": ProviderConfig(enabled=False)}, classes={"steam": SteamProvider}
    )
    assert registry.is_enabled("steam") is False
    assert registry.status()[0]["enabled"] is False


async def test_base_class_probe_is_unsupported() -> None:
    class Plain(MetadataProvider):
        name = "plain"
        display_name = "Plain"
        capabilities = SteamProvider.capabilities

        async def search(self, query: str, media_type: MediaType, *, limit: int = 20) -> list[Any]:
            return []

        async def get(self, external_id: str, media_type: MediaType) -> Any:
            raise NotFound("x")

    from lumtracker.providers import UnsupportedOperation

    with pytest.raises(UnsupportedOperation):
        await Plain().probe()
