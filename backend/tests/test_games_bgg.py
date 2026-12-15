"""BoardGameGeek client tests. No network: hand-written XML replayed via MockTransport."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from lumtracker.config import ProviderConfig, Settings
from lumtracker.games import bgg
from lumtracker.games.bgg import BggClient, GameDetails, get_bgg_client
from lumtracker.providers import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailable,
)
from lumtracker.providers.client import RateLimiter, bypass_caches

FIX = Path(__file__).parent / "fixtures" / "bgg"
TOKEN = "sekret-token-123"


def xml(name: str, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status, content=(FIX / name).read_bytes(), headers={"Content-Type": "text/xml"}
    )


class Api:
    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def make(
    handler: Callable[[httpx.Request], httpx.Response], token: str | None = TOKEN
) -> tuple[BggClient, Api]:
    api = Api(handler)
    clock = Clock()
    client = BggClient(
        token,
        transport=httpx.MockTransport(api),
        clock=clock,
        sleep=clock.sleep,
        rate_limiter=RateLimiter(1000, 1.0, clock=clock, sleep=clock.sleep),
    )
    return client, api


async def test_search_filters_expansions_and_alternate_only_items() -> None:
    client, api = make(lambda r: xml("search_catan.xml"))
    results = await client.search("catan")
    # An item that only has a non-primary name still lists, under that name.
    assert [(r.bgg_id, r.name, r.year) for r in results] == [
        (13, "CATAN", 1995),
        (27710, "Settlers of Catan Card Game", 1996),
        (99999, "Catan Mystery", None),
    ]
    req = api.requests[0]
    assert req.url.path == "/xmlapi2/search"
    assert req.url.params["query"] == "catan" and req.url.params["type"] == "boardgame"
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert "LumTracker" in req.headers["user-agent"]
    assert not any(r.is_expansion for r in results)


async def test_search_includes_expansions_on_request() -> None:
    client, api = make(lambda r: xml("search_catan.xml"))
    results = await client.search("catan", include_expansions=True)
    assert any(r.is_expansion and r.bgg_id == 926 for r in results)
    assert api.requests[0].url.params["type"] == "boardgame,boardgameexpansion"


async def test_search_empty_and_blank() -> None:
    client, api = make(lambda r: xml("search_empty.xml"))
    assert await client.search("zzzz") == []
    assert await client.search("   ") == []
    assert len(api.requests) == 1


async def test_search_limit() -> None:
    client, _ = make(lambda r: xml("search_catan.xml"))
    assert len(await client.search("catan", limit=1)) == 1


async def test_get_details() -> None:
    client, api = make(lambda r: xml("thing_catan.xml"))
    game = await client.get(13)
    assert game.name == "CATAN" and game.alternate_names == ("Die Siedler von Catan", "Catan")
    assert game.year == 1995 and not game.is_expansion
    assert (game.min_players, game.max_players) == (3, 4)
    assert (game.playing_time, game.min_playtime, game.max_playtime) == (120, 60, 120)
    assert game.weight == 2.3 and game.rating == 7.1
    assert game.designers == ("Klaus Teuber",)
    assert game.categories == ("Economic", "Negotiation")
    assert game.image_url == "https://cf.geekdo-images.com/catan.jpg"
    assert game.thumbnail_url == "https://cf.geekdo-images.com/catan_thumb.jpg"
    assert game.description is not None
    assert "&" in game.description and "&amp;" not in game.description
    assert "<b>" not in game.description and "Trade wins games." in game.description
    assert "\n" in game.description
    req = api.requests[0]
    assert req.url.path == "/xmlapi2/thing"
    assert req.url.params["id"] == "13" and req.url.params["stats"] == "1"
    with pytest.raises(ValidationError):
        game.name = "x"


async def test_get_sparse_fields_become_none() -> None:
    client, _ = make(lambda r: xml("thing_sparse.xml"))
    game = await client.get(926)
    assert game.name == "CATAN: Seafarers" and game.is_expansion
    assert game.alternate_names == ("Seafarers",)
    assert game.year is None and game.min_players is None and game.max_players == 6
    assert game.playing_time is None and game.weight is None and game.rating is None
    assert game.description is None and game.image_url is None
    assert game.designers == () and game.categories == ()


async def test_get_unknown_id_is_not_found() -> None:
    client, _ = make(lambda r: xml("thing_empty.xml"))
    with pytest.raises(NotFound):
        await client.get(123456789)
    with pytest.raises(NotFound):
        await client.get(0)


async def test_202_then_200_retries_with_backoff() -> None:
    answers = [xml("queued.xml", 202), xml("queued.xml", 202), xml("thing_catan.xml")]
    client, api = make(lambda r: answers.pop(0))
    game = await client.get(13)
    assert isinstance(game, GameDetails) and len(api.requests) == 3


async def test_202_forever_gives_up_as_unavailable() -> None:
    client, api = make(lambda r: xml("queued.xml", 202))
    with pytest.raises(ProviderUnavailable):
        await client.get(13)
    assert len(api.requests) == 5


@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_token_is_config_error(status: int) -> None:
    client, _ = make(lambda r: httpx.Response(status, text="denied"))
    with pytest.raises(ProviderConfigError) as err:
        await client.search("catan")
    assert "manually" in str(err.value) and TOKEN not in str(err.value)
    with pytest.raises(ProviderConfigError):
        await client.get(13)


@pytest.mark.parametrize("token", [None, "", "  "])
async def test_missing_token_is_config_error_without_request(token: str | None) -> None:
    client, api = make(lambda r: xml("search_empty.xml"), token=token)
    assert not client.configured
    with pytest.raises(ProviderConfigError) as err:
        await client.search("catan")
    assert "manually" in str(err.value) and "LUMTRACKER_PROVIDERS__BGG__TOKEN" in str(err.value)
    with pytest.raises(ProviderConfigError):
        await client.get(13)
    assert api.requests == []


async def test_malformed_xml_is_provider_error() -> None:
    client, _ = make(lambda r: xml("malformed.xml"))
    with pytest.raises(ProviderError, match="not valid XML"):
        await client.search("x")


async def test_entity_expansion_is_refused() -> None:
    client, _ = make(lambda r: xml("entity_attack.xml"))
    with pytest.raises(ProviderError, match="DTD or entities"):
        await client.search("x")
    with pytest.raises(ProviderError):
        await client.get(13)


async def test_unexpected_root_and_oversized() -> None:
    client, _ = make(lambda r: httpx.Response(200, text="<html></html>"))
    with pytest.raises(ProviderError, match="no <items>"):
        await client.search("x")
    big = "<items>" + " " * bgg.MAX_XML_BYTES + "</items>"
    client, _ = make(lambda r: httpx.Response(200, text=big))
    with pytest.raises(ProviderError, match="too large"):
        await client.search("x")


async def test_server_error_is_unavailable() -> None:
    client, _ = make(lambda r: httpx.Response(503))
    with pytest.raises(ProviderUnavailable):
        await client.search("x")


async def test_cache_and_bypass() -> None:
    client, api = make(lambda r: xml("thing_catan.xml"))
    await client.get(13)
    await client.get(13)
    assert len(api.requests) == 1
    with bypass_caches():
        await client.get(13)
    assert len(api.requests) == 2
    await client.get(13)
    assert len(api.requests) == 2


def test_get_bgg_client_reads_settings_and_reuses() -> None:
    bgg.reset_bgg_client()
    settings = Settings(providers={"bgg": ProviderConfig.model_validate({"token": TOKEN})})
    client = get_bgg_client(settings)
    assert client.configured and get_bgg_client(settings) is client
    assert not get_bgg_client(Settings()).configured
    off = Settings(
        providers={"bgg": ProviderConfig.model_validate({"token": TOKEN, "enabled": False})}
    )
    assert not get_bgg_client(off).configured
    bgg.reset_bgg_client()


def test_token_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMTRACKER_PROVIDERS__BGG__TOKEN", TOKEN)
    assert bgg.bgg_token(Settings()) == TOKEN
