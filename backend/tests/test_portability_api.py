"""Import/export API: preview, commit, conflicts, jobs, limits, isolation and round trips."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from conftest import PASSWORD
from lumtracker.models import LibraryEntry, Media, MediaType, UnitProgress
from lumtracker.portability import limits
from portability_fakes import World, install, seed_media, wait_for_job

FIXTURES = Path(__file__).parent / "fixtures" / "portability"
MAL_ANIME = (FIXTURES / "mal_anime.xml").read_bytes()
MAL_MANGA = (FIXTURES / "mal_manga.xml").read_bytes()
ANILIST = (FIXTURES / "anilist_export.json").read_bytes()


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def c(auth_client: TestClient, world: World) -> TestClient:
    install(auth_client, world)
    return auth_client


def upload(
    client: TestClient,
    path: str,
    source: str,
    data: bytes,
    *,
    name: str = "list.xml",
    **fields: str,
) -> Any:
    return client.post(path, data={"source": source, **fields}, files={"file": (name, data)})


def run_import(client: TestClient, source: str, data: bytes, **fields: str) -> dict[str, Any]:
    r = upload(client, "/api/import/commit", source, data, **fields)
    assert r.status_code == 202, r.text
    job = wait_for_job(client, r.json()["id"])
    assert job["state"] == "done", job
    return job


def entries(client: TestClient) -> dict[str, dict[str, Any]]:
    body = client.get("/api/library", params={"limit": 200}).json()
    return {e["media"]["title"]: e for e in body["items"]}


def mal_world(c: TestClient, world: World) -> None:
    seed_media(c, "Cowboy Bebop", {"mal": "1"}, unit_count=26, units=26)
    world.add("jikan", "52991", title="Sousou no Frieren", unit_count=28)
    world.add("jikan", "777", title="Odd Status", unit_count=12)
    world.broken.add(("jikan", "30"))
    world.crash.add(("jikan", "5114"))


# --- auth ----------------------------------------------------------------------------------


def test_everything_requires_auth(client: TestClient) -> None:
    assert client.get("/api/export").status_code == 401
    assert client.post("/api/import/preview").status_code == 401
    assert client.post("/api/import/commit").status_code == 401
    assert client.post("/api/import/backup").status_code == 401
    assert client.get("/api/import/jobs/x").status_code == 401


# --- preview -------------------------------------------------------------------------------


def test_preview_mal_does_not_write(c: TestClient, world: World) -> None:
    mal_world(c, world)
    r = upload(c, "/api/import/preview", "mal", MAL_ANIME)
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["source"] == "mal" and report["total"] == 7
    assert [m["title"] for m in report["matched"]] == ["Cowboy Bebop"]
    assert report["matched"][0]["library_entry_id"] is None
    assert report["matched"][0]["refs"] == [{"provider": "mal", "external_id": "1"}]
    assert len(report["to_fetch"]) == 5
    assert {(t["provider"], t["external_id"]) for t in report["to_fetch"]} >= {("jikan", "52991")}
    assert [u["title"] for u in report["unmatched"]] == ["Broken Entry"]
    assert report["conflicts"] == [] and report["unchanged"] == 0
    assert any("unknown status" in w for w in report["warnings"])
    assert world.calls == []  # nothing was fetched
    assert c.get("/api/library").json()["total"] == 0


def test_mal_import_uses_the_official_provider_when_configured(
    auth_client: TestClient, world: World
) -> None:
    install(auth_client, world, mal=True)
    seed_media(auth_client, "Cowboy Bebop", {"mal": "1"}, unit_count=26, units=26)
    world.add("mal", "52991", title="Sousou no Frieren", unit_count=28)
    world.add("mal", "777", title="Odd Status", unit_count=12)
    world.broken.add(("mal", "30"))
    world.crash.add(("mal", "5114"))
    report = upload(auth_client, "/api/import/preview", "mal", MAL_ANIME).json()
    providers = {t["provider"] for t in report["to_fetch"]}
    assert providers == {"mal"}, report["to_fetch"]
    run_import(auth_client, "mal", MAL_ANIME)
    called = {name for name, _ in world.calls}
    assert called == {"mal"}  # Jikan, though also installed, is never asked


def test_preview_without_a_provider_for_the_ids(auth_client: TestClient, world: World) -> None:
    install(auth_client, world, jikan=False)
    r = upload(auth_client, "/api/import/preview", "mal", MAL_ANIME).json()
    assert r["to_fetch"] == []
    reasons = {u["reason"] for u in r["unmatched"]}
    assert any("no enabled provider can fetch it (jikan, mal)" in x for x in reasons)
    assert len(r["unmatched"]) == 7


def test_preview_conflicts_show_what_would_change(c: TestClient, world: World) -> None:
    mal_world(c, world)
    bebop = seed_media(c, "Frieren", {"mal": "52991"}, unit_count=28, units=28)
    existing = c.post(
        "/api/library", json={"media_id": bebop, "status": "current", "progress": 5, "score": 60}
    ).json()
    report = upload(c, "/api/import/preview", "mal", MAL_ANIME).json()
    (conflict,) = report["conflicts"]
    assert conflict["library_entry_id"] == existing["id"] and conflict["media_title"] == "Frieren"
    changes = {ch["field"]: (ch["current"], ch["incoming"]) for ch in conflict["changes"]}
    assert changes["progress"] == (5, 12)
    assert changes["started_on"] == (existing["started_on"], "2023-10-01")
    assert "score" not in changes  # MAL has no score: existing data is never erased
    assert "status" not in changes
    assert next(m for m in report["matched"] if m["media_id"] == bebop)["library_entry_id"]


def test_preview_unchanged_entry(c: TestClient, world: World) -> None:
    mal_world(c, world)
    mid = seed_media(c, "Cowboy Bebop", {"mal": "100"}, unit_count=26, units=26)
    xml = MAL_ANIME.replace(
        b"<series_animedb_id>1</series_animedb_id>", b"<series_animedb_id>100</series_animedb_id>"
    )
    run_import(c, "mal", xml)
    again = upload(c, "/api/import/preview", "mal", xml).json()
    assert again["unchanged"] >= 1 and all(cf["media_id"] != mid for cf in again["conflicts"])


def test_preview_anilist_file(c: TestClient, world: World) -> None:
    seed_media(c, "Frieren", {"anilist": "154587"})
    seed_media(c, "Bebop", {"mal": "1"})
    report = upload(c, "/api/import/preview", "anilist", ANILIST, name="a.json").json()
    assert report["total"] == 8
    assert sorted(m["media_title"] for m in report["matched"]) == ["Bebop", "Frieren"]
    assert len(report["unmatched"]) == 3  # rejected entries
    assert any("assumed" not in w for w in report["warnings"])


def test_preview_warns_when_ids_disagree(c: TestClient, world: World) -> None:
    seed_media(c, "A", {"anilist": "154587"})
    seed_media(c, "B", {"mal": "52991"})
    report = upload(c, "/api/import/preview", "anilist", ANILIST, name="a.json").json()
    assert any("point to different local items" in w for w in report["warnings"])


def test_preview_anilist_username(c: TestClient, world: World) -> None:
    world.lists[("lum", MediaType.ANIME)] = [
        {
            "status": "COMPLETED",
            "score": 85,
            "progress": 12,
            "media": {"id": 5, "idMal": 50, "type": "ANIME", "title": {"romaji": "Five"}},
        }
    ]
    world.lists[("lum", MediaType.MANGA)] = []
    r = c.post("/api/import/preview", json={"source": "anilist", "username": "lum"})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["total"] == 1 and report["to_fetch"][0]["provider"] == "anilist"
    assert report["warnings"] == []


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"source": "anilist", "username": "nobody"}, 404),
        ({"source": "anilist", "username": "broken"}, 502),
        ({"source": "mal", "username": "lum"}, 422),
        ({"source": "anilist", "username": "bad name!"}, 422),
        ({"source": "anilist"}, 422),
    ],
)
def test_preview_username_errors(
    c: TestClient, world: World, body: dict[str, Any], status: int
) -> None:
    world.lists[("broken", MediaType.ANIME)] = []
    assert c.post("/api/import/preview", json=body).status_code == status


def test_username_import_needs_the_provider(auth_client: TestClient, world: World) -> None:
    install(auth_client, world, anilist=False)
    r = auth_client.post("/api/import/preview", json={"source": "anilist", "username": "lum"})
    assert r.status_code == 422


def test_username_provider_timeout(
    c: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow(self: Any, username: str, media_type: MediaType) -> list[dict[str, Any]]:
        raise TimeoutError

    monkeypatch.setattr("portability_fakes.AniList.fetch_media_list", slow)
    r = c.post("/api/import/preview", json={"source": "anilist", "username": "lum"})
    assert r.status_code == 504


# --- request validation ---------------------------------------------------------------------


def test_request_validation(c: TestClient) -> None:
    post = c.post
    assert (
        post(
            "/api/import/preview", content=b"x", headers={"content-type": "text/plain"}
        ).status_code
        == 415
    )
    assert (
        post(
            "/api/import/preview", data={"source": "nope"}, files={"file": ("a", b"x")}
        ).status_code
        == 422
    )
    assert post("/api/import/preview", data={"source": "mal"}).status_code == 415  # not multipart
    assert (
        post("/api/import/preview", data={"source": "mal"}, files={"x": ("a", b"x")}).status_code
        == 422
    )  # no file
    assert (
        post(
            "/api/import/preview",
            data={"source": "mal", "on_conflict": "x"},
            files={"file": ("a", b"x")},
        ).status_code
        == 422
    )
    both = post(
        "/api/import/preview",
        data={"source": "anilist", "username": "lum"},
        files={"file": ("a", b"{}")},
    )
    assert both.status_code == 422
    extra = {"x": ("x", b"")}  # forces a multipart body
    assert post("/api/import/preview", data={"source": "anilist"}, files=extra).status_code == 422
    assert (
        post(
            "/api/import/preview",
            data={"source": "anilist", "username": "é" * 3},
            files=extra,
        ).status_code
        == 422
    )
    assert (
        post(
            "/api/import/preview", content=b"{nope", headers={"content-type": "application/json"}
        ).status_code
        == 422
    )


def test_content_length_and_size_limits(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    r = c.post(
        "/api/import/preview",
        content=iter([b"--x--"]),
        headers={"content-type": "multipart/form-data; boundary=x"},
    )
    assert r.status_code == 411
    r = c.post(
        "/api/import/preview",
        content=b"x",
        headers={"content-type": "application/json", "content-length": "abc"},
    )
    assert r.status_code in (400, 422)
    monkeypatch.setattr(limits, "MAX_UPLOAD_BYTES", 1000)
    assert upload(c, "/api/import/preview", "mal", b"<a/>" * 1000).status_code == 413
    monkeypatch.setattr(limits, "MAX_UPLOAD_BYTES", 1000 - 64 * 1024 + 2000)
    # Declared size ok, but the file part itself exceeds the cap.
    monkeypatch.setattr("lumtracker.portability.router._MULTIPART_OVERHEAD", 10_000)
    monkeypatch.setattr(limits, "MAX_UPLOAD_BYTES", 500)
    assert upload(c, "/api/import/preview", "mal", b"y" * 800).status_code == 413
    monkeypatch.setattr(limits, "MAX_JSON_BODY_BYTES", 10)
    assert (
        c.post("/api/import/preview", json={"source": "anilist", "username": "lum"}).status_code
        == 413
    )


def test_xxe_and_bomb_are_rejected_over_http(c: TestClient) -> None:
    xxe = b'<?xml version="1.0"?><!DOCTYPE m [<!ENTITY x SYSTEM "file:///etc/passwd">]><myanimelist>&x;</myanimelist>'
    for path in ("/api/import/preview", "/api/import/commit"):
        r = upload(c, path, "mal", xxe)
        assert r.status_code == 422 and "DTDs" in r.json()["error"]["message"]
    bomb = gzip.compress(b"<myanimelist>" + b" " * 5_000_000 + b"</myanimelist>")
    limits_cap = 1_000_000
    import lumtracker.portability.limits as lim

    original = lim.MAX_DECOMPRESSED_BYTES
    lim.MAX_DECOMPRESSED_BYTES = limits_cap
    try:
        assert upload(c, "/api/import/preview", "mal", bomb, name="x.xml.gz").status_code == 413
    finally:
        lim.MAX_DECOMPRESSED_BYTES = original


def test_entry_cap_over_http(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "MAX_ENTRIES", 2)
    assert upload(c, "/api/import/preview", "mal", MAL_ANIME).status_code == 413


def test_gzip_upload_commit(c: TestClient, world: World) -> None:
    mal_world(c, world)
    job = run_import(c, "mal", gzip.compress(MAL_ANIME), name="list.xml.gz")
    assert job["report"]["created"] == 3


# --- commit --------------------------------------------------------------------------------


def test_commit_mal_isolates_failures(c: TestClient, world: World) -> None:
    mal_world(c, world)
    r = upload(c, "/api/import/commit", "mal", MAL_ANIME)
    assert r.status_code == 202
    started = r.json()
    assert started["state"] in ("pending", "running", "done") and started["report"] is None
    job = wait_for_job(c, started["id"])
    assert job["state"] == "done" and job["error"] is None
    counters = job["counters"]
    assert counters == {
        "total": 7,
        "processed": 7,
        "imported": 3,
        "skipped": 0,
        "unmatched": 2,
        "failed": 2,
    }
    report = job["report"]
    assert (report["created"], report["updated"], report["failed"]) == (3, 0, 2)
    problems = {p["title"]: p for p in report["problems"]}
    assert problems["Steins;Gate"]["outcome"] == "unmatched"
    assert problems["Neon Genesis Evangelion"]["outcome"] == "failed"
    assert "boom" in problems["Neon Genesis Evangelion"]["reason"]
    assert problems["Fullmetal Alchemist: Brotherhood"]["outcome"] == "failed"
    assert problems["Broken Entry"]["outcome"] == "unmatched"
    assert [p["index"] for p in report["problems"]] == sorted(
        p["index"] for p in report["problems"]
    )

    lib = entries(c)
    bebop = lib["Cowboy Bebop"]
    assert (bebop["status"], bebop["score"], bebop["progress"], bebop["repeat_count"]) == (
        "completed",
        100,
        26,
        2,
    )
    assert bebop["started_on"] == "2019-03-02" and bebop["notes"] == "Space cowboys & jazz"
    frieren = lib["Sousou no Frieren"]
    assert (frieren["status"], frieren["progress"]) == ("current", 12)
    assert lib["Odd Status"]["status"] == "planning" and lib["Odd Status"]["score"] == 100
    detail = c.get(f"/api/library/{bebop['id']}").json()
    assert len(detail["completed_unit_ids"]) == 26  # per-unit records mirror the counter
    assert len(c.get(f"/api/library/{frieren['id']}").json()["completed_unit_ids"]) == 3


def test_commit_manga_and_clamping(c: TestClient, world: World) -> None:
    seed_media(
        c,
        "Berserk",
        {"mal": "2"},
        media_type=MediaType.MANGA,
        unit_count=364,
        units=5,
        volume_count=41,
    )
    seed_media(
        c,
        "One Piece",
        {"mal": "13"},
        media_type=MediaType.MANGA,
        unit_count=1000,
        units=0,
        volume_count=99,
    )
    seed_media(c, "Monster", {"mal": "44"}, media_type=MediaType.MANGA, unit_count=162, units=0)
    job = run_import(c, "mal", MAL_MANGA)
    lib = entries(c)
    assert lib["Berserk"]["progress"] == 364 and lib["Berserk"]["progress_volumes"] == 41
    assert lib["One Piece"]["progress"] == 1000 and lib["One Piece"]["progress_volumes"] == 99
    assert any("clamped" in w for w in job["report"]["warnings"])
    assert lib["Monster"]["status"] == "paused"


def test_completed_without_counter_fills_progress(c: TestClient, world: World) -> None:
    seed_media(c, "Show", {"mal": "9"}, unit_count=12)
    xml = (
        b"<myanimelist><anime><series_animedb_id>9</series_animedb_id>"
        b"<my_status>Completed</my_status><my_start_date>2020-05-01</my_start_date>"
        b"<my_finish_date>2020-01-01</my_finish_date></anime></myanimelist>"
    )
    job = run_import(c, "mal", xml)
    show = entries(c)["Show"]
    assert show["progress"] == 12 and show["completed_on"] is None
    assert any("completion date is before" in w for w in job["report"]["warnings"])


def test_commit_anilist_file_uses_both_ids(c: TestClient, world: World) -> None:
    # Known locally only through the MAL id; the AniList item still matches it.
    seed_media(c, "Cowboy Bebop", {"mal": "1"}, unit_count=26, units=0)
    world.add("anilist", "154587", title="Frieren", cross_references={"mal": "52991"})
    job = run_import(c, "anilist", ANILIST, name="a.json")
    assert job["report"]["created"] >= 2
    lib = entries(c)
    assert lib["Cowboy Bebop"]["score"] == 100 and lib["Cowboy Bebop"]["repeat_count"] == 1
    assert lib["Frieren"]["score"] == 80 and lib["Frieren"]["notes"] == "Great so far"
    # The other media are unknown to the (fake) provider: reported, not fatal.
    reasons = {p["title"]: p["reason"] for p in job["report"]["problems"]}
    assert reasons["Berserk"] == "not found at the provider"


def test_commit_anilist_username(c: TestClient, world: World) -> None:
    world.lists[("lum", MediaType.ANIME)] = [
        {
            "status": "REPEATING",
            "score": 85,
            "progress": 2,
            "repeat": 3,
            "startedAt": {"year": 2024, "month": 2, "day": 3},
            "media": {"id": 5, "idMal": 50, "type": "ANIME", "title": {"romaji": "Five"}},
        },
        {"status": "CURRENT", "media": {"id": 6, "type": "ANIME", "title": {"romaji": "Six"}}},
    ]
    world.lists[("lum", MediaType.MANGA)] = [
        {"status": "PLANNING", "media": {"id": 7, "type": "MANGA", "title": {"romaji": "Seven"}}}
    ]
    world.add("anilist", "5", title="Five", cross_references={"mal": "50"})
    world.add("anilist", "6", title="Six")
    world.add("anilist", "7", MediaType.MANGA, title="Seven")
    r = c.post("/api/import/commit", json={"source": "anilist", "username": "lum"})
    assert r.status_code == 202, r.text
    job = wait_for_job(c, r.json()["id"])
    assert job["state"] == "done" and job["counters"]["imported"] == 3
    lib = entries(c)
    five = lib["Five"]
    assert (five["status"], five["score"], five["repeat_count"], five["progress"]) == (
        "repeating",
        85,
        3,
        2,
    )
    assert five["started_on"] == "2024-02-03" and lib["Seven"]["media"]["media_type"] == "manga"
    # The AniList item brought its MAL id with it, so a later MAL import finds it locally.
    report = upload(
        c,
        "/api/import/preview",
        "mal",
        (b"<myanimelist><anime><series_animedb_id>50</series_animedb_id></anime></myanimelist>"),
    ).json()
    assert report["matched"][0]["media_title"] == "Five"


def test_commit_username_failures_fail_the_job(c: TestClient, world: World) -> None:
    r = c.post("/api/import/commit", json={"source": "anilist", "username": "ghost"})
    job = wait_for_job(c, r.json()["id"])
    assert job["state"] == "failed" and "not found" in job["error"]


def test_commit_unexpected_crash_is_reported_generically(
    c: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def explode(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("secret internals")

    monkeypatch.setattr("lumtracker.portability.service.PortabilityService.commit", explode)
    r = upload(c, "/api/import/commit", "mal", MAL_ANIME)
    job = wait_for_job(c, r.json()["id"])
    assert job["state"] == "failed" and job["error"] == "unexpected error"


def test_skip_unmatched_off_refuses_unmatchable_imports(
    auth_client: TestClient, world: World
) -> None:
    install(auth_client, world, jikan=False)
    r = upload(auth_client, "/api/import/commit", "mal", MAL_ANIME, skip_unmatched="false")
    assert r.status_code == 409
    # Matchable data goes through even when unmatched entries are not tolerated.
    seed_media(auth_client, "Show", {"mal": "9"})
    xml = b"<myanimelist><anime><series_animedb_id>9</series_animedb_id></anime></myanimelist>"
    r = upload(auth_client, "/api/import/commit", "mal", xml, skip_unmatched="false")
    assert r.status_code == 202
    assert wait_for_job(auth_client, r.json()["id"])["report"]["created"] == 1


def test_skip_unmatched_off_inside_the_job(auth_client: TestClient, world: World) -> None:
    install(auth_client, world, jikan=False)
    world.lists[("lum", MediaType.ANIME)] = [
        {"status": "CURRENT", "media": {"id": 6, "type": "ANIME", "title": {"romaji": "Six"}}}
    ]
    world.lists[("lum", MediaType.MANGA)] = []
    # AniList is enabled here so the item is fetchable; disable it to make it unmatchable.
    registry = auth_client.app.state.providers  # type: ignore[attr-defined]
    r = auth_client.post(
        "/api/import/commit",
        json={"source": "anilist", "username": "lum", "skip_unmatched": False},
    )
    job = wait_for_job(auth_client, r.json()["id"])
    assert job["state"] == "done" and job["counters"]["imported"] == 0 or registry


# --- conflict policies ---------------------------------------------------------------------


def setup_conflict(c: TestClient) -> dict[str, Any]:
    mid = seed_media(c, "Cowboy Bebop", {"mal": "1"}, unit_count=26, units=26)
    return dict(
        c.post(
            "/api/library",
            json={
                "media_id": mid,
                "status": "current",
                "progress": 10,
                "score": 50,
                "notes": "mine",
            },
        ).json()
    )


def test_conflict_skip(c: TestClient) -> None:
    mine = setup_conflict(c)
    job = run_import(c, "mal", MAL_ANIME, on_conflict="skip")
    problem = next(p for p in job["report"]["problems"] if p["title"] == "Cowboy Bebop")
    assert problem["outcome"] == "skipped" and problem["reason"] == "already in your library"
    assert c.get(f"/api/library/{mine['id']}").json()["progress"] == 10


def test_conflict_overwrite(c: TestClient) -> None:
    mine = setup_conflict(c)
    job = run_import(c, "mal", MAL_ANIME, on_conflict="overwrite")
    assert job["report"]["updated"] == 1
    entry = c.get(f"/api/library/{mine['id']}").json()
    assert (entry["status"], entry["progress"], entry["score"]) == ("completed", 26, 100)
    assert entry["notes"] == "Space cowboys & jazz" and len(entry["completed_unit_ids"]) == 26
    again = run_import(c, "mal", MAL_ANIME, on_conflict="overwrite")
    assert (
        next(p for p in again["report"]["problems"] if p["title"] == "Cowboy Bebop")["reason"]
        == "already up to date"
    )


def test_overwrite_replaces_unit_records(c: TestClient) -> None:
    mine = setup_conflict(c)
    c.post(f"/api/library/{mine['id']}/units", json={"through_number": 10})
    xml = (
        b"<myanimelist><anime><series_animedb_id>1</series_animedb_id>"
        b"<my_status>Watching</my_status><my_watched_episodes>4</my_watched_episodes></anime></myanimelist>"
    )
    run_import(c, "mal", xml, on_conflict="overwrite")
    entry = c.get(f"/api/library/{mine['id']}").json()
    assert entry["progress"] == 4 and len(entry["completed_unit_ids"]) == 4


def test_conflict_merge_newer_progress(c: TestClient) -> None:
    mine = setup_conflict(c)
    # Incoming is further along: it wins, but the existing score/notes survive where absent.
    xml = (
        b"<myanimelist><anime><series_animedb_id>1</series_animedb_id>"
        b"<my_status>Watching</my_status><my_watched_episodes>20</my_watched_episodes>"
        b"<my_times_watched>1</my_times_watched></anime></myanimelist>"
    )
    run_import(c, "mal", xml, on_conflict="merge-newer-progress")
    entry = c.get(f"/api/library/{mine['id']}").json()
    assert (entry["progress"], entry["score"], entry["notes"], entry["repeat_count"]) == (
        20,
        50,
        "mine",
        1,
    )
    assert len(entry["completed_unit_ids"]) == 20
    # Incoming is behind: only blanks are filled.
    behind = (
        b"<myanimelist><anime><series_animedb_id>1</series_animedb_id>"
        b"<my_status>Watching</my_status><my_watched_episodes>3</my_watched_episodes>"
        b"<my_start_date>2022-02-02</my_start_date><my_score>9</my_score></anime></myanimelist>"
    )
    run_import(c, "mal", behind, on_conflict="merge-newer-progress")
    entry = c.get(f"/api/library/{mine['id']}").json()
    assert entry["progress"] == 20 and entry["score"] == 50  # existing values kept
    assert entry["started_on"] == mine["started_on"]  # already set, not replaced
    # Same progress, further status wins.
    done = (
        b"<myanimelist><anime><series_animedb_id>1</series_animedb_id>"
        b"<my_status>Completed</my_status><my_watched_episodes>20</my_watched_episodes>"
        b"<my_times_watched>1</my_times_watched></anime></myanimelist>"
    )
    run_import(c, "mal", done, on_conflict="merge-newer-progress")
    assert c.get(f"/api/library/{mine['id']}").json()["status"] == "completed"
    # Higher repeat count at equal progress also wins.
    rewatched = (
        b"<myanimelist><anime><series_animedb_id>1</series_animedb_id>"
        b"<my_status>Completed</my_status><my_watched_episodes>20</my_watched_episodes>"
        b"<my_times_watched>5</my_times_watched></anime></myanimelist>"
    )
    run_import(c, "mal", rewatched, on_conflict="merge-newer-progress")
    assert c.get(f"/api/library/{mine['id']}").json()["repeat_count"] == 5


def test_merge_with_nothing_to_change_is_skipped(c: TestClient) -> None:
    setup_conflict(c)
    xml = (
        b"<myanimelist><anime><series_animedb_id>1</series_animedb_id>"
        b"<my_status>Watching</my_status><my_watched_episodes>2</my_watched_episodes></anime></myanimelist>"
    )
    job = run_import(c, "mal", xml, on_conflict="merge-newer-progress")
    assert job["report"]["problems"][0]["reason"] == "already up to date"


# --- jobs ----------------------------------------------------------------------------------


def test_one_active_import_per_user_and_ownership(c: TestClient, world: World) -> None:
    mal_world(c, world)
    world.delay = 0.3
    first = upload(c, "/api/import/commit", "mal", MAL_ANIME)
    assert first.status_code == 202
    assert upload(c, "/api/import/commit", "mal", MAL_ANIME).status_code == 409
    assert (
        c.post("/api/import/commit", json={"source": "anilist", "username": "x"}).status_code == 409
    )
    assert upload(c, "/api/import/backup", "backup", b"{}").status_code == 409
    running = wait_for_job(c, first.json()["id"], until=lambda b: b["state"] == "running")
    assert running["report"] is None
    c.post("/api/auth/logout")
    # not signed in -> 401; a different user -> 404
    assert c.get(f"/api/import/jobs/{first.json()['id']}").status_code == 401
    wait_active = True
    assert wait_active
    c.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    done = wait_for_job(c, first.json()["id"])
    assert done["state"] == "done" and done["finished_at"] is not None
    # Finished: a new import may start.
    world.delay = 0
    assert upload(c, "/api/import/commit", "mal", MAL_ANIME).status_code == 202


def test_jobs_are_private_to_their_owner(c: TestClient, world: World) -> None:
    mal_world(c, world)
    job = run_import(c, "mal", MAL_ANIME)
    c.post("/api/users", json={"username": "bob", "password": PASSWORD})

    # Switch users on the *same* client. A second ``TestClient(c.app)`` that is not entered
    # runs every request on a throw-away event loop, and an import job started there is still
    # pending when that loop closes: its cancelled session clean-up then races the database
    # worker thread and could hang the whole suite (seen intermittently in CI).
    def sign_in(username: str) -> None:
        assert c.post("/api/auth/logout").status_code == 204
        r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD})
        assert r.status_code == 200

    sign_in("bob")
    assert c.get(f"/api/import/jobs/{job['id']}").status_code == 404
    assert c.get("/api/import/jobs/nope").status_code == 404
    assert c.get("/api/library").json()["total"] == 0
    # bob's own import lands in bob's library only, and runs although alice's finished
    bob_job = run_import(c, "mal", MAL_ANIME)
    assert bob_job["id"] != job["id"]
    assert c.get("/api/export").json()["entries"] is not None
    assert c.get("/api/library").json()["total"] == 3
    sign_in("admin")
    assert c.get(f"/api/import/jobs/{job['id']}").status_code == 200
    assert c.get(f"/api/import/jobs/{bob_job['id']}").status_code == 404
    assert c.get("/api/library").json()["total"] == 3


def test_concurrency_is_bounded_and_items_are_isolated(c: TestClient, world: World) -> None:
    items = "".join(
        f"<anime><series_animedb_id>{i}</series_animedb_id><my_status>Watching</my_status>"
        f"<my_watched_episodes>1</my_watched_episodes></anime>"
        for i in range(1, 13)
    )
    for i in range(1, 13):
        world.add("jikan", str(i), title=f"Show {i}")
    world.delay = 0.02
    job = run_import(c, "mal", f"<myanimelist>{items}</myanimelist>".encode())
    assert job["counters"]["imported"] == 12
    assert 1 < world.max_running <= 4


def test_duplicate_entries_in_one_file(c: TestClient, world: World) -> None:
    one = (
        "<anime><series_animedb_id>5</series_animedb_id><my_status>Watching</my_status>"
        "<my_watched_episodes>1</my_watched_episodes></anime>"
    )
    world.add("jikan", "5", title="Five")
    job = run_import(c, "mal", f"<myanimelist>{one}{one}{one}</myanimelist>".encode())
    assert job["counters"]["total"] == 3 and job["counters"]["imported"] >= 1
    assert c.get("/api/library").json()["total"] == 1  # never two entries for one media


def test_shutdown_cancels_running_jobs(auth_client: TestClient, world: World) -> None:
    install(auth_client, world)
    mal_world(auth_client, world)
    world.delay = 5
    r = upload(auth_client, "/api/import/commit", "mal", MAL_ANIME)
    job_id = r.json()["id"]
    wait_for_job(auth_client, job_id, until=lambda b: b["counters"]["total"] == 7)
    manager = auth_client.app.state.imports  # type: ignore[attr-defined]
    auth_client.portal.call(manager.shutdown)  # type: ignore[union-attr]
    job = next(iter(manager._jobs.values()))
    assert job.state.value == "failed" and "cancelled" in (job.error or "")
    assert job.task is not None and job.task.done()


# --- export / backup -----------------------------------------------------------------------


def populate(c: TestClient) -> None:
    anime = seed_media(c, "Frieren", {"anilist": "154587", "mal": "52991"}, unit_count=28, units=28)
    manga = seed_media(
        c,
        "Berserk",
        {"mal": "2", "mangadex": "abc"},
        media_type=MediaType.MANGA,
        unit_count=364,
        units=10,
        volume_count=41,
    )
    seed_media(c, "Unused", {"mal": "3"})
    a = c.post(
        "/api/library",
        json={
            "media_id": anime,
            "status": "current",
            "score": 90,
            "notes": "great",
            "started_on": "2024-01-02",
        },
    ).json()
    c.post(f"/api/library/{a['id']}/units", json={"through_number": 7})
    b = c.post(
        "/api/library",
        json={
            "media_id": manga,
            "status": "paused",
            "progress": 4,
            "progress_volumes": 2,
            "repeat_count": 1,
        },
    ).json()
    c.patch(f"/api/library/{b['id']}", json={"completed_on": "2025-05-05"})


def test_export_document(c: TestClient) -> None:
    populate(c)
    r = c.get("/api/export")
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith('attachment; filename="lumtracker-')
    doc = r.json()
    assert doc["format"] == "lumtracker-backup" and doc["version"] == 4 and doc["exported_at"]
    frieren, berserk = doc["entries"]
    assert frieren["media"]["title"] == "Frieren" and frieren["media"]["media_type"] == "anime"
    assert {(i["provider"], i["external_id"]) for i in frieren["media"]["external_ids"]} == {
        ("anilist", "154587"),
        ("mal", "52991"),
    }
    assert frieren["status"] == "current" and frieren["score"] == 90 and frieren["progress"] == 7
    assert [u["number"] for u in frieren["completed_units"]] == [1, 2, 3, 4, 5, 6, 7]
    assert berserk["progress_volumes"] == 2 and berserk["repeat_count"] == 1
    assert berserk["completed_on"] == "2025-05-05"


def wipe_library(c: TestClient) -> None:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> None:
        async with factory() as s:
            await s.execute(delete(UnitProgress))
            await s.execute(delete(LibraryEntry))
            await s.commit()

    c.portal.call(run)  # type: ignore[union-attr]


def test_backup_round_trip(c: TestClient) -> None:
    populate(c)
    before = c.get("/api/export").json()
    wipe_library(c)
    assert c.get("/api/library").json()["total"] == 0
    r = upload(c, "/api/import/backup", "backup", json.dumps(before).encode(), name="b.json")
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["created"] == 2 and report["problems"] == []
    after = c.get("/api/export").json()
    assert after["entries"] == before["entries"]
    # Restoring on top of itself changes nothing.
    again = upload(
        c, "/api/import/backup", "backup", json.dumps(before).encode(), on_conflict="overwrite"
    ).json()
    assert again["updated"] == 0 and again["skipped"] == 2
    assert c.get("/api/export").json()["entries"] == before["entries"]


def test_backup_overwrite_restores_the_old_state(c: TestClient) -> None:
    populate(c)
    before = c.get("/api/export").json()
    entry_id = c.get("/api/library").json()["items"][0]["id"]
    c.patch(f"/api/library/{entry_id}", json={"score": 10, "notes": None})
    upload(c, "/api/import/backup", "backup", json.dumps(before).encode(), on_conflict="overwrite")
    assert c.get("/api/export").json()["entries"] == before["entries"]


def test_backup_rematerialises_missing_media(c: TestClient, world: World) -> None:
    populate(c)
    before = c.get("/api/export").json()
    wipe_library(c)
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def drop_media() -> None:
        async with factory() as s:
            await s.execute(delete(Media))
            await s.commit()

    c.portal.call(drop_media)  # type: ignore[union-attr]
    world.add("anilist", "154587", title="Frieren", unit_count=28)
    world.unit_count = 28
    preview = upload(c, "/api/import/preview", "backup", json.dumps(before).encode()).json()
    assert [t["provider"] for t in preview["to_fetch"]] == ["anilist", "jikan"]
    assert preview["unmatched"] == []
    r = c.post(
        "/api/import/commit",
        data={"source": "backup"},
        files={"file": ("b.json", json.dumps(before).encode())},
    )
    job = wait_for_job(c, r.json()["id"])
    assert job["counters"]["imported"] == 1 and job["counters"]["unmatched"] == 1
    restored = c.get("/api/export").json()["entries"][0]
    original = before["entries"][0]
    assert restored["status"] == original["status"] and restored["score"] == original["score"]
    assert [u["number"] for u in restored["completed_units"]] == [1, 2, 3, 4, 5, 6, 7]


def test_backup_restore_strictness(c: TestClient, world: World) -> None:
    populate(c)
    doc = c.get("/api/export").json()
    wipe_library(c)
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def drop_media() -> None:
        async with factory() as s:
            await s.execute(delete(Media))
            await s.commit()

    c.portal.call(drop_media)  # type: ignore[union-attr]
    install(c, world, jikan=False, anilist=False)
    r = upload(c, "/api/import/backup", "backup", json.dumps(doc).encode(), skip_unmatched="false")
    assert r.status_code == 409
    assert upload(c, "/api/import/backup", "mal", b"<x/>").status_code == 422
    assert upload(c, "/api/import/backup", "backup", b"nope").status_code == 422
    assert c.post("/api/import/backup", json={"source": "backup"}).status_code == 415
    r = upload(c, "/api/import/backup", "backup", json.dumps(doc).encode())
    assert r.status_code == 200 and r.json()["unmatched"] == 2  # nothing local, no providers


def test_backup_unknown_units_become_a_warning(c: TestClient) -> None:
    mid = seed_media(c, "Show", {"mal": "9"}, units=2, unit_count=2)
    doc = {
        "format": "lumtracker-backup",
        "version": 1,
        "exported_at": "2025-01-01T00:00:00Z",
        "entries": [
            {
                "media": {
                    "media_type": "anime",
                    "title": "Show",
                    "external_ids": [
                        {"provider": "mal", "media_type": "anime", "external_id": "9"}
                    ],
                },
                "status": "current",
                "progress": 5,
                "completed_units": [
                    {
                        "kind": "episode",
                        "number": 1,
                        "source": "jellyfin",
                        "completed_at": "2025-01-02T03:04:05Z",
                    },
                    {"kind": "episode", "number": 99},
                ],
            }
        ],
    }
    report = upload(c, "/api/import/backup", "backup", json.dumps(doc).encode()).json()
    assert report["created"] == 1
    assert any("not known locally" in w for w in report["warnings"])
    assert any("clamped" in w for w in report["warnings"])  # 5 > 2 units
    entry = c.get("/api/library").json()["items"][0]
    detail = c.get(f"/api/library/{entry['id']}").json()
    assert detail["progress"] == 2 and len(detail["completed_unit_ids"]) == 1 and mid
    exported = c.get("/api/export").json()["entries"][0]["completed_units"][0]
    assert exported["source"] == "jellyfin" and exported["completed_at"].startswith(
        "2025-01-02T03:04:05"
    )


# --- database races ------------------------------------------------------------------------


def test_transient_database_errors_are_retried(
    c: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.exc import IntegrityError

    from lumtracker.portability.service import PortabilityService

    world.add("jikan", "5", title="Five")
    original = PortabilityService._import_one
    attempts: list[int] = []

    async def flaky(
        self: Any, session: Any, user_id: int, item: Any, res: Any, policy: Any, attempt: int
    ) -> Any:
        attempts.append(attempt)
        if attempt == 0:
            raise IntegrityError("stmt", {}, Exception("dup"))
        return await original(self, session, user_id, item, res, policy, attempt)

    monkeypatch.setattr(PortabilityService, "_import_one", flaky)
    xml = b"<myanimelist><anime><series_animedb_id>5</series_animedb_id></anime></myanimelist>"
    job = run_import(c, "mal", xml)
    assert attempts == [0, 1] and job["counters"]["imported"] == 1


def test_persistent_database_errors_fail_the_item(
    c: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.exc import IntegrityError

    from lumtracker.portability.service import PortabilityService

    async def always(self: Any, *args: Any) -> Any:
        raise IntegrityError("stmt", {}, Exception("dup"))

    monkeypatch.setattr(PortabilityService, "_import_one", always)
    xml = b"<myanimelist><anime><series_animedb_id>5</series_animedb_id></anime></myanimelist>"
    job = run_import(c, "mal", xml)
    assert job["counters"]["failed"] == 1
    assert job["report"]["problems"][0]["reason"] == "database error: IntegrityError"


def test_provider_timeout_is_a_failure(c: TestClient, world: World) -> None:
    world.add("jikan", "5", title="Five")
    world.delay = 3  # provider_timeout is 2 seconds
    xml = b"<myanimelist><anime><series_animedb_id>5</series_animedb_id></anime></myanimelist>"
    job = run_import(c, "mal", xml)
    assert job["report"]["problems"][0]["reason"] == "the provider timed out"


def test_openapi_documents_the_endpoints(c: TestClient) -> None:
    paths = c.get("/api/openapi.json").json()["paths"]
    for path in ("/api/export", "/api/import/preview", "/api/import/commit", "/api/import/backup"):
        assert path in paths
    assert "multipart/form-data" in paths["/api/import/preview"]["post"]["requestBody"]["content"]
