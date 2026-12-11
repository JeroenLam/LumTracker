"""Per-user source preferences: API, search/discovery wiring, connection test, migration."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy import inspect, text

from conftest import PASSWORD
from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings
from lumtracker.db import run_migrations, sync_url
from lumtracker.models import MediaType
from lumtracker.providers import (
    DiscoveryKind,
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderConfigError,
    ProviderRegistry,
    ProviderUnavailable,
    SearchResult,
)
from lumtracker.providers.registry import ProviderConfig  # type: ignore[attr-defined]
from lumtracker.sources.service import ProbeThrottle, probe_media_type, scrub


@dataclass
class World:
    broken: set[str] = field(default_factory=set)
    crash: set[str] = field(default_factory=set)
    slow: set[str] = field(default_factory=set)
    leak: str | None = None
    searched: list[tuple[str, str, str, int]] = field(default_factory=list)
    discovered: list[str] = field(default_factory=list)


class Scripted(MetadataProvider):
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MANGA}),
        discovery=frozenset({DiscoveryKind.TRENDING}),
        has_recommendations=True,
    )

    def __init__(self, options: Mapping[str, Any] | None = None, *, world: World) -> None:
        super().__init__(options)
        self.world = world

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.world.searched.append((self.name, query, media_type.value, limit))
        if self.name in self.world.slow:
            await asyncio.sleep(5)
        if self.name in self.world.broken:
            msg = self.world.leak or "boom"
            raise ProviderUnavailable(msg, provider=self.name)
        if self.name in self.world.crash:
            raise RuntimeError("secret internals")
        return [
            SearchResult(
                provider=self.name, external_id="1", media_type=media_type, title=f"{self.name} hit"
            )
        ][:limit]

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        if external_id != "1":
            raise NotFound(external_id)
        return MediaDetails(
            provider=self.name, external_id="1", media_type=media_type, title="Frieren"
        )

    async def discover(self, kind: DiscoveryKind, media_type: MediaType, **kw: Any) -> list[Any]:
        self.world.discovered.append(self.name)
        return [
            SearchResult(
                provider=self.name, external_id="d", media_type=media_type, title=f"{self.name} hot"
            )
        ]

    async def recommendations(
        self, external_id: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.world.discovered.append(self.name)
        return []


class AniList(Scripted):
    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"


class Jikan(Scripted):
    name: ClassVar[str] = "jikan"
    display_name: ClassVar[str] = "Jikan"


class Keyed(Scripted):
    name: ClassVar[str] = "keyed"
    display_name: ClassVar[str] = "Keyed"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MOVIE, MediaType.SERIES}),
        requires_api_key=True,
        options=("api_key",),
    )

    async def discover(self, *a: Any, **k: Any) -> list[Any]:  # pragma: no cover
        raise AssertionError


class Off(Scripted):
    name: ClassVar[str] = "off"
    display_name: ClassVar[str] = "Off"


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def setup(auth_client: TestClient, world: World) -> TestClient:
    app: Any = auth_client.app
    settings = app.state.settings
    settings.aggregation = AggregationSettings(
        provider_timeout=0.2, cache_images=False, discovery_cache_seconds=0
    )
    registry = ProviderRegistry(
        {"keyed": ProviderConfig(), "off": ProviderConfig(enabled=False)},
        classes={"anilist": AniList, "jikan": Jikan, "keyed": Keyed, "off": Off},
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    app.state.providers = registry
    app.state.aggregation = AggregationService(registry, settings.aggregation)
    app.state.discovery_cache = None
    return auth_client


def switch_to_bob(c: TestClient) -> None:
    c.post("/api/users", json={"username": "bob", "password": PASSWORD})
    c.post("/api/auth/logout")
    r = c.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
    assert r.status_code == 200


def switch_to_admin(c: TestClient) -> None:
    c.post("/api/auth/logout")
    r = c.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    assert r.status_code == 200


def by_name(rows: list[dict[str, Any]], key: str = "name") -> dict[str, dict[str, Any]]:
    return {r[key]: r for r in rows}


def statuses(body: dict[str, Any]) -> dict[str, str]:
    return {p["provider"]: p["status"] for p in body["providers"]}


# --- listing and toggling --------------------------------------------------------------------


def test_requires_auth(client: TestClient) -> None:
    assert client.get("/api/sources").status_code == 401
    assert client.put("/api/sources/jikan", json={"enabled": False}).status_code == 401
    assert client.post("/api/sources/jikan/test").status_code == 401


def test_list_defaults_to_enabled(setup: TestClient) -> None:
    rows = by_name(setup.get("/api/sources").json())
    assert list(rows) == ["anilist", "jikan", "keyed", "off"]  # priority, then name
    jikan = rows["jikan"]
    assert jikan["display_name"] == "Jikan"
    assert jikan["media_types"] == ["anime", "manga"]
    assert jikan["discovery"] == ["trending"] and jikan["has_recommendations"] is True
    assert jikan["globally_enabled"] and jikan["user_enabled"] and jikan["effective_enabled"]
    assert jikan["disabled_reason"] is None


def test_globally_disabled_reasons(setup: TestClient) -> None:
    rows = by_name(setup.get("/api/sources").json())
    keyed, off = rows["keyed"], rows["off"]
    assert keyed["globally_enabled"] is False and keyed["effective_enabled"] is False
    assert "api_key" in keyed["disabled_reason"]
    assert off["disabled_reason"] == "Turned off in the server configuration"
    assert off["user_enabled"] is True


def test_toggle_persists_and_can_be_reverted(setup: TestClient) -> None:
    r = setup.put("/api/sources/jikan", json={"enabled": False})
    assert r.status_code == 200
    assert r.json()["user_enabled"] is False and r.json()["effective_enabled"] is False
    assert by_name(setup.get("/api/sources").json())["jikan"]["user_enabled"] is False
    # idempotent
    assert setup.put("/api/sources/jikan", json={"enabled": False}).status_code == 200
    r = setup.put("/api/sources/jikan", json={"enabled": True})
    assert r.json()["user_enabled"] is True
    assert by_name(setup.get("/api/sources").json())["jikan"]["effective_enabled"] is True


def test_toggle_errors(setup: TestClient) -> None:
    assert setup.put("/api/sources/ghost", json={"enabled": False}).status_code == 404
    assert setup.put("/api/sources/jikan", json={}).status_code == 422
    r = setup.put("/api/sources/keyed", json={"enabled": False})
    assert r.status_code == 409 and "api_key" in r.json()["error"]["message"]
    assert setup.put("/api/sources/off", json={"enabled": False}).status_code == 409


def test_preferences_are_per_user(setup: TestClient) -> None:
    setup.put("/api/sources/jikan", json={"enabled": False})
    switch_to_bob(setup)
    assert by_name(setup.get("/api/sources").json())["jikan"]["user_enabled"] is True
    setup.put("/api/sources/anilist", json={"enabled": False})
    switch_to_admin(setup)
    rows = by_name(setup.get("/api/sources").json())
    assert rows["jikan"]["user_enabled"] is False and rows["anilist"]["user_enabled"] is True


def test_deleting_a_user_removes_preferences(setup: TestClient) -> None:
    switch_to_bob(setup)
    setup.put("/api/sources/jikan", json={"enabled": False})
    switch_to_admin(setup)
    bob = next(u for u in setup.get("/api/users").json() if u["username"] == "bob")
    assert setup.delete(f"/api/users/{bob['id']}").status_code == 204

    async def count(s: Any) -> int:
        return int(
            (await s.execute(text("select count(*) from user_provider_preference"))).scalar()
        )

    factory: Any = setup.app.state.session_factory  # type: ignore[attr-defined]

    async def go() -> int:
        async with factory() as s:
            return await count(s)

    assert setup.portal.call(go) == 0  # type: ignore[union-attr]


# --- search ----------------------------------------------------------------------------------


def test_search_skips_disabled_and_reports_it(setup: TestClient, world: World) -> None:
    setup.put("/api/sources/jikan", json={"enabled": False})
    world.slow.add("jikan")  # would time out if it were asked
    body = setup.get("/api/search", params={"q": "x", "type": "anime"}).json()
    assert statuses(body) == {"anilist": "ok", "jikan": "disabled"}
    assert [r["title"] for r in body["results"]] == ["anilist hit"]
    assert body["message"] is None
    assert all(call[0] != "jikan" for call in world.searched)
    jikan = next(p for p in body["providers"] if p["provider"] == "jikan")
    assert jikan["count"] == 0 and jikan["error"] is None


def test_search_other_user_still_asks_the_source(setup: TestClient, world: World) -> None:
    setup.put("/api/sources/jikan", json={"enabled": False})
    switch_to_bob(setup)
    body = setup.get("/api/search", params={"q": "x", "type": "anime"}).json()
    assert statuses(body) == {"anilist": "ok", "jikan": "ok"}


def test_search_without_type_reports_disabled_once(setup: TestClient) -> None:
    setup.put("/api/sources/jikan", json={"enabled": False})
    body = setup.get("/api/search", params={"q": "x"}).json()
    assert [p["provider"] for p in body["providers"]].count("jikan") == 1


def test_providers_param_restricts_request(setup: TestClient, world: World) -> None:
    body = setup.get("/api/search", params={"q": "x", "type": "anime", "providers": "jikan"}).json()
    assert statuses(body) == {"jikan": "ok"}
    assert {c[0] for c in world.searched} == {"jikan"}


def test_providers_param_is_intersected_with_user_choice(setup: TestClient, world: World) -> None:
    setup.put("/api/sources/jikan", json={"enabled": False})
    body = setup.get(
        "/api/search", params={"q": "x", "type": "anime", "providers": "jikan, anilist"}
    ).json()
    assert statuses(body) == {"anilist": "ok", "jikan": "disabled"}
    only_off = setup.get(
        "/api/search", params={"q": "x", "type": "anime", "providers": "jikan"}
    ).json()
    assert only_off["results"] == []
    assert only_off["message"] and "turned off" in only_off["message"]
    assert not any(c[0] == "jikan" for c in world.searched)


def test_providers_param_validation(setup: TestClient) -> None:
    r = setup.get("/api/search", params={"q": "x", "providers": "ghost,jikan"})
    assert r.status_code == 422 and "ghost" in r.json()["error"]["message"]
    assert setup.get("/api/search", params={"q": "x", "providers": " , "}).status_code == 422


def test_search_all_sources_disabled_gives_message_not_error(
    setup: TestClient, world: World
) -> None:
    for name in ("anilist", "jikan"):
        setup.put(f"/api/sources/{name}", json={"enabled": False})
    r = setup.get("/api/search", params={"q": "x", "type": "anime"})
    assert r.status_code == 200
    body = r.json()
    assert body["results"] == []
    assert statuses(body) == {"anilist": "disabled", "jikan": "disabled"}
    assert "anime" in body["message"] and "Settings" in body["message"]
    assert world.searched == []


def test_search_nothing_configured_has_no_message(setup: TestClient) -> None:
    body = setup.get("/api/search", params={"q": "x", "type": "movie"}).json()
    assert body["providers"] == [] and body["message"] is None


def test_library_materialisation_ignores_user_choice(setup: TestClient, world: World) -> None:
    """Adding by explicit provider is server-side: a turned-off source still works there."""
    setup.put("/api/sources/anilist", json={"enabled": False})
    r = setup.post(
        "/api/library", json={"provider": "anilist", "external_id": "1", "media_type": "anime"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["media"]["title"] == "Frieren"


# --- discovery -------------------------------------------------------------------------------


def test_discovery_skips_disabled(setup: TestClient, world: World) -> None:
    setup.put("/api/sources/jikan", json={"enabled": False})
    body = setup.get("/api/discover", params={"kind": "trending", "type": "anime"}).json()
    assert statuses(body) == {"anilist": "ok", "jikan": "disabled"}
    assert world.discovered == ["anilist"]
    assert [r["title"] for r in body["results"]] == ["anilist hot"]
    switch_to_bob(setup)
    body = setup.get("/api/discover", params={"kind": "trending", "type": "anime"}).json()
    assert statuses(body) == {"anilist": "ok", "jikan": "ok"}


def test_discovery_all_disabled_gives_message(setup: TestClient, world: World) -> None:
    for name in ("anilist", "jikan"):
        setup.put(f"/api/sources/{name}", json={"enabled": False})
    r = setup.get("/api/discover", params={"kind": "trending", "type": "anime"})
    assert r.status_code == 200
    body = r.json()
    assert body["results"] == [] and "turned off" in body["message"]
    assert world.discovered == []


def test_discovery_ignores_disabled_source_that_could_not_serve(setup: TestClient) -> None:
    # No provider offers seasonal lists here, so a disabled one is neither asked nor reported.
    setup.put("/api/sources/jikan", json={"enabled": False})
    body = setup.get("/api/discover", params={"kind": "seasonal", "type": "anime"}).json()
    assert body["providers"] == [] and body["message"] is None


def test_because_skips_disabled(setup: TestClient, world: World) -> None:
    from sqlalchemy import select

    from lumtracker.models import ExternalId, LibraryEntry, LibraryStatus, Media, User

    async def seed(s: Any) -> None:
        s.add(Media(id=1, media_type=MediaType.ANIME, title="Frieren"))
        await s.flush()
        for provider, ref in (("anilist", "1"), ("jikan", "2")):
            s.add(
                ExternalId(
                    media_id=1, media_type=MediaType.ANIME, provider=provider, external_id=ref
                )
            )
        uid = await s.scalar(select(User.id))
        s.add(LibraryEntry(user_id=uid, media_id=1, status=LibraryStatus.CURRENT))

    factory: Any = setup.app.state.session_factory  # type: ignore[attr-defined]

    async def go() -> None:
        async with factory() as s:
            await seed(s)
            await s.commit()

    setup.portal.call(go)  # type: ignore[union-attr]
    setup.put("/api/sources/jikan", json={"enabled": False})
    body = setup.get("/api/discover", params={"kind": "because", "media_id": 1}).json()
    assert statuses(body) == {"anilist": "ok", "jikan": "disabled"}
    assert world.discovered == ["anilist"]
    setup.put("/api/sources/anilist", json={"enabled": False})
    body = setup.get("/api/discover", params={"kind": "because", "media_id": 1}).json()
    assert body["message"] and "turned off" in body["message"]


# --- connection test -------------------------------------------------------------------------


def test_probe_ok_uses_tiny_request(setup: TestClient, world: World) -> None:
    r = setup.post("/api/sources/jikan/test")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["error"] is None and body["media_type"] == "anime"
    assert isinstance(body["latency_ms"], int) and body["latency_ms"] >= 0
    assert world.searched == [("jikan", "one piece", "anime", 1)]


def test_probe_media_type_choice(setup: TestClient, world: World) -> None:
    r = setup.post("/api/sources/jikan/test", params={"media_type": "manga"})
    assert r.json()["media_type"] == "manga"
    assert (
        setup.post("/api/sources/anilist/test", params={"media_type": "movie"}).status_code == 422
    )
    assert world.searched[-1][2] == "manga"


def test_probe_works_for_user_disabled_source(setup: TestClient) -> None:
    setup.put("/api/sources/jikan", json={"enabled": False})
    assert setup.post("/api/sources/jikan/test").json()["ok"] is True


def test_probe_failure_timeout_and_crash(setup: TestClient, world: World) -> None:
    app: Any = setup.app
    app.state.source_probe_throttle = ProbeThrottle(0)
    world.broken.add("jikan")
    body = setup.post("/api/sources/jikan/test").json()
    assert body["ok"] is False and body["error"] == "boom"
    world.broken.clear()
    world.slow.add("jikan")
    body = setup.post("/api/sources/jikan/test").json()
    assert body["ok"] is False and body["error"] == "timed out after 0.2s"
    assert 150 <= body["latency_ms"] < 2000
    world.slow.clear()
    world.crash.add("jikan")
    body = setup.post("/api/sources/jikan/test").json()
    assert body["error"] == "unexpected error: RuntimeError"  # no internals leaked
    assert "secret" not in str(body)


def test_probe_never_leaks_credentials(setup: TestClient, world: World) -> None:
    app: Any = setup.app
    app.state.source_probe_throttle = ProbeThrottle(0)
    app.state.providers._instances["jikan"].options = {"api_key": "s3cr3t-value"}
    world.broken.add("jikan")
    world.leak = "GET https://x/search?api_key=s3cr3t-value&q=a failed; token s3cr3t-value"
    body = setup.post("/api/sources/jikan/test").json()
    assert "s3cr3t" not in body["error"] and "***" in body["error"]


def test_probe_errors(setup: TestClient) -> None:
    assert setup.post("/api/sources/ghost/test").status_code == 404
    r = setup.post("/api/sources/keyed/test")
    assert r.status_code == 409 and "api_key" in r.json()["error"]["message"]


def test_probe_rate_limit_per_user_and_provider(setup: TestClient) -> None:
    assert setup.post("/api/sources/jikan/test").status_code == 200
    r = setup.post("/api/sources/jikan/test")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert setup.post("/api/sources/anilist/test").status_code == 200  # other provider
    switch_to_bob(setup)
    assert setup.post("/api/sources/jikan/test").status_code == 200  # other user


def test_throttle_window_and_eviction() -> None:
    now = [0.0]
    t = ProbeThrottle(5, clock=lambda: now[0], max_keys=2)
    assert t.acquire(1, "a") is None
    assert t.acquire(1, "a") == pytest.approx(5)
    now[0] = 3
    assert t.acquire(1, "a") == pytest.approx(2)
    assert t.acquire(2, "a") is None
    now[0] = 6  # first window over; table is full so stale keys are pruned
    assert t.acquire(3, "a") is None
    assert t.acquire(1, "a") is None


def test_helpers() -> None:
    p = Jikan({"api_key": "abcdefgh", "lang": "en"}, world=World())
    assert scrub("bad abcdefgh at ?key=zzz&x=1", p) == "bad *** at ?key=***&x=1"
    assert probe_media_type(p, None) is MediaType.ANIME
    assert probe_media_type(p, MediaType.MOVIE) is None
    movie_only = Keyed(world=World())
    assert probe_media_type(movie_only, None) is MediaType.MOVIE
    assert issubclass(ProviderConfigError, Exception)


# --- migration -------------------------------------------------------------------------------


async def test_migration_on_populated_database(tmp_path: Path) -> None:
    from alembic import command
    from alembic.config import Config

    from lumtracker.db import alembic_config

    url = f"sqlite+aiosqlite:///{tmp_path / 'm.db'}"
    cfg: Config = alembic_config(url)

    def run(fn: Any, *args: Any) -> None:
        fn(cfg, *args)

    await asyncio.to_thread(run, command.upgrade, "0008")
    engine = create_sync_engine(sync_url(url))
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into user (username, password_hash, is_admin, created_at) "
                    "values ('old', 'x', 1, '2026-01-01 00:00:00')"
                )
            )
        assert "user_provider_preference" not in inspect(engine).get_table_names()
        await asyncio.to_thread(run, command.upgrade, "head")
        with engine.begin() as conn:
            assert conn.execute(text("select count(*) from user")).scalar() == 1
            assert conn.execute(text("select count(*) from user_provider_preference")).scalar() == 0
            conn.execute(text("insert into user_provider_preference values (1, 'jikan', 0)"))
            conn.execute(text("delete from user"))  # cascades (pragma set by the app engine only)
        await asyncio.to_thread(run, command.downgrade, "0008")
        assert "user_provider_preference" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()
    await run_migrations(url)  # and forward again on the same file
