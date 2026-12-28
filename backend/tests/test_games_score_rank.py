"""Score-only plays derive their ranks (issue #116): stored like a ranked play, placement unchanged."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from test_games_api import game, me, play, player


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


def ranks(p: dict[str, Any]) -> dict[str, int | None]:
    return {x["player_name"]: x["rank"] for x in p["results"]}


def placement_of(c: TestClient, pid: int) -> dict[str, Any]:
    resp = c.get(f"/api/games/players/{pid}/placements")
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def test_score_only_play_stores_ranks_and_ties_share(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Azul")["id"]
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    b = player(c, "Bob")["id"]
    p = play(c, g, [r(m, score=5), r(a, score=9), r(b, score=9)])
    assert ranks(p) == {"admin": 3, "Ann": 1, "Bob": 1}
    # scores are kept as given; winners are the players with the best score
    assert {x["player_name"]: x["score"] for x in p["results"]} == {"admin": 5, "Ann": 9, "Bob": 9}
    assert sorted(w["player_name"] for w in p["winners"]) == ["Ann", "Bob"]
    got = c.get(f"/api/games/plays/{p['id']}").json()
    assert ranks(got) == {"admin": 3, "Ann": 1, "Bob": 1}


def test_partial_scores_store_no_ranks(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Azul")["id"]
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    p = play(c, g, [r(m, score=5), r(a)])
    assert ranks(p) == {"admin": None, "Ann": None}
    assert [w["player_name"] for w in p["winners"]] == ["admin"]


def test_explicit_rank_and_winner_are_respected(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Azul")["id"]
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    p = play(c, g, [r(m, score=9, rank=2), r(a, score=1)])
    assert ranks(p) == {"admin": 2, "Ann": None}
    assert [w["player_name"] for w in p["winners"]] == ["admin"]
    p2 = play(c, g, [r(m, score=9, is_winner=False), r(a, score=1, is_winner=True)])
    assert ranks(p2) == {"admin": None, "Ann": None}
    assert [w["player_name"] for w in p2["winners"]] == ["Ann"]


def test_cooperative_play_stores_no_ranks(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Pandemic")["id"]
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    p = play(c, g, [r(m, score=50, is_winner=True), r(a, score=40)], cooperative=True)
    assert ranks(p) == {"admin": None, "Ann": None}
    assert sorted(w["player_name"] for w in p["winners"]) == ["Ann", "admin"]


def test_placement_unchanged_by_derived_ranks(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Azul")["id"]
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    b = player(c, "Bob")["id"]
    # Score-only: me 5, Ann 9, Bob 9 (ties share first: positions 1.5, 1.5, 3).
    play(c, g, [r(m, score=5), r(a, score=9), r(b, score=9)], played_at="2026-01-01T10:00:00Z")
    scored = placement_of(c, m)
    # The same play with the ranks typed in by hand: the placement figures must match.
    play(c, g, [r(m, rank=3), r(a, rank=1), r(b, rank=1)], played_at="2026-01-02T10:00:00Z")
    ranked = placement_of(c, m)
    # Two plays, me third of three in each: raw 3.0, normalised 1.0.
    assert scored["average_raw"] == ranked["average_raw"] == 3.0
    assert scored["average_normalised"] == ranked["average_normalised"] == 1.0
