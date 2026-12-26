"""Play groups (issue #90): CRUD and ownership, tagging plays, filters, per-group statistics,
deleting a group keeps its plays, and the Games section of the backup (version 3 and older)."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery staple"
T1 = "2026-12-01T20:00:00Z"
T2 = "2026-12-02T20:00:00Z"
T3 = "2026-12-03T20:00:00Z"
T4 = "2026-12-04T20:00:00Z"
T5 = "2026-12-05T20:00:00Z"


@pytest.fixture
def bob(auth_client: TestClient) -> Iterator[TestClient]:
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as b:
        assert b.post("/api/auth/login", json={"username": "bob", "password": PASSWORD}).is_success
        yield b


def ok(r: Any, status: int = 201) -> dict[str, Any]:
    assert r.status_code == status, r.text
    out: dict[str, Any] = r.json()
    return out


def group(c: TestClient, name: str, **kw: Any) -> dict[str, Any]:
    return ok(c.post("/api/games/groups", json={"name": name, **kw}))


def game(c: TestClient, name: str) -> dict[str, Any]:
    return ok(c.post("/api/games", json={"name": name}))


def player(c: TestClient, name: str) -> dict[str, Any]:
    return ok(c.post("/api/games/players", json={"name": name}))


def me(c: TestClient) -> dict[str, Any]:
    found: dict[str, Any] = next(
        p for p in c.get("/api/games/players").json()["items"] if p["is_me"]
    )
    return found


def play(c: TestClient, game_id: int, results: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    body = {"game_id": game_id, "played_at": kw.pop("played_at", T1), "results": results, **kw}
    return ok(c.post("/api/games/plays", json=body))


def ranked(*pairs: tuple[int, int]) -> list[dict[str, Any]]:
    """Results from (player_id, rank) pairs; rank 1 wins."""
    return [{"player_id": pid, "rank": rank} for pid, rank in pairs]


# --- CRUD and ownership --------------------------------------------------------------------


def test_group_crud(auth_client: TestClient) -> None:
    g = group(auth_client, "  Friends ", colour="#336699")
    assert g["name"] == "Friends" and g["colour"] == "#336699"
    assert g["archived"] is False and g["play_count"] == 0

    listed = ok(auth_client.get("/api/games/groups"), 200)["items"]
    assert [x["id"] for x in listed] == [g["id"]]

    renamed = ok(
        auth_client.patch(f"/api/games/groups/{g['id']}", json={"name": "Old friends"}), 200
    )
    assert renamed["name"] == "Old friends" and renamed["colour"] == "#336699"
    cleared = ok(auth_client.patch(f"/api/games/groups/{g['id']}", json={"colour": None}), 200)
    assert cleared["colour"] is None and cleared["name"] == "Old friends"

    archived = ok(auth_client.patch(f"/api/games/groups/{g['id']}", json={"archived": True}), 200)
    assert archived["archived"] is True
    assert ok(auth_client.get("/api/games/groups"), 200)["items"] == []  # hidden by default
    only = ok(auth_client.get("/api/games/groups", params={"archived": "only"}), 200)["items"]
    assert [x["id"] for x in only] == [g["id"]]
    assert (
        len(ok(auth_client.get("/api/games/groups", params={"archived": "include"}), 200)["items"])
        == 1
    )


def test_group_names_unique_ignoring_case(auth_client: TestClient) -> None:
    a = group(auth_client, "Friends")
    ok(auth_client.post("/api/games/groups", json={"name": "friends"}), 409)
    b = group(auth_client, "Work")
    ok(auth_client.patch(f"/api/games/groups/{b['id']}", json={"name": "FRIENDS"}), 409)
    ok(auth_client.patch(f"/api/games/groups/{a['id']}", json={"name": "Friends"}), 200)  # itself


def test_group_validation(auth_client: TestClient) -> None:
    ok(auth_client.post("/api/games/groups", json={"name": "   "}), 422)
    ok(auth_client.post("/api/games/groups", json={"name": "x" * 65}), 422)
    ok(auth_client.post("/api/games/groups", json={"name": "A", "colour": "red"}), 422)
    g = group(auth_client, "A")
    ok(auth_client.patch(f"/api/games/groups/{g['id']}", json={"name": None}), 422)
    ok(auth_client.patch(f"/api/games/groups/{g['id']}", json={"archived": None}), 422)
    ok(auth_client.get("/api/games/groups", params={"archived": "maybe"}), 422)


def test_group_counts_plays(auth_client: TestClient) -> None:
    azul = game(auth_client, "Azul")
    ann = player(auth_client, "Ann")
    g = group(auth_client, "Friends")
    play(
        auth_client,
        azul["id"],
        ranked((me(auth_client)["id"], 1), (ann["id"], 2)),
        group_id=g["id"],
    )
    play(auth_client, azul["id"], ranked((me(auth_client)["id"], 1), (ann["id"], 2)))
    items = ok(auth_client.get("/api/games/groups"), 200)["items"]
    assert items[0]["play_count"] == 1


def test_groups_are_private_to_their_owner(auth_client: TestClient, bob: TestClient) -> None:
    mine = group(auth_client, "Friends")
    ok(bob.patch(f"/api/games/groups/{mine['id']}", json={"name": "Stolen"}), 404)
    ok(bob.patch(f"/api/games/groups/{mine['id']}", json={"archived": True}), 404)
    ok(bob.delete(f"/api/games/groups/{mine['id']}"), 404)
    assert bob.get("/api/games/groups").json()["items"] == []
    # Bob may reuse the same name, and a foreign group cannot be used by a play or a filter.
    theirs = group(bob, "Friends")
    azul = game(bob, "Azul")
    ok(
        bob.post(
            "/api/games/plays",
            json={
                "game_id": azul["id"],
                "played_at": T1,
                "results": [{"player_id": me(bob)["id"]}],
                "group_id": mine["id"],
            },
        ),
        422,
    )
    ok(bob.get("/api/games/plays", params={"group_id": mine["id"]}), 404)
    ok(bob.get("/api/games/stats", params={"group_id": mine["id"]}), 404)
    assert theirs["id"] != mine["id"]


# --- tagging plays ----------------------------------------------------------------------------


def test_play_tagging_create_update_and_untag(auth_client: TestClient) -> None:
    azul = game(auth_client, "Azul")
    ann = player(auth_client, "Ann")
    me_id = me(auth_client)["id"]
    friends = group(auth_client, "Friends")
    work = group(auth_client, "Work")

    p = play(auth_client, azul["id"], ranked((me_id, 1), (ann["id"], 2)), group_id=friends["id"])
    assert p["group_id"] == friends["id"] and p["group_name"] == "Friends"

    moved = ok(auth_client.patch(f"/api/games/plays/{p['id']}", json={"group_id": work["id"]}), 200)
    assert moved["group_id"] == work["id"] and moved["group_name"] == "Work"
    # Editing other fields keeps the group.
    kept = ok(auth_client.patch(f"/api/games/plays/{p['id']}", json={"location": "Home"}), 200)
    assert kept["group_id"] == work["id"]
    untagged = ok(auth_client.patch(f"/api/games/plays/{p['id']}", json={"group_id": None}), 200)
    assert untagged["group_id"] is None and untagged["group_name"] is None

    plain = play(auth_client, azul["id"], ranked((me_id, 1), (ann["id"], 2)))
    assert plain["group_id"] is None


def test_archived_group_stays_usable_for_tagging(auth_client: TestClient) -> None:
    azul = game(auth_client, "Azul")
    me_id = me(auth_client)["id"]
    old = group(auth_client, "Old")
    auth_client.patch(f"/api/games/groups/{old['id']}", json={"archived": True})
    p = play(auth_client, azul["id"], ranked((me_id, 1)), group_id=old["id"])
    assert p["group_name"] == "Old"


def test_play_with_foreign_or_missing_group_is_refused(
    auth_client: TestClient, bob: TestClient
) -> None:
    azul = game(auth_client, "Azul")
    me_id = me(auth_client)["id"]
    body = {"game_id": azul["id"], "played_at": T1, "results": [{"player_id": me_id, "rank": 1}]}
    ok(auth_client.post("/api/games/plays", json={**body, "group_id": 9999}), 422)
    foreign = group(bob, "Theirs")
    ok(auth_client.post("/api/games/plays", json={**body, "group_id": foreign["id"]}), 422)
    p = play(auth_client, azul["id"], ranked((me_id, 1)))
    ok(auth_client.patch(f"/api/games/plays/{p['id']}", json={"group_id": foreign["id"]}), 422)
    assert ok(auth_client.get(f"/api/games/plays/{p['id']}"), 200)["group_id"] is None


def test_play_list_filters_by_group(auth_client: TestClient) -> None:
    azul = game(auth_client, "Azul")
    me_id = me(auth_client)["id"]
    a = group(auth_client, "A")
    b = group(auth_client, "B")
    play(auth_client, azul["id"], ranked((me_id, 1)), group_id=a["id"], played_at=T1)
    play(auth_client, azul["id"], ranked((me_id, 1)), group_id=a["id"], played_at=T2)
    play(auth_client, azul["id"], ranked((me_id, 1)), group_id=b["id"], played_at=T3)
    play(auth_client, azul["id"], ranked((me_id, 1)), played_at=T3)

    in_a = ok(auth_client.get("/api/games/plays", params={"group_id": a["id"]}), 200)
    assert in_a["total"] == 2 and {p["group_id"] for p in in_a["items"]} == {a["id"]}
    assert ok(auth_client.get("/api/games/plays"), 200)["total"] == 4
    ok(auth_client.get("/api/games/plays", params={"group_id": 9999}), 404)


# --- deleting a group keeps its plays ---------------------------------------------------------


def test_delete_group_keeps_plays_untagged(auth_client: TestClient) -> None:
    azul = game(auth_client, "Azul")
    ann = player(auth_client, "Ann")
    me_id = me(auth_client)["id"]
    doomed = group(auth_client, "Doomed")
    p = play(auth_client, azul["id"], ranked((me_id, 1), (ann["id"], 2)), group_id=doomed["id"])

    assert auth_client.delete(f"/api/games/groups/{doomed['id']}").status_code == 204
    kept = ok(auth_client.get(f"/api/games/plays/{p['id']}"), 200)
    assert kept["group_id"] is None and kept["winners"][0]["player_name"] == "admin"
    assert (
        ok(auth_client.get("/api/games/groups", params={"archived": "include"}), 200)["items"] == []
    )
    stats = ok(auth_client.get("/api/games/stats"), 200)
    assert stats["totals"]["plays"] == 1
    ok(auth_client.delete(f"/api/games/groups/{doomed['id']}"), 404)


# --- statistics --------------------------------------------------------------------------------


class World:
    """Two friend groups sharing Ann; one untagged play.

    Friends: F1 Azul me 1st / Ann 2nd (me win), F2 Catan me 2nd / Ann 1st (me loss),
    F3 Azul me 1st / Cy 2nd (me win, 60 min).
    Work: W1 Azul Ann 1st / me 2nd (me loss), W2 Azul tie on 1st (draw).
    Untagged: U1 Catan me 1st / Ann 2nd (me win).
    """

    def __init__(self, c: TestClient) -> None:
        self.c = c
        self.azul = game(c, "Azul")
        self.catan = game(c, "Catan")
        self.me = me(c)["id"]
        self.ann = player(c, "Ann")["id"]
        self.cy = player(c, "Cy")["id"]
        self.friends = group(c, "Friends")["id"]
        self.work = group(c, "Work")["id"]
        play(
            c,
            self.azul["id"],
            ranked((self.me, 1), (self.ann, 2)),
            group_id=self.friends,
            played_at=T1,
        )
        play(
            c,
            self.catan["id"],
            ranked((self.me, 2), (self.ann, 1)),
            group_id=self.friends,
            played_at=T2,
        )
        play(
            c,
            self.azul["id"],
            ranked((self.me, 1), (self.cy, 2)),
            group_id=self.friends,
            played_at=T3,
            duration_minutes=60,
        )
        play(
            c,
            self.azul["id"],
            ranked((self.ann, 1), (self.me, 2)),
            group_id=self.work,
            played_at=T4,
        )
        play(
            c,
            self.azul["id"],
            [{"player_id": self.me, "rank": 1}, {"player_id": self.ann, "rank": 1}],
            group_id=self.work,
            played_at=T5,
        )
        play(c, self.catan["id"], ranked((self.me, 1), (self.ann, 2)), played_at=T3)

    def stats(self, **params: Any) -> dict[str, Any]:
        return ok(self.c.get("/api/games/stats", params=params), 200)


@pytest.fixture
def world(auth_client: TestClient) -> World:
    return World(auth_client)


def h2h(s: dict[str, Any], pid: int) -> dict[str, Any]:
    found: dict[str, Any] = next(h for h in s["head_to_head"] if h["player_id"] == pid)
    return found


def test_all_groups_view_is_unchanged_and_counts_every_play(world: World) -> None:
    s = world.stats()
    assert s["filters"]["group_id"] is None
    assert s["totals"]["plays"] == 6
    assert (
        s["totals"]["my_wins"] == 3
        and s["totals"]["my_losses"] == 2
        and s["totals"]["my_draws"] == 1
    )
    ann = h2h(s, world.ann)
    assert (ann["plays_together"], ann["my_wins"], ann["their_wins"], ann["draws"]) == (5, 2, 2, 1)
    assert ann["my_win_rate"] == 0.4


def test_group_filter_scopes_every_figure(world: World) -> None:
    s = world.stats(group_id=world.friends)
    assert s["filters"]["group_id"] == world.friends
    assert s["totals"]["plays"] == 3 and s["totals"]["games"] == 2
    assert s["totals"]["players"] == 3  # me, Ann, Cy
    assert s["totals"]["my_wins"] == 2 and s["totals"]["my_losses"] == 1
    assert s["totals"]["my_win_rate"] == 0.6667
    assert s["totals"]["hours_played"] == 1.0 and s["totals"]["plays_with_duration"] == 1
    assert sum(g["plays"] for g in s["by_game"]) == 3
    assert sum(p["plays"] for p in s["players"] if p["name"] == "Cy") == 1
    assert s["activity"]["most_played_games"][0] == {
        "game_id": world.azul["id"],
        "name": "Azul",
        "plays": 2,
    }
    assert s["activity"]["available_years"] == [2026]
    assert sum(p["plays"] for p in s["activity"]["periods"]) == 3


def test_a_player_in_two_groups_has_separate_head_to_head(world: World) -> None:
    friends = h2h(world.stats(group_id=world.friends), world.ann)
    work = h2h(world.stats(group_id=world.work), world.ann)
    assert (friends["plays_together"], friends["my_wins"], friends["their_wins"]) == (2, 1, 1)
    assert friends["my_win_rate"] == 0.5
    assert (work["plays_together"], work["my_wins"], work["their_wins"], work["draws"]) == (
        2,
        0,
        1,
        1,
    )
    assert work["my_win_rate"] == 0.0 and work["their_win_rate"] == 0.5
    # The untagged play is in neither group: Ann's all-groups record is the sum minus nothing.
    everyone = h2h(world.stats(), world.ann)
    assert everyone["plays_together"] == friends["plays_together"] + work["plays_together"] + 1


def test_untagged_plays_only_appear_in_the_all_groups_view(world: World) -> None:
    all_plays = world.stats()["totals"]["plays"]
    in_groups = sum(world.stats(group_id=g)["totals"]["plays"] for g in (world.friends, world.work))
    assert all_plays - in_groups == 1
    untagged_only = world.stats(group_id=world.friends)
    assert all(h["plays_together"] <= 3 for h in untagged_only["head_to_head"])
    assert sum(g["plays"] for g in world.stats()["groups"]) == in_groups


def test_groups_summary_lists_every_group_with_the_other_filters(world: World) -> None:
    s = world.stats()
    rows = {g["name"]: g for g in s["groups"]}
    assert list(rows) == ["Friends", "Work"]  # most plays first
    assert rows["Friends"]["plays"] == 3 and rows["Friends"]["my_wins"] == 2
    assert rows["Friends"]["my_losses"] == 1 and rows["Friends"]["my_win_rate"] == 0.6667
    assert rows["Work"]["plays"] == 2 and rows["Work"]["my_wins"] == 0
    assert rows["Work"]["my_losses"] == 1 and rows["Work"]["my_draws"] == 1
    assert rows["Work"]["my_win_rate"] == 0.0

    # The summary ignores the group filter (so the groups stay side by side) ...
    by_filter = world.stats(group_id=world.work)
    assert {g["name"] for g in by_filter["groups"]} == {"Friends", "Work"}
    # ... but respects the other filters.
    just_azul = {g["name"]: g for g in world.stats(game_id=world.azul["id"])["groups"]}
    assert just_azul["Friends"]["plays"] == 2 and just_azul["Work"]["plays"] == 2


def test_groups_summary_keeps_archived_groups(world: World, auth_client: TestClient) -> None:
    auth_client.patch(f"/api/games/groups/{world.work}", json={"archived": True})
    rows = {g["name"]: g for g in world.stats()["groups"]}
    assert rows["Work"]["archived"] is True and rows["Work"]["plays"] == 2


def test_group_stats_ids_and_errors(world: World, auth_client: TestClient) -> None:
    ok(auth_client.get("/api/games/stats", params={"group_id": 9999}), 404)
    empty = group(auth_client, "Empty")
    s = world.stats(group_id=empty["id"])
    assert s["totals"]["plays"] == 0 and s["head_to_head"] == [] and s["groups"][-1]["plays"] == 0
    assert s["filters"]["group_id"] == empty["id"]


def test_group_and_year_filters_combine(world: World) -> None:
    assert world.stats(group_id=world.friends, year=2025)["totals"]["plays"] == 0
    assert world.stats(group_id=world.friends, year=2026)["totals"]["plays"] == 3


def test_deleting_a_group_only_removes_it_from_the_summary(
    world: World, auth_client: TestClient
) -> None:
    auth_client.delete(f"/api/games/groups/{world.work}")
    s = world.stats()
    assert s["totals"]["plays"] == 6  # the two plays became untagged, not lost
    assert [g["name"] for g in s["groups"]] == ["Friends"]


# --- backup: version 3 round trip and older documents -------------------------------------


def export(c: TestClient) -> dict[str, Any]:
    return ok(c.get("/api/export"), 200)


def restore(c: TestClient, doc: dict[str, Any], **fields: str) -> Any:
    return c.post(
        "/api/import/backup",
        data={"source": "backup", **fields},
        files={"file": ("backup.json", json.dumps(doc).encode())},
    )


def tagged(c: TestClient) -> list[tuple[str, str, str, str | None]]:
    """Every play as (time, game, players, group name): what a user sees, without ids."""
    items = ok(c.get("/api/games/plays", params={"limit": 200}), 200)["items"]
    own = me(c)["name"]  # the owner's "me" player has the owner's name on each side
    rows = [
        (
            p["played_at"],
            p["game_name"],
            ",".join(
                sorted("me" if r["player_name"] == own else r["player_name"] for r in p["results"])
            ),
            p["group_name"],
        )
        for p in items
    ]
    return sorted(rows, key=lambda r: (r[0], r[1], r[2]))


def test_backup_round_trip_carries_groups(auth_client: TestClient, bob: TestClient) -> None:
    World(auth_client)
    before = tagged(auth_client)
    assert {row[3] for row in before} == {"Friends", "Work", None}
    doc = export(auth_client)
    assert doc["version"] == 5
    section = doc["games"]
    assert {g["name"] for g in section["groups"]} == {"Friends", "Work"}
    keys = {g["key"] for g in section["groups"]}
    assert all(p["group_key"] in keys for p in section["plays"] if p["group_key"] is not None)
    assert sum(p["group_key"] is None for p in section["plays"]) == 1

    r = restore(bob, doc)
    assert r.status_code == 200, r.text
    report = r.json()["games"]
    assert report["groups_created"] == 2 and report["plays_created"] == 6
    assert tagged(bob) == before
    assert {g["name"] for g in ok(bob.get("/api/games/groups"), 200)["items"]} == {
        "Friends",
        "Work",
    }

    # Restoring the same backup again changes nothing.
    again = restore(bob, doc).json()["games"]
    assert again["groups_created"] == 0 and again["plays_created"] == 0


def test_restore_policies_decide_whether_a_moved_play_goes_back(
    auth_client: TestClient, bob: TestClient
) -> None:
    World(auth_client)
    doc = export(auth_client)
    restore(bob, doc)
    expected = tagged(bob)
    # Bob moves one Friends play to Work by hand.
    p = next(
        x for x in ok(bob.get("/api/games/plays"), 200)["items"] if x["group_name"] == "Friends"
    )
    work = next(g for g in ok(bob.get("/api/games/groups"), 200)["items"] if g["name"] == "Work")
    bob.patch(f"/api/games/plays/{p['id']}", json={"group_id": work["id"]})
    assert tagged(bob) != expected

    kept = restore(bob, doc, on_conflict="merge-newer-progress").json()["games"]
    assert kept["plays_updated"] == 0  # a merge never overrides a group that is set
    assert tagged(bob) != expected

    back = restore(bob, doc, on_conflict="overwrite").json()["games"]
    assert back["plays_updated"] == 1
    assert tagged(bob) == expected


def test_old_backup_without_groups_restores_untagged(
    auth_client: TestClient, bob: TestClient
) -> None:
    World(auth_client)
    doc = copy.deepcopy(export(auth_client))
    doc["version"] = 2
    del doc["games"]["groups"]
    for p in doc["games"]["plays"]:
        del p["group_key"]
    r = restore(bob, doc)
    assert r.status_code == 200, r.text
    report = r.json()["games"]
    assert report["groups_created"] == 0 and report["plays_created"] == 6
    assert ok(bob.get("/api/games/groups", params={"archived": "include"}), 200)["items"] == []
    assert {row[3] for row in tagged(bob)} == {None}


def test_unknown_group_key_restores_the_play_untagged(
    auth_client: TestClient, bob: TestClient
) -> None:
    World(auth_client)
    doc = copy.deepcopy(export(auth_client))
    doc["games"]["plays"][0]["group_key"] = "pg99"
    r = restore(bob, doc)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["games"]["plays_created"] == 6
    assert any("unknown group" in w for w in body.get("warnings", []))
    assert None in {row[3] for row in tagged(bob)}
