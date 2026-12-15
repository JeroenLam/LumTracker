"""Streaming availability: TMDB watch providers, the ``watch_region`` preference, the endpoint.

The sandbox cannot reach TMDB, so ``tests/fixtures/tmdb/watch_*.json`` are written by hand to
match TMDB's documented ``/watch/providers`` shape (not recordings). Requests are answered by
an ``httpx.MockTransport``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from lumtracker.config import ProviderConfig
from lumtracker.models import ExternalId, Media, MediaFormat, MediaType
from lumtracker.providers import (
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderRegistry,
    UnsupportedOperation,
)
from lumtracker.providers.sources.tmdb import TMDBProvider
from lumtracker.watch.regions import REGIONS, normalize_region

FIXTURES = Path(__file__).parent / "fixtures" / "tmdb"
KEY = "0123456789abcdef0123456789abcdef"


def fx(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Api:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status: int | None = None
        self.raises: Exception | None = None
        self.docs: dict[str, Any] = {
            "movie/603/watch/providers": fx("watch_movie_603.json"),
            "tv/95396/watch/providers": fx("watch_tv_95396.json"),
            "movie/999001/watch/providers": fx("watch_empty.json"),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        if self.status is not None:
            return httpx.Response(self.status, json={"success": False})
        path = request.url.path.removeprefix("/3/")
        if path in self.docs:
            return httpx.Response(200, json=self.docs[path])
        return httpx.Response(404, json=fx("not_found.json"))


@pytest.fixture
def api() -> Api:
    return Api()


def provider(api: Callable[[httpx.Request], httpx.Response]) -> TMDBProvider:
    p = TMDBProvider({"api_key": KEY}, transport=httpx.MockTransport(api))

    async def instant(_: float) -> None:
        return None

    p._http._sleep = instant
    return p


# -- provider -------------------------------------------------------------------------------


async def test_normal_response_is_grouped_and_cleaned(api: Api) -> None:
    got = await provider(api).watch_providers("603", MediaType.MOVIE, "us")
    assert got.region == "US"
    assert got.link == "https://www.themoviedb.org/movie/603-the-matrix/watch?locale=US"
    assert [p.name for p in got.flatrate] == ["Max", "Netflix"]
    assert (
        got.flatrate[1].logo_url == "https://image.tmdb.org/t/p/w92/t2yyOv40HZeVlLjYsCsPHnWLk4W.jpg"
    )
    assert [p.name for p in got.ads] == ["Tubi TV"]
    assert [p.name for p in got.free] == ["Plex"]
    assert [p.name for p in got.rent] == ["Apple TV"]  # duplicate id dropped
    assert [p.name for p in got.buy] == ["Apple TV", "Google Play Movies"]  # no-id entry skipped
    assert got.buy[1].logo_url is None
    assert got.attribution == "Streaming data provided by JustWatch"
    assert not got.is_empty
    assert api.requests[0].url.path == "/3/movie/603/watch/providers"


async def test_series_uses_the_tv_endpoint(api: Api) -> None:
    got = await provider(api).watch_providers("95396", MediaType.SERIES, "US")
    assert [p.name for p in got.flatrate] == ["Apple TV+"]
    assert api.requests[0].url.path == "/3/tv/95396/watch/providers"


async def test_missing_region_and_empty_results(api: Api) -> None:
    p = provider(api)
    missing = await p.watch_providers("603", MediaType.MOVIE, "JP")
    assert missing.is_empty
    assert missing.link is None
    assert missing.region == "JP"
    empty = await p.watch_providers("999001", MediaType.MOVIE, "US")
    assert empty.is_empty


async def test_insecure_link_is_dropped(api: Api) -> None:
    got = await provider(api).watch_providers("603", MediaType.MOVIE, "FR")
    assert got.link is None
    assert got.is_empty


async def test_responses_are_cached_across_regions(api: Api) -> None:
    p = provider(api)
    await p.watch_providers("603", MediaType.MOVIE, "US")
    await p.watch_providers("603", MediaType.MOVIE, "DE")
    await p.watch_providers("603", MediaType.MOVIE, "US")
    assert len(api.requests) == 1  # one cached document serves every region
    assert (await p.watch_providers("603", MediaType.MOVIE, "DE")).flatrate[0].name == "Netflix"


async def test_cache_lasts_twelve_hours(api: Api) -> None:
    now = [1000.0]
    p = provider(api)
    p._http._cache._clock = lambda: now[0]  # type: ignore[union-attr]
    await p.watch_providers("603", MediaType.MOVIE, "US")
    now[0] += 11 * 3600
    await p.watch_providers("603", MediaType.MOVIE, "US")
    assert len(api.requests) == 1
    now[0] += 2 * 3600
    await p.watch_providers("603", MediaType.MOVIE, "US")
    assert len(api.requests) == 2


async def test_unknown_id_and_bad_id(api: Api) -> None:
    p = provider(api)
    with pytest.raises(NotFound):
        await p.watch_providers("1", MediaType.MOVIE, "US")
    with pytest.raises(NotFound):
        await p.watch_providers("abc", MediaType.MOVIE, "US")


async def test_default_provider_capability_is_unsupported() -> None:
    from lumtracker.providers.sources.jikan import JikanProvider

    assert not JikanProvider.capabilities.has_watch_providers
    with pytest.raises(UnsupportedOperation):
        await MetadataProvider.watch_providers(JikanProvider(), "1", MediaType.ANIME, "US")


def test_capability_flag_and_implementation_must_agree() -> None:
    from lumtracker.providers.registry import check_discovery_support

    class Flagged(MetadataProvider):
        name = "flagged"
        display_name = "Flagged"
        capabilities = ProviderCapabilities(
            media_types=frozenset({MediaType.MOVIE}), has_watch_providers=True
        )  # claims watch providers, implements none

        async def search(self, query: str, media_type: MediaType, *, limit: int = 20) -> list[Any]:
            return []

        async def get(self, external_id: str, media_type: MediaType) -> Any:
            raise NotImplementedError

    with pytest.raises(ValueError, match="watch_providers"):
        check_discovery_support(Flagged)
    check_discovery_support(TMDBProvider)
    assert TMDBProvider.capabilities.has_watch_providers


def test_region_table() -> None:
    assert all(len(code) == 2 and code.isupper() for code in REGIONS)
    assert normalize_region(" de ") == "DE"
    assert normalize_region("ZZ") is None
    assert normalize_region("USA") is None


def test_regions_endpoint_lists_named_regions_sorted(auth_client: TestClient) -> None:
    body = auth_client.get("/api/watch/regions").json()
    assert {"code": "US", "name": "United States"} in body
    assert [r["name"] for r in body] == sorted(r["name"] for r in body)
    assert {r["code"] for r in body} == set(REGIONS)


def test_regions_endpoint_requires_login(client: TestClient) -> None:
    assert client.get("/api/watch/regions").status_code == 401


# -- preference -----------------------------------------------------------------------------


def test_region_preference_roundtrip(auth_client: TestClient) -> None:
    assert auth_client.get("/api/me/preferences").json()["watch_region"] is None
    r = auth_client.patch("/api/me/preferences", json={"watch_region": "de"})
    assert r.status_code == 200
    assert r.json() == {
        "title_language": "english",
        "watch_region": "DE",
        "ui_mode": "auto",
        "hidden_modules": [],
    }
    # An unrelated patch keeps it; null clears it.
    auth_client.patch("/api/me/preferences", json={"title_language": "native"})
    assert auth_client.get("/api/me/preferences").json()["watch_region"] == "DE"
    r = auth_client.patch("/api/me/preferences", json={"watch_region": None})
    assert r.json()["watch_region"] is None
    assert r.json()["title_language"] == "native"


@pytest.mark.parametrize("value", ["ZZ", "USA", "", "1", "U", 12])
def test_region_preference_validation(auth_client: TestClient, value: Any) -> None:
    auth_client.patch("/api/me/preferences", json={"watch_region": "FR"})
    r = auth_client.patch("/api/me/preferences", json={"watch_region": value})
    assert r.status_code == 422
    assert auth_client.get("/api/me/preferences").json()["watch_region"] == "FR"


# -- endpoint -------------------------------------------------------------------------------


def run(c: TestClient, fn: Callable[[Any], Any]) -> Any:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def go() -> Any:
        async with factory() as s:
            out = await fn(s)
            await s.commit()
            return out

    return c.portal.call(go)  # type: ignore[union-attr]


def make_media(c: TestClient, media_type: MediaType, tmdb_id: str | None) -> int:
    async def fn(s: Any) -> int:
        media = Media(media_type=media_type, format=MediaFormat.TV, title="Work")
        s.add(media)
        await s.flush()
        if tmdb_id is not None:
            s.add(
                ExternalId(
                    media_id=media.id, media_type=media_type, provider="tmdb", external_id=tmdb_id
                )
            )
        return int(media.id)

    return int(run(c, fn))


def install(c: TestClient, api: Api, *, key: str | None = KEY, enabled: bool = True) -> None:
    options = {"api_key": key} if key else {}
    c.app.state.providers = ProviderRegistry(  # type: ignore[attr-defined]
        {"tmdb": ProviderConfig.model_validate({"enabled": enabled, **options})},
        {"tmdb": TMDBProvider},
        factory=lambda cls, opts: cls(opts, transport=httpx.MockTransport(api)),  # type: ignore[call-arg]
    )


@pytest.fixture
def movie(auth_client: TestClient, api: Api) -> int:
    install(auth_client, api)
    return make_media(auth_client, MediaType.MOVIE, "603")


def test_requires_login(client: TestClient) -> None:
    assert client.get("/api/media/1/watch").status_code == 401


def test_unknown_media_is_404(auth_client: TestClient) -> None:
    assert auth_client.get("/api/media/999/watch?region=US").status_code == 404


def test_endpoint_returns_groups(auth_client: TestClient, movie: int) -> None:
    r = auth_client.get(f"/api/media/{movie}/watch?region=us")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["region"] == "US"
    assert body["reason"] is None
    assert body["attribution"] == "Streaming data provided by JustWatch"
    assert body["link"].startswith("https://www.themoviedb.org/movie/603")
    assert [p["name"] for p in body["flatrate"]] == ["Max", "Netflix"]
    assert body["flatrate"][1] == {
        "id": 8,
        "name": "Netflix",
        "logo_url": "https://image.tmdb.org/t/p/w92/t2yyOv40HZeVlLjYsCsPHnWLk4W.jpg",
    }
    for group in ("rent", "buy", "free", "ads"):
        assert body[group]


def test_endpoint_defaults_to_the_saved_region(auth_client: TestClient, movie: int) -> None:
    auth_client.patch("/api/me/preferences", json={"watch_region": "DE"})
    body = auth_client.get(f"/api/media/{movie}/watch").json()
    assert body["region"] == "DE"
    assert [p["name"] for p in body["flatrate"]] == ["Netflix"]
    # An explicit region wins over the preference.
    assert auth_client.get(f"/api/media/{movie}/watch?region=US").json()["region"] == "US"


def test_no_region_set_is_not_an_error(auth_client: TestClient, movie: int, api: Api) -> None:
    body = auth_client.get(f"/api/media/{movie}/watch").json()
    assert body["region"] is None
    assert body["reason"] == "region not set"
    assert body["flatrate"] == []
    assert api.requests == []


def test_invalid_region_is_422(auth_client: TestClient, movie: int) -> None:
    assert auth_client.get(f"/api/media/{movie}/watch?region=ZZ").status_code == 422


def test_region_without_availability_is_empty(auth_client: TestClient, movie: int) -> None:
    body = auth_client.get(f"/api/media/{movie}/watch?region=JP").json()
    assert body["region"] == "JP"
    assert body["reason"] is None
    assert all(body[g] == [] for g in ("flatrate", "rent", "buy", "free", "ads"))
    assert body["link"] is None


def test_empty_result(auth_client: TestClient, api: Api) -> None:
    install(auth_client, api)
    media = make_media(auth_client, MediaType.MOVIE, "999001")
    body = auth_client.get(f"/api/media/{media}/watch?region=US").json()
    assert body["flatrate"] == [] and body["reason"] is None


def test_series(auth_client: TestClient, api: Api) -> None:
    install(auth_client, api)
    media = make_media(auth_client, MediaType.SERIES, "95396")
    body = auth_client.get(f"/api/media/{media}/watch?region=US").json()
    assert [p["name"] for p in body["flatrate"]] == ["Apple TV+"]


def test_media_without_a_tmdb_id(auth_client: TestClient, api: Api) -> None:
    install(auth_client, api)
    anime = make_media(auth_client, MediaType.ANIME, None)
    body = auth_client.get(f"/api/media/{anime}/watch?region=US").json()
    assert body["reason"] == "no TMDB id"
    assert body["flatrate"] == []
    assert api.requests == []


def test_missing_api_key(auth_client: TestClient, api: Api) -> None:
    install(auth_client, api, key=None)
    media = make_media(auth_client, MediaType.MOVIE, "603")
    r = auth_client.get(f"/api/media/{media}/watch?region=US")
    assert r.status_code == 200
    assert "api_key" in r.json()["reason"]
    assert KEY not in r.text
    assert api.requests == []


def test_source_turned_off_in_config(auth_client: TestClient, api: Api) -> None:
    install(auth_client, api, enabled=False)
    media = make_media(auth_client, MediaType.MOVIE, "603")
    reason = auth_client.get(f"/api/media/{media}/watch?region=US").json()["reason"]
    assert "turned off" in reason


def test_user_disabled_source(auth_client: TestClient, movie: int, api: Api) -> None:
    assert auth_client.put("/api/sources/tmdb", json={"enabled": False}).status_code == 200
    body = auth_client.get(f"/api/media/{movie}/watch?region=US").json()
    assert body["reason"] == "source disabled"
    assert body["flatrate"] == []
    assert api.requests == []
    auth_client.put("/api/sources/tmdb", json={"enabled": True})
    assert auth_client.get(f"/api/media/{movie}/watch?region=US").json()["reason"] is None


def test_other_users_source_choice_does_not_leak(auth_client: TestClient, movie: int) -> None:
    auth_client.post("/api/users", json={"username": "bob", "password": "correct horse battery"})
    auth_client.put("/api/sources/tmdb", json={"enabled": False})
    auth_client.post("/api/auth/logout")
    auth_client.post(
        "/api/auth/login", json={"username": "bob", "password": "correct horse battery"}
    )
    assert auth_client.get(f"/api/media/{movie}/watch?region=US").json()["reason"] is None


def test_unknown_at_tmdb_is_empty_not_error(auth_client: TestClient, api: Api) -> None:
    install(auth_client, api)
    media = make_media(auth_client, MediaType.MOVIE, "1")
    body = auth_client.get(f"/api/media/{media}/watch?region=US").json()
    assert body["reason"] == "not found at TMDB"


def test_provider_outage_is_502(auth_client: TestClient, movie: int, api: Api) -> None:
    api.status = 503
    r = auth_client.get(f"/api/media/{movie}/watch?region=US")
    assert r.status_code == 502
    assert KEY not in r.text


def test_provider_timeout_is_504(auth_client: TestClient, api: Api) -> None:
    import asyncio

    class Slow(TMDBProvider):
        async def watch_providers(self, *args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(5)

    auth_client.app.state.providers = ProviderRegistry(  # type: ignore[attr-defined]
        {"tmdb": ProviderConfig.model_validate({"api_key": KEY})}, {"tmdb": Slow}
    )
    auth_client.app.state.settings.aggregation.provider_timeout = 0.05  # type: ignore[attr-defined]
    media = make_media(auth_client, MediaType.MOVIE, "603")
    assert auth_client.get(f"/api/media/{media}/watch?region=US").status_code == 504


def test_endpoint_caches_through_the_provider(
    auth_client: TestClient, movie: int, api: Api
) -> None:
    for region in ("US", "DE", "US"):
        assert auth_client.get(f"/api/media/{movie}/watch?region={region}").status_code == 200
    assert len(api.requests) == 1
