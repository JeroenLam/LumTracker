"""Game kinds (issue #91): board, video, web and other.

Covers the kind on manual and BoardGameGeek games, the list and statistics filters, the rules
for score-only, undecided and single-participant plays, and the backup (version 4 and 3).
"""

from __future__ import annotations

import copy
from typing import Any

from fastapi.testclient import TestClient

from test_games_api import bob, fake, game, me, play, player  # noqa: F401  (fixtures)
from test_games_groups import export, restore, tagged  # noqa: F401

KINDS = ("board", "video", "web", "other")


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


def ok(resp: Any, code: int) -> Any:
    assert resp.status_code == code, resp.text
    return resp.json()


def stats(c: TestClient, **params: Any) -> dict[str, Any]:
    return ok(c.get("/api/games/stats", params=params), 200)  # type: ignore[no-any-return]


# --- kinds on games ----------------------------------------------------------------------


def test_kind_defaults_to_board_and_is_validated(auth_client: TestClient) -> None:
    c = auth_client
    assert game(c, "Azul")["kind"] == "board"
    for kind in KINDS:
        g = game(c, f"Manual {kind}", kind=kind)
        assert g["kind"] == kind
    bad = c.post("/api/games", json={"name": "Film", "kind": "film"})
    assert bad.status_code == 422
    assert c.post("/api/games", json={"name": "Null", "kind": None}).status_code == 422
    g = game(c, "Patch")
    assert c.patch(f"/api/games/{g['id']}", json={"kind": "tabletop"}).status_code == 422
    assert c.patch(f"/api/games/{g['id']}", json={"kind": None}).status_code == 422
    assert c.get(f"/api/games/{g['id']}").json()["kind"] == "board"


def test_manual_add_keeps_every_field_for_each_kind(auth_client: TestClient) -> None:
    c = auth_client
    for kind in KINDS:
        body = {
            "name": f"Game {kind}",
            "kind": kind,
            "year": 2019,
            "min_players": 1,
            "max_players": 4,
            "image_url": "https://example.test/cover.png",
            "notes": "a note",
        }
        out = ok(c.post("/api/games", json=body), 201)
        assert out["kind"] == kind and out["source"] == "manual" and out["bgg_id"] is None
        assert (out["year"], out["min_players"], out["max_players"]) == (2019, 1, 4)
        assert out["image_url"] == "https://example.test/cover.png" and out["notes"] == "a note"


def test_bgg_add_is_a_board_game(auth_client: TestClient, fake: Any) -> None:  # noqa: F811
    c = auth_client
    added = ok(c.post("/api/games/from-bgg", json={"bgg_id": 230802}), 201)
    assert added["kind"] == "board"
    # Editing the kind is allowed; a BGG refresh keeps the kind the user set.
    ok(c.patch(f"/api/games/{added['id']}", json={"kind": "video"}), 200)
    refreshed = ok(c.post(f"/api/games/{added['id']}/refresh-bgg"), 200)
    assert refreshed["kind"] == "video"


def test_editing_kind_does_not_touch_plays(auth_client: TestClient) -> None:
    c = auth_client
    g = game(c, "Doom", kind="video")
    m = me(c)["id"]
    p = play(c, g["id"], [r(m, score=10)])
    before = ok(c.get(f"/api/games/{g['id']}/plays"), 200)
    ok(c.patch(f"/api/games/{g['id']}", json={"kind": "web"}), 200)
    after = ok(c.get(f"/api/games/{g['id']}/plays"), 200)
    assert before["items"] == after["items"]
    assert after["items"][0]["id"] == p["id"]
    assert ok(c.get(f"/api/games/{g['id']}"), 200)["play_count"] == 1


def test_list_filters_by_kind(auth_client: TestClient) -> None:
    c = auth_client
    game(c, "Azul")
    game(c, "Doom", kind="video")
    game(c, "GeoGuessr", kind="web")

    def names(**params: Any) -> list[str]:
        return sorted(g["name"] for g in ok(c.get("/api/games", params=params), 200)["items"])

    assert names(kind="video") == ["Doom"]
    assert names(kind="web") == ["GeoGuessr"]
    assert names() == ["Azul", "Doom", "GeoGuessr"]
    assert c.get("/api/games", params={"kind": "film"}).status_code == 422


# --- plays under the rules ---------------------------------------------------------------


def test_score_only_plays_follow_the_highest_score_rule(auth_client: TestClient) -> None:
    c = auth_client
    web = game(c, "GeoGuessr", kind="web")["id"]
    m, ann = me(c)["id"], player(c, "Ann")["id"]
    p = play(c, web, [r(m, score=4800), r(ann, score=4100)])
    assert [w["player_id"] for w in p["winners"]] == [m]
    tie = play(c, web, [r(m, score=2000), r(ann, score=2000)])
    assert len(tie["winners"]) == 2  # ties keep several winners
    # every result has a score and no rank: the ranks are derived from the scores (issue #116)
    assert {res["player_name"]: res["rank"] for res in p["results"]} == {"admin": 1, "Ann": 2}


def test_undecided_play_without_scores_or_winner_is_valid(auth_client: TestClient) -> None:
    c = auth_client
    other = game(c, "Unfinished", kind="other")["id"]
    m, ann = me(c)["id"], player(c, "Ann")["id"]
    p = play(c, other, [r(m), r(ann)])
    assert p["winners"] == []
    assert all(res["is_winner"] is False for res in p["results"])
    t = stats(c, kind="other")["totals"]
    assert (t["plays"], t["my_plays"], t["my_undecided"], t["my_wins"], t["my_losses"]) == (
        1,
        1,
        1,
        0,
        0,
    )
    assert t["my_win_rate"] is None


def test_single_participant_play(auth_client: TestClient) -> None:
    """Existing rule (docs/games-stats.md): a lone participant who wins is a win, one who does not
    win is undecided; either way the play counts as played."""
    c = auth_client
    solo = game(c, "Patience", kind="other")["id"]
    m = me(c)["id"]
    won = play(c, solo, [r(m, score=100)])
    assert [w["player_id"] for w in won["winners"]] == [m]
    play(c, solo, [r(m, is_winner=False)])
    t = stats(c, kind="other")["totals"]
    assert (t["plays"], t["my_plays"], t["my_wins"], t["my_undecided"]) == (2, 2, 1, 1)


# --- statistics filter -------------------------------------------------------------------


def seed(c: TestClient) -> dict[str, int]:
    """Azul (board), Doom (video), GeoGuessr (web) and Patience (other), all played by me and Ann."""
    azul = game(c, "Azul")["id"]
    doom = game(c, "Doom", kind="video")["id"]
    geo = game(c, "GeoGuessr", kind="web")["id"]
    patience = game(c, "Patience", kind="other")["id"]
    m, ann = me(c)["id"], player(c, "Ann")["id"]
    play(c, azul, [r(m, score=50), r(ann, score=40)], played_at="2026-01-10T10:00:00Z")
    play(c, doom, [r(m, score=30), r(ann, score=45)], played_at="2026-01-11T10:00:00Z")
    play(c, geo, [r(m, score=4800), r(ann, score=4100)], played_at="2026-02-01T10:00:00Z")
    play(c, geo, [r(m, score=2000), r(ann, score=2000)], played_at="2026-02-02T10:00:00Z")
    play(c, patience, [r(m)], played_at="2025-06-01T10:00:00Z")
    return {"azul": azul, "doom": doom, "geo": geo, "patience": patience, "me": m, "ann": ann}


def test_stats_kind_filter_numbers(auth_client: TestClient) -> None:
    c = auth_client
    seed(c)
    web = stats(c, kind="web")
    t = web["totals"]
    # Two rounds: one won by me on score, one tie (both win). Decided: wins 1, draws 1.
    assert (t["plays"], t["games"], t["my_wins"], t["my_losses"], t["my_draws"]) == (2, 1, 1, 0, 1)
    assert t["my_win_rate"] == round(1 / 2, 4)
    assert web["filters"]["kind"] == "web"
    assert [g["name"] for g in web["by_game"]] == ["GeoGuessr"]
    assert stats(c)["filters"]["kind"] is None

    video = stats(c, kind="video")["totals"]
    assert (video["plays"], video["my_wins"], video["my_losses"]) == (1, 0, 1)
    board = stats(c, kind="board")["totals"]
    assert (board["plays"], board["my_wins"]) == (1, 1)
    everything = stats(c)["totals"]
    assert everything["plays"] == 5
    assert sum(stats(c, kind=k)["totals"]["plays"] for k in KINDS) == everything["plays"]


def test_kind_filter_composes_with_other_filters(auth_client: TestClient) -> None:
    c = auth_client
    ids = seed(c)
    # year: the 2025 solo Patience play is outside 2026 and "other" has nothing in 2026.
    assert stats(c, kind="other", year=2026)["totals"]["plays"] == 0
    assert stats(c, kind="other", year=2025)["totals"]["plays"] == 1
    # game_id must be a game of that kind, otherwise nothing is left.
    assert stats(c, kind="web", game_id=ids["doom"])["totals"]["plays"] == 0
    assert stats(c, kind="web", game_id=ids["geo"])["totals"]["plays"] == 2
    # player_id: Ann took part in both web rounds and not in the solo play.
    assert stats(c, kind="web", player_id=ids["ann"])["totals"]["plays"] == 2
    assert stats(c, kind="other", player_id=ids["ann"])["totals"]["plays"] == 0
    # Activity follows the kind too.
    activity = stats(c, kind="web", year=2026)["activity"]
    assert sum(p["plays"] for p in activity["periods"]) == 2
    # include_archived=false drops a kind's archived game.
    ok(c.post(f"/api/games/{ids['geo']}/archive"), 200)
    assert stats(c, kind="web", include_archived=False)["totals"]["plays"] == 0
    assert stats(c, kind="web")["totals"]["plays"] == 2
    # group_id: tag the Doom play; the web filter keeps no plays of that group.
    group = ok(c.post("/api/games/groups", json={"name": "Friends"}), 201)
    doom_play = ok(c.get("/api/games/plays", params={"game_id": ids["doom"]}), 200)["items"][0]
    ok(c.patch(f"/api/games/plays/{doom_play['id']}", json={"group_id": group["id"]}), 200)
    assert stats(c, kind="video", group_id=group["id"])["totals"]["plays"] == 1
    assert stats(c, kind="web", group_id=group["id"])["totals"]["plays"] == 0


def test_stats_rejects_unknown_kind(auth_client: TestClient) -> None:
    assert auth_client.get("/api/games/stats", params={"kind": "film"}).status_code == 422


# --- backup ------------------------------------------------------------------------------


def test_backup_v4_round_trip_carries_kind(auth_client: TestClient, bob: TestClient) -> None:  # noqa: F811
    seed(auth_client)
    before = tagged(auth_client)
    doc = export(auth_client)
    assert doc["version"] == 5
    assert {g["name"]: g["kind"] for g in doc["games"]["games"]} == {
        "Azul": "board",
        "Doom": "video",
        "GeoGuessr": "web",
        "Patience": "other",
    }
    r_ = restore(bob, doc)
    assert r_.status_code == 200, r_.text
    kinds = {g["name"]: g["kind"] for g in ok(bob.get("/api/games"), 200)["items"]}
    assert kinds == {"Azul": "board", "Doom": "video", "GeoGuessr": "web", "Patience": "other"}
    assert tagged(bob) == before


def test_backup_v3_restores_games_as_board(auth_client: TestClient, bob: TestClient) -> None:  # noqa: F811
    seed(auth_client)
    doc = copy.deepcopy(export(auth_client))
    doc["version"] = 3
    for g in doc["games"]["games"]:
        del g["kind"]
    r_ = restore(bob, doc)
    assert r_.status_code == 200, r_.text
    assert {g["kind"] for g in ok(bob.get("/api/games"), 200)["items"]} == {"board"}


def test_backup_v3_keeps_the_kind_of_an_existing_game(
    auth_client: TestClient,
    bob: TestClient,  # noqa: F811
) -> None:
    seed(auth_client)
    doc = copy.deepcopy(export(auth_client))
    doc["version"] = 3
    for g in doc["games"]["games"]:
        del g["kind"]
    restore(bob, doc)
    doom = next(g for g in ok(bob.get("/api/games"), 200)["items"] if g["name"] == "Doom")
    assert doom["kind"] == "board"  # restored as board, then set by hand
    ok(bob.patch(f"/api/games/{doom['id']}", json={"kind": "video"}), 200)
    again = restore(bob, doc, on_conflict="overwrite")
    assert again.status_code == 200, again.text
    doom = next(g for g in ok(bob.get("/api/games"), 200)["items"] if g["name"] == "Doom")
    assert doom["kind"] == "video"  # an old backup says nothing about the kind


def test_backup_v4_rejects_an_unknown_kind(auth_client: TestClient, bob: TestClient) -> None:  # noqa: F811
    seed(auth_client)
    doc = copy.deepcopy(export(auth_client))
    doc["games"]["games"][0]["kind"] = "film"
    r_ = restore(bob, doc)
    assert r_.status_code == 422, r_.text
    assert ok(bob.get("/api/games"), 200)["items"] == []
