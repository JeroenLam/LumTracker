"""Placement statistics (issue #94): every figure checked against a hand-computed history.

Definitions: ``docs/games-stats.md`` ("Placement"). Each expected value below is worked out by
hand in the comments; the player is "me" unless a test says otherwise.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from test_games_api import bob, game, me, play, player  # noqa: F401  (bob is a fixture)


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


def placements(c: TestClient, pid: int, **q: Any) -> dict[str, Any]:
    resp = c.get(f"/api/games/players/{pid}/placements", params=q)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def bins(s: dict[str, Any]) -> list[int]:
    return [b["plays"] for b in s["histogram"]]


class World:
    """Me against Ann, Bob, Cy, Dee, Eve, Fay in Azul and Brass (16 plays, see below)."""

    def __init__(self, c: TestClient) -> None:
        self.c = c
        self.me = me(c)["id"]
        self.ann, self.bob, self.cy, self.dee, self.eve, self.fay = (
            player(c, n)["id"] for n in ("Ann", "Bob", "Cy", "Dee", "Eve", "Fay")
        )
        self.azul = game(c, "Azul")["id"]
        self.brass = game(c, "Brass")["id"]
        self.group = c.post("/api/games/groups", json={"name": "Friends"}).json()["id"]
        m, a, b, cy, d, e, f = (self.me, self.ann, self.bob, self.cy, self.dee, self.eve, self.fay)
        z, br, g = self.azul, self.brass, self.group

        def add(gid: int, results: list[dict[str, Any]], day: int, **kw: Any) -> None:
            play(c, gid, results, played_at=f"2026-01-{day:02d}T10:00:00Z", **kw)

        # P1 3 players by rank: me 1 (win), Ann 2, Bob 3. Normalised 0. Group Friends.
        add(
            z,
            [
                r(m, rank=1, is_winner=True),
                r(a, rank=2, is_winner=False),
                r(b, rank=3, is_winner=False),
            ],
            1,
            group_id=g,
        )
        # P2 3 players by rank, tie: me and Ann 1 (both win), Bob 3. Share 1.5: normalised 0.25.
        add(
            z,
            [
                r(m, rank=1, is_winner=True),
                r(a, rank=1, is_winner=True),
                r(b, rank=3, is_winner=False),
            ],
            2,
            group_id=g,
        )
        # P3 3 players by score: Ann 20 (win), me 10, Bob 5. Me 2nd: normalised 0.5 (loss).
        add(
            z,
            [
                r(m, score=10, is_winner=False),
                r(a, score=20, is_winner=True),
                r(b, score=5, is_winner=False),
            ],
            3,
            group_id=g,
        )
        # P4 2 players by score, tie 7-7 (both win = draw). Share 1.5: normalised 0.5.
        add(z, [r(m, score=7, is_winner=True), r(a, score=7, is_winner=True)], 4, group_id=g)
        # P5 2 players by rank: Ann 1 (win), me 2. Last: normalised 1 (loss).
        add(z, [r(m, rank=2, is_winner=False), r(a, rank=1, is_winner=True)], 5, group_id=g)
        # P6 2 players by rank: me 1 (win), Ann 2. First: normalised 0.
        add(z, [r(m, rank=1, is_winner=True), r(a, rank=2, is_winner=False)], 6, group_id=g)
        # P7 Brass, 4 players by score: me 30 (win) first. Normalised 0.
        add(
            br,
            [
                r(m, score=30, is_winner=True),
                r(a, score=20, is_winner=False),
                r(b, score=10, is_winner=False),
                r(cy, score=5, is_winner=False),
            ],
            7,
        )
        # P8 Brass, 4 players by rank: Ann 1, Cy 2, me 3 (loss), Bob 4. Normalised 2/3.
        add(
            br,
            [
                r(m, rank=3, is_winner=False),
                r(a, rank=1, is_winner=True),
                r(b, rank=4, is_winner=False),
                r(cy, rank=2, is_winner=False),
            ],
            8,
        )
        # P9 Azul, 5 players all rank 1 (everyone wins = draw). Share 3: normalised 0.5.
        add(z, [r(p, rank=1, is_winner=True) for p in (m, a, b, cy, d)], 9)
        # P10 Azul, 6 players by rank: Ann 1 (win), Bob 2, Cy 3, Dee 4, Eve 5, me 6 (loss).
        # Last: normalised 1. Bucket 6+.
        add(
            z,
            [
                r(m, rank=6, is_winner=False),
                r(a, rank=1, is_winner=True),
                r(b, rank=2, is_winner=False),
                r(cy, rank=3, is_winner=False),
                r(d, rank=4, is_winner=False),
                r(e, rank=5, is_winner=False),
            ],
            10,
        )
        # P11 Azul, 7 players by score: me 70 (win) first. Normalised 0. Bucket 6+.
        add(
            z,
            [
                r(m, score=70, is_winner=True),
                r(a, score=60, is_winner=False),
                r(b, score=50, is_winner=False),
                r(cy, score=40, is_winner=False),
                r(d, score=30, is_winner=False),
                r(e, score=20, is_winner=False),
                r(f, score=10, is_winner=False),
            ],
            11,
        )
        # P12 Azul, me alone and the winner: solo, skipped (still a win in the win rate).
        add(z, [r(m, is_winner=True)], 12)
        # P13 Azul, cooperative, won: skipped as cooperative (never in a win rate).
        add(
            z,
            [r(m, is_winner=True), r(a, is_winner=True), r(b, is_winner=True)],
            13,
            cooperative=True,
        )
        # P14 Azul, 3 players, no rank and no score: no order, skipped. Me a win.
        add(z, [r(m, is_winner=True), r(a, is_winner=False), r(b, is_winner=False)], 14)
        # P15 Brass, 2 players, no rank and no score: no order, skipped. Me a loss.
        add(br, [r(m, is_winner=False), r(a, is_winner=True)], 15)
        # P16 Azul without me: Ann 1, Bob 2. Not counted for me at all.
        add(z, [r(a, rank=1, is_winner=True), r(b, rank=2, is_winner=False)], 16)

    def stats(self, **q: Any) -> dict[str, Any]:
        return placements(self.c, self.me, **q)


@pytest.fixture
def w(auth_client: TestClient) -> World:
    return World(auth_client)


def test_totals_skips_and_averages(w: World) -> None:
    s = w.stats()
    # 15 plays with me. Used 11 (P1-P11). Skipped: no order P14 P15, cooperative P13, solo P12.
    assert s["plays"] == 11
    assert s["skipped"] == {"no_order": 2, "cooperative": 1, "solo": 1}
    # Normalised values: 0 0.25 0.5 0.5 1 0 0 2/3 0.5 1 0 sum 53/12, mean 53/132 = 0.4015.
    assert s["average_normalised"] == 0.4015
    # Raw: 1 1.5 2 1.5 2 1 1 3 3 6 1 sum 23, mean 23/11 = 2.09.
    assert s["average_raw"] == 2.09
    # Participants per used play: 3 3 3 2 2 2 4 4 5 6 7 sum 41, mean 41/11 = 3.73.
    assert s["players_average_raw"] == 3.73
    # Win rate over all my plays: wins P1 P2 P6 P7 P11 P12 P14 = 7, losses P3 P5 P8 P10 P15 = 5,
    # draws P4 P9 = 2; cooperative P13 left out. 7 / 14 = 0.5.
    assert s["win_rate"] == 0.5
    assert s["player_id"] == w.me


def test_histogram_bins_and_edges(w: World) -> None:
    s = w.stats()
    # Normalised 0 (P1 P6 P7 P11) in bin 0; 0.25 (P2) in bin 2; 0.5 (P3 P4 P9) in bin 5;
    # 2/3 (P8) in bin 6; 1 (P5 P10) in the last bin, which includes 1.
    assert bins(s) == [4, 0, 1, 0, 0, 3, 1, 0, 0, 2]
    assert s["histogram"][0] == {"low": 0.0, "high": 0.1, "plays": 4}
    assert s["histogram"][-1] == {"low": 0.9, "high": 1.0, "plays": 2}
    assert len(s["histogram"]) == 10


def test_player_count_buckets(w: World) -> None:
    by = {(b["min_players"], b["max_players"]): b for b in w.stats()["by_player_count"]}
    assert list(by) == [(2, 2), (3, 3), (4, 4), (5, 5), (6, None)]

    # 2 players: P4 (0.5, draw) P5 (1, loss) P6 (0, win); no-order P15 (loss) counts in the rate.
    b2 = by[(2, 2)]
    assert (b2["plays"], b2["average_normalised"], b2["average_raw"]) == (3, 0.5, 1.5)
    assert b2["win_rate"] == 0.25  # 1 win of 4 decided (1 win, 2 losses, 1 draw)
    assert [x["plays"] for x in b2["histogram"]] == [1, 0, 1, 0, 1]

    # 3 players: P1 (0) P2 (0.25) P3 (0.5); no-order P14 (win) counts in the rate: 3 of 4.
    b3 = by[(3, 3)]
    assert (b3["plays"], b3["average_normalised"], b3["average_raw"]) == (3, 0.25, 1.5)
    assert b3["win_rate"] == 0.75
    assert [x["plays"] for x in b3["histogram"]] == [1, 1, 1, 0, 0]

    # 4 players: P7 (0) P8 (2/3): mean 1/3; raw 1 and 3; one win, one loss.
    b4 = by[(4, 4)]
    assert (b4["plays"], b4["average_normalised"], b4["average_raw"]) == (2, 0.3333, 2.0)
    assert b4["win_rate"] == 0.5
    assert [x["plays"] for x in b4["histogram"]] == [1, 0, 0, 1, 0]

    # 5 players: P9 all tied first, share 3, normalised 0.5, a draw: rate 0 of 1.
    b5 = by[(5, 5)]
    assert (b5["plays"], b5["average_normalised"], b5["average_raw"]) == (1, 0.5, 3.0)
    assert b5["win_rate"] == 0.0
    assert [x["plays"] for x in b5["histogram"]] == [0, 0, 1, 0, 0]

    # 6+: P10 (6 players, last, loss) and P11 (7 players, first, win): mean 0.5, raw 3.5.
    b6 = by[(6, None)]
    assert (b6["plays"], b6["average_normalised"], b6["average_raw"]) == (2, 0.5, 3.5)
    assert b6["win_rate"] == 0.5
    assert [x["plays"] for x in b6["histogram"]] == [1, 0, 0, 0, 1]


def test_by_game(w: World) -> None:
    games = [
        (g["game_id"], g["name"], g["plays"], g["average_normalised"], g["win_rate"])
        for g in w.stats()["by_game"]
    ]
    # Azul: 9 used plays, mean 3.75/9 = 0.4167; my rate 6 wins / 11 decided = 0.5455.
    # Brass: 2 used plays (P15 has no order), mean 1/3; rate 1 win of 3 = 0.3333.
    assert games == [
        (w.azul, "Azul", 9, 0.4167, 0.5455),
        (w.brass, "Brass", 2, 0.3333, 0.3333),
    ]


def test_group_filter(w: World) -> None:
    s = w.stats(group_id=w.group)
    # Friends holds P1 to P6, all used: normalised sum 2.25 over 6 = 0.375; raw sum 9 = 1.5.
    # Wins P1 P2 P6, losses P3 P5, draw P4: 3 / 6 = 0.5.
    assert (s["plays"], s["average_normalised"], s["average_raw"], s["win_rate"]) == (
        6,
        0.375,
        1.5,
        0.5,
    )
    assert s["skipped"] == {"no_order": 0, "cooperative": 0, "solo": 0}
    assert s["filters"]["group_id"] == w.group


def test_game_filter(w: World) -> None:
    s = w.stats(game_id=w.brass)
    # Brass: P7, P8 used; P15 no order. Mean 1/3, one bin-0 and one bin-6 play.
    assert s["plays"] == 2
    assert s["skipped"] == {"no_order": 1, "cooperative": 0, "solo": 0}
    assert s["average_normalised"] == 0.3333
    assert bins(s) == [1, 0, 0, 0, 0, 0, 1, 0, 0, 0]
    assert [g["game_id"] for g in s["by_game"]] == [w.brass]


@pytest.mark.parametrize("q", [{"kind": "video"}, {"year": 2025}])
def test_empty_scope_has_null_averages(w: World, q: dict[str, Any]) -> None:
    s = w.stats(**q)
    assert s["plays"] == 0
    assert s["skipped"] == {"no_order": 0, "cooperative": 0, "solo": 0}
    assert (s["average_normalised"], s["average_raw"], s["players_average_raw"]) == (
        None,
        None,
        None,
    )
    assert s["win_rate"] is None
    assert bins(s) == [0] * 10
    assert s["by_game"] == []
    assert all(b["plays"] == 0 and b["win_rate"] is None for b in s["by_player_count"])


def test_year_and_kind_filters_echo(w: World) -> None:
    s = w.stats(year=2026, kind="board")
    assert s["plays"] == 11
    assert s["filters"] == {"year": 2026, "game_id": None, "group_id": None, "kind": "board"}


def test_rank_beats_score(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Azul")["id"]
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    # Rank says Ann first, score says me first: the rank decides, so I am last (normalised 1).
    play(
        c,
        g,
        [r(m, rank=2, score=90, is_winner=False), r(a, rank=1, score=10, is_winner=True)],
        played_at="2026-01-01T10:00:00Z",
    )
    s = placements(c, m)
    assert s["average_normalised"] == 1.0 and s["average_raw"] == 2.0
    assert bins(s)[-1] == 1


def test_partial_ranks_fall_back_to_score(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Azul")["id"]
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    b = player(c, "Bob")["id"]
    # Not everyone has a rank, so the order is by score: Ann 9, Bob 7, me 5. Me third of three.
    play(
        c,
        g,
        [
            r(m, rank=1, score=5, is_winner=False),
            r(a, rank=2, score=9, is_winner=True),
            r(b, score=7, is_winner=False),
        ],
        played_at="2026-01-01T10:00:00Z",
    )
    s = placements(c, m)
    assert s["average_raw"] == 3.0 and s["average_normalised"] == 1.0


def test_absent_player_and_no_order_only(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Azul")["id"]
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    b = player(c, "Bob")["id"]
    # A ranked play without me, and a play with me but no order: only the second counts.
    play(c, g, [r(a, rank=1), r(b, rank=2)], played_at="2026-01-01T10:00:00Z")
    play(c, g, [r(m, is_winner=True), r(a, is_winner=False)], played_at="2026-01-02T10:00:00Z")
    s = placements(c, m)
    assert s["plays"] == 0
    assert s["skipped"] == {"no_order": 1, "cooperative": 0, "solo": 0}
    assert s["win_rate"] == 1.0  # the no-order win still counts for the win rate


def test_foreign_player_group_and_game_are_404(auth_client: TestClient, bob: TestClient) -> None:  # noqa: F811
    m = me(auth_client)["id"]
    assert bob.get(f"/api/games/players/{m}/placements").status_code == 404
    assert auth_client.get("/api/games/players/999999/placements").status_code == 404
    other_game = game(bob, "Theirs")["id"]
    other_group = bob.post("/api/games/groups", json={"name": "Theirs"}).json()["id"]
    assert (
        auth_client.get(
            f"/api/games/players/{m}/placements", params={"game_id": other_game}
        ).status_code
        == 404
    )
    assert (
        auth_client.get(
            f"/api/games/players/{m}/placements", params={"group_id": other_group}
        ).status_code
        == 404
    )


def test_unknown_kind_is_422(auth_client: TestClient) -> None:
    m = me(auth_client)["id"]
    resp = auth_client.get(f"/api/games/players/{m}/placements", params={"kind": "bogus"})
    assert resp.status_code == 422


def test_placements_route_not_shadowed(auth_client: TestClient) -> None:
    # The route sits before the /{game_id} routes; a numeric player id must not reach them.
    m = me(auth_client)["id"]
    assert auth_client.get(f"/api/games/players/{m}/placements").status_code == 200


def test_query_count_is_flat(auth_client: TestClient) -> None:
    c = auth_client
    engine = c.app.state.engine.sync_engine  # type: ignore[attr-defined]
    m = me(c)["id"]
    others = [player(c, f"P{i}")["id"] for i in range(3)]
    g = game(c, "Azul")["id"]
    play(c, g, [r(m, rank=1), r(others[0], rank=2)], played_at="2026-02-01T10:00:00Z")
    path = f"/api/games/players/{m}/placements"

    def statements() -> int:
        seen: list[str] = []

        def on(*args: Any) -> None:
            seen.append(args[2])

        event.listen(engine, "before_cursor_execute", on)
        try:
            resp = c.get(path)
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
            [r(m, score=i), *[r(p, score=1) for p in others]],
            played_at="2026-03-01T10:00:00Z",
        )
    assert statements() == few
    assert few < 12
