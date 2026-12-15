"""BGG collection and plays parsers and client calls (hand-written XML, no network)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx
import pytest

from lumtracker.games.bgg import (
    BggClient,
    CollectionQueued,
    parse_collection,
    parse_plays,
)
from lumtracker.providers import NotFound, ProviderConfigError, ProviderError, ProviderUnavailable
from lumtracker.providers.client import RateLimiter

FIX = Path(__file__).parent / "fixtures" / "bgg"


def text(name: str) -> str:
    return (FIX / name).read_text()


def xml(name: str, status: int = 200) -> httpx.Response:
    return httpx.Response(status, content=(FIX / name).read_bytes())


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[BggClient, list[httpx.Request], Clock]:
    seen: list[httpx.Request] = []
    clock = Clock()

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = BggClient(
        "token",
        transport=httpx.MockTransport(wrapped),
        clock=clock,
        sleep=clock.sleep,
        rate_limiter=RateLimiter(1000, 1.0, clock=clock, sleep=clock.sleep),
    )
    return client, seen, clock


# --- parsers ---------------------------------------------------------------------------------


def test_parse_collection_reads_games_and_skips_broken_items() -> None:
    items = parse_collection(text("collection.xml"))
    assert [(i.bgg_id, i.name) for i in items] == [
        (13, "CATAN"),
        (230802, "Azul"),
        (30549, "Pandemic"),
    ]
    catan, azul, pandemic = items
    assert (catan.year, catan.image_url, catan.min_players, catan.max_players) == (
        1995,
        "https://cf.geekdo-images.com/catan.jpg",
        3,
        4,
    )
    assert (catan.playing_time, catan.num_plays, catan.is_expansion) == (90, 12, False)
    assert (
        azul.image_url is None and azul.thumbnail_url == "https://cf.geekdo-images.com/azul_t.jpg"
    )
    # Missing fields become None / 0, never errors.
    assert (pandemic.year, pandemic.image_url, pandemic.min_players, pandemic.num_plays) == (
        None,
        None,
        None,
        0,
    )


def test_parse_collection_queued_message_and_errors() -> None:
    with pytest.raises(CollectionQueued):
        parse_collection(text("queued.xml"))
    with pytest.raises(NotFound):
        parse_collection(text("collection_invalid_user.xml"))
    with pytest.raises(ProviderError, match="not valid XML"):
        parse_collection("<items")
    with pytest.raises(ProviderError, match="DTD"):
        parse_collection(text("entity_attack.xml"))
    with pytest.raises(ProviderError, match="no <items>"):
        parse_collection("<plays/>")


def test_parse_plays_page_one_fields() -> None:
    page = parse_plays(text("plays_page1.xml"))
    assert (page.username, page.total, page.page, page.skipped) == ("jeroenlam", 150, 1, 0)
    first, second = page.plays
    assert (first.play_id, first.played_on, first.quantity, first.length) == (
        1001,
        date(2024, 3, 2),
        1,
        90,
    )
    assert (first.location, first.comments, first.incomplete, first.no_win_stats) == (
        "Home",
        "Great game, close finish.",
        False,
        False,
    )
    assert (first.game_id, first.game_name) == (13, "CATAN")
    me, anna, bob = first.players
    assert (me.name, me.username, me.user_id, me.score, me.win, me.color) == (
        "Jeroen",
        "jeroenlam",
        42,
        10.0,
        True,
        "red",
    )
    assert (anna.username, anna.new, anna.win, anna.score) == (None, True, False, 7.0)
    assert bob.color is None
    # nowinstats, quantity and empty length/location.
    assert (second.quantity, second.length, second.location, second.no_win_stats) == (
        3,
        None,
        None,
        True,
    )
    assert second.players[1].score is None and second.players[1].score_text is None


def test_parse_plays_edge_cases() -> None:
    page = parse_plays(text("plays_page2.xml"))
    # The video game is skipped; the others stay, even the one without a date or players.
    assert page.skipped == 1
    assert [p.play_id for p in page.plays] == [1003, 1004, 1006]
    no_date, incomplete, scores = page.plays
    assert no_date.played_on is None
    assert incomplete.incomplete and incomplete.players == () and incomplete.length is None
    # Non-numeric scores are kept as text, with no number.
    assert [(p.score_text, p.score) for p in scores.players] == [
        ("A+", None),
        ("12.5", 12.5),
        (None, None),
        ("3", 3.0),
    ]


def test_parse_plays_errors() -> None:
    with pytest.raises(NotFound):
        parse_plays(text("plays_invalid_user.xml"))
    with pytest.raises(ProviderError, match="no <plays>"):
        parse_plays(text("collection.xml"))
    assert parse_plays('<plays total="0" page="1"/>').plays == ()


# --- client ----------------------------------------------------------------------------------


async def test_collection_request_and_result() -> None:
    client, seen, _ = make(lambda r: xml("collection.xml"))
    items = await client.collection("jeroenlam")
    assert len(items) == 3
    req = seen[0]
    assert req.url.path == "/xmlapi2/collection"
    assert dict(req.url.params) == {
        "username": "jeroenlam",
        "own": "1",
        "subtype": "boardgame",
        "stats": "1",
    }
    assert req.headers["Authorization"] == "Bearer token"


async def test_collection_retries_while_queued_then_succeeds() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return xml("queued.xml", 202) if calls < 3 else xml("collection.xml")

    client, _, clock = make(handler)
    assert len(await client.collection("jeroenlam")) == 3
    assert calls == 3 and clock.sleeps == [2.0, 4.0]


async def test_collection_gives_up_with_try_again_later() -> None:
    client, seen, clock = make(lambda r: xml("queued.xml", 202))
    with pytest.raises(ProviderUnavailable, match="try again later"):
        await client.collection("jeroenlam")
    assert len(seen) == 5 and clock.sleeps == [2.0, 4.0, 8.0, 16.0]


async def test_unknown_user_maps_to_not_found() -> None:
    client, _, _ = make(lambda r: xml("collection_invalid_user.xml"))
    with pytest.raises(NotFound):
        await client.collection("nobody")
    client, _, _ = make(lambda r: httpx.Response(400, text="Invalid username"))
    with pytest.raises(NotFound):
        await client.plays("nobody")


async def test_user_calls_are_not_cached() -> None:
    client, seen, _ = make(lambda r: xml("plays_page1.xml"))
    await client.plays("jeroenlam")
    await client.plays("jeroenlam")
    assert len(seen) == 2


async def test_plays_params_and_pagination_args() -> None:
    client, seen, _ = make(lambda r: xml("plays_page2.xml"))
    page = await client.plays("jeroenlam", 2, mindate=date(2024, 1, 1), maxdate=date(2024, 12, 31))
    assert page.page == 2
    params = seen[0].url.params
    assert seen[0].url.path == "/xmlapi2/plays"
    assert (params["page"], params["mindate"], params["maxdate"], params["username"]) == (
        "2",
        "2024-01-01",
        "2024-12-31",
        "jeroenlam",
    )


async def test_user_calls_without_token_raise_config_error() -> None:
    client = BggClient("")
    with pytest.raises(ProviderConfigError):
        await client.collection("x")
    with pytest.raises(ProviderConfigError):
        await client.plays("x")


async def test_rejected_token_is_a_config_error() -> None:
    client, _, _ = make(lambda r: httpx.Response(401))
    with pytest.raises(ProviderConfigError, match="rejected"):
        await client.collection("x")
