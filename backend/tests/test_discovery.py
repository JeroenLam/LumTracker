"""Discovery service and ``GET /api/discover`` with scripted providers.

Covers exclusion of tracked/franchise works, cross-provider de-duplication, per-provider
failure reporting, providers without the capability and the short-lived cache.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lumtracker.config import AggregationSettings
from lumtracker.models import (
    ExternalId,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaRelation,
    MediaTitle,
    MediaType,
    RelationType,
    TitleKind,
    User,
)
from lumtracker.providers import (
    DiscoveryKind,
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderRegistry,
    ProviderUnavailable,
    SearchResult,
    Season,
    season_of,
)


@dataclass
class World:
    lists: dict[str, list[SearchResult]] = field(default_factory=dict)
    recs: dict[str, list[SearchResult]] = field(default_factory=dict)
    broken: set[str] = field(default_factory=set)
    crash: set[str] = field(default_factory=set)
    slow: set[str] = field(default_factory=set)
    calls: list[tuple[str, str, str, Season | None, int | None, int]] = field(default_factory=list)


class Scripted(MetadataProvider):
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MANGA}),
        discovery=frozenset(DiscoveryKind),
        has_recommendations=True,
    )

    def __init__(self, options: Mapping[str, Any] | None = None, *, world: World) -> None:
        super().__init__(options)
        self.world = world

    def can_discover(self, kind: DiscoveryKind, media_type: MediaType) -> bool:
        if kind is DiscoveryKind.SEASONAL and media_type is not MediaType.ANIME:
            return False
        return super().can_discover(kind, media_type)

    async def _maybe_fail(self) -> None:
        if self.name in self.world.slow:
            await asyncio.sleep(5)
        if self.name in self.world.broken:
            raise ProviderUnavailable("boom", provider=self.name)
        if self.name in self.world.crash:
            raise RuntimeError("bug")

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        return []

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        raise NotFound(external_id)

    async def discover(
        self,
        kind: DiscoveryKind,
        media_type: MediaType,
        *,
        season: Season | None = None,
        year: int | None = None,
        limit: int = 20,
    ) -> list[SearchResult]:
        self.world.calls.append((self.name, kind.value, media_type.value, season, year, limit))
        await self._maybe_fail()
        hits = self.world.lists.get(self.name, [])
        return [h for h in hits if h.media_type == media_type][:limit]

    async def recommendations(
        self, external_id: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.world.calls.append((self.name, "because", media_type.value, None, None, limit))
        await self._maybe_fail()
        return self.world.recs.get(f"{self.name}:{external_id}", [])[:limit]


class AniList(Scripted):
    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"


class Jikan(Scripted):
    name: ClassVar[str] = "jikan"
    display_name: ClassVar[str] = "Jikan"


class PlainSource(Scripted):
    """No discovery capability at all (like MangaDex)."""

    name: ClassVar[str] = "plain"
    display_name: ClassVar[str] = "Plain"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MANGA})
    )

    async def discover(self, *a: Any, **k: Any) -> list[SearchResult]:  # pragma: no cover
        raise AssertionError("must never be asked")

    async def recommendations(self, *a: Any, **k: Any) -> list[SearchResult]:  # pragma: no cover
        raise AssertionError("must never be asked")


def hit(provider: str, ref: str, title: str, **kw: Any) -> SearchResult:
    base: dict[str, Any] = {
        "provider": provider,
        "external_id": ref,
        "media_type": MediaType.ANIME,
        "title": title,
    }
    return SearchResult(**{**base, **kw})


FRIEREN = ("anilist", "154587", "Frieren")
SEQUEL = ("anilist", "170068", "Frieren Season 2")
SLAYER = ("anilist", "101922", "Demon Slayer")
FRESH = ("anilist", "777", "Brand New Show")


@pytest.fixture
def world() -> World:
    w = World()
    w.lists = {
        "anilist": [
            hit(*FRIEREN),
            hit(*SEQUEL),
            hit(*SLAYER, year=2019),
            hit(*FRESH),
            hit("anilist", "m1", "A Manga", media_type=MediaType.MANGA),
        ],
        "jikan": [
            hit("jikan", "52991", "Sousou no Frieren"),  # same work as FRIEREN via mal id
            hit("jikan", "38000", "Demon Slayer", year=2019),  # same as SLAYER by title
            hit("jikan", "999", "Frieren"),  # unmapped, but a tracked title
        ],
    }
    w.recs = {
        "anilist:154587": [hit(*SEQUEL), hit(*SLAYER), hit(*FRIEREN), hit(*FRESH)],
        "jikan:52991": [hit("jikan", "38000", "Demon Slayer", year=2019)],
    }
    return w


def run(c: TestClient, fn: Any) -> Any:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def go() -> Any:
        async with factory() as s:
            out = await fn(s)
            await s.commit()
            return out

    return c.portal.call(go)  # type: ignore[union-attr]


@pytest.fixture
def setup(auth_client: TestClient, world: World) -> TestClient:
    """Signed-in client; providers are scripted fakes; library holds Frieren (media 1).

    Media 2 (Frieren Season 2) is an *untracked* sequel of media 1, so it belongs to the same
    franchise and must never be suggested.
    """
    app: Any = auth_client.app
    app.state.settings.aggregation = AggregationSettings(
        provider_timeout=0.2, cache_images=False, discovery_cache_seconds=0
    )
    app.state.providers = ProviderRegistry(
        classes={"anilist": AniList, "jikan": Jikan, "plain": PlainSource},
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    app.state.discovery_cache = None

    async def seed(s: Any) -> None:
        s.add_all(
            [
                Media(
                    id=1, media_type=MediaType.ANIME, title="Frieren", start_date=date(2023, 9, 29)
                ),
                Media(id=2, media_type=MediaType.ANIME, title="Frieren Season 2"),
                Media(id=3, media_type=MediaType.ANIME, title="Untracked Lone Work"),
            ]
        )
        await s.flush()
        s.add_all(
            [
                ExternalId(
                    media_id=1, media_type=MediaType.ANIME, provider="anilist", external_id="154587"
                ),
                ExternalId(
                    media_id=1, media_type=MediaType.ANIME, provider="mal", external_id="52991"
                ),
                ExternalId(
                    media_id=2, media_type=MediaType.ANIME, provider="anilist", external_id="170068"
                ),
                MediaRelation(source_id=1, target_id=2, relation_type=RelationType.SEQUEL),
                MediaTitle(media_id=1, kind=TitleKind.ENGLISH, title="Frieren"),
            ]
        )
        uid = await s.scalar(select(User.id))
        s.add(LibraryEntry(user_id=uid, media_id=1, status=LibraryStatus.CURRENT))

    run(auth_client, seed)
    return auth_client


def titles(body: dict[str, Any]) -> list[str]:
    return [r["title"] for r in body["results"]]


def statuses(body: dict[str, Any]) -> dict[str, str]:
    return {p["provider"]: p["status"] for p in body["providers"]}


# -- lists -----------------------------------------------------------------------------------


def test_requires_auth(client: TestClient) -> None:
    assert client.get("/api/discover", params={"kind": "trending"}).status_code == 401


def test_trending_excludes_library_franchise_and_duplicates(setup: TestClient) -> None:
    body = setup.get("/api/discover", params={"kind": "trending", "type": "anime"}).json()
    assert body["kind"] == "trending" and body["because"] is None
    # Frieren (in library, by anilist id AND by mal id), its untracked sequel (same franchise),
    # and the unmapped "Frieren" (tracked title) are all gone; Demon Slayer appears once.
    assert titles(body) == ["Demon Slayer", "Brand New Show"]
    slayer = body["results"][0]
    assert [s["provider"] for s in slayer["sources"]] == ["anilist", "jikan"]
    assert slayer["in_library"] is False and slayer["library_entry_id"] is None
    assert all(not r["in_library"] for r in body["results"])
    assert statuses(body) == {"anilist": "ok", "jikan": "ok"}  # "plain" is never asked
    counts = {p["provider"]: p["count"] for p in body["providers"]}
    assert counts == {"anilist": 4, "jikan": 3}


def test_nothing_in_library_ever_listed(setup: TestClient) -> None:
    for kind in ("trending", "popular", "seasonal"):
        body = setup.get("/api/discover", params={"kind": kind}).json()
        assert all(not r["in_library"] for r in body["results"])
        assert "Frieren" not in titles(body)
        assert "Frieren Season 2" not in titles(body)


def test_adding_to_library_removes_from_next_list(setup: TestClient, world: World) -> None:
    before = setup.get("/api/discover", params={"kind": "popular", "type": "anime"}).json()
    assert "Brand New Show" in titles(before)

    async def track(s: Any) -> None:
        s.add(Media(id=9, media_type=MediaType.ANIME, title="Brand New Show"))
        await s.flush()
        s.add(
            ExternalId(
                media_id=9, media_type=MediaType.ANIME, provider="anilist", external_id="777"
            )
        )
        uid = await s.scalar(select(User.id))
        s.add(LibraryEntry(user_id=uid, media_id=9, status=LibraryStatus.PLANNING))

    run(setup, track)
    after = setup.get("/api/discover", params={"kind": "popular", "type": "anime"}).json()
    assert titles(after) == ["Demon Slayer"]


def test_other_users_library_does_not_exclude(setup: TestClient) -> None:
    async def other(s: Any) -> None:
        s.add(User(username="bob", password_hash="x", is_admin=False))
        await s.flush()
        bob = await s.scalar(select(User.id).where(User.username == "bob"))
        s.add(Media(id=9, media_type=MediaType.ANIME, title="Brand New Show"))
        await s.flush()
        s.add(
            ExternalId(
                media_id=9, media_type=MediaType.ANIME, provider="anilist", external_id="777"
            )
        )
        s.add(LibraryEntry(user_id=bob, media_id=9, status=LibraryStatus.COMPLETED))

    run(setup, other)
    body = setup.get("/api/discover", params={"kind": "popular", "type": "anime"}).json()
    brand_new = next(r for r in body["results"] if r["title"] == "Brand New Show")
    assert brand_new["media_id"] == 9 and brand_new["in_library"] is False


def test_all_media_types_and_seasonal_only_for_anime(setup: TestClient, world: World) -> None:
    body = setup.get("/api/discover", params={"kind": "trending"}).json()
    assert "A Manga" in titles(body)
    seasonal = setup.get("/api/discover", params={"kind": "seasonal"}).json()
    assert "A Manga" not in titles(seasonal)
    called = {(c[0], c[2]) for c in world.calls if c[1] == "seasonal"}
    assert called == {("anilist", "anime"), ("jikan", "anime")}


def test_module_scopes_lists(setup: TestClient) -> None:
    def get(**q: str) -> dict[str, Any]:
        r = setup.get("/api/discover", params={"kind": "trending", **q})
        assert r.status_code == 200, r.text
        return dict(r.json())

    assert "A Manga" not in titles(get(module="watch"))
    assert "Demon Slayer" in titles(get(module="watch"))
    assert titles(get(module="read")) == ["A Manga"]
    assert titles(get(module="watch", type="anime")) == ["Demon Slayer", "Brand New Show"]
    outside = get(module="read", type="anime")  # a type outside the module: empty, not an error
    assert outside["results"] == [] and outside["providers"] == []
    games = get(module="games")
    assert games["results"] == [] and games["providers"] == []


def test_module_scopes_because(setup: TestClient) -> None:
    ok = setup.get("/api/discover", params={"kind": "because", "media_id": 1, "module": "watch"})
    assert titles(ok.json()) == ["Demon Slayer", "Brand New Show"]
    # Frieren is anime: outside Read, nothing is asked, but the source is still reported.
    body = setup.get(
        "/api/discover", params={"kind": "because", "media_id": 1, "module": "read"}
    ).json()
    assert body["results"] == [] and body["providers"] == []
    assert body["because"]["title"] == "Frieren"


def test_seasonal_defaults_to_current_season_and_passes_explicit_one(
    setup: TestClient, world: World
) -> None:
    today = datetime.now(UTC).date()
    body = setup.get("/api/discover", params={"kind": "seasonal", "type": "anime"}).json()
    assert body["season"] == season_of(today).value and body["year"] == today.year
    body = setup.get(
        "/api/discover",
        params={"kind": "seasonal", "type": "anime", "season": "fall", "year": 2024},
    ).json()
    assert (body["season"], body["year"]) == ("fall", 2024)
    last = [c for c in world.calls if c[1] == "seasonal"][-1]
    assert last[3] is Season.FALL and last[4] == 2024


def test_overfetch_and_limit(setup: TestClient, world: World) -> None:
    body = setup.get(
        "/api/discover", params={"kind": "popular", "type": "anime", "limit": 1}
    ).json()
    assert titles(body) == ["Demon Slayer"]
    assert {c[5] for c in world.calls} == {2}  # asked for twice the page, to survive exclusion


# -- graceful degradation ----------------------------------------------------------------------


def test_partial_failure_degrades(setup: TestClient, world: World) -> None:
    world.broken.add("jikan")
    world.crash.add("anilist")
    body = setup.get("/api/discover", params={"kind": "trending", "type": "anime"}).json()
    status = {p["provider"]: p for p in body["providers"]}
    assert status["jikan"]["status"] == "failed" and "boom" in status["jikan"]["error"]
    assert status["anilist"]["status"] == "failed" and "RuntimeError" in status["anilist"]["error"]
    assert body["results"] == []

    world.crash.clear()
    body = setup.get("/api/discover", params={"kind": "trending", "type": "anime"}).json()
    assert statuses(body) == {"anilist": "ok", "jikan": "failed"}
    assert titles(body) == ["Demon Slayer", "Brand New Show"]


def test_timeout_is_reported(setup: TestClient, world: World) -> None:
    world.slow.add("jikan")
    r = setup.get("/api/discover", params={"kind": "popular", "type": "anime"})
    assert r.status_code == 200
    body = r.json()
    assert statuses(body) == {"anilist": "ok", "jikan": "timed_out"}
    assert titles(body) == ["Demon Slayer", "Brand New Show"]


def test_no_capable_provider_gives_empty_result(setup: TestClient) -> None:
    app: Any = setup.app
    app.state.providers = ProviderRegistry(
        classes={"plain": PlainSource},
        factory=lambda cls, o: cls(o, world=World()),  # type: ignore[call-arg]
    )
    body = setup.get("/api/discover", params={"kind": "trending"}).json()
    assert body["results"] == [] and body["providers"] == []
    body = setup.get("/api/discover", params={"kind": "because", "media_id": 1}).json()
    assert body["results"] == [] and body["providers"] == []
    assert body["because"]["title"] == "Frieren"


# -- because ---------------------------------------------------------------------------------


def test_because_by_media_id_and_entry_id(setup: TestClient, world: World) -> None:
    entry_id = setup.get("/api/library").json()["items"][0]["id"]
    by_media = setup.get("/api/discover", params={"kind": "because", "media_id": 1}).json()
    by_entry = setup.get("/api/discover", params={"kind": "because", "entry_id": entry_id}).json()
    assert by_media == by_entry
    assert by_media["because"] == {"media_id": 1, "title": "Frieren", "media_type": "anime"}
    # the source itself and its (untracked) sequel are not "similar works"
    assert titles(by_media) == ["Demon Slayer", "Brand New Show"]
    assert statuses(by_media) == {"anilist": "ok", "jikan": "ok"}
    asked = {c[0] for c in world.calls}
    assert asked == {"anilist", "jikan"}  # jikan was reached through the stored mal id


def test_because_skips_providers_without_a_mapping(setup: TestClient, world: World) -> None:
    async def drop_mal(s: Any) -> None:
        from sqlalchemy import delete

        await s.execute(delete(ExternalId).where(ExternalId.provider == "mal"))

    run(setup, drop_mal)
    body = setup.get("/api/discover", params={"kind": "because", "media_id": 1}).json()
    assert statuses(body) == {"anilist": "ok"}


def test_because_source_not_in_library_still_excludes_itself(setup: TestClient) -> None:
    body = setup.get("/api/discover", params={"kind": "because", "media_id": 3}).json()
    assert body["because"]["title"] == "Untracked Lone Work"
    assert body["results"] == [] and body["providers"] == []  # no provider ids for media 3


def test_because_errors(setup: TestClient) -> None:
    assert setup.get("/api/discover", params={"kind": "because"}).status_code == 422
    both = {"kind": "because", "media_id": 1, "entry_id": 1}
    assert setup.get("/api/discover", params=both).status_code == 422
    assert setup.get("/api/discover", params={"kind": "because", "media_id": 99}).status_code == 404
    assert setup.get("/api/discover", params={"kind": "because", "entry_id": 99}).status_code == 404


def test_because_other_users_entry_is_404(setup: TestClient) -> None:
    async def other(s: Any) -> int:
        s.add(User(username="bob", password_hash="x", is_admin=False))
        await s.flush()
        bob = await s.scalar(select(User.id).where(User.username == "bob"))
        e = LibraryEntry(user_id=bob, media_id=3, status=LibraryStatus.PLANNING)
        s.add(e)
        await s.flush()
        return int(e.id)

    bobs = run(setup, other)
    assert (
        setup.get("/api/discover", params={"kind": "because", "entry_id": bobs}).status_code == 404
    )


def test_parameter_validation(setup: TestClient) -> None:
    assert setup.get("/api/discover").status_code == 422
    assert setup.get("/api/discover", params={"kind": "nope"}).status_code == 422
    assert setup.get("/api/discover", params={"kind": "trending", "media_id": 1}).status_code == 422
    assert (
        setup.get("/api/discover", params={"kind": "trending", "season": "fall"}).status_code == 422
    )
    assert setup.get("/api/discover", params={"kind": "trending", "year": 2024}).status_code == 422
    assert setup.get("/api/discover", params={"kind": "seasonal", "season": "x"}).status_code == 422
    assert setup.get("/api/discover", params={"kind": "popular", "limit": 0}).status_code == 422


# -- cache -----------------------------------------------------------------------------------


def test_provider_lists_are_cached_but_library_is_not(setup: TestClient, world: World) -> None:
    app: Any = setup.app
    app.state.settings.aggregation = AggregationSettings(
        provider_timeout=0.2, cache_images=False, discovery_cache_seconds=60
    )
    app.state.discovery_cache = None
    params = {"kind": "popular", "type": "anime"}
    first = setup.get("/api/discover", params=params).json()
    n = len(world.calls)
    second = setup.get("/api/discover", params=params).json()
    assert len(world.calls) == n  # served from the cache
    assert first == second

    async def track(s: Any) -> None:
        s.add(Media(id=9, media_type=MediaType.ANIME, title="Demon Slayer"))
        await s.flush()
        s.add(
            ExternalId(
                media_id=9, media_type=MediaType.ANIME, provider="anilist", external_id="101922"
            )
        )
        uid = await s.scalar(select(User.id))
        s.add(LibraryEntry(user_id=uid, media_id=9, status=LibraryStatus.PLANNING))

    run(setup, track)
    third = setup.get("/api/discover", params=params).json()
    assert len(world.calls) == n  # still cached ...
    assert titles(third) == ["Brand New Show"]  # ... yet the new library entry is honoured


def test_failures_are_not_cached(setup: TestClient, world: World) -> None:
    app: Any = setup.app
    app.state.settings.aggregation = AggregationSettings(
        provider_timeout=0.2, cache_images=False, discovery_cache_seconds=60
    )
    app.state.discovery_cache = None
    world.broken.add("anilist")
    params = {"kind": "popular", "type": "anime"}
    assert statuses(setup.get("/api/discover", params=params).json())["anilist"] == "failed"
    world.broken.clear()
    assert statuses(setup.get("/api/discover", params=params).json())["anilist"] == "ok"


def test_cache_disabled_with_zero_ttl(setup: TestClient, world: World) -> None:
    params = {"kind": "popular", "type": "anime"}
    setup.get("/api/discover", params=params)
    n = len(world.calls)
    setup.get("/api/discover", params=params)
    assert len(world.calls) == 2 * n
