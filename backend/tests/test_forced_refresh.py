"""Forced refresh of source data: cache bypass, scopes, single run, no announcements (#60)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, ClassVar

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings
from lumtracker.models import Media, MediaType, MediaUnit, UnitKind
from lumtracker.providers import (
    MediaDetails,
    MetadataProvider,
    ProviderCapabilities,
    ProviderHttpClient,
    ProviderRegistry,
    SearchResult,
    TTLCache,
    UnitInfo,
)
from lumtracker.providers.client import bypass_caches
from lumtracker.refresh.jobs import RefreshJobManager, RefreshProgress
from lumtracker.refresh.service import RefreshScope
from lumtracker.scheduler.announce import announce_pending
from portability_fakes import World, install, seed_media


def add_to_library(client: TestClient, media_id: int) -> None:
    r = client.post("/api/library", json={"media_id": media_id})
    assert r.status_code == 201, r.text


def run_refresh(
    client: TestClient, scope: str = "manga", *, timeout: float = 10.0
) -> dict[str, Any]:
    r = client.post("/api/library/refresh", json={"scope": scope})
    assert r.status_code == 202, r.text
    return wait_done(client, timeout=timeout)


def wait_done(client: TestClient, *, timeout: float = 10.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        body = client.get("/api/library/refresh").json()
        if not body["running"]:
            job: dict[str, Any] = body["job"]
            return job
        assert time.monotonic() < deadline, body
        time.sleep(0.02)


def set_media(client: TestClient, media_id: int, **fields: Any) -> None:
    app: Any = client.app

    async def run() -> None:
        async with app.state.session_factory() as s:
            media = await s.get(Media, media_id)
            assert media is not None
            for k, v in fields.items():
                setattr(media, k, v)
            await s.commit()

    client.portal.call(run)  # type: ignore[union-attr]


def units_of(client: TestClient, media_id: int) -> list[tuple[float, bool]]:
    app: Any = client.app

    async def run() -> list[tuple[float, bool]]:
        async with app.state.session_factory() as s:
            rows = await s.scalars(
                select(MediaUnit).where(MediaUnit.media_id == media_id).order_by(MediaUnit.number)
            )
            return [(u.number, u.announced_at is not None) for u in rows]

    return client.portal.call(run)  # type: ignore[union-attr]


@pytest.fixture
def world() -> World:
    w = World()
    w.unit_count = 5
    return w


@pytest.fixture
def c(auth_client: TestClient, world: World) -> TestClient:
    install(auth_client, world)
    return auth_client


def manga(c: TestClient, world: World, title: str, ref: str, **kw: Any) -> int:
    world.add("anilist", ref, MediaType.MANGA, title=title)
    media_id = seed_media(c, title, {"anilist": ref}, media_type=MediaType.MANGA, units=1)
    add_to_library(c, media_id)
    if kw:
        set_media(c, media_id, **kw)
    return media_id


# --- cache bypass ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bypass_caches_rereads_and_repopulates() -> None:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(1)
        return httpx.Response(200, json=len(seen))

    cache = TTLCache(ttl=3600)
    client = ProviderHttpClient(
        "t", base_url="https://x.test", cache=cache, transport=httpx.MockTransport(handler)
    )
    assert await client.get_json("/a") == 1
    assert await client.get_json("/a") == 1  # cached
    with bypass_caches():
        assert await client.get_json("/a") == 2  # re-fetched although fresh
    assert await client.get_json("/a") == 2  # the fresh response replaced the cached one
    assert len(seen) == 2
    await client.aclose()


class CachedProvider(MetadataProvider):
    """Talks to a counting fake server through the real client and its cache."""

    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MANGA}), has_units=True
    )
    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"

    def __init__(self, options: Mapping[str, Any] | None = None, *, hits: list[str]) -> None:
        super().__init__(options)
        self.hits = hits

        def handler(request: httpx.Request) -> httpx.Response:
            hits.append(request.url.path)
            return httpx.Response(200, json={"n": 4})

        self.http = ProviderHttpClient(
            "t",
            base_url="https://x.test",
            cache=TTLCache(ttl=3600),
            transport=httpx.MockTransport(handler),
        )

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        return []

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        await self.http.get_json(f"/manga/{external_id}")
        return MediaDetails(
            provider="anilist", external_id=external_id, media_type=media_type, title="Cached"
        )

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        data = await self.http.get_json(f"/manga/{external_id}/chapters")
        return [UnitInfo(kind=UnitKind.CHAPTER, number=float(n)) for n in range(1, data["n"] + 1)]


def test_forced_run_refetches_despite_fresh_caches_and_ttls(auth_client: TestClient) -> None:
    hits: list[str] = []
    app: Any = auth_client.app
    settings = app.state.settings
    settings.aggregation = AggregationSettings(provider_timeout=2, cache_images=False)
    registry = ProviderRegistry(
        classes={"anilist": CachedProvider},
        factory=lambda cls, options: cls(options, hits=hits),  # type: ignore[call-arg]
    )
    app.state.providers = registry
    app.state.aggregation = AggregationService(registry, settings.aggregation)
    media_id = seed_media(auth_client, "Cached", {"anilist": "7"}, media_type=MediaType.MANGA)
    add_to_library(auth_client, media_id)

    first = run_refresh(auth_client)
    assert first["state"] == "done" and first["processed"] == 1
    warm = len(hits)
    assert warm == 2  # details + chapters
    # A normal refresh right now is not stale and asks nobody; the caches are warm and fresh.
    assert auth_client.post(f"/api/media/{media_id}/refresh").status_code == 200
    assert len(hits) == warm * 2  # forced again: every response fetched anew, not from cache
    run_refresh(auth_client)
    assert len(hits) == warm * 3


# --- scopes ----------------------------------------------------------------------------------


def test_scopes_pick_the_right_items(c: TestClient, world: World) -> None:
    a = manga(c, world, "Needs: none", "1")
    b = manga(
        c, world, "Needs: mangadex", "2", latest_chapter=5.0, latest_chapter_source="mangadex"
    )
    d = manga(c, world, "Done", "3", latest_chapter=9.0, latest_chapter_source="mangaupdates")
    world.add("jikan", "9", MediaType.ANIME, title="Anime")
    anime = seed_media(c, "Anime", {"jikan": "9"}, media_type=MediaType.ANIME)
    add_to_library(c, anime)
    seed_media(c, "Not in library", {"anilist": "99"}, media_type=MediaType.MANGA)
    assert a and b and d

    assert run_refresh(c, "all")["total"] == 4
    assert run_refresh(c, "manga")["total"] == 3
    assert run_refresh(c, "anime")["total"] == 1
    assert run_refresh(c, "movie")["total"] == 0
    needs = run_refresh(c, "needs_update")
    assert (needs["total"], needs["scope"], needs["state"]) == (2, "needs_update", "done")


def test_scope_default_and_validation(c: TestClient) -> None:
    assert c.post("/api/library/refresh", json={"scope": "bogus"}).status_code == 422
    r = c.post("/api/library/refresh", json={})
    assert r.status_code == 202 and r.json()["scope"] == "manga"
    wait_done(c)


# --- progress, lock, failures ----------------------------------------------------------------


def test_progress_shape_and_updated_vs_unchanged(c: TestClient, world: World) -> None:
    assert c.get("/api/library/refresh").json() == {"running": False, "job": None}
    manga(c, world, "One", "1")  # seeded with 1 unit, provider says 5: updated
    job = run_refresh(c)
    assert job["state"] == "done"
    assert (job["total"], job["processed"], job["updated"], job["unchanged"], job["failed"]) == (
        1,
        1,
        1,
        0,
        0,
    )
    assert job["errors"] == [] and job["warnings"] == [] and job["error"] is None
    assert job["started_at"] and job["finished_at"] and job["created_at"]
    again = run_refresh(c)  # nothing differs the second time
    assert (again["updated"], again["unchanged"]) == (0, 1)
    assert again["id"] != job["id"]


def test_second_start_while_running_is_refused(c: TestClient, world: World) -> None:
    manga(c, world, "Slow", "1")
    world.delay = 0.3
    first = c.post("/api/library/refresh", json={"scope": "manga"})
    assert first.status_code == 202
    status = c.get("/api/library/refresh").json()
    assert status["running"] is True and status["job"]["id"] == first.json()["id"]
    second = c.post("/api/library/refresh", json={"scope": "manga"})
    assert second.status_code == 409
    assert "already running" in second.json()["error"]["message"]
    done = wait_done(c)
    assert done["state"] == "done"
    assert c.post("/api/library/refresh", json={"scope": "manga"}).status_code == 202
    wait_done(c)


def test_failures_do_not_abort_the_run(c: TestClient, world: World) -> None:
    manga(c, world, "Fine", "1")
    manga(c, world, "Broken", "2")
    world.broken.add(("anilist", "2"))
    manga(c, world, "Fine too", "3")
    world.crash.add(("anilist", "4"))
    manga(c, world, "Crashes", "4")
    job = run_refresh(c)
    assert job["state"] == "done"
    assert (job["total"], job["processed"], job["failed"], job["updated"]) == (4, 4, 2, 2)
    assert len(job["errors"]) == 2
    assert any(e.startswith("Crashes: ") and "bug" in e for e in job["errors"])


@pytest.mark.asyncio
async def test_manager_records_crash_cancel_and_purges() -> None:
    manager = RefreshJobManager()

    async def crash(_: RefreshProgress) -> None:
        raise RuntimeError("x")

    job = manager.start(1, RefreshScope.ALL, crash)
    assert job.task is not None
    await job.task
    assert (job.state.value, job.error) == ("failed", "unexpected error")
    assert manager.latest_for(2) is None and manager.latest_for(1) is job

    started = asyncio.Event()

    async def hang(_: RefreshProgress) -> None:
        started.set()
        await asyncio.sleep(60)

    job2 = manager.start(1, RefreshScope.ALL, hang)
    await started.wait()
    await manager.shutdown()
    assert job2.state.value == "failed" and "shutting down" in (job2.error or "")
    p = RefreshProgress()
    for i in range(8):
        p.warn(str(i))
    assert (len(p.warnings), p.more_warnings) == (5, 3)
    manager._clock = lambda: job2.finished_at.replace(year=3000)  # type: ignore[union-attr]
    manager.purge()
    assert manager.latest_for(1) is None


# --- announcements, toggles, auth ------------------------------------------------------------


def test_forced_run_announces_nothing(c: TestClient, world: World) -> None:
    media_id = manga(c, world, "Backfill", "1")
    job = run_refresh(c)
    assert job["updated"] == 1
    units = units_of(c, media_id)
    assert [n for n, _ in units] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert units[1:] == [(2.0, True), (3.0, True), (4.0, True), (5.0, True)]
    app: Any = c.app

    async def pending_utc() -> list[Any]:
        async with app.state.session_factory() as s:
            return await announce_pending(s, media_id, datetime.now(UTC))

    assert c.portal.call(pending_utc) == []  # type: ignore[union-attr]


def test_units_already_waiting_stay_for_the_sweep(c: TestClient, world: World) -> None:
    media_id = manga(c, world, "Waiting", "1")  # the seeded chapter has announced_at NULL
    run_refresh(c)
    assert units_of(c, media_id)[0] == (1.0, False)


def test_users_disabled_sources_are_skipped(c: TestClient, world: World) -> None:
    world.add("jikan", "J1", MediaType.MANGA, title="Both")
    world.add("anilist", "A1", MediaType.MANGA, title="Both")
    media_id = seed_media(
        c, "Both", {"anilist": "A1", "mal": "J1"}, media_type=MediaType.MANGA, units=1
    )
    add_to_library(c, media_id)
    run_refresh(c)
    assert {p for p, _ in world.calls} == {"anilist", "jikan"}
    world.calls.clear()
    assert c.put("/api/sources/jikan", json={"enabled": False}).status_code == 200
    run_refresh(c)
    assert {p for p, _ in world.calls} == {"anilist"}
    world.calls.clear()
    assert c.post(f"/api/media/{media_id}/refresh").status_code == 200
    assert {p for p, _ in world.calls} == {"anilist"}


def test_everything_requires_auth(client: TestClient) -> None:
    assert client.get("/api/library/refresh").status_code == 401
    assert client.post("/api/library/refresh", json={}).status_code == 401
    assert client.post("/api/media/1/refresh").status_code == 401


# --- single item -----------------------------------------------------------------------------


def test_media_refresh_returns_the_refreshed_detail(c: TestClient, world: World) -> None:
    media_id = manga(c, world, "Single", "1")
    r = c.post(f"/api/media/{media_id}/refresh")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == media_id and len(body["units"]) == 5
    assert body["library_entry_id"] is not None


def test_media_refresh_errors(c: TestClient, world: World) -> None:
    assert c.post("/api/media/9999/refresh").status_code == 404
    lonely = seed_media(c, "No ids", {}, media_type=MediaType.MANGA)
    r = c.post(f"/api/media/{lonely}/refresh")
    assert r.status_code == 502 and "No source" in r.json()["error"]["message"]
    world.add("anilist", "T", MediaType.MANGA, title="T")
    world.delay = 5
    slow = seed_media(c, "Slow", {"anilist": "T"}, media_type=MediaType.MANGA)
    c.app.state.aggregation._settings.provider_timeout = 0.05  # type: ignore[attr-defined]
    r = c.post(f"/api/media/{slow}/refresh")
    assert r.status_code == 502


def test_media_refresh_provider_error(
    c: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lumtracker.providers import ProviderUnavailable

    async def down(*_: Any, **__: Any) -> None:
        raise ProviderUnavailable("down")

    monkeypatch.setattr("lumtracker.refresh.router.service.refresh_item", down)
    r = c.post("/api/media/1/refresh")
    assert r.status_code == 502 and "down" in r.json()["error"]["message"]
