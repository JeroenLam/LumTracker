"""Games REST API (issue #80): CRUD, rules, isolation, merge, BGG with a fake client."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.games.bgg import GameDetails, GameSearchResult
from lumtracker.games.router import bgg_client
from lumtracker.providers import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)

PASSWORD = "correct horse battery staple"
T1 = "2026-12-01T20:00:00Z"
T2 = "2026-12-02T20:00:00Z"
T3 = "2026-12-03T20:00:00Z"


class FakeBgg:
    def __init__(self) -> None:
        self.error: ProviderError | None = None
        self.calls: list[str] = []

    async def search(self, query: str, **_: Any) -> list[GameSearchResult]:
        self.calls.append(f"search:{query}")
        if self.error:
            raise self.error
        return [
            GameSearchResult(bgg_id=230802, name="Azul", year=2017),
            GameSearchResult(bgg_id=2, name="Azul: Stained Glass", year=2018),
        ]

    async def get(self, bgg_id: int) -> GameDetails:
        self.calls.append(f"get:{bgg_id}")
        if self.error:
            raise self.error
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
def fake(auth_client: TestClient) -> FakeBgg:
    f = FakeBgg()
    auth_client.app.dependency_overrides[bgg_client] = lambda: f  # type: ignore[attr-defined]
    return f


@pytest.fixture
def bob(auth_client: TestClient) -> Iterator[TestClient]:
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as b:
        assert b.post("/api/auth/login", json={"username": "bob", "password": PASSWORD}).is_success
        yield b


def game(c: TestClient, name: str = "Azul", **kw: Any) -> dict[str, Any]:
    r = c.post("/api/games", json={"name": name, **kw})
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def player(c: TestClient, name: str) -> dict[str, Any]:
    r = c.post("/api/games/players", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def me(c: TestClient) -> dict[str, Any]:
    found: dict[str, Any] = next(
        p for p in c.get("/api/games/players").json()["items"] if p["is_me"]
    )
    return found


def play(c: TestClient, game_id: int, results: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    r = c.post(
        "/api/games/plays",
        json={"game_id": game_id, "played_at": kw.pop("played_at", T1), "results": results, **kw},
    )
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


# --- games ---------------------------------------------------------------------------------


def test_game_crud(auth_client: TestClient) -> None:
    g = game(auth_client, "Azul", year=2017, designers=["Kiesling"], min_players=2, max_players=4)
    assert g["source"] == "manual" and g["play_count"] == 0 and g["last_played_at"] is None
    assert auth_client.get(f"/api/games/{g['id']}").json()["name"] == "Azul"
    r = auth_client.patch(f"/api/games/{g['id']}", json={"name": " Azul 2 ", "year": None})
    assert r.json()["name"] == "Azul 2" and r.json()["year"] is None
    assert r.json()["designers"] == ["Kiesling"]
    assert auth_client.delete(f"/api/games/{g['id']}").status_code == 204
    assert auth_client.get(f"/api/games/{g['id']}").status_code == 404


def test_game_validation(auth_client: TestClient) -> None:
    for body in (
        {"name": "  "},
        {"name": "x", "min_players": 5, "max_players": 2},
        {"name": "x", "weight": 9},
        {"name": "x", "unknown": 1},
    ):
        assert auth_client.post("/api/games", json=body).status_code == 422, body
    g = game(auth_client, min_players=2, max_players=4)
    assert auth_client.patch(f"/api/games/{g['id']}", json={"min_players": 6}).status_code == 422
    assert auth_client.patch(f"/api/games/{g['id']}", json={"name": None}).status_code == 422
    assert auth_client.get(f"/api/games/{g['id']}").json()["min_players"] == 2


def test_archive_unarchive_and_filters(auth_client: TestClient) -> None:
    a, b = game(auth_client, "Azul"), game(auth_client, "Brass")
    r = auth_client.post(f"/api/games/{b['id']}/archive")
    assert r.json()["archived"] is True

    def names(q: str) -> list[str]:
        return [g["name"] for g in auth_client.get(f"/api/games?{q}").json()["items"]]

    assert names("") == ["Azul"]
    assert names("archived=include") == ["Azul", "Brass"]
    assert names("archived=only") == ["Brass"]
    assert auth_client.post(f"/api/games/{b['id']}/unarchive").json()["archived"] is False
    assert names("q=BRA") == ["Brass"]
    assert names("q=%25") == []  # wildcards are literal
    assert a["id"]


def test_delete_game_with_plays_is_refused(auth_client: TestClient) -> None:
    g = game(auth_client)
    p = play(auth_client, g["id"], [{"player_id": me(auth_client)["id"], "score": 3}])
    r = auth_client.delete(f"/api/games/{g['id']}")
    assert r.status_code == 409 and "archive" in r.json()["error"]["message"]
    assert auth_client.delete(f"/api/games/plays/{p['id']}").status_code == 204
    assert auth_client.delete(f"/api/games/{g['id']}").status_code == 204


def test_list_stats_sorting_and_pagination(auth_client: TestClient) -> None:
    azul, brass, cat = (
        game(auth_client, "Azul", year=2017),
        game(auth_client, "brass", year=2007),
        game(auth_client, "Cat", year=None),
    )
    m = me(auth_client)["id"]
    ann = player(auth_client, "Ann")["id"]
    play(
        auth_client,
        brass["id"],
        [{"player_id": m, "score": 5}, {"player_id": ann, "score": 3}],
        played_at=T1,
    )
    play(
        auth_client,
        brass["id"],
        [{"player_id": m, "score": 1}, {"player_id": ann, "score": 3}],
        played_at=T3,
    )
    play(auth_client, azul["id"], [{"player_id": ann, "rank": 1}], played_at=T2)

    def items(q: str) -> list[dict[str, Any]]:
        return auth_client.get(f"/api/games?{q}").json()["items"]  # type: ignore[no-any-return]

    assert [g["name"] for g in items("sort=name")] == ["Azul", "brass", "Cat"]
    assert [g["name"] for g in items("sort=plays")] == ["brass", "Azul", "Cat"]
    assert [g["name"] for g in items("sort=last_played")] == ["brass", "Azul", "Cat"]
    assert [g["name"] for g in items("sort=year")] == ["Azul", "brass", "Cat"]
    b = items("sort=plays")[0]
    assert (b["play_count"], b["my_play_count"], b["my_wins"]) == (2, 2, 1)
    assert b["last_played_at"].startswith("2026-12-03")
    a = next(g for g in items("") if g["name"] == "Azul")
    assert (a["play_count"], a["my_play_count"], a["my_wins"]) == (1, 0, 0)
    page = auth_client.get("/api/games?limit=2&offset=2").json()
    assert page["total"] == 3 and [g["name"] for g in page["items"]] == ["Cat"]
    assert cat["id"]
    assert auth_client.get("/api/games?sort=bogus").status_code == 422
    assert auth_client.get("/api/games?limit=0").status_code == 422


# --- BGG ---------------------------------------------------------------------------------


def test_add_from_bgg_and_duplicate(auth_client: TestClient, fake: FakeBgg) -> None:
    r = auth_client.post("/api/games/from-bgg", json={"bgg_id": 230802})
    assert r.status_code == 201, r.text
    g = r.json()
    assert (g["source"], g["bgg_id"], g["playing_time_minutes"], g["designers"]) == (
        "bgg",
        230802,
        45,
        ["Michael Kiesling"],
    )
    dup = auth_client.post("/api/games/from-bgg", json={"bgg_id": 230802})
    assert dup.status_code == 409
    assert dup.json()["error"]["details"] == {"game_id": g["id"]}
    assert fake.calls == ["get:230802"]  # the duplicate did not hit BGG


def test_bgg_isolation_between_users(
    auth_client: TestClient, bob: TestClient, fake: FakeBgg
) -> None:
    assert auth_client.post("/api/games/from-bgg", json={"bgg_id": 230802}).status_code == 201
    assert bob.post("/api/games/from-bgg", json={"bgg_id": 230802}).status_code == 201


def test_search_bgg_flags_added(auth_client: TestClient, fake: FakeBgg) -> None:
    g = auth_client.post("/api/games/from-bgg", json={"bgg_id": 230802}).json()
    items = auth_client.get("/api/games/search-bgg?q=azul").json()["items"]
    assert [(i["bgg_id"], i["already_added"], i["game_id"]) for i in items] == [
        (230802, True, g["id"]),
        (2, False, None),
    ]
    assert auth_client.get("/api/games/search-bgg").status_code == 422


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (NotFound("x", provider="bgg"), 404),
        (ProviderConfigError("no token; add games manually", provider="bgg"), 503),
        (RateLimited("slow", provider="bgg"), 429),
        (ProviderUnavailable("down", provider="bgg"), 502),
        (ProviderError("bad xml", provider="bgg"), 502),
    ],
)
def test_bgg_error_mapping(
    auth_client: TestClient, fake: FakeBgg, error: ProviderError, status: int
) -> None:
    fake.error = error
    assert auth_client.post("/api/games/from-bgg", json={"bgg_id": 5}).status_code == status
    assert auth_client.get("/api/games/search-bgg?q=a").status_code == status
    assert auth_client.get("/api/games").json()["total"] == 0


def test_unconfigured_bgg_says_manual_add_works(auth_client: TestClient) -> None:
    r = auth_client.post("/api/games/from-bgg", json={"bgg_id": 5})
    assert r.status_code == 503
    assert "manually" in r.json()["error"]["message"]


def test_refresh_bgg(auth_client: TestClient, fake: FakeBgg) -> None:
    g = auth_client.post("/api/games/from-bgg", json={"bgg_id": 7}).json()
    auth_client.patch(f"/api/games/{g['id']}", json={"name": "Old", "notes": "mine"})
    r = auth_client.post(f"/api/games/{g['id']}/refresh-bgg")
    assert r.json()["name"] == "Azul" and r.json()["notes"] == "mine"
    manual = game(auth_client, "Hand")
    assert auth_client.post(f"/api/games/{manual['id']}/refresh-bgg").status_code == 422


# --- players -----------------------------------------------------------------------------


def test_players_list_has_lazy_me_first(auth_client: TestClient) -> None:
    player(auth_client, "Zed")
    player(auth_client, "ann")
    items = auth_client.get("/api/games/players").json()["items"]
    assert [(p["name"], p["is_me"]) for p in items] == [
        ("admin", True),
        ("ann", False),
        ("Zed", False),
    ]
    assert len(auth_client.get("/api/games/players").json()["items"]) == 3  # me created once


def test_player_rename_colour_archive(auth_client: TestClient) -> None:
    ann, bo = player(auth_client, "Ann"), player(auth_client, "Bo")
    url = f"/api/games/players/{ann['id']}"
    assert auth_client.post("/api/games/players", json={"name": "ANN"}).status_code == 409
    assert auth_client.patch(url, json={"name": "bo"}).status_code == 409
    assert (
        auth_client.patch(url, json={"name": "ANN"}).json()["name"] == "ANN"
    )  # own name, new case
    assert auth_client.patch(url, json={"colour": "#f00"}).json()["colour"] == "#f00"
    assert auth_client.patch(url, json={"colour": None}).json()["colour"] is None
    assert auth_client.patch(url, json={"archived": True}).json()["archived"] is True
    names = [p["name"] for p in auth_client.get("/api/games/players").json()["items"]]
    assert "ANN" not in names and bo["name"] in names
    inc = auth_client.get("/api/games/players?archived=include").json()["items"]
    assert "ANN" in [p["name"] for p in inc]
    assert auth_client.patch(url, json={"name": " "}).status_code == 422
    assert (
        auth_client.patch(
            f"/api/games/players/{me(auth_client)['id']}", json={"archived": True}
        ).status_code
        == 409
    )


def test_delete_player_rules(auth_client: TestClient) -> None:
    g = game(auth_client)
    ann, idle = player(auth_client, "Ann"), player(auth_client, "Idle")
    play(auth_client, g["id"], [{"player_id": ann["id"], "score": 1}])
    assert auth_client.delete(f"/api/games/players/{ann['id']}").status_code == 409
    assert auth_client.delete(f"/api/games/players/{me(auth_client)['id']}").status_code == 409
    assert auth_client.delete(f"/api/games/players/{idle['id']}").status_code == 204
    assert auth_client.delete(f"/api/games/players/{idle['id']}").status_code == 404
    assert (
        next(
            p for p in auth_client.get("/api/games/players").json()["items"] if p["id"] == ann["id"]
        )["play_count"]
        == 1
    )


def test_merge_players(auth_client: TestClient) -> None:
    g = game(auth_client)
    m = me(auth_client)["id"]
    ann, anna = player(auth_client, "Ann"), player(auth_client, "Anna")
    only_src = play(
        auth_client, g["id"], [{"player_id": anna["id"], "score": 4}, {"player_id": m, "score": 9}]
    )
    both = play(
        auth_client,
        g["id"],
        [
            {"player_id": ann["id"], "rank": 2, "team": "red"},
            {"player_id": anna["id"], "rank": 1, "score": 7, "is_winner": True},
        ],
    )
    r = auth_client.post(f"/api/games/players/{anna['id']}/merge", json={"into_id": ann["id"]})
    assert r.status_code == 200, r.text
    assert (r.json()["moved_results"], r.json()["combined_results"]) == (1, 1)
    assert r.json()["player"]["play_count"] == 2
    p = auth_client.get(f"/api/games/plays/{both['id']}").json()
    assert len(p["results"]) == 1
    res = p["results"][0]
    assert (res["player_name"], res["rank"], res["score"], res["is_winner"], res["team"]) == (
        "Ann",
        1,
        7,
        True,
        "red",
    )
    p = auth_client.get(f"/api/games/plays/{only_src['id']}").json()
    assert {x["player_name"] for x in p["results"]} == {"Ann", "admin"}
    assert [x["id"] for x in auth_client.get("/api/games/players").json()["items"]] == [
        m,
        ann["id"],
    ]


def test_merge_rules(auth_client: TestClient) -> None:
    ann = player(auth_client, "Ann")
    m = me(auth_client)["id"]
    url = f"/api/games/players/{ann['id']}/merge"
    assert auth_client.post(url, json={"into_id": ann["id"]}).status_code == 422
    assert auth_client.post(url, json={"into_id": 9999}).status_code == 404
    assert (
        auth_client.post(f"/api/games/players/{m}/merge", json={"into_id": ann["id"]}).status_code
        == 409
    )
    assert auth_client.post(url, json={"into_id": m}).status_code == 200  # into "me" is allowed


# --- plays -------------------------------------------------------------------------------


def test_play_crud_and_winner_rules(auth_client: TestClient) -> None:
    g = game(auth_client)
    m = me(auth_client)["id"]
    ann = player(auth_client, "Ann")["id"]
    p = play(
        auth_client,
        g["id"],
        [{"player_id": m, "score": 10}, {"player_id": ann, "score": 12}],
        location="Home",
        duration_minutes=45,
    )
    assert p["game_name"] == "Azul" and [w["player_name"] for w in p["winners"]] == ["Ann"]
    # results are ordered by rank: the score-only play derived Ann 1, me 2
    assert [(r["player_name"], r["is_winner"], r["rank"]) for r in p["results"]] == [
        ("Ann", True, 1),
        ("admin", False, 2),
    ]
    # explicit beats score
    p2 = play(
        auth_client,
        g["id"],
        [{"player_id": m, "score": 10, "is_winner": True}, {"player_id": ann, "score": 12}],
    )
    assert [w["player_id"] for w in p2["winners"]] == [m]
    # rank beats score; tie shares
    p3 = play(
        auth_client,
        g["id"],
        [{"player_id": m, "rank": 1, "score": 1}, {"player_id": ann, "rank": 1, "score": 9}],
    )
    assert len(p3["winners"]) == 2
    # nobody
    assert play(auth_client, g["id"], [{"player_id": m}])["winners"] == []
    # cooperative
    co = play(
        auth_client,
        g["id"],
        [{"player_id": m, "is_winner": True}, {"player_id": ann}],
        cooperative=True,
    )
    assert len(co["winners"]) == 2
    assert auth_client.get(f"/api/games/plays/{p['id']}").json()["location"] == "Home"
    assert auth_client.delete(f"/api/games/plays/{p['id']}").status_code == 204
    assert auth_client.get(f"/api/games/plays/{p['id']}").status_code == 404
    assert auth_client.delete(f"/api/games/plays/{p['id']}").status_code == 404


def test_play_validation(auth_client: TestClient) -> None:
    g = game(auth_client)
    m = me(auth_client)["id"]
    ann = player(auth_client, "Ann")["id"]

    def post(results: list[dict[str, Any]], **kw: Any) -> Any:
        return auth_client.post(
            "/api/games/plays", json={"game_id": g["id"], "played_at": T1, "results": results, **kw}
        )

    assert post([]).status_code == 422
    assert post([{"player_id": m}, {"player_id": m}]).status_code == 422
    assert post([{"player_id": m, "rank": 0}]).status_code == 422
    assert post([{"player_id": m}], cooperative=True).status_code == 422  # outcome required
    assert (
        post(
            [{"player_id": m, "is_winner": True}, {"player_id": ann, "is_winner": False}],
            cooperative=True,
        ).status_code
        == 422
    )
    assert (
        post([{"player_id": m, "is_winner": True, "rank": 1}], cooperative=True).status_code == 422
    )
    assert post([{"player_id": 9999}]).status_code == 422
    assert (
        auth_client.post(
            "/api/games/plays",
            json={"game_id": 9999, "played_at": T1, "results": [{"player_id": m}]},
        ).status_code
        == 422
    )
    assert (
        auth_client.post(
            "/api/games/plays", json={"game_id": g["id"], "results": [{"player_id": m}]}
        ).status_code
        == 422
    )
    r = post([{"player_id": m}, {"player_id": m}])
    assert (
        "twice" in r.json()["error"]["details"][0]["msg"]
        if "details" in r.json()["error"]
        else "twice" in r.json()["error"]["message"]
    )
    assert auth_client.get("/api/games/plays").json()["total"] == 0


def test_play_patch(auth_client: TestClient) -> None:
    g, g2 = game(auth_client), game(auth_client, "Brass")
    m = me(auth_client)["id"]
    ann = player(auth_client, "Ann")["id"]
    p = play(
        auth_client,
        g["id"],
        [{"player_id": m, "score": 1}, {"player_id": ann, "score": 2}],
        location="Home",
    )
    url = f"/api/games/plays/{p['id']}"
    r = auth_client.patch(url, json={"location": None, "notes": "n", "game_id": g2["id"]})
    assert (
        r.json()["location"] is None
        and r.json()["game_name"] == "Brass"
        and len(r.json()["results"]) == 2
    )
    r = auth_client.patch(
        url, json={"results": [{"player_id": m, "score": 9}, {"player_id": ann, "score": 2}]}
    )
    assert [w["player_id"] for w in r.json()["winners"]] == [m] and r.json()["results"][0][
        "score"
    ] == 9
    # same players again (replace must not collide on the unique constraint)
    assert (
        auth_client.patch(url, json={"results": [{"player_id": ann, "rank": 1}]}).json()["winners"][
            0
        ]["player_id"]
        == ann
    )
    # to cooperative without new results: stored winner is the only stated outcome
    assert auth_client.patch(url, json={"cooperative": True}).status_code == 422  # rank not allowed
    assert (
        auth_client.patch(
            url, json={"cooperative": True, "results": [{"player_id": ann, "is_winner": False}]}
        ).json()["winners"]
        == []
    )
    assert auth_client.patch(url, json={"results": []}).status_code == 422
    assert auth_client.patch(url, json={"game_id": 9999}).status_code == 422
    assert auth_client.patch(url, json={"played_at": None}).status_code == 422
    assert auth_client.patch("/api/games/plays/9999", json={"notes": "x"}).status_code == 404


def test_play_listing_filters_and_order(auth_client: TestClient) -> None:
    g, g2 = game(auth_client), game(auth_client, "Brass")
    m = me(auth_client)["id"]
    ann = player(auth_client, "Ann")["id"]
    a = play(auth_client, g["id"], [{"player_id": m}], played_at=T1)
    b = play(auth_client, g2["id"], [{"player_id": ann}], played_at=T3)
    c = play(auth_client, g["id"], [{"player_id": m}, {"player_id": ann}], played_at=T2)

    def ids(q: str) -> list[int]:
        return [p["id"] for p in auth_client.get(f"/api/games/plays?{q}").json()["items"]]

    assert ids("") == [b["id"], c["id"], a["id"]]
    assert ids(f"game_id={g['id']}") == [c["id"], a["id"]]
    assert ids(f"player_id={ann}") == [b["id"], c["id"]]
    assert ids("from=2026-12-02T00:00:00Z&to=2026-12-02T23:00:00Z") == [c["id"]]
    page = auth_client.get("/api/games/plays?limit=1&offset=1").json()
    assert page["total"] == 3 and [p["id"] for p in page["items"]] == [c["id"]]
    per_game = auth_client.get(f"/api/games/{g['id']}/plays").json()
    assert [p["id"] for p in per_game["items"]] == [c["id"], a["id"]] and per_game["total"] == 2
    assert auth_client.get("/api/games/9999/plays").status_code == 404


# --- isolation ---------------------------------------------------------------------------


def test_users_cannot_see_or_touch_each_others_data(
    auth_client: TestClient, bob: TestClient
) -> None:
    g = game(auth_client)
    m = me(auth_client)["id"]
    ann = player(auth_client, "Ann")["id"]
    p = play(auth_client, g["id"], [{"player_id": m, "score": 1}])
    bm = me(bob)["id"]
    assert bm != m and me(bob)["name"] == "bob"
    assert bob.get("/api/games").json()["items"] == []
    assert bob.get("/api/games/plays").json()["items"] == []
    assert [x["name"] for x in bob.get("/api/games/players").json()["items"]] == ["bob"]
    gid, pid = g["id"], p["id"]
    for method, url, body in [
        ("get", f"/api/games/{gid}", None),
        ("patch", f"/api/games/{gid}", {"name": "x"}),
        ("post", f"/api/games/{gid}/archive", None),
        ("post", f"/api/games/{gid}/unarchive", None),
        ("delete", f"/api/games/{gid}", None),
        ("get", f"/api/games/{gid}/plays", None),
        ("get", f"/api/games/plays/{pid}", None),
        ("patch", f"/api/games/plays/{pid}", {"notes": "x"}),
        ("delete", f"/api/games/plays/{pid}", None),
        ("patch", f"/api/games/players/{ann}", {"name": "x"}),
        ("delete", f"/api/games/players/{ann}", None),
        ("post", f"/api/games/players/{ann}/merge", {"into_id": bm}),
        ("post", f"/api/games/players/{bm}/merge", {"into_id": ann}),
    ]:
        r = getattr(bob, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (method, url, r.status_code)
    # Bob cannot log plays with Alice's game or players, nor mix them.
    bg = game(bob, "Mine")
    assert (
        bob.post(
            "/api/games/plays",
            json={"game_id": gid, "played_at": T1, "results": [{"player_id": bm}]},
        ).status_code
        == 422
    )
    assert (
        bob.post(
            "/api/games/plays",
            json={"game_id": bg["id"], "played_at": T1, "results": [{"player_id": m}]},
        ).status_code
        == 422
    )
    assert bob.post(f"/api/games/plays/{pid}", json={}).status_code in (404, 405)
    # Bob's same-named player does not collide with Alice's.
    assert bob.post("/api/games/players", json={"name": "Ann"}).status_code == 201
    # Alice's data is intact.
    assert auth_client.get(f"/api/games/plays/{pid}").json()["results"][0]["score"] == 1


def test_requires_login(client: TestClient) -> None:
    for url in (
        "/api/games",
        "/api/games/players",
        "/api/games/plays",
        "/api/games/search-bgg?q=a",
    ):
        assert client.get(url).status_code == 401
