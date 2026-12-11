"""Jellyfin connector against a hand-written fake server (the sandbox has no real Jellyfin).

The response shapes follow the documented Jellyfin REST API (``BaseItemDto``/``UserItemDataDto``);
they are not recordings. Re-check them against a real server when you have one.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from integration_contract import IntegrationContract
from lumtracker.integrations import ConflictPolicy, Integration, SyncDirection
from lumtracker.integrations.base import MediaRef
from lumtracker.integrations.connectors.jellyfin import JellyfinConfig, JellyfinIntegration
from lumtracker.models import MediaType, ProgressSource
from mediaserver_helpers import T0, Env

KEY = "jf-secret-key-123"
UID = "a" * 32
SERVER = "http://jf.test:8096"


def gid(n: int) -> str:
    return f"{n:032x}"


def movie(
    n: int, name: str, year: int, ids: dict[str, str], played: bool = False, last: str | None = None
) -> dict[str, Any]:
    return {
        "Id": gid(n),
        "Name": name,
        "Type": "Movie",
        "ProductionYear": year,
        "ProviderIds": ids,
        "UserData": {"Played": played, "PlayCount": int(played), "LastPlayedDate": last},
    }


def series(n: int, name: str, year: int, ids: dict[str, str]) -> dict[str, Any]:
    return {
        "Id": gid(n),
        "Name": name,
        "Type": "Series",
        "ProductionYear": year,
        "ProviderIds": ids,
        "UserData": {"Played": False},
    }


def episode(
    n: int,
    parent: int,
    season: int,
    num: int,
    played: bool = False,
    last: str | None = None,
    end: int | None = None,
    virtual: bool = False,
) -> dict[str, Any]:
    return {
        "Id": gid(n),
        "Type": "Episode",
        "SeriesId": gid(parent),
        "ParentIndexNumber": season,
        "IndexNumber": num,
        "IndexNumberEnd": end,
        "LocationType": "Virtual" if virtual else "FileSystem",
        "UserData": {"Played": played, "LastPlayedDate": last},
    }


class FakeJellyfin:
    def __init__(self) -> None:
        self.works: list[dict[str, Any]] = []
        self.episodes: dict[int, list[dict[str, Any]]] = {}
        self.requests: list[httpx.Request] = []
        self.fail_push: set[str] = set()
        self.raw: dict[str, httpx.Response] = {}
        self.page_sizes: list[int] = []

    def item(self, item_id: str) -> dict[str, Any] | None:
        for w in self.works:
            if w["Id"] == item_id:
                return w
        for eps in self.episodes.values():
            for e in eps:
                if e["Id"] == item_id:
                    return e
        return None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, q = request.url.path, dict(request.url.params)
        if path in self.raw:
            return self.raw[path]
        if path == "/System/Info/Public":
            return httpx.Response(200, json={"Version": "10.9.11", "ServerName": "Home"})
        if f'Token="{KEY}"' not in request.headers.get("authorization", ""):
            return httpx.Response(401)
        if path == f"/Users/{UID}":
            return httpx.Response(200, json={"Name": "alice"})
        if path == f"/Users/{UID}/Items":
            return self._list(q)
        if path.startswith(f"/Users/{UID}/Items/"):
            found = self.item(path.rsplit("/", 1)[1])
            return httpx.Response(200, json=found) if found else httpx.Response(404)
        if path.startswith(f"/Users/{UID}/PlayedItems/"):
            item_id = path.rsplit("/", 1)[1]
            if item_id in self.fail_push:
                return httpx.Response(500)
            found = self.item(item_id)
            if found is None:
                return httpx.Response(404)
            found["UserData"]["Played"] = request.method == "POST"
            return httpx.Response(200, json={"Played": request.method == "POST"})
        if path.startswith("/Shows/") and path.endswith("/Episodes"):
            sid = int(path.split("/")[2], 16)
            return self._page(self.episodes.get(sid, []), q)
        return httpx.Response(404)

    def _list(self, q: dict[str, str]) -> httpx.Response:
        items = [w for w in self.works if w["Type"] in q.get("IncludeItemTypes", "").split(",")]
        if "AnyProviderIdEquals" in q:
            prov, _, val = q["AnyProviderIdEquals"].partition(".")
            items = [w for w in items if w["ProviderIds"].get(prov.capitalize()) == val]
        if "SearchTerm" in q:
            items = [w for w in items if q["SearchTerm"].lower() in w["Name"].lower()]
        if "ParentId" in q:
            items = [w for w in items if w.get("Library") == q["ParentId"]]
        return self._page(items, q)

    def _page(self, items: list[dict[str, Any]], q: dict[str, str]) -> httpx.Response:
        start, limit = int(q.get("StartIndex", 0)), int(q.get("Limit", 100))
        self.page_sizes.append(limit)
        return httpx.Response(
            200, json={"Items": items[start : start + limit], "TotalRecordCount": len(items)}
        )


def make(fake: FakeJellyfin, key: str = KEY, **extra: Any) -> JellyfinIntegration:
    cfg = JellyfinConfig(base_url=SERVER, api_key=key, user_id=UID, **extra)  # type: ignore[arg-type]
    return JellyfinIntegration(cfg, transport=httpx.MockTransport(fake))


@pytest.fixture
def fake() -> FakeJellyfin:
    f = FakeJellyfin()
    f.works = [
        series(1, "Severance", 2022, {"Tvdb": "371980", "Tmdb": "95396", "Imdb": "tt11280740"}),
        movie(
            2, "Dune", 2021, {"Tmdb": "438631"}, played=True, last="2025-03-01T20:15:00.0000000Z"
        ),
        movie(3, "Not Tracked", 1999, {"Tmdb": "1"}, played=True),
    ]
    f.episodes[1] = [
        episode(11, 1, 1, 1, True, "2025-04-01T20:00:00.0000000Z"),
        episode(12, 1, 1, 2, True, "2025-04-02T20:00:00.0000000Z"),
        episode(13, 1, 1, 3, False),
        episode(14, 1, 0, 1, True),  # special: not tracked by LumTracker
    ]
    return f


class TestJellyfinContract(IntegrationContract):
    @pytest.fixture
    def integration(self, fake: FakeJellyfin) -> Integration[Any]:
        return make(fake)

    @pytest.fixture
    def broken_integration(self, fake: FakeJellyfin) -> Integration[Any]:
        return make(fake, key="wrong-key-xyz")


# -- config ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"base_url": "ftp://x"},
        {"base_url": "http://user:pw@x"},
        {"base_url": "not a url"},
        {"base_url": "http://x/?a=1"},
        {"user_id": "alice"},
        {"library_ids": "abc"},
        {"api_key": 'has"quote'},
        {"api_key": "has space"},
        {"public_url": "javascript:alert(1)"},
    ],
)
def test_config_rejects_unsafe_values(bad: dict[str, str]) -> None:
    values: dict[str, Any] = {"base_url": SERVER, "api_key": KEY, "user_id": UID} | bad
    with pytest.raises(ValidationError) as exc:
        JellyfinConfig(**values)
    assert KEY not in str(exc.value) or "api_key" not in bad


def test_config_normalises() -> None:
    cfg = JellyfinConfig(
        base_url=" http://jf.local:8096/ ",
        api_key=SecretStr(KEY),
        user_id=UID,
        public_url="  ",
        library_ids=f"{gid(5)}, {gid(5)},{gid(6)}",
    )
    assert cfg.base_url == "http://jf.local:8096"
    assert cfg.public_url is None
    assert cfg.library_ids == f"{gid(5)}, {gid(6)}"


# -- connection and error mapping -----------------------------------------------------------


async def test_connection_details(fake: FakeJellyfin) -> None:
    status = await make(fake).test_connection()
    assert status.ok and status.details == {"version": "10.9.11", "user": "alice", "server": "Home"}


async def test_connection_rejected_key_and_header_only(fake: FakeJellyfin) -> None:
    from lumtracker.integrations.errors import IntegrationError

    with pytest.raises(IntegrationError, match="rejected the credentials"):
        await make(fake, key="nope").test_connection()
    sent = [r for r in fake.requests if r.url.path != "/System/Info/Public"]
    assert all(KEY not in str(r.url) for r in fake.requests)
    ok = make(fake)
    await ok.test_connection()
    assert fake.requests[-1].headers["authorization"].startswith("MediaBrowser ")
    assert f'Token="{KEY}"' in fake.requests[-1].headers["authorization"]
    assert sent


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(500), "HTTP 500"),
        (httpx.Response(302, headers={"location": "http://evil.test/"}), "redirect"),
        (httpx.Response(200, content=b"<html>"), "not JSON"),
        (httpx.Response(200, json=["x"]), "does not look like a Jellyfin"),
    ],
)
async def test_connection_error_mapping(
    fake: FakeJellyfin, response: httpx.Response, message: str
) -> None:
    from lumtracker.integrations.errors import IntegrationError

    fake.raw["/System/Info/Public"] = response
    with pytest.raises(IntegrationError, match=message):
        await make(fake).test_connection()
    assert not any(r.url.host == "evil.test" for r in fake.requests)


async def test_unknown_user_is_404(fake: FakeJellyfin) -> None:
    from lumtracker.integrations.errors import IntegrationError

    fake.raw[f"/Users/{UID}"] = httpx.Response(404)
    with pytest.raises(IntegrationError, match="HTTP 404"):
        await make(fake).test_connection()


@pytest.mark.parametrize(
    "exc", [httpx.ReadTimeout("slow"), httpx.ConnectError("refused http://x?k=1")]
)
async def test_network_failures_are_mapped(exc: Exception) -> None:
    from lumtracker.integrations.errors import IntegrationError

    def boom(request: httpx.Request) -> httpx.Response:
        raise exc

    cfg = JellyfinConfig(base_url=SERVER, api_key=KEY, user_id=UID)  # type: ignore[arg-type]
    jf = JellyfinIntegration(cfg, transport=httpx.MockTransport(boom))
    with pytest.raises(IntegrationError) as caught:
        await jf.test_connection()
    assert "refused" not in str(caught.value) and KEY not in str(caught.value)


# -- sync_in ---------------------------------------------------------------------------------


async def test_sync_in_marks_episodes_and_movie(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 3})
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    ctx = env.ctx()
    result = await make(fake).sync_in(ctx)
    assert (result.updated, result.skipped, result.failed) == (2, 1, 0)  # Not Tracked skipped
    assert await env.watched(show) == {(1, 1.0), (1, 2.0)}
    assert await env.watched(film) == {(0, 1.0)}
    rows = await env.progress_rows(show)
    assert {r.source for r in rows} == {ProgressSource.JELLYFIN}
    assert {r.completed_at.date().isoformat() for r in rows} == {"2025-04-01", "2025-04-02"}
    assert (await env.entry(show)).progress == 2
    assert (await env.entry(film)).progress == 1
    assert ctx.state["report"]["matched_by_id"] == 2 and ctx.state["report"]["unmatched"] == 1
    assert "last_sync_in" in ctx.state
    json.dumps(ctx.state)
    # idempotent
    again = await make(fake).sync_in(env.ctx(state=ctx.state))
    assert (again.updated, again.failed) == (0, 0)


async def test_sync_in_does_not_import_untracked_media(env: Env, fake: FakeJellyfin) -> None:
    from sqlalchemy import func, select

    from lumtracker.models import Media

    await make(fake).sync_in(env.ctx())
    async with env.factory() as s:
        assert await s.scalar(select(func.count()).select_from(Media)) == 0


async def test_multi_episode_file_covers_the_range(env: Env, fake: FakeJellyfin) -> None:
    fake.episodes[1] = [episode(11, 1, 1, 1, True, end=2)]
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    await make(fake).sync_in(env.ctx())
    assert await env.watched(show) == {(1, 1.0), (1, 2.0)}


async def test_title_fallback_and_ambiguity(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [
        series(1, "Severance", 2022, {}),
        movie(2, "Dune", 2021, {}, played=True),
        movie(3, "Heat", 1995, {}, played=True),
        movie(4, "Remake", 2020, {"Tmdb": "999"}, played=True),
    ]
    fake.episodes[1] = [episode(11, 1, 1, 1, True)]
    _, show = await env.seed("Severance", year=2022, seasons={1: 1})
    await env.seed("Dune", kind=MediaType.MOVIE, year=2021)
    await env.seed("Heat", kind=MediaType.MOVIE, year=1995)
    await env.seed("Heat", kind=MediaType.MOVIE, year=1995)  # two entries: ambiguous
    await env.seed("Remake", kind=MediaType.MOVIE, year=2020, ids={"tmdb": "111"})  # other id
    ctx = env.ctx()
    result = await make(fake).sync_in(ctx)
    assert await env.watched(show) == {(1, 1.0)}
    assert result.failed == 1 and "ambiguous" in result.errors[0].message
    assert result.errors[0].item == "Heat"
    report = ctx.state["report"]
    assert report["matched_by_title"] == 2 and report["ambiguous"] == 1
    assert report["unmatched"] == 1 and report["unmatched_titles"] == ["Remake"]


async def test_ids_pointing_at_two_entries_are_ambiguous(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [series(1, "Severance", 2022, {"Tvdb": "1", "Tmdb": "2"})]
    await env.seed("A", ids={"tvdb": "1"})
    await env.seed("B", ids={"tmdb": "2"})
    result = await make(fake).sync_in(env.ctx())
    assert result.failed == 1 and "different library entries" in result.errors[0].message


async def test_duplicate_server_copies_are_counted_once(env: Env, fake: FakeJellyfin) -> None:
    fake.works.append(movie(9, "Dune (copy)", 2021, {"Tmdb": "438631"}, played=True))
    await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    ctx = env.ctx()
    await make(fake).sync_in(ctx)
    assert ctx.state["report"]["duplicates"] == 1


async def test_unmapped_units_are_reported(env: Env, fake: FakeJellyfin) -> None:
    await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 3})
    ctx = env.ctx()
    await make(fake).sync_in(ctx)
    assert ctx.state["report"]["unmapped_units"] == 1  # the special


async def test_library_selection_uses_parent_id(env: Env, fake: FakeJellyfin) -> None:
    fake.works[1]["Library"] = gid(77)
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    await env.seed("Severance", ids={"tvdb": "371980"})
    await make(fake, library_ids=gid(77)).sync_in(env.ctx())
    assert await env.watched(film) == {(0, 1.0)}
    assert all(
        r.url.params.get("ParentId") == gid(77)
        for r in fake.requests
        if r.url.path.endswith("/Items")
    )


async def test_pagination_reads_every_page(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [
        movie(100 + i, f"Film {i}", 2000, {"Tmdb": str(i)}, played=True) for i in range(130)
    ]
    _, film = await env.seed("Film 129", kind=MediaType.MOVIE, year=2000, ids={"tmdb": "129"})
    await make(fake, page_size=50).sync_in(env.ctx())
    assert await env.watched(film) == {(0, 1.0)}
    assert fake.page_sizes == [50, 50, 50]


async def test_server_error_mid_listing_fails_the_run(env: Env, fake: FakeJellyfin) -> None:
    from lumtracker.integrations.errors import IntegrationError

    fake.raw[f"/Users/{UID}/Items"] = httpx.Response(503)
    with pytest.raises(IntegrationError, match="HTTP 503"):
        await make(fake).sync_in(env.ctx())


async def test_one_failing_series_does_not_stop_the_run(env: Env, fake: FakeJellyfin) -> None:
    fake.raw[f"/Shows/{gid(1)}/Episodes"] = httpx.Response(500)
    await env.seed("Severance", ids={"tvdb": "371980"})
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    result = await make(fake).sync_in(env.ctx())
    assert result.failed == 1 and result.errors[0].item == "Severance"
    assert await env.watched(film) == {(0, 1.0)}


async def test_bad_item_ids_are_rejected(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [{**movie(1, "Dune", 2021, {"Tmdb": "438631"}), "Id": "../etc/passwd"}]
    await env.seed("Dune", kind=MediaType.MOVIE, ids={"tmdb": "438631"})
    result = await make(fake).sync_in(env.ctx())
    assert result.failed == 1


async def test_unexpected_payload_shape(env: Env, fake: FakeJellyfin) -> None:
    from lumtracker.integrations.errors import IntegrationError

    fake.raw[f"/Users/{UID}/Items"] = httpx.Response(200, json={"nope": 1})
    with pytest.raises(IntegrationError, match="unexpected"):
        await make(fake).sync_in(env.ctx())


async def test_nameless_and_unknown_types_are_ignored(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [
        {"Id": gid(1), "Type": "Movie", "Name": ""},
        {"Id": gid(2), "Type": "BoxSet", "Name": "x"},
    ]
    result = await make(fake).sync_in(env.ctx())
    assert result.summary.startswith("0 created, 0 updated, 0 skipped")


# -- conflict policies -----------------------------------------------------------------------

P = ConflictPolicy


@pytest.mark.parametrize(
    (
        "policy",
        "local_when",
        "expect_local",
        "conflicts_in",
        "conflicts_out",
    ),
    [
        # local watched (unit 1) vs remote unplayed-after-sync-seen is built via the snapshot
        (P.LUMTRACKER_WINS, T0, True, 0, 1),
        (P.REMOTE_WINS, T0, False, 1, 0),
        (P.NEWEST_WINS, T0, True, 0, 1),  # remote unplayed has no timestamp: local wins
    ],
)
async def test_policies_when_remote_unplays_a_synced_episode(
    env: Env,
    fake: FakeJellyfin,
    policy: ConflictPolicy,
    local_when: Any,
    expect_local: bool,
    conflicts_in: int,
    conflicts_out: int,
) -> None:
    fake.works = [series(1, "Severance", 2022, {"Tvdb": "371980"})]
    fake.episodes[1] = [episode(11, 1, 1, 1, True, "2025-04-01T20:00:00Z")]
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 1})
    state: dict[str, Any] = {}
    await make(fake).sync_in(env.ctx(policy, state=state))  # both watched, remembered
    assert await env.watched(show) == {(1, 1.0)}
    fake.episodes[1][0]["UserData"]["Played"] = False  # unplayed on Jellyfin afterwards
    ctx = env.ctx(policy, state=state)
    res_in = await make(fake).sync_in(ctx)
    assert res_in.conflicts == conflicts_in
    assert (await env.watched(show) == {(1, 1.0)}) is expect_local
    res_out = await make(fake).sync_out(ctx)
    assert res_out.conflicts == conflicts_out
    assert fake.episodes[1][0]["UserData"]["Played"] is (policy is not P.REMOTE_WINS)


async def test_remote_wins_applies_remote_unplay_locally(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [series(1, "Severance", 2022, {"Tvdb": "371980"})]
    fake.episodes[1] = [episode(11, 1, 1, 1, True)]
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 1})
    state: dict[str, Any] = {}
    await make(fake).sync_in(env.ctx(P.REMOTE_WINS, state=state))
    fake.episodes[1][0]["UserData"]["Played"] = False
    result = await make(fake).sync_in(env.ctx(P.REMOTE_WINS, state=state))
    assert result.conflicts == 1 and result.updated == 1
    assert await env.watched(show) == set()


async def test_local_unmark_is_pushed_as_unplayed(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [series(1, "Severance", 2022, {"Tvdb": "371980"})]
    fake.episodes[1] = [episode(11, 1, 1, 1, True), episode(12, 1, 1, 2, True)]
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 2})
    state: dict[str, Any] = {}
    await make(fake).sync_in(env.ctx(state=state))
    await env.unmark(show, [(1, 2.0)])
    result = await make(fake).sync_out(env.ctx(state=state))
    assert (result.updated, result.conflicts, result.failed) == (1, 1, 0)
    assert [e["UserData"]["Played"] for e in fake.episodes[1]] == [True, False]
    deletes = [r for r in fake.requests if r.method == "DELETE"]
    assert [r.url.path for r in deletes] == [f"/Users/{UID}/PlayedItems/{gid(12)}"]
    # Remembered as in sync: running again changes nothing.
    again = await make(fake).sync_out(env.ctx(state=state))
    assert again.updated == 0


async def test_newest_wins_local_unmark_vs_newer_remote_play(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [series(1, "Severance", 2022, {"Tvdb": "371980"})]
    fake.episodes[1] = [episode(11, 1, 1, 1, True, "2000-01-01T00:00:00Z")]
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 1})
    state: dict[str, Any] = {}
    await make(fake).sync_in(env.ctx(P.NEWEST_WINS, state=state))
    await env.unmark(show, [(1, 1.0)])
    fake.episodes[1][0]["UserData"]["LastPlayedDate"] = "2099-01-01T00:00:00Z"
    result = await make(fake).sync_in(env.ctx(P.NEWEST_WINS, state=state))
    assert result.conflicts == 1 and await env.watched(show) == {(1, 1.0)}


async def test_lumtracker_wins_keeps_local_unmark_on_import(env: Env, fake: FakeJellyfin) -> None:
    fake.works = [series(1, "Severance", 2022, {"Tvdb": "371980"})]
    fake.episodes[1] = [episode(11, 1, 1, 1, True)]
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 1})
    state: dict[str, Any] = {}
    await make(fake).sync_in(env.ctx(state=state))
    await env.unmark(show, [(1, 1.0)])
    await make(fake).sync_in(env.ctx(state=state))
    assert await env.watched(show) == set()  # still unwatched; conflict remembered
    assert state["snapshot"][str(show and (await env.entry(show)).id)] == [1]


# -- sync_out --------------------------------------------------------------------------------


async def test_sync_out_pushes_locally_watched_units(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, watched=[(1, 3.0)])
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    ctx = env.ctx()
    result = await make(fake).sync_out(ctx)
    assert result.updated == 1 and result.failed == 0
    assert fake.episodes[1][2]["UserData"]["Played"] is True
    posts = [r for r in fake.requests if r.method == "POST"]
    assert [r.url.path for r in posts] == [f"/Users/{UID}/PlayedItems/{gid(13)}"]
    assert "last_sync_out" in ctx.state
    # Dune is played on the server but not locally: nothing is pushed, nothing un-played.
    assert fake.works[1]["UserData"]["Played"] is True
    assert await env.watched(film) == set()
    assert not any(r.method == "DELETE" for r in fake.requests)
    # Untracked "Not Tracked" movie was never touched.
    assert not any(gid(3) in r.url.path for r in fake.requests if r.method in ("POST", "DELETE"))


async def test_sync_out_push_failure_is_isolated(env: Env, fake: FakeJellyfin) -> None:
    fake.fail_push.add(gid(13))
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, watched=[(1, 3.0), (1, 1.0)])
    state: dict[str, Any] = {}
    result = await make(fake).sync_out(env.ctx(state=state))
    assert result.failed == 1 and "S01E3" in result.errors[0].item
    # Episode 1 was already played remotely; episode 3 failed, so it is not marked as synced.
    assert state["snapshot"][str((await env.entry(show)).id)] == [1]


async def test_sync_out_only_direction_never_changes_library(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, watched=[(1, 3.0)])
    await make(fake).sync_out(env.ctx())
    assert await env.watched(show) == {(1, 3.0)}


# -- webhooks --------------------------------------------------------------------------------


async def test_webhook_applies_one_episode(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    ctx = env.ctx(direction=SyncDirection.IN)
    payload = {
        "NotificationType": "PlaybackStop",
        "ItemId": gid(12),
        "ItemType": "Episode",
        "UserId": UID,
    }
    result = await make(fake).handle_webhook(ctx, payload, {})
    assert (result.updated, result.failed) == (1, 0)
    assert await env.watched(show) == {(1, 2.0)}  # only the changed episode
    assert "last_webhook" in ctx.state
    paths = [r.url.path for r in fake.requests]
    assert not any("/Episodes" in p for p in paths)  # quick: no full listing


async def test_webhook_movie_and_series_item(env: Env, fake: FakeJellyfin) -> None:
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    j = make(fake)
    assert (await j.handle_webhook(env.ctx(), {"ItemId": gid(2)}, {})).updated == 1
    assert await env.watched(film) == {(0, 1.0)}
    assert (await j.handle_webhook(env.ctx(), {"ItemId": gid(1), "UserId": UID}, {})).updated == 1
    assert await env.watched(show) == {(1, 1.0), (1, 2.0)}


@pytest.mark.parametrize(
    ("payload", "failed", "skipped"),
    [
        ({}, 1, 0),
        ({"ItemId": "zzz"}, 1, 0),
        ({"ItemId": gid(999)}, 0, 1),  # unknown item (deleted)
        ({"ItemId": gid(12), "UserId": gid(555)}, 0, 1),  # another user's event
        ({"ItemId": gid(50)}, 0, 1),  # not a video item
    ],
)
async def test_webhook_edge_cases(
    env: Env, fake: FakeJellyfin, payload: dict[str, Any], failed: int, skipped: int
) -> None:
    fake.works.append({"Id": gid(50), "Type": "Audio", "Name": "Song", "UserData": {}})
    await env.seed("Severance", ids={"tvdb": "371980"})
    result = await make(fake).handle_webhook(env.ctx(), payload, {})
    assert (result.failed, result.skipped, result.updated) == (failed, skipped, 0)


async def test_webhook_untracked_item_is_skipped_and_out_only_ignores(
    env: Env, fake: FakeJellyfin
) -> None:
    result = await make(fake).handle_webhook(env.ctx(), {"ItemId": gid(2)}, {})
    assert (result.skipped, result.failed) == (1, 0)
    await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    before = len(fake.requests)
    out = await make(fake).handle_webhook(
        env.ctx(direction=SyncDirection.OUT), {"ItemId": gid(2)}, {}
    )
    assert out.skipped == 1 and len(fake.requests) == before  # export-only: no network at all


async def test_webhook_episode_without_numbers_is_skipped(env: Env, fake: FakeJellyfin) -> None:
    fake.episodes[1].append({**episode(60, 1, 1, 9), "IndexNumber": None})
    result = await make(fake).handle_webhook(env.ctx(), {"ItemId": gid(60)}, {})
    assert result.skipped == 1


async def test_webhook_bad_server_payload(env: Env, fake: FakeJellyfin) -> None:
    fake.raw[f"/Users/{UID}/Items/{gid(7)}"] = httpx.Response(200, json=[1])
    result = await make(fake).handle_webhook(env.ctx(), {"ItemId": gid(7)}, {})
    assert result.failed == 1


# -- scrobbling ------------------------------------------------------------------------------

TICKS = 10_000_000


def playing(item: int, pct: float, kind: str = "PlaybackProgress", **extra: Any) -> dict[str, Any]:
    """A Webhook-plugin playback event (hand-written from the documented template variables)."""
    base: dict[str, Any] = {
        "NotificationType": kind,
        "ItemId": gid(item),
        "UserId": UID,
        "RunTimeTicks": 3000 * TICKS,
        "PlaybackPositionTicks": int(3000 * TICKS * pct / 100),
    }
    return {**base, **extra}


async def test_scrobble_marks_exactly_that_unit_at_threshold(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    j = make(fake)
    below = await j.handle_webhook(env.ctx(), playing(13, 89), {})
    assert (below.skipped, below.updated) == (1, 0) and await env.watched(show) == set()
    done = await j.handle_webhook(env.ctx(), playing(13, 90), {})  # server still says unplayed
    assert (done.updated, done.failed) == (1, 0)
    assert await env.watched(show) == {(1, 3.0)}
    assert [r.source for r in await env.progress_rows(show)] == [ProgressSource.JELLYFIN]


async def test_scrobble_accepts_quoted_template_values(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    j = make(fake)
    quoted = {"NotificationType": "PlaybackProgress", "ItemId": gid(13)}
    quoted |= {
        "PlaybackPositionTicks": "2900",
        "RunTimeTicks": "3000",
        "PlayedToCompletion": "False",
    }
    assert (await j.handle_webhook(env.ctx(), quoted, {})).updated == 1
    assert await env.watched(show) == {(1, 3.0)}
    await env.unmark(show, [(1, 3.0)])
    flagged = {"NotificationType": "PlaybackStop", "ItemId": gid(13), "PlayedToCompletion": "True"}
    assert (await j.handle_webhook(env.ctx(), flagged, {})).updated == 1
    junk = {"NotificationType": "PlaybackProgress", "ItemId": gid(13), "RunTimeTicks": "abc"}
    assert (await j.handle_webhook(env.ctx(), junk, {})).updated == 0


async def test_scrobble_repeats_never_double_count(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    j = make(fake)
    ctx = env.ctx()
    stop = {"NotificationType": "PlaybackStop", "ItemId": gid(13), "PlayedToCompletion": True}
    assert (await j.handle_webhook(ctx, stop, {})).updated == 1
    before = len(fake.requests)
    again = await j.handle_webhook(ctx, playing(13, 99), {})  # inside the dedupe window
    assert (again.skipped, again.updated) == (1, 0) and len(fake.requests) == before
    fresh = await j.handle_webhook(env.ctx(), playing(13, 99), {})  # no dedupe memory
    assert fresh.updated == 0
    assert len(await env.progress_rows(show)) == 1


async def test_scrobble_dedupe_window_expires_and_state_is_pruned(
    env: Env, fake: FakeJellyfin
) -> None:
    await env.seed("Severance", ids={"tvdb": "371980"})
    old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    state: dict[str, Any] = {"scrobbled": {gid(13): old, **{f"k{i}": old for i in range(150)}}}
    ctx = env.ctx(state=state)
    result = await make(fake).handle_webhook(ctx, playing(13, 95), {})
    assert result.updated == 1
    assert len(ctx.state["scrobbled"]) == 100 and gid(13) in ctx.state["scrobbled"]


async def test_scrobble_disabled_ignores_playback_but_not_state_events(
    env: Env, fake: FakeJellyfin
) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    j = make(fake, scrobble=False)
    off = await j.handle_webhook(env.ctx(), playing(13, 100), {})
    assert off.skipped == 1 and await env.watched(show) == set()
    saved = await j.handle_webhook(
        env.ctx(), {"NotificationType": "UserDataSaved", "ItemId": gid(12)}, {}
    )
    assert saved.updated == 1  # reconciliation of server state still works


async def test_scrobble_custom_threshold(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    j = make(fake, scrobble_threshold=50)
    assert (await j.handle_webhook(env.ctx(), playing(13, 49), {})).updated == 0
    assert (await j.handle_webhook(env.ctx(), playing(13, 50), {})).updated == 1
    assert await env.watched(show) == {(1, 3.0)}
    with pytest.raises(ValidationError):
        JellyfinConfig(base_url=SERVER, api_key=KEY, user_id=UID, scrobble_threshold=0)  # type: ignore[arg-type]


async def test_scrobble_movie_and_multi_episode_file(env: Env, fake: FakeJellyfin) -> None:
    _, film = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    fake.works[1]["UserData"]["Played"] = False
    j = make(fake)
    assert (await j.handle_webhook(env.ctx(), playing(2, 92), {})).updated == 1
    assert await env.watched(film) == {(0, 1.0)}
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 4})
    fake.episodes[1].append(episode(15, 1, 1, 3, end=4))  # one file, E3-E4, both unplayed
    fake.episodes[1].pop(2)
    assert (await j.handle_webhook(env.ctx(), playing(15, 95), {})).updated == 1
    assert await env.watched(show) == {(1, 3.0), (1, 4.0)}


async def test_scrobble_respects_direction_and_policy(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    j = make(fake)
    out = await j.handle_webhook(env.ctx(direction=SyncDirection.OUT), playing(13, 100), {})
    assert out.skipped == 1 and await env.watched(show) == set()
    # E3 was in sync once and then un-watched locally: lumtracker_wins keeps it unwatched ...
    await env.mark(show, [(1, 3.0)])
    await env.unmark(show, [(1, 3.0)])
    async with env.factory() as s:
        from sqlalchemy import select

        from lumtracker.models import MediaUnit

        uid = await s.scalar(
            select(MediaUnit.id).where(MediaUnit.number == 3, MediaUnit.season_number == 1)
        )
    snap: dict[str, Any] = {"snapshot": {str(show): [uid]}}
    kept = await j.handle_webhook(
        env.ctx(policy=ConflictPolicy.LUMTRACKER_WINS, state=dict(snap)), playing(13, 100), {}
    )
    assert kept.updated == 0 and await env.watched(show) == set()
    # ... while remote_wins applies the new play.
    won = await j.handle_webhook(
        env.ctx(policy=ConflictPolicy.REMOTE_WINS, state=dict(snap)), playing(13, 100), {}
    )
    assert won.updated == 1 and await env.watched(show) == {(1, 3.0)}


async def test_playback_without_position_falls_back_to_server_state(
    env: Env, fake: FakeJellyfin
) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"})
    j = make(fake)
    bare: dict[str, Any] = {"NotificationType": "PlaybackProgress", "ItemId": gid(13)}
    assert (await j.handle_webhook(env.ctx(), bare, {})).updated == 0  # server: unplayed
    bare = {"NotificationType": "PlaybackStop", "ItemId": gid(12), "RunTimeTicks": 0}
    assert (await j.handle_webhook(env.ctx(), bare, {})).updated == 1  # server: played
    assert await env.watched(show) == {(1, 2.0)}


# -- media_info ------------------------------------------------------------------------------


def ref(title: str, kind: str, **ids: str) -> MediaRef:
    return MediaRef(1, kind, title, ids)


async def test_media_info_series_partial(fake: FakeJellyfin) -> None:
    fake.episodes[1] = [episode(11, 1, 1, 1), episode(12, 1, 1, 2, virtual=True)]
    info = await make(fake).media_info(ref("Severance", "series", tvdb="371980"))
    assert info is not None and info.status == "partial"
    assert info.summary == "1 of 2 episodes available"
    assert info.links[0].label == "Play in Jellyfin"
    assert info.links[0].url == f"{SERVER}/web/index.html#!/details?id={gid(1)}"
    assert [(u.number, u.state) for u in info.units] == [(1.0, "available"), (2.0, "missing")]


async def test_media_info_series_available_and_public_url(fake: FakeJellyfin) -> None:
    info = await make(fake, public_url="https://media.example.org/").media_info(
        ref("x", "series", imdb="tt11280740")
    )
    assert info is not None and info.status == "available" and info.summary == "4 episodes"
    assert info.links[0].url.startswith("https://media.example.org/web/index.html#!/details?id=")


async def test_media_info_movie_title_fallback_and_none(fake: FakeJellyfin) -> None:
    info = await make(fake).media_info(ref("Dune", "movie"))
    assert info is not None and info.status == "available" and info.units[0].state == "available"
    assert await make(fake).media_info(ref("Unknown Film", "movie", tmdb="404")) is None
    assert await make(fake).media_info(ref("Dune", "anime")) is None


async def test_media_info_ambiguous_title_is_none(fake: FakeJellyfin) -> None:
    fake.works.append(movie(8, "Dune", 1984, {}))
    assert await make(fake).media_info(ref("Dune", "movie")) is None


async def test_media_info_series_without_episodes(fake: FakeJellyfin) -> None:
    fake.episodes[1] = []
    info = await make(fake).media_info(ref("Severance", "series", tvdb="371980"))
    assert info is not None and info.status == "unknown"


async def test_media_info_skips_malformed_episodes(fake: FakeJellyfin) -> None:
    fake.episodes[1] = [{"Id": gid(70)}, episode(11, 1, 1, 1)]
    info = await make(fake).media_info(ref("Severance", "series", tvdb="371980"))
    assert info is not None and len(info.units) == 1


# -- secrets ---------------------------------------------------------------------------------


async def test_key_never_leaks(
    env: Env, fake: FakeJellyfin, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake.raw[f"/Shows/{gid(1)}/Episodes"] = httpx.Response(500, text=f"boom {KEY}")
    await env.seed("Severance", ids={"tvdb": "371980"})
    ctx = env.ctx()
    j = make(fake)
    result = await j.sync_in(ctx)
    await j.test_connection()
    blob = json.dumps([e.message for e in result.errors]) + json.dumps(ctx.state) + caplog.text
    blob += repr(j) + repr(j.config)
    assert KEY not in blob
    assert all(KEY not in str(r.url) for r in fake.requests)


def test_callable_signature() -> None:
    _: Callable[..., Any] = JellyfinIntegration
