"""Finishing comparisons: every figure checked against a hand-computed history.

Endpoint: ``GET /api/games/players/{id}/comparisons``. The player is "me" unless a test says
otherwise. Plays (all in Azul unless noted):

* P1 ranks: me 1, Ann 2, Bob 3.      Ann lower, Bob lower.
* P2 ranks: me 2, Ann 1, Bob 3.      Ann higher, Bob lower.
* P3 scores: me 10, Ann 20, Bob 5.   Ann higher, Bob lower.
* P4 ranks: me 1, Ann 1, Bob 2 (tie).  Ann equal, Bob lower.
* P5 cooperative (Brass), ranks me 1, Ann 2: skipped as cooperative.
* P6 solo (Brass), me only: skipped as solo.
* P7 me rank 1, Ann score 5: no common order, skipped as no_order.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from test_games_api import game, me, play, player  # noqa: F401


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


def comparisons(c: TestClient, pid: int, **q: Any) -> dict[str, Any]:
    resp = c.get(f"/api/games/players/{pid}/comparisons", params=q)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def row(out: dict[str, Any], name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(c for c in out["comparisons"] if c["name"] == name)
    return found


@pytest.fixture
def world(auth_client: TestClient) -> dict[str, Any]:
    c = auth_client
    me_player = me(c)
    m = me_player["id"]
    ann = player(c, "Ann")["id"]
    bob = player(c, "Bob")["id"]
    azul = game(c, "Azul")["id"]
    brass = game(c, "Brass")["id"]

    def add(gid: int, results: list[dict[str, Any]], day: int, **kw: Any) -> None:
        play(c, gid, results, played_at=f"2026-02-{day:02d}T10:00:00Z", **kw)

    add(azul, [r(m, rank=1), r(ann, rank=2), r(bob, rank=3)], 1)
    add(azul, [r(m, rank=2), r(ann, rank=1), r(bob, rank=3)], 2)
    add(azul, [r(m, score=10), r(ann, score=20), r(bob, score=5)], 3)
    add(azul, [r(m, rank=1), r(ann, rank=1), r(bob, rank=2)], 4)
    add(brass, [r(m, is_winner=True), r(ann, is_winner=True)], 5, cooperative=True)
    add(brass, [r(m, rank=1)], 6)
    add(azul, [r(m, rank=1), r(ann, score=5)], 7)
    return {
        "c": c,
        "me": m,
        "me_name": me_player["name"],
        "ann": ann,
        "bob": bob,
        "azul": azul,
        "brass": brass,
    }


def test_comparisons_count_higher_lower_and_equal(world: dict[str, Any]) -> None:
    out = comparisons(world["c"], world["me"])
    ann = row(out, "Ann")
    # Compared in P1, P2, P3, P4. Ann higher in P2, P3; lower in P1; level in P4.
    assert (ann["plays_compared"], ann["higher"], ann["lower"], ann["equal"]) == (4, 2, 1, 1)
    assert ann["higher_rate"] == 0.5
    assert ann["lower_rate"] == 0.25
    bob = row(out, "Bob")
    # Bob is lower in all four compared plays.
    assert (bob["plays_compared"], bob["higher"], bob["lower"], bob["equal"]) == (4, 0, 4, 0)
    assert bob["higher_rate"] == 0.0
    assert bob["lower_rate"] == 1.0


def test_skipped_plays_are_counted_by_reason(world: dict[str, Any]) -> None:
    out = comparisons(world["c"], world["me"])
    assert out["skipped"] == {"cooperative": 1, "solo": 1, "no_order": 1}


def test_the_comparison_is_from_the_other_players_side(world: dict[str, Any]) -> None:
    # Viewed from Ann: me is higher in P1 and level in P4, lower in P2 and P3.
    out = comparisons(world["c"], world["ann"])
    me_row = row(out, world["me_name"])
    assert (me_row["higher"], me_row["lower"], me_row["equal"]) == (1, 2, 1)


def test_a_filter_by_game_limits_the_plays(world: dict[str, Any]) -> None:
    out = comparisons(world["c"], world["me"], game_id=world["brass"])
    # Only Brass plays: the cooperative and the solo play. Nothing is comparable.
    assert out["comparisons"] == []
    assert out["skipped"] == {"cooperative": 1, "solo": 1, "no_order": 0}


def test_an_unknown_player_is_not_found(world: dict[str, Any]) -> None:
    resp = world["c"].get("/api/games/players/999999/comparisons")
    assert resp.status_code == 404
