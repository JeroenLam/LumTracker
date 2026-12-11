"""Plex connector against a hand-written fake server (the sandbox has no real Plex Media Server).

Response shapes follow the documented/observed ``MediaContainer`` JSON of Plex Media Server
(``Directory``/``Metadata``/``Guid``); they are not recordings.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from integration_contract import IntegrationContract
from lumtracker.integrations import ConflictPolicy, Integration, SyncDirection
from lumtracker.integrations.base import MediaRef
from lumtracker.integrations.connectors.plex import PlexConfig, PlexIntegration, parse_guids
from lumtracker.integrations.errors import IntegrationError
from lumtracker.models import MediaType, ProgressSource
from mediaserver_helpers import Env

TOKEN = "plex-token-SECRET-42"
SERVER = "http://plex.test:32400"
MACHINE = "0123456789abcdef0123456789abcdef01234567"
P = ConflictPolicy
EPOCH = 1_743_537_600  # 2025-04-01T20:00:00Z


def guids(*ids: str) -> list[dict[str, str]]:
    return [{"id": i} for i in ids]


def pmovie(
    rk: int, title: str, year: int, ids: list[str], views: int = 0, last: int | None = None
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "ratingKey": str(rk),
        "title": title,
        "year": year,
        "type": "movie",
        "Guid": guids(*ids),
        "viewCount": views,
        "librarySectionID": 1,
    }
    if last:
        d["lastViewedAt"] = last
    return d


def pshow(rk: int, title: str, year: int, ids: list[str]) -> dict[str, Any]:
    return {
        "ratingKey": str(rk),
        "title": title,
        "year": year,
        "type": "show",
        "Guid": guids(*ids),
        "librarySectionID": 2,
    }


def pep(
    rk: int, show: int, season: int, num: int, views: int = 0, last: int | None = None
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "ratingKey": str(rk),
        "type": "episode",
        "grandparentRatingKey": str(show),
        "parentIndex": season,
        "index": num,
        "viewCount": views,
        "librarySectionID": 2,
    }
    if last:
        d["lastViewedAt"] = last
    return d


class FakePlex:
    def __init__(self) -> None:
        self.movies: list[dict[str, Any]] = []
        self.shows: list[dict[str, Any]] = []
        self.episodes: dict[str, list[dict[str, Any]]] = {}
        self.requests: list[httpx.Request] = []
        self.raw: dict[str, httpx.Response] = {}
        self.fail_scrobble: set[str] = set()
        self.machine = MACHINE
        self.sizes: list[int] = []

    def find(self, rk: str) -> dict[str, Any] | None:
        for it in [*self.movies, *self.shows, *(e for eps in self.episodes.values() for e in eps)]:
            if it["ratingKey"] == rk:
                return it
        return None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, q = request.url.path, dict(request.url.params)
        if path in self.raw:
            return self.raw[path]
        if path == "/identity":
            return httpx.Response(
                200,
                json={"MediaContainer": {"machineIdentifier": self.machine, "version": "1.40.1"}},
            )
        if request.headers.get("x-plex-token") != TOKEN:
            return httpx.Response(401)
        if path == "/library/sections":
            return httpx.Response(
                200,
                json={
                    "MediaContainer": {
                        "Directory": [
                            {"key": "1", "type": "movie", "title": "Films"},
                            {"key": "2", "type": "show", "title": "TV"},
                            {"key": "3", "type": "artist", "title": "Music"},
                        ]
                    }
                },
            )
        if path.startswith("/library/sections/") and path.endswith("/all"):
            items = self.movies if path.split("/")[3] == "1" else self.shows
            if "title" in q:
                items = [i for i in items if q["title"].lower() in i["title"].lower()]
            return self._page(items, q)
        if path.startswith("/library/metadata/") and path.endswith("/allLeaves"):
            return self._page(self.episodes.get(path.split("/")[3], []), q)
        if path.startswith("/library/metadata/"):
            found = self.find(path.rsplit("/", 1)[1])
            return (
                httpx.Response(200, json={"MediaContainer": {"Metadata": [found]}})
                if found
                else httpx.Response(404)
            )
        if path in ("/:/scrobble", "/:/unscrobble"):
            rk = q["key"]
            assert q["identifier"] == "com.plexapp.plugins.library"
            if rk in self.fail_scrobble:
                return httpx.Response(500)
            found = self.find(rk)
            if found is not None:
                found["viewCount"] = 1 if path == "/:/scrobble" else 0
            return httpx.Response(200, content=b"")
        return httpx.Response(404)

    def _page(self, items: list[dict[str, Any]], q: dict[str, str]) -> httpx.Response:
        start, size = (
            int(q.get("X-Plex-Container-Start", 0)),
            int(q.get("X-Plex-Container-Size", 100)),
        )
        self.sizes.append(size)
        return httpx.Response(
            200,
            json={
                "MediaContainer": {
                    "size": len(items[start : start + size]),
                    "totalSize": len(items),
                    "Metadata": items[start : start + size],
                }
            },
        )


def make(fake: FakePlex, token: str = TOKEN, **extra: Any) -> PlexIntegration:
    cfg = PlexConfig(base_url=SERVER, token=token, **extra)  # type: ignore[arg-type]
    return PlexIntegration(cfg, transport=httpx.MockTransport(fake))


@pytest.fixture
def fake() -> FakePlex:
    f = FakePlex()
    f.movies = [
        pmovie(
            100, "Dune", 2021, ["plex://movie/5d776", "tmdb://438631", "imdb://tt1160419"], 2, EPOCH
        ),
        pmovie(101, "Not Tracked", 1999, ["tmdb://1"], 1),
    ]
    f.shows = [pshow(200, "Severance", 2022, ["plex://show/abc", "tvdb://371980", "tmdb://95396"])]
    f.episodes["200"] = [
        pep(201, 200, 1, 1, 1, EPOCH),
        pep(202, 200, 1, 2, 1, EPOCH + 3600),
        pep(203, 200, 1, 3, 0),
        {"ratingKey": "204", "viewCount": 1},
    ]
    return f


class TestPlexContract(IntegrationContract):
    @pytest.fixture
    def integration(self, fake: FakePlex) -> Integration[Any]:
        return make(fake)

    @pytest.fixture
    def broken_integration(self, fake: FakePlex) -> Integration[Any]:
        return make(fake, token="wrong-token")


# -- config and guids ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"base_url": "file:///etc"},
        {"base_url": "http://u:p@h"},
        {"section_keys": "movies"},
        {"machine_identifier": "!!"},
        {"token": "a b"},
        {"public_url": "ftp://x"},
    ],
)
def test_config_rejects_unsafe_values(bad: dict[str, str]) -> None:
    values: dict[str, Any] = {"base_url": SERVER, "token": TOKEN} | bad
    with pytest.raises(ValidationError):
        PlexConfig(**values)


def test_config_normalises() -> None:
    cfg = PlexConfig(
        base_url=SERVER + "/",
        token=SecretStr(TOKEN),
        machine_identifier="  ",
        section_keys="1,2, 1",
        public_url="",
    )
    assert (cfg.base_url, cfg.machine_identifier, cfg.section_keys, cfg.public_url) == (
        SERVER,
        None,
        "1, 2",
        None,
    )


def test_parse_guids_modern_and_legacy() -> None:
    assert parse_guids(
        {"Guid": guids("tvdb://1", "tmdb://2", "imdb://tt3", "plex://show/x", "bogus")}
    ) == {"tvdb": "1", "tmdb": "2", "imdb": "tt3"}
    assert parse_guids({"guid": "com.plexapp.agents.thetvdb://121361/1/2?lang=en"}) == {
        "tvdb": "121361"
    }
    assert parse_guids({"guid": "com.plexapp.agents.themoviedb://603?lang=en"}) == {"tmdb": "603"}
    assert parse_guids({"guid": "com.plexapp.agents.imdb://tt0133093?lang=en"}) == {
        "imdb": "tt0133093"
    }
    assert parse_guids({"Guid": "nope", "guid": 5}) == {}


# -- connection ------------------------------------------------------------------------------


async def test_connection_ok_and_token_in_header_only(fake: FakePlex) -> None:
    status = await make(fake, machine_identifier=MACHINE).test_connection()
    assert status.ok and status.details["version"] == "1.40.1" and status.details["sections"] == "2"
    assert all(TOKEN not in str(r.url) for r in fake.requests)
    assert all(r.headers["accept"] == "application/json" for r in fake.requests)
    assert any(r.headers.get("x-plex-token") == TOKEN for r in fake.requests)


async def test_connection_problems(fake: FakePlex) -> None:
    with pytest.raises(IntegrationError, match="rejected the credentials"):
        await make(fake, token="bad").test_connection()
    assert not (await make(fake, machine_identifier="f" * 40).test_connection()).ok
    status = await make(fake, section_keys="9").test_connection()
    assert not status.ok and "9" in status.message
    fake.raw["/identity"] = httpx.Response(200, json={"MediaContainer": {}})
    with pytest.raises(IntegrationError, match="does not look like a Plex"):
        await make(fake).test_connection()
    fake.raw.clear()
    fake.raw["/library/sections"] = httpx.Response(200, json={"MediaContainer": {"Directory": 5}})
    with pytest.raises(IntegrationError, match="unexpected"):
        await make(fake).test_connection()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(301, headers={"location": "http://evil.test"}),
        httpx.Response(404),
    ],
)
async def test_http_errors_do_not_follow_or_leak(fake: FakePlex, response: httpx.Response) -> None:
    fake.raw["/identity"] = response
    with pytest.raises(IntegrationError) as caught:
        await make(fake).test_connection()
    assert TOKEN not in str(caught.value)
    assert not any(r.url.host == "evil.test" for r in fake.requests)


async def test_timeout_is_reported() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("t")

    p = PlexIntegration(
        PlexConfig(base_url=SERVER, token=SecretStr(TOKEN)),
        transport=httpx.MockTransport(slow),
    )
    with pytest.raises(IntegrationError, match="in time"):
        await p.test_connection()


# -- sync_in ---------------------------------------------------------------------------------


async def test_sync_in_marks_watched_units(env: Env, fake: FakePlex) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 3})
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    ctx = env.ctx()
    result = await make(fake).sync_in(ctx)
    assert (result.updated, result.skipped, result.failed) == (2, 1, 0)
    assert await env.watched(show) == {(1, 1.0), (1, 2.0)}
    assert await env.watched(film) == {(0, 1.0)}
    assert {r.source for r in await env.progress_rows(show)} == {ProgressSource.PLEX}
    assert {r.completed_at.date().isoformat() for r in await env.progress_rows(film)} == {
        "2025-04-01"
    }
    assert ctx.state["report"]["matched_by_id"] == 2
    json.dumps(ctx.state)
    assert (await make(fake).sync_in(env.ctx(state=ctx.state))).updated == 0


async def test_sections_are_selected_and_paged(env: Env, fake: FakePlex) -> None:
    fake.movies = [pmovie(300 + i, f"Film {i}", 2000, [f"tmdb://{i}"], 1) for i in range(120)]
    _, film = await env.seed("Film 119", kind=MediaType.MOVIE, year=2000, ids={"tmdb": "119"})
    await make(fake, section_keys="1", page_size=50).sync_in(env.ctx())
    assert await env.watched(film) == {(0, 1.0)}
    assert fake.sizes == [50, 50, 50]
    assert not any(
        "/library/sections/2/" in r.url.path or "/library/sections/3/" in r.url.path
        for r in fake.requests
    )


async def test_title_match_ambiguity_and_malformed_item(env: Env, fake: FakePlex) -> None:
    fake.movies = [
        pmovie(1, "Heat", 1995, [], 1),
        pmovie(2, "Dune", 2021, [], 1),
        {"ratingKey": "x", "title": "Broken", "viewCount": 1},
        {"title": ""},
    ]
    fake.shows = []
    await env.seed("Heat", kind=MediaType.MOVIE, year=1995)
    await env.seed("Heat", kind=MediaType.MOVIE, year=1995)
    _, dune = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, aliases=["Dune: Part One"])
    ctx = env.ctx()
    result = await make(fake).sync_in(ctx)
    assert await env.watched(dune) == {(0, 1.0)}
    assert result.failed == 2
    assert {e.item for e in result.errors} == {"Heat", "Broken"}
    assert ctx.state["report"]["ambiguous_titles"] == ["Heat"]


async def test_episode_listing_failure_is_isolated(env: Env, fake: FakePlex) -> None:
    fake.raw["/library/metadata/200/allLeaves"] = httpx.Response(500)
    await env.seed("Severance", ids={"tvdb": "371980"})
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    result = await make(fake).sync_in(env.ctx())
    assert result.failed == 1 and await env.watched(film) == {(0, 1.0)}


async def test_bad_container_shape(env: Env, fake: FakePlex) -> None:
    fake.raw["/library/sections/1/all"] = httpx.Response(
        200, json={"MediaContainer": {"Metadata": "x"}}
    )
    with pytest.raises(IntegrationError, match="unexpected"):
        await make(fake).sync_in(env.ctx())
    fake.raw["/library/sections/1/all"] = httpx.Response(200, json=[])
    with pytest.raises(IntegrationError, match="unexpected"):
        await make(fake).sync_in(env.ctx())


# -- conflict policies -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("policy", "local_after_in", "remote_after_out", "c_in", "c_out"),
    [
        (P.LUMTRACKER_WINS, True, True, 0, 1),
        (P.REMOTE_WINS, False, False, 1, 0),
        (P.NEWEST_WINS, True, True, 0, 1),
    ],
)
async def test_policies_when_remote_unmarks(
    env: Env,
    fake: FakePlex,
    policy: ConflictPolicy,
    local_after_in: bool,
    remote_after_out: bool,
    c_in: int,
    c_out: int,
) -> None:
    fake.shows, fake.movies = [fake.shows[0]], []
    fake.episodes["200"] = [pep(201, 200, 1, 1, 1, EPOCH)]
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 1})
    state: dict[str, Any] = {}
    await make(fake).sync_in(env.ctx(policy, state=state))
    fake.episodes["200"][0]["viewCount"] = 0
    ctx = env.ctx(policy, state=state)
    assert (await make(fake).sync_in(ctx)).conflicts == c_in
    assert bool(await env.watched(show)) is local_after_in
    assert (await make(fake).sync_out(ctx)).conflicts == c_out
    assert (fake.episodes["200"][0]["viewCount"] > 0) is remote_after_out


# -- sync_out --------------------------------------------------------------------------------


async def test_sync_out_scrobbles_and_unscrobbles(env: Env, fake: FakePlex) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 3})
    state: dict[str, Any] = {}
    await make(fake).sync_in(env.ctx(state=state))  # 1 and 2 known as synced
    await env.mark(show, [(1, 3.0)])
    await env.unmark(show, [(1, 2.0)])
    result = await make(fake).sync_out(env.ctx(state=state))
    assert (result.updated, result.failed) == (1, 0)
    calls = [
        (r.url.path, r.url.params["key"]) for r in fake.requests if r.url.path.startswith("/:/")
    ]
    assert sorted(calls) == [("/:/scrobble", "203"), ("/:/unscrobble", "202")]
    assert all(TOKEN not in str(r.url) for r in fake.requests)
    assert [e["viewCount"] for e in fake.episodes["200"][:3]] == [1, 0, 1]


async def test_sync_out_failure_is_isolated(env: Env, fake: FakePlex) -> None:
    fake.fail_scrobble.add("203")
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, watched=[(1, 3.0)])
    result = await make(fake).sync_out(env.ctx())
    assert result.failed == 1 and "S01E3" in result.errors[0].item


async def test_sync_out_direction_only(env: Env, fake: FakePlex) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, watched=[(1, 3.0)])
    await make(fake).sync_out(env.ctx(direction=SyncDirection.OUT))
    assert await env.watched(show) == {(1, 3.0)}


# -- webhooks --------------------------------------------------------------------------------


def event(kind: str, rk: int, typ: str = "episode", **extra: Any) -> dict[str, Any]:
    return {
        "event": kind,
        "user": True,
        "owner": True,
        "Account": {"id": 1, "title": "alice"},
        "Metadata": {"type": typ, "ratingKey": str(rk), **extra},
    }


async def test_webhook_scrobble_episode_and_movie(env: Env, fake: FakePlex) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    p = make(fake)
    ctx = env.ctx()
    r = await p.handle_webhook(ctx, event("media.scrobble", 202), {})
    assert (r.updated, r.failed) == (1, 0) and await env.watched(show) == {(1, 2.0)}
    assert "last_webhook" in ctx.state
    assert not any(r.url.path.endswith("allLeaves") for r in fake.requests)
    r = await p.handle_webhook(env.ctx(), event("media.scrobble", 100, "movie"), {})
    assert r.updated == 1 and await env.watched(film) == {(0, 1.0)}


@pytest.mark.parametrize(
    ("payload", "failed", "skipped"),
    [
        ({"event": "media.play", "Metadata": {"type": "episode", "ratingKey": "202"}}, 0, 1),
        ({"event": "library.new"}, 0, 1),
        ({"event": "media.scrobble"}, 0, 1),
        ({"event": "media.scrobble", "Metadata": {"type": "track", "ratingKey": "1"}}, 0, 1),
        ({"event": "media.scrobble", "Metadata": {"type": "episode", "ratingKey": "abc"}}, 1, 0),
        ({"event": "media.scrobble", "Metadata": {"type": "episode", "ratingKey": "9999"}}, 0, 1),
        ({}, 0, 1),
    ],
)
async def test_webhook_edge_cases(
    env: Env, fake: FakePlex, payload: dict[str, Any], failed: int, skipped: int
) -> None:
    await env.seed("Severance", ids={"tvdb": "371980"})
    result = await make(fake).handle_webhook(env.ctx(), payload, {})
    assert (result.failed, result.skipped, result.updated) == (failed, skipped, 0)


async def test_webhook_unselected_section_unknown_show_and_out_only(
    env: Env, fake: FakePlex
) -> None:
    await env.seed("Severance", ids={"tvdb": "371980"})
    assert (
        await make(fake, section_keys="1").handle_webhook(
            env.ctx(), event("media.scrobble", 202), {}
        )
    ).skipped == 1
    untracked = await make(fake).handle_webhook(
        env.ctx(), event("media.scrobble", 101, "movie"), {}
    )
    assert untracked.skipped == 1
    before = len(fake.requests)
    out = await make(fake).handle_webhook(
        env.ctx(direction=SyncDirection.OUT), event("media.scrobble", 202), {}
    )
    assert out.skipped == 1 and len(fake.requests) == before
    fake.episodes["200"].append(
        {"ratingKey": "300", "type": "episode", "grandparentRatingKey": "200", "viewCount": 1}
    )
    assert (
        await make(fake).handle_webhook(env.ctx(), event("media.scrobble", 300), {})
    ).skipped == 1
    fake.shows[0]["title"] = ""
    assert (
        await make(fake).handle_webhook(env.ctx(), event("media.scrobble", 202), {})
    ).skipped == 1
    fake.movies[0]["title"] = ""
    assert (
        await make(fake).handle_webhook(env.ctx(), event("media.scrobble", 100, "movie"), {})
    ).skipped == 1


# -- scrobbling ------------------------------------------------------------------------------


def stopped(rk: int, offset: int, duration: int = 3_000_000, **extra: Any) -> dict[str, Any]:
    """A ``media.stop`` webhook payload as documented (position and duration in milliseconds)."""
    return event("media.stop", rk, viewOffset=offset, duration=duration, **extra)


async def test_scrobble_stop_at_threshold_marks_that_unit(env: Env, fake: FakePlex) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    p = make(fake)
    below = await p.handle_webhook(env.ctx(), stopped(203, 2_699_999), {})
    assert (below.skipped, below.updated) == (1, 0) and await env.watched(show) == set()
    done = await p.handle_webhook(env.ctx(), stopped(203, 2_700_000), {})  # server: unwatched
    assert (done.updated, done.failed) == (1, 0)
    assert await env.watched(show) == {(1, 3.0)}
    assert [r.source for r in await env.progress_rows(show)] == [ProgressSource.PLEX]


async def test_scrobble_event_marks_played_and_is_idempotent(env: Env, fake: FakePlex) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    p = make(fake)
    ctx = env.ctx()
    assert (await p.handle_webhook(ctx, event("media.scrobble", 203), {})).updated == 1
    before = len(fake.requests)
    again = await p.handle_webhook(ctx, event("media.scrobble", 203), {})
    assert (again.skipped, again.updated) == (1, 0) and len(fake.requests) == before
    fresh = await p.handle_webhook(env.ctx(), stopped(203, 3_000_000), {})
    assert fresh.updated == 0 and len(await env.progress_rows(show)) == 1


async def test_scrobble_disabled_threshold_and_account(env: Env, fake: FakePlex) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    off = await make(fake, scrobble=False).handle_webhook(
        env.ctx(), event("media.scrobble", 203), {}
    )
    assert off.skipped == 1 and await env.watched(show) == set()
    half = make(fake, scrobble_threshold=50)
    assert (await half.handle_webhook(env.ctx(), stopped(203, 1_400_000), {})).updated == 0
    assert (await half.handle_webhook(env.ctx(), stopped(203, 1_500_000), {})).updated == 1
    await env.unmark(show, [(1, 3.0)])
    bob = make(fake, account_name="  BOB ")
    assert bob.config.account_name == "BOB"
    skipped = await bob.handle_webhook(env.ctx(), event("media.scrobble", 203), {})
    assert skipped.skipped == 1 and await env.watched(show) == set()
    no_account = {"event": "media.scrobble", "Metadata": {"type": "episode", "ratingKey": "203"}}
    assert (await bob.handle_webhook(env.ctx(), no_account, {})).skipped == 1
    alice = make(fake, account_name="Alice")  # case-insensitive
    assert (await alice.handle_webhook(env.ctx(), event("media.scrobble", 203), {})).updated == 1
    assert make(fake, account_name=" ").config.account_name is None


async def test_scrobble_movie_and_stop_without_position(env: Env, fake: FakePlex) -> None:
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    fake.movies[0]["viewCount"] = 0
    p = make(fake)
    bare = event("media.stop", 100, "movie")  # no position info: the server's state decides
    assert (await p.handle_webhook(env.ctx(), bare, {})).updated == 0
    done = await p.handle_webhook(env.ctx(), stopped(100, 7_000_000, 7_200_000, type="movie"), {})
    assert done.updated == 1 and await env.watched(film) == {(0, 1.0)}


async def test_scrobble_respects_direction(env: Env, fake: FakePlex) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    out = await make(fake).handle_webhook(
        env.ctx(direction=SyncDirection.OUT), stopped(203, 3_000_000), {}
    )
    assert out.skipped == 1 and await env.watched(show) == set()


# -- media_info ------------------------------------------------------------------------------


def ref(title: str, kind: str, **ids: str) -> MediaRef:
    return MediaRef(1, kind, title, ids)


async def test_media_info_series_and_links(fake: FakePlex) -> None:
    info = await make(fake).media_info(ref("Severance", "series", tvdb="371980"))
    assert info is not None and info.status == "available" and info.summary == "3 episodes"
    assert info.links[0].label == "Play in Plex"
    assert (
        info.links[0].url
        == f"https://app.plex.tv/desktop/#!/server/{MACHINE}/details?key=%2Flibrary%2Fmetadata%2F200"
    )
    assert TOKEN not in info.links[0].url
    custom = await make(
        fake, public_url="https://plex.example.org/", machine_identifier=MACHINE
    ).media_info(ref("Severance", "series", tmdb="95396"))
    assert custom is not None and custom.links[0].url.startswith(
        f"https://plex.example.org/web/index.html#!/server/{MACHINE}/details?key="
    )


async def test_media_info_movie_title_none_and_unsupported(fake: FakePlex) -> None:
    info = await make(fake).media_info(ref("Dune", "movie"))
    assert info is not None and info.units[0].state == "available"
    assert await make(fake).media_info(ref("Nothing", "movie", tmdb="7")) is None
    assert await make(fake).media_info(ref("Dune", "manga")) is None
    fake.movies.append(pmovie(110, "Dune", 1984, [], 0))
    assert await make(fake).media_info(ref("Dune", "movie")) is None  # ambiguous: no guess


async def test_media_info_series_without_episodes(fake: FakePlex) -> None:
    fake.episodes["200"] = []
    info = await make(fake).media_info(ref("Severance", "series", tvdb="371980"))
    assert info is not None and info.status == "unknown"


# -- secrets ---------------------------------------------------------------------------------


async def test_token_never_leaks(
    env: Env, fake: FakePlex, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake.raw["/library/metadata/200/allLeaves"] = httpx.Response(500, text=f"oops {TOKEN}")
    await env.seed("Severance", ids={"tvdb": "371980"})
    ctx = env.ctx()
    p = make(fake)
    result = await p.sync_in(ctx)
    blob = (
        json.dumps([e.message for e in result.errors])
        + json.dumps(ctx.state)
        + caplog.text
        + repr(p)
        + repr(p.config)
    )
    assert TOKEN not in blob
    assert all(TOKEN not in str(r.url) for r in fake.requests)
