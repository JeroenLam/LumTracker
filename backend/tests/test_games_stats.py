"""Games statistics (issue #82): every figure checked against a hand-computed history.

The history (``seed``) is described in ``docs/games-stats.md``; the numbers asserted here are
worked out by hand in the comments.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from test_games_api import bob, game, me, play, player  # noqa: F401  (bob is a fixture)


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


class World:
    """Players me, Ann, Bob, Cy, Dee and games Azul, Brass, Pandemic with 13 plays."""

    def __init__(self, c: TestClient) -> None:
        self.c = c
        self.me = me(c)["id"]
        self.ann, self.bob, self.cy, self.dee = (
            player(c, n)["id"] for n in ("Ann", "Bob", "Cy", "Dee")
        )
        self.azul = game(c, "Azul")["id"]
        self.brass = game(c, "Brass")["id"]
        self.pand = game(c, "Pandemic")["id"]
        m, a, b, cy, d = self.me, self.ann, self.bob, self.cy, self.dee
        z, br, pa = self.azul, self.brass, self.pand
        # P9 (2025): me wins vs Bob, 15 minutes
        play(
            c,
            z,
            [r(m, is_winner=True), r(b)],
            played_at="2025-12-31T10:00:00Z",
            duration_minutes=15,
        )
        # Jan: P1 me wins on score 50-40 (60 min), P2 Ann wins 45-30 (30 min)
        play(
            c,
            z,
            [r(m, score=50), r(a, score=40)],
            played_at="2026-01-10T10:00:00Z",
            duration_minutes=60,
        )
        play(
            c,
            z,
            [r(m, score=30), r(a, score=45)],
            played_at="2026-01-20T10:00:00Z",
            duration_minutes=30,
        )
        # Feb: P3 tie 40-40 (both win), P4 Bob wins explicitly (me and Ann lose)
        play(c, z, [r(m, score=40), r(a, score=40)], played_at="2026-02-05T10:00:00Z")
        play(c, z, [r(m), r(a), r(b, is_winner=True)], played_at="2026-02-06T10:00:00Z")
        # Mar: P5 ranks me 1 Ann 2; P6 Brass no winner (all false); P7 co-op won (90 min);
        # P8 co-op lost
        play(c, z, [r(m, rank=1), r(a, rank=2)], played_at="2026-03-01T10:00:00Z")
        play(
            c, br, [r(m, is_winner=False), r(b, is_winner=False)], played_at="2026-03-02T10:00:00Z"
        )
        play(
            c,
            pa,
            [r(m, is_winner=True), r(a, is_winner=True), r(b, is_winner=True)],
            played_at="2026-03-03T10:00:00Z",
            cooperative=True,
            duration_minutes=90,
        )
        play(
            c,
            pa,
            [r(m, is_winner=False), r(a, is_winner=False)],
            played_at="2026-03-04T10:00:00Z",
            cooperative=True,
        )
        # Apr: P10 without me, Cy beats Dee; P11 three-way tie; P12, P13 me beats Ann 10-5
        play(c, z, [r(cy, is_winner=True), r(d)], played_at="2026-04-01T10:00:00Z")
        play(
            c,
            z,
            [r(m, is_winner=True), r(a, is_winner=True), r(b, is_winner=True)],
            played_at="2026-04-02T10:00:00Z",
        )
        play(c, z, [r(m, score=10), r(a, score=5)], played_at="2026-04-03T10:00:00Z")
        play(c, z, [r(m, score=10), r(a, score=5)], played_at="2026-04-04T10:00:00Z")

    def stats(self, **q: Any) -> dict[str, Any]:
        resp = self.c.get("/api/games/stats", params=q)
        assert resp.status_code == 200, resp.text
        return resp.json()  # type: ignore[no-any-return]


@pytest.fixture
def w(auth_client: TestClient) -> World:
    return World(auth_client)


def h2h(s: dict[str, Any], name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(h for h in s["head_to_head"] if h["name"] == name)
    return found


def test_totals(w: World) -> None:
    t = w.stats()["totals"]
    # 13 plays, 3 games, players me/Ann/Bob/Cy/Dee. Hours: 15+60+30+90 = 195 min = 3.25 h.
    assert (t["plays"], t["games"], t["players"]) == (13, 3, 5)
    assert (t["hours_played"], t["plays_with_duration"]) == (3.25, 4)
    # me: 12 plays (all but P10). Competitive 10: wins P9 P1 P5 P12 P13 = 5, losses P2 P4 = 2,
    # draws P3 P11 = 2, undecided P6 = 1. Rate 5 / (5 + 2 + 2) = 5/9.
    assert (t["my_plays"], t["my_competitive_plays"]) == (12, 10)
    assert (t["my_wins"], t["my_losses"], t["my_draws"], t["my_undecided"]) == (5, 2, 2, 1)
    assert t["my_win_rate"] == round(5 / 9, 4)
    assert (t["cooperative_plays"], t["cooperative_won"], t["cooperative_lost"]) == (2, 1, 1)


def test_head_to_head_ann(w: World) -> None:
    s = w.stats()
    a = h2h(s, "Ann")
    # Together: P1 P2 P3 P4 P5 P7 P8 P11 P12 P13 = 10; competitive 8:
    # me P1 P5 P12 P13 = 4, Ann P2 = 1, both P3 P11 = 2 draws, neither P4 = 1; decided 8.
    assert (a["plays_together"], a["competitive_plays"], a["decided_plays"]) == (10, 8, 8)
    assert (a["my_wins"], a["their_wins"], a["draws"], a["neither"]) == (4, 1, 2, 1)
    assert (a["my_win_rate"], a["their_win_rate"]) == (0.5, 0.125)
    assert (a["cooperative_plays"], a["cooperative_won"], a["cooperative_lost"]) == (2, 1, 1)
    # Order P1 me, P2 her, P3 draw, P4 neither, P5 me, P11 draw, P12 me, P13 me:
    # the draw resets, then two wins: current 2, best 2 (mine) and 1 (hers).
    assert (a["current_streak"], a["best_streak_me"], a["best_streak_them"]) == (2, 2, 1)
    assert a["last_played_at"].startswith("2026-04-04")


def test_head_to_head_bob_and_ordering(w: World) -> None:
    s = w.stats()
    b = h2h(s, "Bob")
    # Together P9 P4 P6 P7 P11 (chronological). P9 me, P4 him, P6 undecided, P7 co-op won,
    # P11 draw -> my 1, his 1, draws 1, neither 0, undecided 1; decided 3.
    assert b["plays_together"] == 5 and b["decided_plays"] == 3 and b["undecided"] == 1
    assert (b["my_wins"], b["their_wins"], b["draws"]) == (1, 1, 1)
    assert b["my_win_rate"] == b["their_win_rate"] == round(1 / 3, 4)
    assert (b["cooperative_won"], b["cooperative_lost"]) == (1, 0)
    assert (b["current_streak"], b["best_streak_me"], b["best_streak_them"]) == (0, 1, 1)
    # Cy and Dee never played with me: not listed. Ann (10) before Bob (5).
    assert [h["name"] for h in s["head_to_head"]] == ["Ann", "Bob"]
    assert [o["name"] for o in s["activity"]["frequent_opponents"]] == ["Ann", "Bob"]
    assert s["activity"]["frequent_opponents"][0]["plays"] == 10


def test_head_to_head_per_game(w: World) -> None:
    s = w.stats()
    ann = h2h(s, "Ann")["games"]
    # Azul holds the 8 competitive plays (4 mine, 1 hers, 2 draws, 1 neither); the 2 co-op plays
    # are Pandemic (one won, one lost). Ordered by plays together.
    assert [g["name"] for g in ann] == ["Azul", "Pandemic"]
    az, pa = ann
    assert (az["plays_together"], az["my_wins"], az["their_wins"], az["draws"], az["neither"]) == (
        8,
        4,
        1,
        2,
        1,
    )
    assert (az["my_win_rate"], az["their_win_rate"]) == (0.5, 0.125)
    assert (pa["plays_together"], pa["cooperative_won"], pa["cooperative_lost"]) == (2, 1, 1)
    assert pa["my_win_rate"] is None
    bob_games = {g["name"]: g for g in h2h(s, "Bob")["games"]}
    # Azul: P9 me, P4 him, P11 draw; Brass: P6 undecided; Pandemic: P7 co-op won.
    assert (bob_games["Azul"]["my_wins"], bob_games["Azul"]["their_wins"]) == (1, 1)
    assert bob_games["Azul"]["draws"] == 1
    assert bob_games["Brass"]["undecided"] == 1 and bob_games["Brass"]["my_win_rate"] is None
    assert bob_games["Pandemic"]["cooperative_won"] == 1
    # The per-game rows add up to the head-to-head totals.
    for h in s["head_to_head"]:
        assert sum(g["plays_together"] for g in h["games"]) == h["plays_together"]
        assert sum(g["my_wins"] for g in h["games"]) == h["my_wins"]


def test_by_game(w: World) -> None:
    s = w.stats()
    assert [g["name"] for g in s["by_game"]] == ["Azul", "Pandemic", "Brass"]
    z = s["by_game"][0]
    # Azul: 10 plays, mine 9 (all but P10): 5 wins, 2 losses, 2 draws.
    assert (z["plays"], z["my_plays"], z["my_wins"], z["my_losses"], z["my_draws"]) == (
        10,
        9,
        5,
        2,
        2,
    )
    assert z["my_win_rate"] == round(5 / 9, 4)
    # Scores: 50 40 30 45 40 40 10 5 10 5 = 275 / 10; mine 50 30 40 10 10 = 140 / 5.
    assert (z["average_score"], z["my_average_score"]) == (27.5, 28.0)
    assert z["last_played_at"].startswith("2026-04-04")
    # Opponents by wins, then plays: Ann 1 win in 8 plays (P2; ties are not wins), Bob 1 in 3
    # (P4), Cy 1 in 1, Dee 0 in 1.
    got = [(o["name"], o["wins"], o["plays"], o["win_rate"]) for o in z["opponents"]]
    assert got == [
        ("Ann", 1, 8, 0.125),
        ("Bob", 1, 3, 0.3333),
        ("Cy", 1, 1, 1.0),
        ("Dee", 0, 1, 0.0),
    ]
    p = s["by_game"][1]
    assert (p["name"], p["plays"], p["cooperative_plays"]) == ("Pandemic", 2, 2)
    assert (p["cooperative_won"], p["cooperative_lost"], p["my_win_rate"]) == (1, 1, None)
    assert p["average_score"] is None
    br = s["by_game"][2]
    assert (br["my_plays"], br["my_wins"], br["my_win_rate"]) == (1, 0, None)


def test_players(w: World) -> None:
    s = w.stats()
    by = {p["name"]: p for p in s["players"]}
    # Plays: me 12, Ann 10, Bob 5, then Cy and Dee 1 each (by name).
    assert [p["name"] for p in s["players"]] == ["admin", "Ann", "Bob", "Cy", "Dee"]
    a = by["Ann"]
    # Ann: 10 plays, 8 competitive: win P2, draws P3 P11, losses P1 P4 P5 P12 P13.
    assert (a["plays"], a["wins"], a["draws"], a["losses"]) == (10, 1, 2, 5)
    assert a["win_rate"] == 0.125 and (a["cooperative_won"], a["cooperative_lost"]) == (1, 1)
    assert a["average_score"] == 27.0  # 40 45 40 5 5
    # P5 has a rank; the score-only plays of Ann also have derived ranks (issue #116), so her
    # average is over those ranks too, not only P5.
    assert a["average_rank"] == 1.67
    mine = next(p for p in s["players"] if p["is_me"])
    # Now six ranked plays of mine (derived ranks count), summing to 7: 7/6 = 1.17.
    assert mine["plays"] == 12 and mine["wins"] == 5 and mine["average_rank"] == 1.17
    assert by["Cy"]["wins"] == 1 and by["Cy"]["win_rate"] == 1.0
    assert by["Dee"]["losses"] == 1


def test_activity_and_years(w: World) -> None:
    s = w.stats()
    a = s["activity"]
    assert a["granularity"] == "year" and a["available_years"] == [2026, 2025]
    assert [(p["period"], p["plays"]) for p in a["periods"]] == [("2025", 1), ("2026", 12)]
    assert [(g["name"], g["plays"]) for g in a["most_played_games"]] == [
        ("Azul", 10),
        ("Pandemic", 2),
        ("Brass", 1),
    ]
    s26 = w.stats(year=2026)
    assert s26["totals"]["plays"] == 12 and s26["totals"]["my_wins"] == 4  # P9 (2025) gone
    assert s26["activity"]["available_years"] == [2026, 2025]  # not narrowed by year
    months = s26["activity"]["periods"]
    assert s26["activity"]["granularity"] == "month" and len(months) == 12
    # Jan P1 P2; Feb P3 P4; Mar P5-P8; Apr P10-P13; rest zero-filled.
    assert [m["plays"] for m in months] == [2, 2, 4, 4, 0, 0, 0, 0, 0, 0, 0, 0]
    assert months[0]["period"] == "2026-01" and months[11]["period"] == "2026-12"
    s25 = w.stats(year=2025)
    assert s25["totals"]["plays"] == 1 and [h["name"] for h in s25["head_to_head"]] == ["Bob"]
    assert w.stats(year=2024)["totals"]["plays"] == 0


def test_game_and_player_filters(w: World) -> None:
    s = w.stats(game_id=w.pand)
    assert s["totals"]["plays"] == 2 and [g["name"] for g in s["by_game"]] == ["Pandemic"]
    assert s["totals"]["my_competitive_plays"] == 0 and s["totals"]["my_win_rate"] is None
    assert h2h(s, "Ann")["plays_together"] == 2 and h2h(s, "Ann")["competitive_plays"] == 0
    assert s["activity"]["available_years"] == [2026]
    s = w.stats(player_id=w.bob)
    # Plays with Bob: P9 P4 P6 P7 P11; head to head only against Bob.
    assert s["totals"]["plays"] == 5
    assert [h["name"] for h in s["head_to_head"]] == ["Bob"]
    assert s["activity"]["available_years"] == [2026, 2025]
    s = w.stats(player_id=w.cy)  # never with me
    assert s["totals"]["plays"] == 1 and s["totals"]["my_plays"] == 0
    assert s["head_to_head"] == []
    s = w.stats(player_id=w.me)  # me: every opponent stays
    assert s["totals"]["plays"] == 12 and len(s["head_to_head"]) == 2
    s = w.stats(game_id=w.azul, player_id=w.ann, year=2026)
    assert s["totals"]["plays"] == 8  # Azul with Ann in 2026: P1 P2 P3 P4 P5 P11 P12 P13
    assert w.c.get("/api/games/stats", params={"game_id": 9999}).status_code == 404
    assert w.c.get("/api/games/stats", params={"player_id": 9999}).status_code == 404
    assert w.c.get("/api/games/stats", params={"year": 1}).status_code == 422


def test_archived(w: World) -> None:
    w.c.patch(f"/api/games/players/{w.dee}", json={"archived": True})
    w.c.post(f"/api/games/{w.brass}/archive")
    s = w.stats()
    assert s["totals"]["plays"] == 13 and s["totals"]["players"] == 5  # default includes all
    assert any(p["archived"] for p in s["players"]) and h2h(s, "Bob")["archived"] is False
    s = w.stats(include_archived="false")
    # Brass (P6) is dropped; Dee hidden from the lists but P10 still counts.
    assert s["totals"]["plays"] == 12 and s["totals"]["players"] == 4
    assert "Dee" not in [p["name"] for p in s["players"]]
    assert [g["name"] for g in s["by_game"]] == ["Azul", "Pandemic"]
    assert "Dee" not in [o["name"] for o in s["by_game"][0]["opponents"]]
    assert h2h(s, "Bob")["undecided"] == 0 and h2h(s, "Bob")["plays_together"] == 4
    w.c.patch(f"/api/games/players/{w.ann}", json={"archived": True})
    assert "Ann" not in [h["name"] for h in w.stats(include_archived="false")["head_to_head"]]
    assert h2h(w.stats(), "Ann")["archived"] is True


def test_isolation_and_empty(auth_client: TestClient, bob: TestClient) -> None:  # noqa: F811
    empty = bob.get("/api/games/stats").json()
    assert empty["has_me"] is False and empty["totals"]["plays"] == 0
    assert empty["head_to_head"] == empty["by_game"] == empty["players"] == []
    assert empty["activity"]["periods"] == [] and empty["activity"]["available_years"] == []
    assert empty["totals"]["my_win_rate"] is None and empty["totals"]["hours_played"] == 0
    assert (
        len(bob.get("/api/games/stats", params={"year": 2026}).json()["activity"]["periods"]) == 12
    )
    World(auth_client)
    # bob (second user) sees nothing of admin's data and cannot filter by admin's ids
    assert bob.get("/api/games/stats").json()["totals"]["plays"] == 0
    admin_game = auth_client.get("/api/games").json()["items"][0]["id"]
    assert bob.get("/api/games/stats", params={"game_id": admin_game}).status_code == 404
    # and the other way round
    g = game(bob, "Chess")
    mb = me(bob)["id"]
    play(bob, g["id"], [r(mb, is_winner=True)])
    assert auth_client.get("/api/games/stats").json()["totals"]["plays"] == 13
    assert bob.get("/api/games/stats").json()["totals"]["plays"] == 1


def test_requires_login(auth_client: TestClient) -> None:
    with TestClient(auth_client.app) as anon:
        assert anon.get("/api/games/stats").status_code == 401


def test_streak_edges(auth_client: TestClient) -> None:
    c = auth_client
    m, a = me(c)["id"], player(c, "Ann")["id"]
    g = game(c, "Azul")["id"]
    co = game(c, "Pandemic")["id"]
    day = iter(range(1, 20))

    def p(results: list[dict[str, Any]], gid: int = g, **kw: Any) -> None:
        play(c, gid, results, played_at=f"2026-05-{next(day):02d}T10:00:00Z", **kw)

    # No plays together yet: nothing listed.
    assert c.get("/api/games/stats").json()["head_to_head"] == []
    # Me wins, undecided and co-op in between do not break the streak, me wins: streak 2.
    p([r(m, is_winner=True), r(a)])
    p([r(m, is_winner=False), r(a, is_winner=False)])
    p([r(m, is_winner=True), r(a, is_winner=True)], gid=co, cooperative=True)
    p([r(m, is_winner=True), r(a)])
    h = h2h_of(c)
    assert (h["current_streak"], h["best_streak_me"], h["best_streak_them"]) == (2, 2, 0)
    # Ann wins three in a row: current -3, best hers 3, mine stays 2.
    for _ in range(3):
        p([r(m), r(a, is_winner=True)])
    h = h2h_of(c)
    assert (h["current_streak"], h["best_streak_me"], h["best_streak_them"]) == (-3, 2, 3)
    # A "neither" play (someone else wins) resets the current streak to 0.
    third = player(c, "Cy")["id"]
    p([r(m), r(a), r(third, is_winner=True)])
    h = h2h_of(c)
    assert (h["current_streak"], h["best_streak_them"], h["neither"]) == (0, 3, 1)
    # Streaks follow played_at, not creation order: a backdated win does not change the end.
    play(c, g, [r(m, is_winner=True), r(a)], played_at="2026-01-01T10:00:00Z")
    assert h2h_of(c)["current_streak"] == 0


def h2h_of(c: TestClient) -> dict[str, Any]:
    return c.get("/api/games/stats").json()["head_to_head"][0]  # type: ignore[no-any-return]


def test_solo_play_is_not_a_draw(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Patience")["id"]
    m = me(c)["id"]
    play(c, g, [r(m, score=100)])
    play(c, g, [r(m, is_winner=False)])
    t = c.get("/api/games/stats").json()["totals"]
    # A single participant who wins is a win (draws need two or more); with nobody winning the
    # play is undecided, not a loss.
    assert (t["my_wins"], t["my_losses"], t["my_draws"], t["my_undecided"]) == (1, 0, 0, 1)


def test_route_not_shadowed_and_query_count(auth_client: TestClient) -> None:
    c = auth_client
    engine = c.app.state.engine.sync_engine  # type: ignore[attr-defined]

    def statements() -> int:
        seen: list[str] = []

        def on(*args: Any) -> None:
            seen.append(args[2])

        event.listen(engine, "before_cursor_execute", on)
        try:
            resp = c.get("/api/games/stats", params={"year": 2026})
        finally:
            event.remove(engine, "before_cursor_execute", on)
        assert resp.status_code == 200, resp.text
        return len(seen)

    m = me(c)["id"]
    ids = [player(c, f"P{i}")["id"] for i in range(3)]
    g = game(c, "Azul")["id"]
    play(c, g, [r(m, score=2), r(ids[0], score=1)], played_at="2026-02-01T10:00:00Z")
    few = statements()
    for i in range(25):
        gid = game(c, f"G{i}")["id"]
        play(
            c,
            gid,
            [r(m, score=i), *[r(p, score=1) for p in ids]],
            played_at="2026-03-01T10:00:00Z",
            duration_minutes=10,
        )
    assert statements() == few
    assert few < 12
