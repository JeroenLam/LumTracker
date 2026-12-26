"""All-players statistics (``GET /api/games/stats/overall``, issue #113).

Figures are worked out by hand in the comments; the records are also compared with the
per-player rows of ``GET /api/games/stats``.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from test_games_api import game, me, play, player  # noqa: F401


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


def overall(c: TestClient, **q: Any) -> dict[str, Any]:
    resp = c.get("/api/games/stats/overall", params=q)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def row(s: dict[str, Any], name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(p for p in s["players"] if p["name"] == name)
    return found


def mine(s: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = next(p for p in s["players"] if p["is_me"])
    return found


def eight_players(c: TestClient) -> tuple[int, list[int]]:
    """Me plus seven others: an 8-player table."""
    m = me(c)["id"]
    others = [player(c, f"P{i}")["id"] for i in range(1, 8)]
    return m, others


def eight_player_play(
    c: TestClient, gid: int, m: int, others: list[int], my_rank: int, **kw: Any
) -> None:
    """An 8-player play where I finish ``my_rank``; the others take the remaining ranks."""
    ranks = [k for k in range(1, 9) if k != my_rank]
    results = [r(m, rank=my_rank, is_winner=my_rank == 1)]
    results += [r(p, rank=k, is_winner=k == 1) for p, k in zip(others, ranks, strict=True)]
    play(c, gid, results, **kw)


def test_records_match_player_stats(auth_client: TestClient) -> None:
    c = auth_client
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    b = player(c, "Bob")["id"]
    azul = game(c, "Azul")["id"]
    brass = game(c, "Brass")["id"]
    play(c, azul, [r(m, is_winner=True), r(a)], played_at="2026-01-01T10:00:00Z")
    play(c, azul, [r(m, score=10), r(a, score=12), r(b, score=5)], played_at="2026-01-02T10:00:00Z")
    play(c, brass, [r(m, is_winner=True), r(a, is_winner=True)], played_at="2026-01-03T10:00:00Z")
    play(c, brass, [r(m), r(b)], played_at="2026-01-04T10:00:00Z")
    play(c, azul, [r(a, rank=1, is_winner=True), r(b, rank=2)], played_at="2026-01-05T10:00:00Z")

    old = c.get("/api/games/stats").json()["players"]
    new = overall(c)["players"]
    assert len(new) == len(old) == 3
    for o in old:
        n = next(p for p in new if p["player_id"] == o["player_id"])
        for key in ("name", "is_me", "archived", "plays", "wins", "losses", "draws", "win_rate"):
            assert n[key] == o[key], key
    # Me: 4 plays. Azul 1 win; Azul 2 has scores, Ann's 12 beats my 10, a loss; Brass 3 a draw;
    # Brass 4 undecided. Decided 3 (1 win, 1 loss, 1 draw): 1/3.
    me_row = mine(overall(c))
    assert (me_row["plays"], me_row["wins"], me_row["losses"], me_row["draws"]) == (4, 1, 1, 1)
    assert me_row["win_rate"] == 0.3333


@pytest.mark.parametrize(
    ("ranks", "expected"),
    [
        ([1, 1, 1], 1.0),  # always first
        ([8, 8], 8.0),  # always last
        ([1, 8], 4.5),  # mix of first and last
        ([2], 2.0),  # 1 + 7 * (2 - 1) / 7
        ([1, 8, 2], 3.67),  # (1 + 8 + 2) / 3
    ],
)
def test_average_position_on_an_eight_player_scale(
    auth_client: TestClient, ranks: list[int], expected: float
) -> None:
    c = auth_client
    m, others = eight_players(c)
    azul = game(c, "Azul")["id"]
    for day, rank in enumerate(ranks, start=1):
        eight_player_play(c, azul, m, others, rank, played_at=f"2026-02-{day:02d}T10:00:00Z")
    assert mine(overall(c))["average_position_8"] == expected


def test_skipped_plays_do_not_count_for_position(auth_client: TestClient) -> None:
    c = auth_client
    m, others = eight_players(c)
    azul = game(c, "Azul")["id"]
    eight_player_play(c, azul, m, others, 1, played_at="2026-02-01T10:00:00Z")  # position 1
    eight_player_play(c, azul, m, others, 8, played_at="2026-02-02T10:00:00Z")  # position 8
    # Cooperative win: skipped for position, still a play (not a competitive win).
    play(
        c,
        azul,
        [r(m, is_winner=True), r(others[0], is_winner=True)],
        cooperative=True,
        played_at="2026-02-03T10:00:00Z",
    )
    # Two players, neither ranked nor scored: no order, skipped; nobody wins so undecided.
    play(
        c,
        azul,
        [r(m, is_winner=False), r(others[0], is_winner=False)],
        played_at="2026-02-04T10:00:00Z",
    )
    # Solo play: skipped.
    play(c, azul, [r(m, rank=8, is_winner=False)], played_at="2026-02-05T10:00:00Z")

    me_row = mine(overall(c))
    assert me_row["plays"] == 5
    # Wins: play 1. Losses: play 2 (others[0] ranked 1 won). Co-op, no-order and solo are not
    # decided. Win rate 1 of 2 decided.
    assert (me_row["wins"], me_row["losses"], me_row["draws"]) == (1, 1, 0)
    assert me_row["win_rate"] == 0.5
    assert me_row["average_position_8"] == 4.5  # (1 + 8) / 2


def test_no_order_only_and_undecided_only(auth_client: TestClient) -> None:
    c = auth_client
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    azul = game(c, "Azul")["id"]
    play(c, azul, [r(m), r(a)], played_at="2026-03-01T10:00:00Z")
    me_row = mine(overall(c))
    assert me_row["plays"] == 1
    assert me_row["win_rate"] is None  # nothing decided
    assert me_row["average_position_8"] is None  # nothing with an order
    assert me_row["favourite_game"] == {"game_id": azul, "name": "Azul", "plays": 1}


def test_favourite_game_tie_break_by_name_then_id(auth_client: TestClient) -> None:
    c = auth_client
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    brass = game(c, "Brass")["id"]  # created first, so the lower id
    azul = game(c, "Azul")["id"]
    for day, gid in enumerate([brass, azul, brass, azul], start=1):
        play(c, gid, [r(m, is_winner=True), r(a)], played_at=f"2026-04-{day:02d}T10:00:00Z")
    s = overall(c)
    # Both played twice; "Azul" sorts before "Brass" although its id is higher.
    assert mine(s)["favourite_game"] == {"game_id": azul, "name": "Azul", "plays": 2}
    assert row(s, "Ann")["favourite_game"] == {"game_id": azul, "name": "Azul", "plays": 2}


def test_favourite_game_tie_break_by_id_when_names_match(auth_client: TestClient) -> None:
    c = auth_client
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    first = game(c, "Same")["id"]
    second = game(c, "Same")["id"]
    for day, gid in enumerate([second, first], start=1):
        play(c, gid, [r(m), r(a)], played_at=f"2026-05-{day:02d}T10:00:00Z")
    assert mine(overall(c))["favourite_game"] == {"game_id": first, "name": "Same", "plays": 1}


def test_sorted_by_plays_then_name_and_has_me(auth_client: TestClient) -> None:
    c = auth_client
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    b = player(c, "Bob")["id"]
    z = game(c, "Azul")["id"]
    play(c, z, [r(m), r(a), r(b)], played_at="2026-06-01T10:00:00Z")
    play(c, z, [r(m), r(a)], played_at="2026-06-02T10:00:00Z")
    s = overall(c)
    assert s["has_me"] is True
    # Plays descending; the two with 2 plays are "me" and Ann in name order (either way round).
    assert [p["plays"] for p in s["players"]] == [2, 2, 1]
    assert [p["name"] for p in s["players"][2:]] == ["Bob"]
    assert {p["name"] for p in s["players"][:2]} == {mine(s)["name"], "Ann"}


def test_filters(auth_client: TestClient) -> None:
    c = auth_client
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    b = player(c, "Bob")["id"]
    azul = game(c, "Azul")["id"]
    brass = game(c, "Brass")["id"]
    stream = game(c, "Stream", kind="video")["id"]
    league = c.post("/api/games/groups", json={"name": "League"}).json()["id"]
    play(c, azul, [r(m, is_winner=True), r(a)], played_at="2025-07-01T10:00:00Z")
    play(c, brass, [r(m), r(b, is_winner=True)], played_at="2026-07-01T10:00:00Z")
    play(
        c,
        stream,
        [r(m, is_winner=True), r(a)],
        played_at="2026-07-02T10:00:00Z",
        group_id=league,
    )

    by_year = overall(c, year=2026)
    assert by_year["filters"]["year"] == 2026
    assert "Ann" in [p["name"] for p in by_year["players"]]  # Ann still has the 2026 video play
    assert mine(by_year)["plays"] == 2

    by_game = overall(c, game_id=brass)
    assert {p["name"] for p in by_game["players"]} == {mine(by_game)["name"], "Bob"}
    assert by_game["filters"]["game_id"] == brass

    by_group = overall(c, group_id=league)
    assert sorted(p["plays"] for p in by_group["players"]) == [1, 1]
    assert by_group["filters"]["group_id"] == league

    by_kind = overall(c, kind="video")
    assert sorted(p["plays"] for p in by_kind["players"]) == [1, 1]
    assert by_kind["filters"]["kind"] == "video"
    assert by_kind["filters"]["player_id"] is None


def test_unknown_group_is_404(auth_client: TestClient) -> None:
    resp = auth_client.get("/api/games/stats/overall", params={"group_id": 999999})
    assert resp.status_code == 404


def test_archived_hidden_unless_included(auth_client: TestClient) -> None:
    c = auth_client
    m = me(c)["id"]
    a = player(c, "Ann")["id"]
    azul = game(c, "Azul")["id"]
    brass = game(c, "Brass")["id"]
    play(c, azul, [r(m), r(a)], played_at="2026-08-01T10:00:00Z")
    play(c, brass, [r(m)], played_at="2026-08-02T10:00:00Z")
    c.patch(f"/api/games/players/{a}", json={"archived": True})
    assert row(overall(c), "Ann")["archived"] is True
    assert "Ann" not in [p["name"] for p in overall(c, include_archived="false")["players"]]
    # Archived game: its plays drop out with include_archived=false.
    c.post(f"/api/games/{azul}/archive")
    s = overall(c, include_archived="false")
    assert mine(s)["plays"] == 1
    assert mine(s)["favourite_game"]["name"] == "Brass"


def test_query_count_is_flat(auth_client: TestClient) -> None:
    c = auth_client
    engine = c.app.state.engine.sync_engine  # type: ignore[attr-defined]

    def statements() -> int:
        seen: list[str] = []

        def on(*args: Any) -> None:
            seen.append(args[2])

        event.listen(engine, "before_cursor_execute", on)
        try:
            resp = c.get("/api/games/stats/overall")
        finally:
            event.remove(engine, "before_cursor_execute", on)
        assert resp.status_code == 200, resp.text
        return len(seen)

    m = me(c)["id"]
    ids = [player(c, f"P{i}")["id"] for i in range(3)]
    g = game(c, "Azul")["id"]
    play(c, g, [r(m, rank=2), r(ids[0], rank=1, is_winner=True)], played_at="2026-09-01T10:00:00Z")
    few = statements()
    for i in range(25):
        pid = player(c, f"Q{i}")["id"]
        gid = game(c, f"G{i}")["id"]
        play(c, gid, [r(m, rank=1, is_winner=True), r(pid, rank=2), r(ids[1], rank=3)])
    # Me, the two players who played in the first play and the 25 new ones (ids[2] never plays).
    assert len(overall(c)["players"]) == 1 + 2 + 25
    assert statements() == few
