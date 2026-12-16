"""Games from the Steam store (issue #92): search, add, duplicates, refresh, switches, backup.

The Steam store is replayed through an httpx.MockTransport: the app's provider registry is
swapped for one whose ``steam`` provider uses the mock (the sandbox has no network). Hand-written
responses; see docs/providers/steam.md.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import PASSWORD
from lumtracker.config import ProviderConfig
from lumtracker.providers import ProviderRegistry
from lumtracker.providers.sources.steam import SteamProvider

PORTAL_2 = {
    "620": {
        "success": True,
        "data": {
            "type": "game",
            "name": "Portal 2",
            "steam_appid": 620,
            "is_free": False,
            "header_image": "https://cdn.akamai.steamstatic.com/steam/apps/620/header.jpg",
            "release_date": {"coming_soon": False, "date": "Apr 18, 2011"},
            "developers": ["Valve"],
            "categories": [{"id": 2, "description": "Single-player"}],
        },
    }
}
DOTA = {
    "570": {
        "success": True,
        "data": {
            "type": "game",
            "name": "Dota 2",
            "is_free": True,
            "release_date": {"coming_soon": False, "date": "Jul 9, 2013"},
        },
    }
}
DLC = {"1234": {"success": True, "data": {"type": "dlc", "name": "An Expansion"}}}
SEARCH = {
    "total": 2,
    "items": [
        {"type": "app", "name": "Portal 2", "id": 620},
        {"type": "app", "name": "Dota 2", "id": 570},
    ],
}


class Store:
    """Answers the two store endpoints from dictionaries; ``status`` forces an HTTP error."""

    def __init__(self) -> None:
        self.search: dict[str, Any] = SEARCH
        self.details: dict[str, Any] = copy.deepcopy({**PORTAL_2, **DOTA, **DLC})
        self.status: int | None = None
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url.path)
        if self.status is not None:
            return httpx.Response(self.status)
        if request.url.path == "/api/storesearch/":
            return httpx.Response(200, json=self.search)
        app_id = request.url.params.get("appids", "")
        return httpx.Response(
            200,
            json={app_id: self.details[app_id]}
            if app_id in self.details
            else {app_id: {"success": False}},
        )


def use_store(client: TestClient, store: Store, *, enabled: bool = True) -> None:
    """Swap the app's provider registry for one whose Steam source talks to ``store``."""
    transport = httpx.MockTransport(store)
    client.app.state.providers = ProviderRegistry(  # type: ignore[attr-defined]
        {"steam": ProviderConfig(enabled=enabled)},
        classes={"steam": SteamProvider},
        factory=lambda cls, options: SteamProvider({"retries": 0}, transport=transport),
    )


@pytest.fixture
def store() -> Store:
    return Store()


@pytest.fixture
def steam(auth_client: TestClient, store: Store) -> Iterator[TestClient]:
    use_store(auth_client, store)
    yield auth_client


def add(c: TestClient, app_id: int) -> Any:
    return c.post("/api/games/from-steam", json={"app_id": app_id})


# --- search and add ---------------------------------------------------------------------


def test_search_lists_apps_and_flags_those_already_added(steam: TestClient, store: Store) -> None:
    items = steam.get("/api/games/search-steam?q=portal").json()["items"]
    assert [(i["app_id"], i["already_added"], i["game_id"]) for i in items] == [
        (620, False, None),
        (570, False, None),
    ]
    game = add(steam, 620).json()
    items = steam.get("/api/games/search-steam?q=portal").json()["items"]
    assert [(i["app_id"], i["already_added"], i["game_id"]) for i in items] == [
        (620, True, game["id"]),
        (570, False, None),
    ]
    assert store.requests[0] == "/api/storesearch/"


def test_add_stores_a_video_game_with_its_store_data(steam: TestClient) -> None:
    r = add(steam, 620)
    assert r.status_code == 201, r.text
    g = r.json()
    assert g["name"] == "Portal 2"
    assert g["kind"] == "video"  # Steam games are computer games
    assert g["source"] == "steam" and g["steam_app_id"] == 620 and g["bgg_id"] is None
    assert g["year"] == 2011
    assert g["image_url"] == "https://cdn.akamai.steamstatic.com/steam/apps/620/header.jpg"
    assert g["designers"] == ["Valve"] and g["categories"] == ["Single-player"]
    assert g["notes"] is None and g["min_players"] is None and g["max_players"] is None


def test_free_game_without_release_extras_is_added(steam: TestClient) -> None:
    g = add(steam, 570).json()
    assert (g["year"], g["designers"], g["categories"]) == (2013, [], [])


def test_duplicate_is_a_409_with_the_existing_game_and_no_store_call(
    steam: TestClient, store: Store
) -> None:
    first = add(steam, 620).json()
    calls = len(store.requests)
    dup = add(steam, 620)
    assert dup.status_code == 409
    assert dup.json()["error"]["details"] == {"game_id": first["id"]}
    assert len(store.requests) == calls  # the duplicate never reached the store
    assert steam.get("/api/games").json()["total"] == 1


def test_a_dlc_or_other_non_game_is_refused(steam: TestClient) -> None:
    r = add(steam, 1234)
    assert r.status_code == 422 and "dlc" in r.json()["error"]["message"]
    assert steam.get("/api/games").json()["total"] == 0


def test_unknown_app_is_404(steam: TestClient) -> None:
    assert add(steam, 99999999).status_code == 404


def test_add_validates_the_body(steam: TestClient) -> None:
    assert steam.post("/api/games/from-steam", json={"app_id": 0}).status_code == 422
    assert steam.post("/api/games/from-steam", json={}).status_code == 422
    assert steam.get("/api/games/search-steam").status_code == 422


@pytest.mark.parametrize(
    ("status", "code"),
    [(429, 429), (500, 502), (503, 502)],
)
def test_store_errors_map_to_statuses(
    steam: TestClient, store: Store, status: int, code: int
) -> None:
    store.status = status
    assert add(steam, 620).status_code == code
    assert steam.get("/api/games/search-steam?q=portal").status_code == code


# --- switches ---------------------------------------------------------------------------


def test_switched_off_for_this_user_is_a_503_and_nothing_is_called(
    steam: TestClient, store: Store
) -> None:
    assert steam.put("/api/sources/steam", json={"enabled": False}).status_code == 200
    calls = len(store.requests)
    r = steam.get("/api/games/search-steam?q=portal")
    assert r.status_code == 503 and "Settings > Sources" in r.json()["error"]["message"]
    assert add(steam, 620).status_code == 503
    assert len(store.requests) == calls
    assert steam.put("/api/sources/steam", json={"enabled": True}).status_code == 200
    assert steam.get("/api/games/search-steam?q=portal").status_code == 200


def test_switched_off_by_the_server_is_a_503_with_the_reason(
    auth_client: TestClient, store: Store
) -> None:
    use_store(auth_client, store, enabled=False)
    r = auth_client.get("/api/games/search-steam?q=portal")
    assert r.status_code == 503
    assert "Adding games manually still works" in r.json()["error"]["message"]
    assert add(auth_client, 620).status_code == 503
    # Manual games keep working.
    assert auth_client.post("/api/games", json={"name": "Hand made"}).status_code == 201


def test_steam_is_on_for_users_by_default_and_listed_in_sources(steam: TestClient) -> None:
    (entry,) = [s for s in steam.get("/api/sources").json() if s["name"] == "steam"]
    assert entry["effective_enabled"] is True and entry["media_types"] == []


def test_source_test_probes_the_store(steam: TestClient, store: Store) -> None:
    r = steam.post("/api/sources/steam/test")
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True and r.json()["media_type"] is None
    assert store.requests[-1] == "/api/storesearch/"


# --- refresh and kind ---------------------------------------------------------------------


def test_refresh_updates_store_fields_and_keeps_kind_notes_and_plays(
    steam: TestClient, store: Store
) -> None:
    g = add(steam, 620).json()
    steam.patch(f"/api/games/{g['id']}", json={"kind": "other", "notes": "co-op fun"})
    store.details["620"]["data"]["name"] = "Portal 2 (renamed)"
    store.details["620"]["data"]["developers"] = ["Valve", "Other Studio"]

    r = steam.post(f"/api/games/{g['id']}/refresh-steam")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["name"] == "Portal 2 (renamed)"
    assert out["designers"] == ["Valve", "Other Studio"]
    assert out["kind"] == "other" and out["notes"] == "co-op fun"
    assert out["steam_app_id"] == 620


def test_refresh_refuses_games_that_are_not_from_steam(steam: TestClient) -> None:
    manual = steam.post("/api/games", json={"name": "Hand made"}).json()
    assert steam.post(f"/api/games/{manual['id']}/refresh-steam").status_code == 422
    bgg_like = steam.post("/api/games", json={"name": "Other"}).json()
    assert steam.post(f"/api/games/{bgg_like['id']}/refresh-steam").status_code == 422


def test_refresh_reports_store_errors(steam: TestClient, store: Store) -> None:
    g = add(steam, 620).json()
    store.status = 429
    assert steam.post(f"/api/games/{g['id']}/refresh-steam").status_code == 429


def test_kind_stays_editable_after_adding(steam: TestClient) -> None:
    g = add(steam, 620).json()
    assert steam.patch(f"/api/games/{g['id']}", json={"kind": "web"}).json()["kind"] == "web"


def test_steam_app_id_is_not_settable_by_hand(steam: TestClient) -> None:
    g = steam.post("/api/games", json={"name": "Hand made"}).json()
    assert steam.patch(f"/api/games/{g['id']}", json={"steam_app_id": 620}).status_code == 422
    assert steam.post("/api/games", json={"name": "X", "steam_app_id": 620}).status_code == 422


def test_same_app_for_another_user_is_allowed(
    steam: TestClient, store: Store, bob: TestClient
) -> None:
    use_store(bob, store)
    assert add(steam, 620).status_code == 201
    assert add(bob, 620).status_code == 201


def test_steam_games_are_listed_with_their_source(steam: TestClient) -> None:
    add(steam, 620)
    items = steam.get("/api/games", params={"kind": "video"}).json()["items"]
    assert [(i["name"], i["source"]) for i in items] == [("Portal 2", "steam")]


@pytest.fixture
def bob(auth_client: TestClient, store: Store) -> Iterator[TestClient]:
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as b:
        # Entering the app again rebuilds its provider registry: keep the mocked store.
        use_store(b, store)
        assert b.post("/api/auth/login", json={"username": "bob", "password": PASSWORD}).is_success
        yield b


# --- backup round trip ------------------------------------------------------------------


def test_backup_keeps_the_steam_id_and_restores_without_duplicates(
    steam: TestClient, bob: TestClient
) -> None:
    add(steam, 620)
    doc = steam.get("/api/export").json()
    games = doc["games"]["games"]
    assert doc["version"] == 5
    assert [(g["name"], g["steam_app_id"], g["source"], g["kind"]) for g in games] == [
        ("Portal 2", 620, "steam", "video")
    ]

    body = json.dumps(doc).encode()
    first = bob.post(
        "/api/import/backup", data={"source": "backup"}, files={"file": ("b.json", body)}
    )
    assert first.status_code == 200, first.text
    assert first.json()["games"]["games_created"] == 1
    assert bob.get("/api/games").json()["items"][0]["steam_app_id"] == 620

    again = bob.post(
        "/api/import/backup", data={"source": "backup"}, files={"file": ("b.json", body)}
    ).json()["games"]
    assert again["games_created"] == 0  # matched by the Steam id, not duplicated
    assert bob.get("/api/games").json()["total"] == 1


def test_a_backup_without_steam_ids_still_restores(steam: TestClient, bob: TestClient) -> None:
    doc = steam.get("/api/export").json()
    doc["version"] = 4
    doc["games"] = {"games": [{"key": "g1", "name": "Old", "bgg_id": None, "kind": "board"}]}
    body = json.dumps(doc).encode()
    r = bob.post("/api/import/backup", data={"source": "backup"}, files={"file": ("b.json", body)})
    assert r.status_code == 200, r.text
    (game,) = bob.get("/api/games").json()["items"]
    assert game["name"] == "Old" and game["steam_app_id"] is None
