"""Skill ratings (issue #96): hand-computed Elo values, pure and through the API.

Model and definitions: ``docs/games-stats.md`` ("Rating"). Start 1500, K 32. Expected score of a
player rated ``a`` against ``b``: ``1 / (1 + 10 ** ((b - a) / 400))``. Values in the comments are
worked out by hand (rounded to 4 decimals where they are not exact).
"""

from __future__ import annotations

from datetime import UTC, datetime
from fractions import Fraction
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from lumtracker.games.rating import (
    HISTORY_MAX_POINTS,
    K_FACTOR,
    START_RATING,
    RatedPlay,
    downsample,
    expected_score,
    play_changes,
    replay,
)
from test_games_api import game, me, play, player  # noqa: F401

WHEN = datetime(2026, 1, 1, 10, tzinfo=UTC)


def rated(play_id: int, positions: dict[int, int], day: int = 1, game_id: int = 1) -> RatedPlay:
    at = datetime(2026, 1, day, 10, tzinfo=UTC)
    return RatedPlay(play_id, game_id, at, {k: Fraction(v) for k, v in positions.items()})


# --- pure functions -----------------------------------------------------------------------


def test_constants() -> None:
    assert (START_RATING, K_FACTOR, HISTORY_MAX_POINTS) == (1500.0, 32.0, 200)


def test_expected_score() -> None:
    assert expected_score(1500, 1500) == pytest.approx(0.5)
    # 400 points higher: 1 / (1 + 10**-1) = 10/11
    assert expected_score(1900, 1500) == pytest.approx(10 / 11)
    # 1516 against 1484: 1 / (1 + 10**-0.08) = 0.5459 (4 decimals)
    assert expected_score(1516, 1484) == pytest.approx(0.5459, abs=1e-4)


def test_two_player_win_is_plain_elo() -> None:
    # Equal players: expected 0.5, the winner moves by K/2 = 16, the loser by -16.
    out = replay([rated(1, {10: 1, 20: 2})])
    assert out.ratings == {10: pytest.approx(1516.0), 20: pytest.approx(1484.0)}
    assert out.rated_plays == {10: 1, 20: 1}


def test_second_two_player_play_uses_updated_ratings() -> None:
    # After play 1 the ratings are 1516 (10) and 1484 (20). In play 2, 10 loses: expected 10 is
    # 0.5459, so 10 changes by 32 * (0 - 0.5459) = -17.4695 and 20 by +17.4695.
    out = replay([rated(1, {10: 1, 20: 2}), rated(2, {10: 2, 20: 1}, day=2)])
    assert out.ratings[10] == pytest.approx(1498.5305, abs=1e-3)
    assert out.ratings[20] == pytest.approx(1501.4695, abs=1e-3)
    assert out.ratings[10] + out.ratings[20] == pytest.approx(3000.0)  # zero-sum


def test_two_player_tie_changes_nothing() -> None:
    # Both placed first (tie): score 0.5 each against an expected 0.5.
    out = replay([rated(1, {10: 1, 20: 1})])
    assert out.ratings == {10: pytest.approx(1500.0), 20: pytest.approx(1500.0)}
    assert out.rated_plays == {10: 1, 20: 1}


def test_three_players_by_position() -> None:
    # A first, B second, C third; all at 1500 (expected 0.5 for every pair).
    # A: pairs (win, win) -> mean (0.5 + 0.5) / 2 = 0.5 -> +16. B: (loss, win) -> 0.
    # C: (loss, loss) -> -0.5 -> -16.
    ch = play_changes(
        {1: 1500.0, 2: 1500.0, 3: 1500.0}, {1: Fraction(1), 2: Fraction(2), 3: Fraction(3)}
    )
    assert ch == {1: pytest.approx(16.0), 2: pytest.approx(0.0), 3: pytest.approx(-16.0)}


def test_three_players_with_a_tie_for_first() -> None:
    # A and B tie for first (1.5 each), C third. A: vs B tie (0), vs C win (+0.5) -> mean 0.25 -> +8.
    # B: the same, +8. C: loses to both (-1) -> mean -0.5 -> -16. Total 0 (zero-sum).
    out = replay([rated(1, {1: 1, 2: 1, 3: 3})])
    assert out.ratings == {
        1: pytest.approx(1508.0),
        2: pytest.approx(1508.0),
        3: pytest.approx(1484.0),
    }


def test_changes_are_zero_sum_for_any_play() -> None:
    ratings = {1: 1600.0, 2: 1450.0, 3: 1500.0, 4: 1333.0}
    positions = {1: Fraction(2), 2: Fraction(1), 3: Fraction(3, 2), 4: Fraction(4)}
    ch = play_changes(ratings, positions)
    assert sum(ch.values()) == pytest.approx(0.0, abs=1e-9)


def test_solo_plays_are_not_rated() -> None:
    out = replay([rated(1, {10: 1}), rated(2, {10: 1, 20: 2}, day=2)])
    assert out.rated_plays == {10: 1, 20: 1}
    assert out.ratings[10] == pytest.approx(1516.0)


def test_replay_order_is_played_at_then_id() -> None:
    # Same played_at: the lower id is replayed first, whatever the input order.
    a = rated(1, {10: 1, 20: 2}, day=1)
    b = rated(2, {10: 2, 20: 1}, day=1)
    forward = replay([a, b])
    backward = replay([b, a])
    assert forward.ratings == backward.ratings
    assert forward.ratings[10] == pytest.approx(1498.5305, abs=1e-3)  # a first, then b


def test_history_records_rating_after_each_play() -> None:
    out = replay([rated(1, {10: 1, 20: 2}), rated(2, {10: 2, 20: 1}, day=2)])
    steps = out.history[10]
    assert [s.play_id for s in steps] == [1, 2]
    assert steps[0].rating == pytest.approx(1516.0)
    assert steps[0].change == pytest.approx(16.0)
    assert steps[1].change == pytest.approx(-17.4695, abs=1e-3)


def test_downsample() -> None:
    assert downsample(list(range(10)), 10) == (list(range(10)), False)
    # 10 items to 4 points: indices round(i * 9 / 3) = 0, 3, 6, 9 (first and last kept).
    assert downsample(list(range(10)), 4) == ([0, 3, 6, 9], True)
    assert downsample(list(range(10)), 2) == ([0, 9], True)
    many = list(range(1000))
    kept, sampled = downsample(many, HISTORY_MAX_POINTS)
    assert sampled and len(kept) == HISTORY_MAX_POINTS
    assert kept[0] == 0 and kept[-1] == 999
    assert kept == sorted(kept)
    with pytest.raises(ValueError):
        downsample(many, 1)


# --- API ------------------------------------------------------------------------------------


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


def ratings(c: TestClient, **q: Any) -> dict[str, Any]:
    resp = c.get("/api/games/ratings", params=q)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


class World:
    """Me and Ann. Azul: two 2-player plays at the same time (order by id). Brass: three
    plays that are not rated (cooperative, solo, and no order)."""

    def __init__(self, c: TestClient) -> None:
        self.c = c
        self.me = me(c)["id"]
        self.ann = player(c, "Ann")["id"]
        self.azul = game(c, "Azul")["id"]
        self.brass = game(c, "Brass")["id"]
        self.group = c.post("/api/games/groups", json={"name": "Friends"}).json()["id"]
        m, a = self.me, self.ann
        self.p1 = play(
            c,
            self.azul,
            [r(m, rank=1, is_winner=True), r(a, rank=2, is_winner=False)],
            played_at="2026-01-01T10:00:00Z",
            group_id=self.group,
        )["id"]
        # Same played_at, created later: replayed second (id order). Ann wins this one.
        self.p2 = play(
            c,
            self.azul,
            [r(m, rank=2, is_winner=False), r(a, rank=1, is_winner=True)],
            played_at="2026-01-01T10:00:00Z",
        )["id"]
        self.coop = play(
            c,
            self.brass,
            [r(m, is_winner=True), r(a, is_winner=True)],
            played_at="2026-01-03T10:00:00Z",
            cooperative=True,
        )["id"]
        self.solo = play(
            c,
            self.brass,
            [r(m, score=5, is_winner=True)],
            played_at="2026-01-04T10:00:00Z",
        )["id"]
        self.no_order = play(
            c,
            self.brass,
            [r(m, is_winner=True), r(a, is_winner=False)],
            played_at="2026-01-05T10:00:00Z",
        )["id"]


@pytest.fixture
def w(auth_client: TestClient) -> World:
    return World(auth_client)


def by_pid(rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    return {row["player_id"]: row for row in rows}


def test_two_plays_rate_both_players(w: World) -> None:
    out = ratings(w.c)
    assert out["constants"] == {"start_rating": 1500.0, "k_factor": 32.0, "history_max_points": 200}
    assert out["plays_used"] == 2
    assert out["skipped"] == {"cooperative": 1, "solo": 1, "no_order": 1}
    players = by_pid(out["players"])
    # Play 1: me 1516, Ann 1484. Play 2 (Ann wins, expected 0.5459 for me):
    # me 1516 - 17.4695 = 1498.5305 -> 1498.5 ; Ann 1484 + 17.4695 = 1501.4695 -> 1501.5.
    assert players[w.me]["rating"] == 1498.5
    assert players[w.me]["rating_change"] == -1.5
    assert players[w.me]["rated_plays"] == 2
    assert players[w.ann]["rating"] == 1501.5
    assert players[w.ann]["rating_change"] == 1.5
    # Rated players first, highest first.
    assert [p["player_id"] for p in out["players"]] == [w.ann, w.me]


def test_history_points_and_order(w: World) -> None:
    mine = by_pid(ratings(w.c)["players"])[w.me]
    assert mine["history_total"] == 2
    assert mine["history_sampled"] is False
    assert [h["play_id"] for h in mine["history"]] == [w.p1, w.p2]
    assert [h["rating"] for h in mine["history"]] == [1516.0, 1498.5]
    assert [h["change"] for h in mine["history"]] == [16.0, -17.5]


def test_by_game_table(w: World) -> None:
    out = ratings(w.c)
    assert [g["name"] for g in out["by_game"]] == ["Azul"]  # Brass has no rated play
    azul = out["by_game"][0]
    assert azul["plays_used"] == 2
    assert [p["player_id"] for p in azul["players"]] == [w.ann, w.me]


def test_group_filter_rates_only_that_group(w: World) -> None:
    out = ratings(w.c, group_id=w.group)
    assert out["plays_used"] == 1
    assert out["skipped"] == {"cooperative": 0, "solo": 0, "no_order": 0}
    players = by_pid(out["players"])
    assert players[w.me]["rating"] == 1516.0
    assert players[w.ann]["rating"] == 1484.0


def test_game_filter_only_unrated_plays(w: World) -> None:
    out = ratings(w.c, game_id=w.brass)
    assert out["plays_used"] == 0
    assert out["skipped"] == {"cooperative": 1, "solo": 1, "no_order": 1}
    players = by_pid(out["players"])
    assert players[w.me]["rating"] is None
    assert players[w.me]["rated_plays"] == 0
    assert players[w.me]["history"] == []
    assert out["by_game"] == []


def test_player_filter_narrows_output_only(w: World) -> None:
    out = ratings(w.c, player_id=w.ann)
    assert [p["player_id"] for p in out["players"]] == [w.ann]
    assert out["players"][0]["rating"] == 1501.5  # computed from all plays, as without the filter
    assert [[p["player_id"] for p in g["players"]] for g in out["by_game"]] == [[w.ann]]
    assert out["plays_used"] == 2


def test_player_filter_leaves_out_games_without_them(w: World) -> None:
    # A rated Chess play between me and Bob: Ann is not in it, so Chess is not in her by_game.
    chess = game(w.c, "Chess")["id"]
    bob = player(w.c, "Bob")["id"]
    play(
        w.c,
        chess,
        [r(w.me, rank=1, is_winner=True), r(bob, rank=2, is_winner=False)],
        played_at="2026-01-06T10:00:00Z",
    )
    assert [g["name"] for g in ratings(w.c)["by_game"]] == ["Azul", "Chess"]
    out = ratings(w.c, player_id=w.ann)
    assert [g["name"] for g in out["by_game"]] == ["Azul"]


def test_year_outside_plays_is_empty(w: World) -> None:
    out = ratings(w.c, year=2025)
    assert out["plays_used"] == 0
    assert out["players"] == []
    assert out["by_game"] == []


def test_kind_filter(w: World) -> None:
    assert ratings(w.c, kind="board")["plays_used"] == 2
    out = ratings(w.c, kind="video")
    assert out["plays_used"] == 0 and out["players"] == []


def test_filters_echo(w: World) -> None:
    out = ratings(w.c, year=2026, game_id=w.azul, kind="board", player_id=w.me)
    assert out["filters"] == {
        "year": 2026,
        "game_id": w.azul,
        "group_id": None,
        "kind": "board",
        "player_id": w.me,
    }


def test_ids_not_yours_and_bad_kind(w: World) -> None:
    assert w.c.get("/api/games/ratings", params={"game_id": 99999}).status_code == 404
    assert w.c.get("/api/games/ratings", params={"group_id": 99999}).status_code == 404
    assert w.c.get("/api/games/ratings", params={"player_id": 99999}).status_code == 404
    assert w.c.get("/api/games/ratings", params={"kind": "bogus"}).status_code == 422


def test_ratings_route_not_shadowed(auth_client: TestClient) -> None:
    # The route sits before the /{game_id} routes.
    assert auth_client.get("/api/games/ratings").status_code == 200


def test_query_count_is_flat(auth_client: TestClient) -> None:
    c = auth_client
    engine = c.app.state.engine.sync_engine  # type: ignore[attr-defined]
    m = me(c)["id"]
    others = [player(c, f"P{i}")["id"] for i in range(3)]
    g = game(c, "Azul")["id"]
    play(
        c,
        g,
        [r(m, rank=1, is_winner=True), r(others[0], rank=2, is_winner=False)],
        played_at="2026-02-01T10:00:00Z",
    )

    def statements() -> int:
        seen: list[str] = []

        def on(*args: Any) -> None:
            seen.append(args[2])

        event.listen(engine, "before_cursor_execute", on)
        try:
            resp = c.get("/api/games/ratings")
        finally:
            event.remove(engine, "before_cursor_execute", on)
        assert resp.status_code == 200, resp.text
        return len(seen)

    few = statements()
    for i in range(25):
        gid = game(c, f"G{i}")["id"]
        play(
            c,
            gid,
            [r(m, rank=1, is_winner=True), *[r(p, rank=2, is_winner=False) for p in others]],
            played_at="2026-03-01T10:00:00Z",
        )
    assert statements() == few
    assert few < 12
