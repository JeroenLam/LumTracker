"""Games data in the JSON backup: export, restore, dry run, conflict policies, bad documents."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.games.bgg import GameDetails
from lumtracker.games.router import bgg_client
from portability_fakes import wait_for_job

PASSWORD = "correct horse battery staple"
T = [f"2026-12-0{d}T20:00:00Z" for d in range(1, 8)]


class FakeBgg:
    async def get(self, bgg_id: int) -> GameDetails:
        return GameDetails(
            bgg_id=bgg_id,
            name="Azul",
            year=2017,
            image_url="https://img/azul.jpg",
            min_players=2,
            max_players=4,
            playing_time=45,
            weight=1.8,
            designers=("Michael Kiesling",),
            categories=("Abstract",),
        )


@pytest.fixture
def bob(auth_client: TestClient) -> Iterator[TestClient]:
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as b:
        assert b.post("/api/auth/login", json={"username": "bob", "password": PASSWORD}).is_success
        yield b


def post(c: TestClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    r = c.post(path, json=body)
    assert r.status_code in (200, 201), r.text
    out: dict[str, Any] = r.json()
    return out


def me(c: TestClient) -> dict[str, Any]:
    found: dict[str, Any] = next(
        p for p in c.get("/api/games/players").json()["items"] if p["is_me"]
    )
    return found


def populate(c: TestClient) -> None:
    """Games (BGG and manual, one archived), players (one archived), varied plays."""
    c.app.dependency_overrides[bgg_client] = lambda: FakeBgg()  # type: ignore[attr-defined]
    azul = post(c, "/api/games/from-bgg", {"bgg_id": 230802})
    pandemic = post(c, "/api/games", {"name": "Pandemic", "year": 2008, "notes": "co-op"})
    old = post(c, "/api/games", {"name": "Old Game"})
    c.post(f"/api/games/{old['id']}/archive")
    ann = post(c, "/api/games/players", {"name": "Ann", "colour": "#ff0000"})
    cy = post(c, "/api/games/players", {"name": "Cy"})
    gone = post(c, "/api/games/players", {"name": "Gone"})
    c.patch(f"/api/games/players/{gone['id']}", json={"archived": True})
    mine = me(c)["id"]
    # Tie on rank and score, with a team.
    post(
        c,
        "/api/games/plays",
        {
            "game_id": azul["id"],
            "played_at": T[0],
            "duration_minutes": 50,
            "location": "Home",
            "results": [
                {"player_id": mine, "score": 80, "rank": 1},
                {"player_id": ann["id"], "score": 80, "rank": 1, "team": "red"},
                {"player_id": cy["id"], "score": 40, "rank": 3},
            ],
        },
    )
    # Winner by score only, one player archived.
    post(
        c,
        "/api/games/plays",
        {
            "game_id": azul["id"],
            "played_at": T[1],
            "results": [
                {"player_id": mine, "score": 10},
                {"player_id": gone["id"], "score": 12.5},
            ],
        },
    )
    # Cooperative, lost and won.
    for when, won in ((T[2], False), (T[3], True)):
        post(
            c,
            "/api/games/plays",
            {
                "game_id": pandemic["id"],
                "played_at": when,
                "cooperative": True,
                "notes": "tense",
                "results": [
                    {"player_id": mine, "is_winner": won},
                    {"player_id": ann["id"], "is_winner": won, "score": 3},
                ],
            },
        )
    # An unfinished game with nobody winning, in an archived game.
    post(
        c,
        "/api/games/plays",
        {"game_id": old["id"], "played_at": T[4], "results": [{"player_id": cy["id"]}]},
    )


def snapshot(c: TestClient) -> dict[str, Any]:
    """Everything a user sees of Games, without database ids."""
    games = c.get("/api/games", params={"archived": "include", "limit": 200}).json()["items"]
    players = c.get("/api/games/players", params={"archived": "include"}).json()["items"]
    plays = c.get("/api/games/plays", params={"limit": 200}).json()["items"]
    return {
        "games": sorted(
            (
                g["name"],
                g["bgg_id"],
                g["year"],
                g["image_url"],
                g["min_players"],
                g["max_players"],
                g["playing_time_minutes"],
                g["weight"],
                tuple(g["designers"]),
                tuple(g["categories"]),
                g["source"],
                g["notes"],
                g["archived"],
            )
            for g in games
        ),
        # The "me" player is named after the user, so it is compared by role.
        "players": sorted(
            (("<me>" if p["is_me"] else p["name"]), p["colour"], p["archived"]) for p in players
        ),
        "plays": sorted(
            (
                p["game_name"],
                p["played_at"],
                p["duration_minutes"],
                p["location"],
                p["notes"],
                p["cooperative"],
                tuple(
                    sorted(
                        (
                            "<me>" if r["player_id"] == me(c)["id"] else r["player_name"],
                            r["score"],
                            r["rank"],
                            r["is_winner"],
                            r["team"],
                        )
                        for r in p["results"]
                    )
                ),
            )
            for p in plays
        ),
    }


def export(c: TestClient) -> dict[str, Any]:
    r = c.get("/api/export")
    assert r.status_code == 200
    out: dict[str, Any] = r.json()
    return out


def restore(c: TestClient, doc: dict[str, Any], **fields: str) -> Any:
    return c.post(
        "/api/import/backup",
        data={"source": "backup", **fields},
        files={"file": ("backup.json", json.dumps(doc).encode())},
    )


def games_of(doc: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = doc["games"]
    return out


def test_export_has_a_games_section_with_local_keys(auth_client: TestClient) -> None:
    populate(auth_client)
    doc = export(auth_client)
    assert doc["version"] == 5
    section = games_of(doc)
    assert len(section["games"]) == 3 and len(section["players"]) == 4  # incl. "me"
    assert len(section["plays"]) == 5
    keys = {g["key"] for g in section["games"]} | {p["key"] for p in section["players"]}
    assert len(keys) == 7 and all(isinstance(k, str) for k in keys)
    azul = next(g for g in section["games"] if g["name"] == "Azul")
    assert azul["bgg_id"] == 230802 and azul["source"] == "bgg" and azul["year"] == 2017
    assert next(g for g in section["games"] if g["name"] == "Old Game")["archived"] is True
    assert sum(p["is_me"] for p in section["players"]) == 1
    assert "id" not in json.dumps(section["plays"])  # no database ids leak


def test_export_without_games_has_no_games_section(auth_client: TestClient) -> None:
    assert export(auth_client)["games"] is None


def test_round_trip_into_a_fresh_user_and_again(auth_client: TestClient, bob: TestClient) -> None:
    populate(auth_client)
    before = snapshot(auth_client)
    doc = export(auth_client)

    r = restore(bob, doc)
    assert r.status_code == 200, r.text
    report = r.json()["games"]
    assert report["games_created"] == 3 and report["plays_created"] == 5
    assert report["players_created"] == 3  # "me" maps to bob's own player
    assert report["plays_invalid"] == 0
    assert snapshot(bob) == before
    assert me(bob)["name"] == "bob"

    # Same backup again, into the same user: nothing is duplicated.
    again = restore(bob, doc).json()["games"]
    assert again["games_created"] == again["players_created"] == again["plays_created"] == 0
    assert again["plays_skipped"] == 5
    assert snapshot(bob) == before
    # And over the original owner's own data.
    assert restore(auth_client, doc).json()["games"]["plays_created"] == 0
    assert snapshot(auth_client) == before
    # Users stay separate.
    assert len(bob.get("/api/games/plays").json()["items"]) == 5


def test_restore_through_the_import_job(auth_client: TestClient, bob: TestClient) -> None:
    populate(auth_client)
    doc = export(auth_client)
    r = bob.post(
        "/api/import/commit",
        data={"source": "backup"},
        files={"file": ("b.json", json.dumps(doc).encode())},
    )
    assert r.status_code == 202
    job = wait_for_job(bob, r.json()["id"])
    assert job["state"] == "done" and job["report"]["games"]["plays_created"] == 5
    assert snapshot(bob) == snapshot(auth_client)


def test_preview_counts_and_writes_nothing(auth_client: TestClient, bob: TestClient) -> None:
    populate(auth_client)
    doc = export(auth_client)
    data = json.dumps(doc).encode()

    def preview(c: TestClient) -> dict[str, Any]:
        r = c.post(
            "/api/import/preview", data={"source": "backup"}, files={"file": ("b.json", data)}
        )
        assert r.status_code == 200, r.text
        out: dict[str, Any] = r.json()["games"]
        return out

    fresh = preview(bob)
    assert fresh == {
        "games_to_create": 3,
        "games_existing": 0,
        "groups_to_create": 0,
        "groups_existing": 0,
        "players_to_create": 3,
        "players_existing": 1,
        "plays_to_create": 5,
        "plays_existing": 0,
        "plays_invalid": 0,
    }
    assert bob.get("/api/games/plays").json()["total"] == 0  # nothing written
    same = preview(auth_client)
    assert same["games_to_create"] == same["players_to_create"] == same["plays_to_create"] == 0
    assert same["games_existing"] == 3 and same["plays_existing"] == 5


def test_old_backup_without_games_still_imports(auth_client: TestClient) -> None:
    post(auth_client, "/api/games", {"name": "Keep me"})
    old = {"format": "lumtracker-backup", "version": 1, "exported_at": T[0], "entries": []}
    r = restore(auth_client, old)
    assert r.status_code == 200, r.text
    assert r.json()["games"] is None
    assert auth_client.get("/api/games").json()["total"] == 1  # untouched


def test_matching_by_bgg_id_then_name(auth_client: TestClient) -> None:
    local = post(auth_client, "/api/games", {"name": "CATAN"})
    doc = {
        "format": "lumtracker-backup",
        "version": 2,
        "exported_at": T[0],
        "entries": [],
        "games": {
            "games": [
                {"key": "a", "name": "Catan", "year": 1995},
                {"key": "b", "name": "Catan Expansion", "bgg_id": 99},
            ],
            "players": [],
            "plays": [],
        },
    }
    report = restore(auth_client, doc).json()["games"]
    assert report["games_created"] == 1 and report["games_skipped"] == 1
    names = [g["name"] for g in auth_client.get("/api/games").json()["items"]]
    assert sorted(names) == ["CATAN", "Catan Expansion"]
    assert auth_client.get(f"/api/games/{local['id']}").json()["year"] is None  # skip


def test_conflict_policies(auth_client: TestClient, bob: TestClient) -> None:
    populate(auth_client)
    doc = export(auth_client)
    restore(bob, doc)
    # Local edits in bob's copy.
    azul = next(g for g in bob.get("/api/games").json()["items"] if g["name"] == "Azul")
    bob.patch(f"/api/games/{azul['id']}", json={"notes": "mine", "year": None})
    ann = next(p for p in bob.get("/api/games/players").json()["items"] if p["name"] == "Ann")
    bob.patch(f"/api/games/players/{ann['id']}", json={"colour": None})
    first = next(p for p in bob.get("/api/games/plays").json()["items"] if p["location"] == "Home")
    bob.patch(f"/api/games/plays/{first['id']}", json={"location": None, "notes": "local"})

    def azul_now() -> dict[str, Any]:
        found: dict[str, Any] = next(
            g for g in bob.get("/api/games").json()["items"] if g["name"] == "Azul"
        )
        return found

    def play_now() -> dict[str, Any]:
        out: dict[str, Any] = bob.get(f"/api/games/plays/{first['id']}").json()
        return out

    doc["games"]["games"][0]["notes"] = "from backup"
    skipped = restore(bob, doc, on_conflict="skip").json()["games"]
    assert skipped["games_updated"] == 0 and azul_now()["notes"] == "mine"

    merged = restore(bob, doc, on_conflict="merge-newer-progress").json()["games"]
    assert merged["games_updated"] == 1 and merged["players_updated"] == 1
    assert merged["plays_updated"] == 1 and merged["plays_created"] == 0
    assert azul_now()["notes"] == "mine" and azul_now()["year"] == 2017  # blanks filled only
    assert play_now()["location"] == "Home" and play_now()["notes"] == "local"

    overwritten = restore(bob, doc, on_conflict="overwrite").json()["games"]
    assert overwritten["games_updated"] == 1 and overwritten["plays_updated"] == 1
    assert azul_now()["notes"] == "from backup"
    assert play_now()["notes"] is None
    assert len(bob.get("/api/games/plays").json()["items"]) == 5
    assert me(bob)["archived"] is False


def test_me_player_maps_to_the_importing_user(auth_client: TestClient, bob: TestClient) -> None:
    doc = {
        "format": "lumtracker-backup",
        "version": 2,
        "exported_at": T[0],
        "entries": [],
        "games": {
            "games": [{"key": "g", "name": "Azul"}],
            "players": [
                {"key": "m", "name": "Somebody Else", "is_me": True, "colour": "#111"},
                {"key": "x", "name": "Bob"},  # a second player, named like the importing user
            ],
            "plays": [
                {
                    "game_key": "g",
                    "played_at": T[0],
                    "results": [
                        {"player_key": "m", "is_winner": True},
                        {"player_key": "x", "is_winner": False},
                    ],
                }
            ],
        },
    }
    report = restore(bob, doc)
    assert report.status_code == 200, report.text
    players = bob.get("/api/games/players").json()["items"]
    assert [p["name"] for p in players if p["is_me"]] == ["bob"]
    assert len(players) == 1  # "Bob" is the same player as "bob" (case-insensitive)
    assert report.json()["games"]["plays_invalid"] == 1  # both keys name one player: invalid


def test_corrupt_games_data(auth_client: TestClient) -> None:
    base: dict[str, Any] = {
        "format": "lumtracker-backup",
        "version": 2,
        "exported_at": T[0],
        "entries": [],
        "games": {
            "games": [{"key": "g", "name": "Azul"}],
            "players": [{"key": "p", "name": "Ann"}, {"key": "q", "name": "Cy"}],
            "plays": [],
        },
    }

    def play(**kw: Any) -> dict[str, Any]:
        body: dict[str, Any] = {
            "game_key": "g",
            "played_at": T[0],
            "results": [{"player_key": "p", "is_winner": True}],
        }
        body.update(kw)
        return body

    # Duplicate keys are a corrupt document.
    for section, rows in (
        ("games", [{"key": "g", "name": "A"}, {"key": "g", "name": "B"}]),
        ("players", [{"key": "p", "name": "A"}, {"key": "p", "name": "B"}]),
    ):
        bad = copy.deepcopy(base)
        bad["games"][section] = rows
        r = restore(auth_client, bad)
        assert r.status_code == 422 and "duplicate key" in r.text, r.text
    # Wrong shapes are rejected too.
    bad = copy.deepcopy(base)
    bad["games"]["plays"] = [play(results=[{"player_key": "p", "rank": 0}])]
    assert restore(auth_client, bad).status_code == 422
    bad["games"]["plays"] = [{"played_at": "nope"}]
    assert restore(auth_client, bad).status_code == 422

    # Dangling references, empty or invalid plays are reported and skipped, never a crash.
    bad = copy.deepcopy(base)
    bad["games"]["plays"] = [
        play(game_key="missing"),
        play(results=[{"player_key": "ghost"}]),
        play(results=[]),
        play(results=[{"player_key": "p"}, {"player_key": "p"}]),
        play(cooperative=True, results=[{"player_key": "p", "is_winner": True, "rank": 1}]),
        play(
            cooperative=True,
            results=[
                {"player_key": "p", "is_winner": True},
                {"player_key": "q", "is_winner": False},
            ],
        ),
        play(played_at=T[1]),  # the one valid play
    ]
    r = restore(auth_client, bad)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["games"]["plays_invalid"] == 6 and body["games"]["plays_created"] == 1
    assert sum("was skipped" in w for w in body["warnings"]) == 6
    assert auth_client.get("/api/games/plays").json()["total"] == 1


def test_duplicate_plays_inside_one_backup_are_restored_once(auth_client: TestClient) -> None:
    one = {"game_key": "g", "played_at": T[0], "results": [{"player_key": "p"}]}
    doc = {
        "format": "lumtracker-backup",
        "version": 2,
        "exported_at": T[0],
        "entries": [],
        "games": {
            "games": [{"key": "g", "name": "Azul"}],
            "players": [{"key": "p", "name": "Ann"}],
            "plays": [one, one],
        },
    }
    report = restore(auth_client, doc).json()["games"]
    assert report["plays_created"] == 1 and report["plays_skipped"] == 1


def test_future_version_is_still_refused(auth_client: TestClient) -> None:
    doc = {"format": "lumtracker-backup", "version": 6, "exported_at": T[0], "entries": []}
    assert restore(auth_client, doc).status_code == 422
