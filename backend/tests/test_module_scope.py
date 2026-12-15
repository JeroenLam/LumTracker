"""The ``module`` query parameter: every per-media-type read API narrows to a module's types.

The shared dependency lives in ``lumtracker.modules.scope``; search and discover are covered in
``test_search.py`` / ``test_discovery.py`` (they need scripted providers).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.models import Media, MediaFormat, MediaType, MediaUnit, UnitKind
from lumtracker.modules import narrow, scope_of
from lumtracker.modules.registry import ModuleId

NOW = datetime.now(UTC)
WATCH = {"Anime Cur", "Movie Done", "Series Plan"}
READ = {"Manga Cur", "Manga Plan"}
SINCE = (NOW - timedelta(days=1)).isoformat()
WINDOW = {
    "start": (NOW - timedelta(days=1)).date().isoformat(),
    "end": (NOW + timedelta(days=5)).date().isoformat(),
}


def seed(c: TestClient, title: str, media_type: MediaType) -> int:
    """A media item with three units: two out, the third airing in three days."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]
    kind = UnitKind.CHAPTER if media_type is MediaType.MANGA else UnitKind.EPISODE

    async def run() -> int:
        async with factory() as s:
            media = Media(media_type=media_type, format=MediaFormat.TV, title=title)
            media.units = [
                MediaUnit(
                    kind=kind,
                    number=float(n),
                    released_at=NOW + timedelta(days=3) if n == 3 else NOW - timedelta(days=30),
                    announced_at=NOW - timedelta(hours=1),
                    first_seen_at=NOW + timedelta(hours=1),  # after the entries are created
                )
                for n in (1, 2, 3)
            ]
            s.add(media)
            await s.commit()
            return media.id

    return int(c.portal.call(run))  # type: ignore[union-attr]


def add(c: TestClient, title: str, media_type: MediaType, status: str, **body: Any) -> None:
    r = c.post(
        "/api/library",
        json={"media_id": seed(c, title, media_type), "status": status, **body},
    )
    assert r.status_code == 201, r.text


@pytest.fixture
def world(auth_client: TestClient) -> TestClient:
    add(auth_client, "Anime Cur", MediaType.ANIME, "current", progress=1, score=80)
    add(auth_client, "Movie Done", MediaType.MOVIE, "completed")
    add(auth_client, "Series Plan", MediaType.SERIES, "planning")
    add(auth_client, "Manga Cur", MediaType.MANGA, "current", progress=1, score=60)
    add(auth_client, "Manga Plan", MediaType.MANGA, "planning")
    return auth_client


def titles(items: list[dict[str, Any]]) -> set[str]:
    return {i["media"]["title"] for i in items}


# --- the helpers --------------------------------------------------------------------------


def test_scope_helpers() -> None:
    assert scope_of(None) is None
    assert scope_of(ModuleId.WATCH) == (MediaType.ANIME, MediaType.MOVIE, MediaType.SERIES)
    assert scope_of("read") == (MediaType.MANGA, MediaType.BOOK)
    assert scope_of("games") == ()
    assert narrow(None, None) is None
    assert narrow((MediaType.MANGA,), None) == (MediaType.MANGA,)
    assert narrow(None, MediaType.ANIME) == (MediaType.ANIME,)
    assert narrow(scope_of("watch"), MediaType.ANIME) == (MediaType.ANIME,)
    assert narrow(scope_of("watch"), MediaType.MANGA) == ()


# --- library listings ---------------------------------------------------------------------


def test_library_filters_by_module(world: TestClient) -> None:
    def get(**q: str) -> dict[str, Any]:
        r = world.get("/api/library", params=q)
        assert r.status_code == 200, r.text
        return dict(r.json())

    assert get()["total"] == 5  # no module: unchanged
    assert titles(get(module="watch")["items"]) == WATCH
    assert titles(get(module="read")["items"]) == READ
    assert get(module="watch")["total"] == 3


def test_library_module_combines_with_type_status_and_search(world: TestClient) -> None:
    def names(**q: str) -> set[str]:
        return titles(world.get("/api/library", params=q).json()["items"])

    assert names(module="watch", media_type="anime") == {"Anime Cur"}
    assert names(module="watch", status="planning") == {"Series Plan"}
    assert names(module="read", status="planning") == {"Manga Plan"}
    assert names(module="watch", hide_completed="true") == {"Anime Cur", "Series Plan"}
    assert names(module="read", q="cur") == {"Manga Cur"}
    assert names(module="watch", q="manga") == set()


def test_library_type_outside_module_is_empty_not_an_error(world: TestClient) -> None:
    r = world.get("/api/library", params={"module": "watch", "media_type": "manga"})
    assert r.status_code == 200
    assert r.json()["items"] == [] and r.json()["total"] == 0


def test_games_module_is_empty(world: TestClient) -> None:
    for path in ("/api/library", "/api/library/franchises", "/api/groups/library"):
        r = world.get(path, params={"module": "games"})
        assert r.status_code == 200, (path, r.text)
        assert r.json()["items"] == [] and r.json()["total"] == 0, path


def test_unknown_module_is_422_everywhere(world: TestClient) -> None:
    paths = {
        "/api/library": {},
        "/api/library/franchises": {},
        "/api/groups/library": {},
        "/api/library/stats": {},
        "/api/home": {},
        "/api/search": {"q": "x"},
        "/api/discover": {"kind": "trending"},
        "/api/calendar": WINDOW,
        "/api/feed/new": {"since": SINCE},
        "/api/stats": {},
    }
    for path, params in paths.items():
        r = world.get(path, params={**params, "module": "music"})
        assert r.status_code == 422, path
        assert "unknown module" in r.json()["error"]["message"], path


def test_franchise_and_group_listings_filter_by_module(world: TestClient) -> None:
    fr = world.get("/api/library/franchises", params={"module": "read"}).json()
    assert {e["media"]["title"] for g in fr["items"] for e in g["entries"]} == READ
    gl = world.get("/api/groups/library", params={"module": "watch"}).json()
    assert {i["entry"]["media"]["title"] for i in gl["items"]} == WATCH
    out = world.get("/api/groups/library", params={"module": "watch", "media_type": "manga"})
    assert out.json()["items"] == []


# --- library stats ------------------------------------------------------------------------


def lib_stats(c: TestClient, **q: str) -> dict[str, Any]:
    r = c.get("/api/library/stats", params=q)
    assert r.status_code == 200, r.text
    return dict(r.json())


def test_library_stats_follow_the_module(world: TestClient) -> None:
    whole = lib_stats(world)
    assert whole["total"] == 5 and set(whole["by_type"]) == {"anime", "movie", "series", "manga"}

    watch = lib_stats(world, module="watch")
    assert watch["total"] == 3
    assert watch["by_status"]["current"] == 1 and watch["by_status"]["planning"] == 1
    assert watch["by_status"]["completed"] == 1
    assert watch["by_type"] == {"anime": 1, "movie": 1, "series": 1}
    assert watch["units_consumed"].get("manga") is None
    assert watch["mean_score"] == 80

    read = lib_stats(world, module="read")
    assert read["total"] == 2 and read["by_type"] == {"manga": 2}
    assert read["by_status"]["current"] == 1 and read["by_status"]["completed"] == 0
    assert read["mean_score"] == 60
    assert read["minutes_watched"] == 0


def test_library_stats_keep_the_type_and_status_facets_inside_a_module(world: TestClient) -> None:
    # `type` narrows the status counts (and total); `by_type` ignores it, so every chip stays.
    s = lib_stats(world, module="watch", type="anime")
    assert s["total"] == 1 and s["by_status"]["current"] == 1 and s["by_status"]["planning"] == 0
    assert s["by_type"] == {"anime": 1, "movie": 1, "series": 1}
    # `status` narrows `by_type` only; the status tabs keep their counts.
    s = lib_stats(world, module="watch", status="planning")
    assert s["by_type"] == {"series": 1} and s["total"] == 3
    # Both at once, as the library page sends them.
    s = lib_stats(world, module="read", type="manga", status="current")
    assert s["total"] == 2 and s["by_type"] == {"manga": 1}


def test_library_stats_type_outside_module_and_games_are_empty(world: TestClient) -> None:
    out = lib_stats(world, module="watch", type="manga")
    assert out["total"] == 0 and all(n == 0 for n in out["by_status"].values())
    assert set(out["by_type"]) == {"anime", "movie", "series"}  # the chips stay
    games = lib_stats(world, module="games")
    assert games["total"] == 0 and games["by_type"] == {} and games["units_consumed"] == {}
    assert games["mean_score"] is None and games["minutes_watched"] == 0
    assert games["by_status"]["current"] == 0


# --- home ---------------------------------------------------------------------------------


def home(c: TestClient, **q: str) -> dict[str, Any]:
    r = c.get("/api/home", params={"since": SINCE, **q})
    assert r.status_code == 200, r.text
    return dict(r.json())


def test_home_follows_the_module(world: TestClient) -> None:
    whole = home(world)
    assert whole["entry_count"] == 5
    assert {i["entry"]["media"]["title"] for i in whole["continue"]} == {"Anime Cur", "Manga Cur"}

    watch = home(world, module="watch")
    assert watch["entry_count"] == 3
    assert {i["entry"]["media"]["title"] for i in watch["continue"]} == {"Anime Cur"}
    assert {e["media"]["title"] for e in watch["planned"]} == {"Series Plan"}
    assert titles(watch["upcoming"]) == {"Anime Cur", "Movie Done", "Series Plan"}
    assert {g["media"]["title"] for g in watch["new_since"]["groups"]} == WATCH
    assert watch["new_since"]["total_units"] == 9

    read = home(world, module="read")
    assert read["entry_count"] == 2
    assert {i["entry"]["media"]["title"] for i in read["continue"]} == {"Manga Cur"}
    assert {e["media"]["title"] for e in read["planned"]} == {"Manga Plan"}
    assert titles(read["upcoming"]) == READ


def test_home_games_is_empty(world: TestClient) -> None:
    h = home(world, module="games")
    assert h["entry_count"] == 0 and h["continue"] == [] and h["planned"] == []
    assert h["upcoming"] == [] and h["new_since"]["groups"] == []
    assert h["new_since"]["total_units"] == 0 and h["new_since"]["latest"] is None


# --- calendar and feed --------------------------------------------------------------------


def test_calendar_and_new_feed_follow_the_module(world: TestClient) -> None:
    def cal(**q: str) -> set[str]:
        r = world.get("/api/calendar", params={**WINDOW, **q})
        assert r.status_code == 200, r.text
        return titles(r.json()["items"])

    def feed(**q: str) -> dict[str, Any]:
        r = world.get("/api/feed/new", params={"since": SINCE, **q})
        assert r.status_code == 200, r.text
        return dict(r.json())

    assert cal() == WATCH | READ
    assert cal(module="watch") == WATCH
    assert cal(module="read") == READ
    assert cal(module="games") == set()

    assert {g["media"]["title"] for g in feed()["groups"]} == WATCH | READ
    assert {g["media"]["title"] for g in feed(module="read")["groups"]} == READ
    assert feed(module="read")["total_units"] == 6
    assert feed(module="games") == {"groups": [], "total_units": 0, "latest": None}


# --- stats --------------------------------------------------------------------------------


def user_stats(c: TestClient, **q: str) -> dict[str, Any]:
    r = c.get("/api/stats", params=q)
    assert r.status_code == 200, r.text
    return dict(r.json())


def test_stats_follow_the_module_including_categories(world: TestClient) -> None:
    whole = user_stats(world)
    assert [c["media_type"] for c in whole["categories"]] == [t.value for t in MediaType]

    watch = user_stats(world, module="watch")
    assert [c["media_type"] for c in watch["categories"]] == ["anime", "movie", "series"]
    assert watch["totals"]["entries"] == 3 and watch["totals"]["chapters_read"] == 0
    assert watch["totals"]["episodes_watched"] == 1
    assert {c["key"] for c in watch["media_types"]} == {"anime", "movie", "series"}
    assert sum(c["count"] for c in watch["statuses"]) == 3
    assert watch["totals"]["mean_score"] == 80

    read = user_stats(world, module="read")
    assert [c["media_type"] for c in read["categories"]] == ["manga", "book"]
    assert read["totals"]["entries"] == 2 and read["totals"]["chapters_read"] == 1
    assert read["totals"]["episodes_watched"] == 0
    assert [c["key"] for c in read["media_types"]] == ["manga", "book"]


def test_stats_module_with_type_and_games(world: TestClient) -> None:
    both = user_stats(world, module="watch", type="anime")
    assert both["totals"]["entries"] == 1 and both["media_type"] == "anime"
    assert [c["media_type"] for c in both["categories"]] == ["anime", "movie", "series"]

    outside = user_stats(world, module="watch", type="manga")
    assert outside["totals"]["entries"] == 0 and outside["activity"] == []

    games = user_stats(world, module="games")
    assert games["categories"] == [] and games["media_types"] == []
    assert games["totals"]["entries"] == 0 and games["recap"] is None
    assert user_stats(world, module="games", year="2024")["recap"]["completed_titles"] == 0
