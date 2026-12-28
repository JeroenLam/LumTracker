"""Player group tags and play group inference (issue #117)."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event

from lumtracker.games.service import infer_play_group
from lumtracker.models import Player
from test_games_api import bob, game, me, play, player  # noqa: F401  (bob is a fixture)


def tagged(group_id: int | None) -> Player:
    """A player object for the pure inference rule (no session needed)."""
    return Player(user_id=1, name="x", group_id=group_id)


def group(c: TestClient, name: str, **kw: Any) -> dict[str, Any]:
    r = c.post("/api/games/groups", json={"name": name, **kw})
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def r(pid: int, **kw: Any) -> dict[str, Any]:
    return {"player_id": pid, **kw}


def by_name(c: TestClient) -> dict[str, dict[str, Any]]:
    return {p["name"]: p for p in c.get("/api/games/players").json()["items"]}


# --- inference (pure) --------------------------------------------------------------------


def test_infer_all_same_tag_gives_that_group() -> None:
    assert infer_play_group([tagged(4), tagged(4), tagged(4)]) == 4


def test_infer_mixed_tags_give_none() -> None:
    assert infer_play_group([tagged(4), tagged(5)]) is None


def test_infer_one_untagged_gives_none() -> None:
    assert infer_play_group([tagged(4), tagged(None)]) is None


def test_infer_all_untagged_or_no_players_give_none() -> None:
    assert infer_play_group([tagged(None), tagged(None)]) is None
    assert infer_play_group([]) is None


# --- player tags over the API ------------------------------------------------------------


def test_create_and_patch_player_group(auth_client: TestClient) -> None:
    c = auth_client
    friends = group(c, "Friends")
    ann = c.post("/api/games/players", json={"name": "Ann", "group_id": friends["id"]})
    assert ann.status_code == 201, ann.text
    assert (ann.json()["group_id"], ann.json()["group_name"]) == (friends["id"], "Friends")
    assert by_name(c)["Ann"]["group_name"] == "Friends"
    # PATCH without group_id keeps the tag
    kept = c.patch(f"/api/games/players/{ann.json()['id']}", json={"colour": "#112233"})
    assert kept.json()["group_id"] == friends["id"]
    # explicit null clears it
    cleared = c.patch(f"/api/games/players/{ann.json()['id']}", json={"group_id": None})
    assert cleared.status_code == 200, cleared.text
    assert (cleared.json()["group_id"], cleared.json()["group_name"]) == (None, None)
    # an archived group is allowed as a tag
    club = group(c, "Club")
    assert c.patch(f"/api/games/groups/{club['id']}", json={"archived": True}).status_code == 200
    tag = c.patch(f"/api/games/players/{ann.json()['id']}", json={"group_id": club["id"]})
    assert tag.status_code == 200 and tag.json()["group_name"] == "Club"


def test_foreign_or_missing_group_is_refused(
    auth_client: TestClient,
    bob: TestClient,  # noqa: F811
) -> None:
    theirs = bob.post("/api/games/groups", json={"name": "Bobs"}).json()["id"]
    ann = player(auth_client, "Ann")["id"]
    created = auth_client.post("/api/games/players", json={"name": "Cy", "group_id": theirs})
    # a group that is not the user's (or missing) is refused like a play's group: 422
    assert created.status_code == 422
    patched = auth_client.patch(f"/api/games/players/{ann}", json={"group_id": theirs})
    assert patched.status_code == 422
    missing = auth_client.patch(f"/api/games/players/{ann}", json={"group_id": 999})
    assert missing.status_code == 422
    assert by_name(auth_client)["Ann"]["group_id"] is None


def test_deleting_a_group_untags_its_players(auth_client: TestClient) -> None:
    c = auth_client
    g = group(c, "Friends")
    ann = c.post("/api/games/players", json={"name": "Ann", "group_id": g["id"]}).json()
    gm = game(c, "Azul")["id"]
    p = play(c, gm, [r(ann["id"], score=3), r(me(c)["id"], score=1)], group_id=g["id"])
    assert c.delete(f"/api/games/groups/{g['id']}").status_code == 204
    assert by_name(c)["Ann"]["group_id"] is None
    assert c.get(f"/api/games/plays/{p['id']}").json()["group_id"] is None  # play kept


# --- inference on play create ------------------------------------------------------------


def test_play_group_is_inferred_from_players(auth_client: TestClient) -> None:
    c = auth_client
    g = group(c, "Friends")
    m = me(c)["id"]
    ann = c.post("/api/games/players", json={"name": "Ann", "group_id": g["id"]}).json()["id"]
    bo = player(c, "Bo")["id"]
    gm = game(c, "Azul")["id"]
    # the tag of me is not set, so a play with me is untagged
    assert play(c, gm, [r(m, score=2), r(ann, score=1)])["group_id"] is None
    c.patch(f"/api/games/players/{m}", json={"group_id": g["id"]})
    inferred = play(c, gm, [r(m, score=2), r(ann, score=1)])
    assert inferred["group_id"] == g["id"] and inferred["group_name"] == "Friends"
    # one untagged player: no group
    assert play(c, gm, [r(m, score=2), r(bo, score=1)])["group_id"] is None
    # mixed tags: no group
    other = group(c, "Other")
    c.patch(f"/api/games/players/{bo}", json={"group_id": other["id"]})
    assert play(c, gm, [r(m, score=2), r(bo, score=1)])["group_id"] is None


def test_explicit_group_id_wins_over_inference(auth_client: TestClient) -> None:
    c = auth_client
    g = group(c, "Friends")
    other = group(c, "Other")
    m = me(c)["id"]
    c.patch(f"/api/games/players/{m}", json={"group_id": g["id"]})
    gm = game(c, "Azul")["id"]
    # explicit null: no group even though the players would infer one
    none = play(c, gm, [r(m, score=2)], group_id=None)
    assert none["group_id"] is None
    # explicit value: that group, whatever the players carry
    explicit = play(c, gm, [r(m, score=2)], group_id=other["id"])
    assert explicit["group_id"] == other["id"]


def test_editing_a_play_does_not_reinfer(auth_client: TestClient) -> None:
    c = auth_client
    g = group(c, "Friends")
    m = me(c)["id"]
    gm = game(c, "Azul")["id"]
    p = play(c, gm, [r(m, score=2)])
    assert p["group_id"] is None
    c.patch(f"/api/games/players/{m}", json={"group_id": g["id"]})
    edited = c.patch(f"/api/games/plays/{p['id']}", json={"location": "Home"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["group_id"] is None


def test_players_list_query_count_is_flat(auth_client: TestClient) -> None:
    c = auth_client
    engine = c.app.state.engine.sync_engine  # type: ignore[attr-defined]
    g = group(c, "Friends")
    player(c, "P0")

    def statements() -> int:
        seen: list[str] = []

        def on(*args: Any) -> None:
            seen.append(args[2])

        event.listen(engine, "before_cursor_execute", on)
        try:
            resp = c.get("/api/games/players")
        finally:
            event.remove(engine, "before_cursor_execute", on)
        assert resp.status_code == 200, resp.text
        return len(seen)

    few = statements()
    for i in range(20):
        c.post("/api/games/players", json={"name": f"G{i}", "group_id": g["id"]})
    assert statements() == few
