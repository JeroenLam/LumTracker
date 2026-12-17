"""Who-beats-whom rivalry matrix: every figure checked against a hand-computed history.

Definitions: ``docs/games-stats.md`` ("Rivalries"). The application user is "admin" (the "me"
player); the others are Ann and Bob. Placement order: rank, else score; ties share positions.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from test_games_api import bob, game, me, play, player  # noqa: F401  (bob is a fixture)


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


def matrix(c: TestClient, **q: Any) -> dict[str, Any]:
    resp = c.get("/api/games/rivalries", params=q)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def cell(m: dict[str, Any], a: int, b: int) -> dict[str, Any]:
    (found,) = [c for c in m["cells"] if c["player_id"] == a and c["opponent_id"] == b]
    return dict(found)


def counts(c: dict[str, Any]) -> tuple[int, int, int, int, int, int]:
    """(plays, decided, wins, losses, ties, undecided) of one cell."""
    return (
        c["plays"],
        c["decided_plays"],
        c["wins"],
        c["losses"],
        c["ties"],
        c["undecided_plays"],
    )


class World:
    """admin, Ann and Bob in Azul and Brass. Nine plays, see the list below."""

    def __init__(self, c: TestClient) -> None:
        self.c = c
        self.me = me(c)["id"]
        self.ann = player(c, "Ann")["id"]
        self.bob = player(c, "Bob")["id"]
        self.azul = game(c, "Azul")["id"]
        self.brass = game(c, "Brass")["id"]
        self.group = c.post("/api/games/groups", json={"name": "Friends"}).json()["id"]
        m, a, b = self.me, self.ann, self.bob
        z, br, g = self.azul, self.brass, self.group

        def add(gid: int, results: list[dict[str, Any]], at: str, **kw: Any) -> None:
            play(c, gid, results, played_at=at, **kw)

        # P1 (Jan 1, Azul, group Friends) rank: admin 1, Ann 2, Bob 3.
        add(z, [r(m, rank=1), r(a, rank=2), r(b, rank=3)], "2026-01-01T10:00:00Z", group_id=g)
        # P2 (Jan 2, Azul, group Friends) score: admin 10, Ann 10, Bob 5 -> admin and Ann tie for 1st.
        add(
            z,
            [r(m, score=10), r(a, score=10), r(b, score=5)],
            "2026-01-02T10:00:00Z",
            group_id=g,
        )
        # P3 (Jan 3, Azul) rank: Ann 1, admin 2, Bob 2 -> admin and Bob tie for 2nd.
        add(z, [r(m, rank=2), r(a, rank=1), r(b, rank=2)], "2026-01-03T10:00:00Z")
        # P4 (Jan 4, Brass) no order: only the winner flag -> undecided for every pair.
        add(
            br,
            [r(m, is_winner=True), r(a, is_winner=False), r(b, is_winner=False)],
            "2026-01-04T10:00:00Z",
        )
        # P5 (Jan 5, Brass) cooperative: excluded.
        add(
            br,
            [r(m, is_winner=True), r(a, is_winner=True), r(b, is_winner=True)],
            "2026-01-05T10:00:00Z",
            cooperative=True,
        )
        # P6 (Jan 6, Azul) solo: excluded.
        add(z, [r(m, rank=1)], "2026-01-06T10:00:00Z")
        # P7 (Feb 1, Brass) rank, without admin: Bob 1, Ann 2.
        add(br, [r(b, rank=1), r(a, rank=2)], "2026-02-01T10:00:00Z")
        # P8 (June 2025, Azul) rank: Bob 1, admin 2.
        add(z, [r(b, rank=1), r(m, rank=2)], "2025-06-01T10:00:00Z")

    def get(self, **q: Any) -> dict[str, Any]:
        return matrix(self.c, **q)


@pytest.fixture
def w(auth_client: TestClient) -> World:
    return World(auth_client)


def test_three_player_matrix_with_ties_and_undecided(w: World) -> None:
    m = w.get()
    # Counted: P1, P2, P3, P4, P7, P8 (P5 cooperative and P6 solo are out).
    assert m["totals"] == {"plays": 6, "decided_plays": 5, "undecided_plays": 1}
    # admin: P1 P2 P3 P4 P8; Ann: P1 P2 P3 P4 P7; Bob: all six. Decided: no P4.
    by_id = {p["player_id"]: p for p in m["players"]}
    assert (by_id[w.me]["plays"], by_id[w.me]["decided_plays"]) == (5, 4)
    assert (by_id[w.ann]["plays"], by_id[w.ann]["decided_plays"]) == (5, 4)
    assert (by_id[w.bob]["plays"], by_id[w.bob]["decided_plays"]) == (6, 5)
    assert by_id[w.me]["is_me"] is True and by_id[w.ann]["is_me"] is False
    # Most plays first (Bob 6); the two with 5 by name (admin before Ann).
    assert [p["player_id"] for p in m["players"]] == [w.bob, w.me, w.ann]

    # Hand-computed, (plays, decided, wins, losses, ties, undecided), rows beat columns:
    # admin v Ann: P1 admin 1st, P2 tie, P3 Ann 1st, P4 undecided.
    assert counts(cell(m, w.me, w.ann)) == (4, 3, 1, 1, 1, 1)
    assert counts(cell(m, w.ann, w.me)) == (4, 3, 1, 1, 1, 1)
    # admin v Bob: P1 win, P2 win, P3 tie (2nd, 2nd), P8 Bob 1st, P4 undecided.
    assert counts(cell(m, w.me, w.bob)) == (5, 4, 2, 1, 1, 1)
    assert counts(cell(m, w.bob, w.me)) == (5, 4, 1, 2, 1, 1)
    # Ann v Bob: P1 win, P2 win, P3 win, P7 Bob 1st, P4 undecided.
    assert counts(cell(m, w.ann, w.bob)) == (5, 4, 3, 1, 0, 1)
    assert counts(cell(m, w.bob, w.ann)) == (5, 4, 1, 3, 0, 1)
    # Every ordered pair is there, the diagonal is not.
    assert len(m["cells"]) == 6 and all(c["player_id"] != c["opponent_id"] for c in m["cells"])


def test_top_rivalries_by_plays_then_closest_record(w: World) -> None:
    top = w.get()["top_rivalries"]
    # Bob v admin and Bob v Ann have 5 plays; admin v Ann has 4. Margin 1 before margin 2.
    assert [(t["name"], t["opponent_name"], t["plays"]) for t in top] == [
        ("Bob", "admin", 5),
        ("Bob", "Ann", 5),
        ("admin", "Ann", 4),
    ]
    assert (top[0]["wins"], top[0]["losses"], top[0]["ties"], top[0]["decided_plays"]) == (
        1,
        2,
        1,
        4,
    )
    assert (top[1]["wins"], top[1]["losses"], top[1]["ties"]) == (1, 3, 0)


def test_year_filter(w: World) -> None:
    m = w.get(year=2026)
    assert m["totals"] == {"plays": 5, "decided_plays": 4, "undecided_plays": 1}
    assert counts(cell(m, w.me, w.bob)) == (4, 3, 2, 0, 1, 1)
    assert m["filters"]["year"] == 2026
    assert w.get(year=2024)["cells"] == [] and w.get(year=2024)["players"] == []


def test_group_filter_keeps_only_tagged_plays(w: World) -> None:
    m = w.get(group_id=w.group)
    assert m["totals"] == {"plays": 2, "decided_plays": 2, "undecided_plays": 0}
    assert counts(cell(m, w.me, w.ann)) == (2, 2, 1, 0, 1, 0)
    assert counts(cell(m, w.me, w.bob)) == (2, 2, 2, 0, 0, 0)
    assert counts(cell(m, w.ann, w.bob)) == (2, 2, 2, 0, 0, 0)


def test_game_filter(w: World) -> None:
    m = w.get(game_id=w.brass)
    # Brass counted plays: P4 (no order) and P7 (Bob over Ann). P5 is cooperative.
    assert m["totals"] == {"plays": 2, "decided_plays": 1, "undecided_plays": 1}
    assert counts(cell(m, w.me, w.ann)) == (1, 0, 0, 0, 0, 1)
    assert counts(cell(m, w.ann, w.bob)) == (2, 1, 0, 1, 0, 1)
    assert counts(cell(m, w.bob, w.ann)) == (2, 1, 1, 0, 0, 1)
    # Ann and Bob have two Brass plays each (by name), admin one (P4).
    assert [p["player_id"] for p in m["players"]] == [w.ann, w.bob, w.me]
    assert w.get(game_id=w.azul)["totals"]["plays"] == 4


def test_filters_are_echoed_and_bad_values_rejected(w: World, bob: TestClient) -> None:  # noqa: F811
    m = w.get(year=2026, group_id=w.group, game_id=w.azul)
    assert m["filters"] == {"year": 2026, "game_id": w.azul, "group_id": w.group, "kind": None}
    assert w.c.get("/api/games/rivalries", params={"kind": "bogus"}).status_code == 422
    assert w.c.get("/api/games/rivalries", params={"group_id": 999999}).status_code == 404
    assert w.c.get("/api/games/rivalries", params={"game_id": 999999}).status_code == 404
    other_group = bob.post("/api/games/groups", json={"name": "Theirs"}).json()["id"]
    assert w.c.get("/api/games/rivalries", params={"group_id": other_group}).status_code == 404


def test_kind_filter(auth_client: TestClient) -> None:
    c = auth_client
    m_id = me(c)["id"]
    ann = player(c, "Ann")["id"]
    video = game(c, "Chess", kind="video")["id"]
    board = game(c, "Azul")["id"]
    play(c, video, [r(m_id, rank=1), r(ann, rank=2)], played_at="2026-03-01T10:00:00Z")
    play(c, board, [r(m_id, rank=2), r(ann, rank=1)], played_at="2026-03-02T10:00:00Z")
    assert matrix(c)["totals"]["plays"] == 2
    v = matrix(c, kind="video")
    assert v["filters"]["kind"] == "video"
    assert v["totals"] == {"plays": 1, "decided_plays": 1, "undecided_plays": 0}
    assert counts(cell(v, m_id, ann)) == (1, 1, 1, 0, 0, 0)


def test_no_plays_gives_empty_matrix(auth_client: TestClient) -> None:
    m = matrix(auth_client)
    assert m["totals"] == {"plays": 0, "decided_plays": 0, "undecided_plays": 0}
    assert m["players"] == [] and m["cells"] == [] and m["top_rivalries"] == []


def test_query_count_is_flat(auth_client: TestClient) -> None:
    c = auth_client
    engine = c.app.state.engine.sync_engine  # type: ignore[attr-defined]
    m_id = me(c)["id"]
    others = [player(c, f"P{i}")["id"] for i in range(3)]
    g = game(c, "Azul")["id"]
    play(c, g, [r(m_id, rank=1), r(others[0], rank=2)], played_at="2026-02-01T10:00:00Z")

    def statements() -> int:
        seen: list[str] = []

        def on(*args: Any) -> None:
            seen.append(args[2])

        event.listen(engine, "before_cursor_execute", on)
        try:
            resp = c.get("/api/games/rivalries")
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
            [r(m_id, rank=1), r(others[i % 3], rank=2), r(others[(i + 1) % 3], rank=3)],
            played_at=f"2026-03-{(i % 28) + 1:02d}T10:00:00Z",
        )
    assert statements() == few
