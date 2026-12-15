"""End to end: movies and series through search, library, calendar, scheduler and backup.

Uses the real TMDB provider against hand-written fixtures (no network); no schema change is
involved, which is the point of the exercise.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import PASSWORD
from lumtracker.config import Settings
from lumtracker.main import create_app
from lumtracker.models import ReleaseStatus
from lumtracker.scheduler import NewUnitAvailable
from test_provider_tmdb import MATRIX, SEVERANCE, V3_KEY, Api, make


@pytest.fixture
def api() -> Api:
    return Api()


@pytest.fixture
def c(monkeypatch: pytest.MonkeyPatch, api: Api) -> Any:
    monkeypatch.setenv("LUMTRACKER_PROVIDERS__TMDB__API_KEY", V3_KEY)
    for other in (
        "ANILIST",
        "JIKAN",
        "MANGADEX",
        "MANGAUPDATES",
        "OPENLIBRARY",
        "GOOGLEBOOKS",
    ):  # never reach for the real anime, manga or book sources
        monkeypatch.setenv(f"LUMTRACKER_PROVIDERS__{other}__ENABLED", "false")
    monkeypatch.setenv("LUMTRACKER_AGGREGATION__CACHE_IMAGES", "false")  # no image downloads
    with TestClient(create_app(Settings())) as client:
        r = client.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert r.status_code == 201, r.text
        # swap the real network transport for the fixtures
        client.app.state.providers._instances["tmdb"] = make(api)  # type: ignore[attr-defined]
        yield client


def add(c: TestClient, ref: str, media_type: str, **body: Any) -> dict[str, Any]:
    r = c.post(
        "/api/library",
        json={"provider": "tmdb", "external_id": ref, "media_type": media_type, **body},
    )
    assert r.status_code == 201, r.text
    return dict(r.json())


def test_tmdb_is_listed_enabled_for_movie_and_series(c: TestClient) -> None:
    info = next(p for p in c.get("/api/providers").json() if p["name"] == "tmdb")
    assert info["enabled"] and info["media_types"] == ["movie", "series"]
    assert V3_KEY not in c.get("/api/providers").text


def test_search_by_type_uses_the_capability_lookup(c: TestClient) -> None:
    movies = c.get("/api/search", params={"q": "matrix", "type": "movie"}).json()
    assert [r["title"] for r in movies["results"]][0] == "The Matrix"
    assert {r["media_type"] for r in movies["results"]} == {"movie"}
    assert movies["providers"][0]["provider"] == "tmdb"
    series = c.get("/api/search", params={"q": "severance", "type": "series"}).json()
    assert {r["media_type"] for r in series["results"]} == {"series"}
    assert c.get("/api/search", params={"q": "x", "type": "anime"}).json()["providers"] == []
    both = c.get("/api/search", params={"q": "matrix"}).json()
    assert {r["media_type"] for r in both["results"]} == {"movie", "series"}


def test_movie_lifecycle(c: TestClient) -> None:
    entry = add(c, MATRIX, "movie")
    assert entry["status"] == "planning" and entry["progress"] == 0
    assert entry["media"]["unit_count"] == 1 and entry["media"]["format"] == "movie"
    media = c.get(f"/api/media/{entry['media']['id']}").json()
    assert [(u["kind"], u["number"], u["season_number"]) for u in media["units"]] == [
        ("movie", 1.0, 0)
    ]
    ids = {(e["provider"], e["external_id"]) for e in media["external_ids"]}
    assert ids == {("tmdb", MATRIX), ("imdb", "tt0133093")}
    assert {i["kind"] for i in media["images"]} == {"poster", "backdrop"}
    assert entry["media"]["cover_url"].endswith("f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg")

    # searching again now knows it is in the library
    hit = c.get("/api/search", params={"q": "matrix", "type": "movie"}).json()["results"][0]
    assert hit["in_library"] and hit["library_entry_id"] == entry["id"]

    # progress 1 completes the film and marks its only unit
    done = c.patch(f"/api/library/{entry['id']}", json={"progress": 1}).json()
    assert done["status"] == "completed" and done["completed_on"]
    assert done["completed_unit_ids"] == [media["units"][0]["id"]]
    # back to unwatched clears the unit again
    undone = c.patch(f"/api/library/{entry['id']}", json={"progress": 0, "status": "planning"})
    assert undone.json()["completed_unit_ids"] == []
    # marking the unit completes via the units endpoint, too
    r = c.post(
        f"/api/library/{entry['id']}/units", json={"unit_ids": [media["units"][0]["id"]]}
    ).json()
    assert r["entry"]["progress"] == 1 and r["entry"]["status"] == "completed"
    assert c.get("/api/library/stats").json()["minutes_watched"] == 136


def test_completing_a_movie_directly_marks_the_unit(c: TestClient) -> None:
    entry = add(c, MATRIX, "movie", status="completed")
    assert entry["progress"] == 1 and len(entry["completed_unit_ids"]) == 1
    fresh = c.post(
        "/api/library", json={"provider": "tmdb", "external_id": "999001", "media_type": "movie"}
    )
    assert fresh.json()["completed_unit_ids"] == []


def test_series_lifecycle_and_new_episode_detection(c: TestClient, api: Api) -> None:
    entry = add(c, SEVERANCE, "series")
    media_id = entry["media"]["id"]
    media = c.get(f"/api/media/{media_id}").json()
    assert media["release_status"] == ReleaseStatus.RELEASING
    assert entry["media"]["unit_count"] is None  # still running: no total yet
    assert len(media["units"]) == 21
    assert {(e["provider"]) for e in media["external_ids"]} == {"tmdb", "imdb", "tvdb"}
    assert {u["season_number"] for u in media["units"]} == {1, 2, 3}

    season1 = [u["id"] for u in media["units"] if u["season_number"] == 1]
    marked = c.post(f"/api/library/{entry['id']}/units", json={"unit_ids": season1}).json()
    assert marked["entry"]["progress"] == 9 and marked["entry"]["status"] == "current"
    # releasing series: finishing every known episode must not complete the entry
    all_ids = [u["id"] for u in media["units"]]
    full = c.post(f"/api/library/{entry['id']}/units", json={"unit_ids": all_ids}).json()
    assert full["entry"]["progress"] == 21 and full["entry"]["status"] == "current"

    # calendar shows season 1 episodes for a window in 2022
    cal = c.get("/api/calendar", params={"start": "2022-02-18", "end": "2022-02-25"}).json()
    assert {(i["season_number"], i["number"]) for i in cal["items"]} >= {(1, 1), (1, 4)}
    assert all(i["media"]["media_type"] == "series" for i in cal["items"])

    # back catalogue is never "new"; a freshly listed episode is announced exactly once
    since = "2000-01-01T00:00:00Z"
    assert c.get("/api/feed/new", params={"since": since}).json()["groups"] == []
    events: list[NewUnitAvailable] = []

    async def collect(event: NewUnitAvailable) -> None:
        events.append(event)

    c.app.state.events.subscribe(NewUnitAvailable, collect)  # type: ignore[attr-defined]
    api.seasons["season/3"]["episodes"].append(
        {"episode_number": 3, "name": "New One", "air_date": "2027-01-22", "runtime": 50}
    )
    api.docs[f"tv/{SEVERANCE}"]["seasons"][3]["episode_count"] = 3

    async def refresh() -> None:
        factory = c.app.state.session_factory  # type: ignore[attr-defined]
        async with factory() as s:
            await c.app.state.aggregation.refresh(s, media_id, force=True)  # type: ignore[attr-defined]
            await s.commit()

    c.app.state.providers.get("tmdb")._http._cache._data.clear()  # type: ignore[attr-defined]
    c.portal.call(refresh)  # type: ignore[union-attr]
    assert c.post("/api/scheduler/jobs/detect_new_units/run").status_code == 202
    for _ in range(200):
        if events:
            break
        time.sleep(0.02)
    assert [(e.kind.value, e.numbers, e.media_type.value) for e in events] == [
        ("episode", (3.0,), "series")
    ]
    feed = c.get("/api/feed/new", params={"since": since}).json()
    assert [(g["kind"], g["count"]) for g in feed["groups"]] == [("episode", 1)]
    assert feed["groups"][0]["media"]["media_type"] == "series"


def test_movies_never_announce_new_units(c: TestClient) -> None:
    entry = add(c, MATRIX, "movie")
    media_id = entry["media"]["id"]

    async def refresh() -> None:
        factory = c.app.state.session_factory  # type: ignore[attr-defined]
        async with factory() as s:
            await c.app.state.aggregation.refresh(s, media_id, force=True)  # type: ignore[attr-defined]
            await s.commit()

    c.portal.call(refresh)  # type: ignore[union-attr]
    since = datetime(2000, 1, 1, tzinfo=UTC).isoformat()
    assert c.get("/api/feed/new", params={"since": since}).json()["groups"] == []
    cal = c.get("/api/calendar", params={"start": "1999-03-30", "end": "1999-03-30"}).json()
    assert [i["kind"] for i in cal["items"]] == ["movie"]  # but its release date is on the calendar


def test_backup_round_trip_of_movie_and_series(c: TestClient) -> None:
    movie = add(c, MATRIX, "movie", status="completed", score=90)
    series = add(c, SEVERANCE, "series")
    sid = series["media"]["id"]
    units = [u["id"] for u in c.get(f"/api/media/{sid}").json()["units"]][:4]
    c.post(f"/api/library/{series['id']}/units", json={"unit_ids": units})

    backup = c.get("/api/export").json()
    types = {e["media"]["media_type"] for e in backup["entries"]}
    assert types == {"movie", "series"}
    refs = {x["provider"] for e in backup["entries"] for x in e["media"]["external_ids"]}
    assert {"tmdb", "imdb", "tvdb"} <= refs

    # wipe the entries, then restore: both are matched locally by their TMDB ids
    for e in (movie, series):
        assert c.delete(f"/api/library/{e['id']}").status_code == 204
    import json

    r = c.post(
        "/api/import/backup",
        data={"source": "backup"},
        files={"file": ("b.json", json.dumps(backup).encode())},
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2 and r.json()["failed"] == 0
    restored = {e["media"]["media_type"]: e for e in c.get("/api/library").json()["items"]}
    assert restored["movie"]["status"] == "completed" and restored["movie"]["score"] == 90
    assert restored["series"]["progress"] == 4
